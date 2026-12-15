"""Request-scoped LLM clients for the local editor. Never persist or echo a credential."""

import gzip
import http.client
import io
import json
import os
import re
import urllib.error
import urllib.request
import zlib
from dataclasses import dataclass, field
from urllib.parse import urlsplit

OPENAI = "https://api.openai.com/v1"
ROUTES = {"responses": "/responses", "chat": "/chat/completions"}
LOOPBACK = {"localhost", "127.0.0.1", "::1"}
MAX_REPLY = 4_000_000


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def has_system_key():
    return bool(os.environ.get("OPENAI_API_KEY", "").strip())


def _base_url(value, protocol):
    if not isinstance(value, str) or not re.fullmatch(r"[!-~]{1,1024}", value):
        raise ValueError("请填写有效的接口地址")
    try:
        url = urlsplit(value)
        host = url.hostname
        port = url.port
    except ValueError:
        raise ValueError("接口地址或端口无效") from None
    if not host or port == 0 or any(ch in value for ch in "\\?#@") or "%" in url.netloc:
        raise ValueError("接口地址不能含密钥、查询参数或片段")
    if url.scheme != "https" and not (url.scheme == "http" and host in LOOPBACK):
        raise ValueError("远程接口请使用 HTTPS，本机接口可使用 HTTP")
    path = url.path.rstrip("/")
    for name, route in ROUTES.items():
        if path.endswith(route):
            if name != protocol:
                raise ValueError("接口地址与所选协议不一致，请检查请求路径")
            path = path.removesuffix(route)
            break
    if not path and url.path.rstrip("/") == "":
        path = "/v1"
    if not re.fullmatch(r"[/a-zA-Z0-9_~.\-]*", path) or ".." in path.split("/"):
        raise ValueError("接口路径无效，请填写服务商提供的 Base URL")
    return f"{url.scheme}://{url.netloc}{path}"


def _read_text(result, protocol):
    try:
        if protocol == "responses":
            if result.get("status") == "incomplete":
                raise ValueError("模型未完成输出，请缩短材料或减少目标页数")
            if result.get("status", "completed") != "completed":
                raise ValueError("模型未能完成请求，请检查接口和模型设置")
            text = "\n".join(
                part["text"]
                for item in result.get("output", [])
                if item.get("type") == "message" and item.get("role", "assistant") == "assistant"
                for part in item["content"]
                if part.get("type") == "output_text"
            ) or result.get("output_text", "")
        else:
            choice = result["choices"][0]
            if choice.get("finish_reason") == "length":
                raise ValueError("模型未完成输出，请缩短材料或减少目标页数")
            text = choice["message"]["content"]
            if isinstance(text, list):
                text = "\n".join(part["text"] for part in text if part.get("type") == "text")
        if not isinstance(text, str):
            raise TypeError
        text = re.sub(r"(?is)^\s*<think>.*?</think>", "", text).strip()
        if not text:
            raise KeyError
        return text
    except (AttributeError, IndexError, KeyError, TypeError):
        raise ValueError("没有收到模型正文，请检查接口协议和模型名称") from None


@dataclass(frozen=True)
class Client:
    base: str
    protocol: str
    model: str
    key: str = field(repr=False)

    @classmethod
    def from_form(cls, config, *, listing=False):
        if not isinstance(config, dict):
            raise TypeError("请刷新网页并在「AI 整理」中确认模型设置")
        protocol = config.get("protocol")
        if protocol not in ("chat", "responses"):
            raise ValueError("请选择 Responses 或 Chat Completions 协议")
        base = _base_url(config.get("base_url"), protocol)
        model = config.get("model", "")
        if (
            not isinstance(model, str)
            or len(model) > 180
            or not model.isprintable()
            or (not listing and not model.strip())
        ):
            raise ValueError("请输入有效的模型名称")
        key = config.get("api_key", "")
        if config.get("use_system_key") is True:
            if base != OPENAI or key:
                raise ValueError("本机 OpenAI 密钥只能用于 OpenAI 官方接口")
            key = os.environ.get("OPENAI_API_KEY", "").strip()
        if not isinstance(key, str) or not re.fullmatch(r"[!-~]{0,8192}", key):
            raise ValueError("API Key 格式无效，请检查空格和换行")
        if not key and urlsplit(base).hostname not in LOOPBACK:
            raise ValueError("请在「模型设置」中填写 API Key")
        return cls(base, protocol, model.strip(), key)

    def _request(self, path, data=None, *, timeout=180):
        # Avoid proxies for local servers. Never forward credentials through redirects.
        local = urlsplit(self.base).hostname in LOOPBACK
        handlers = [_NoRedirect()]
        if local:
            handlers.append(urllib.request.ProxyHandler({}))
        body = None if data is None else json.dumps(data, ensure_ascii=False).encode()
        req = urllib.request.Request(
            self.base + path,
            data=body,
            headers={"Accept": "application/json", "Accept-Encoding": "gzip"},
        )
        if body is not None:
            req.add_header("Content-Type", "application/json")
        if self.key:
            req.add_unredirected_header("Authorization", "Bearer " + self.key)
        try:
            with urllib.request.build_opener(*handlers).open(req, timeout=timeout) as res:
                raw = res.read(MAX_REPLY + 1)
                if (
                    len(raw) <= MAX_REPLY
                    and res.getheader("Content-Encoding", "").lower() == "gzip"
                ):
                    with gzip.GzipFile(fileobj=io.BytesIO(raw)) as stream:
                        raw = stream.read(MAX_REPLY + 1)
            if len(raw) <= MAX_REPLY and isinstance(reply := json.loads(raw), dict):
                return reply
        except urllib.error.HTTPError as exc:
            exc.close()
            hint = {
                400: "请检查模型和协议是否匹配",
                401: "API Key 无效或已过期",
                402: "请检查接口账户余额",
                403: "没有该模型的访问权限，请核对密钥和模型",
                404: "请核对接口地址和模型名",
                429: "已达到接口限额，请检查额度或稍后重试",
            }.get(exc.code, "请检查接口地址，或稍后重试")
            raise ValueError(f"接口返回 HTTP {exc.code}，{hint}") from None
        except TimeoutError:
            raise ValueError("模型响应超时，请稍后再试或缩短材料") from None
        except (OSError, http.client.HTTPException):
            raise ValueError("无法连接模型服务，请检查接口地址、网络和证书") from None
        except (ValueError, RecursionError, EOFError, zlib.error):
            pass
        raise ValueError("接口没有返回有效的 JSON，请检查接口地址和协议")

    def models(self):
        data = self._request("/models", timeout=20).get("data")
        names = sorted(
            {
                item["id"]
                for item in (data if isinstance(data, list) else [])
                if isinstance(item, dict)
                and isinstance(item.get("id"), str)
                and 0 < len(item["id"]) <= 180
                and item["id"].isprintable()
            }
        )
        if not names:
            raise ValueError("接口未提供模型列表，请手动填写模型名")
        return names

    def complete(self, system, prompt, budget, *, timeout=180):
        data = {"model": self.model}
        if self.protocol == "responses":
            data.update(instructions=system, input=prompt, max_output_tokens=budget, store=False)
            if self.base == OPENAI and self.model.startswith(("gpt-5", "gpt-6")):
                data["reasoning"] = {"effort": "low"}
        else:
            data["messages"] = [
                {"role": "system", "content": system},
                {"role": "user", "content": prompt},
            ]
            if self.base == OPENAI:
                data.update(max_completion_tokens=budget, store=False)
            else:
                data["max_tokens"] = budget
        return _read_text(
            self._request(ROUTES[self.protocol], data, timeout=timeout), self.protocol
        )

    def test(self):
        # Test inference without sending any document data or returning arbitrary server text.
        self.complete("Reply with OK only.", "OK", 256, timeout=45)
        return {"ok": True, "model": self.model}
