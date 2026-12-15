"""Exercise the UI's model configuration without any external requests or real credentials."""

import gzip
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from inkleaf.notebook.llm import OPENAI, Client


@pytest.fixture
def provider():
    calls = []

    class API(BaseHTTPRequestHandler):
        def send_json(self, code, data):
            body = gzip.compress(json.dumps(data).encode())
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Encoding", "gzip")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            calls.append((self.path, self.headers.get("Authorization"), None))
            self.send_json(200, {"data": [{"id": "abc"}, {"id": "abc"}, {"id": "z"}, {}]})

        def do_POST(self):
            data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            calls.append((self.path, self.headers.get("Authorization"), data))
            if self.path.startswith("/deny/"):
                return self.send_json(
                    401, {"message": "never echo this diagnostic or the user key"}
                )
            if self.path.startswith("/redirect/"):
                self.send_response(302)
                self.send_header("Location", "/unexpected")
                self.end_headers()
                return
            if self.path.endswith("/responses"):
                return self.send_json(
                    200,
                    {
                        "status": "completed",
                        "output": [
                            {"type": "reasoning", "content": []},
                            {
                                "type": "message",
                                "role": "assistant",
                                "content": [{"type": "output_text", "text": "# A"}],
                            },
                        ],
                    },
                )
            self.send_json(
                200,
                {
                    "choices": [
                        {
                            "finish_reason": "stop",
                            "message": {"content": "<think>hidden</think># A"},
                        }
                    ]
                },
            )

    with ThreadingHTTPServer(("127.0.0.1", 0), API) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}", calls
        finally:
            server.shutdown()
            thread.join(5)


@pytest.mark.parametrize(
    ("protocol", "route"), [("chat", "/chat/completions"), ("responses", "/responses")]
)
def test_web_config_works_with_no_environment(monkeypatch, provider, protocol, route):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    root, calls = provider
    config = {
        "protocol": protocol,
        "base_url": root + "/v1" + route + "/",
        "api_key": "one-tab-only",
    }
    assert Client.from_form(config, listing=True).models() == ["abc", "z"]
    config["model"] = "abc"
    client = Client.from_form(config)
    assert client.test() == {"ok": True, "model": "abc"}
    assert client.complete("guide", "sample material", 300) == "# A"
    assert [path for path, _, _ in calls] == ["/v1/models", "/v1" + route, "/v1" + route]
    assert all(header == "Bearer one-tab-only" for _, header, _ in calls)
    test = calls[1][2]
    data = calls[2][2]
    assert "one-tab-only" not in repr(client) + json.dumps(data)
    assert "sample material" not in json.dumps(test)
    if protocol == "responses":
        assert (
            data["input"] == "sample material"
            and not data["store"]
            and data["instructions"] == "guide"
        )
    else:
        assert data["messages"] == [
            {"role": "system", "content": "guide"},
            {"role": "user", "content": "sample material"},
        ]
    assert data["model"] == "abc"


def test_system_key_is_opt_in_and_only_for_the_official_api(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "existing-server-key")
    config = {"protocol": "responses", "base_url": OPENAI, "model": "gpt-6.2-sol"}
    with pytest.raises(ValueError, match="API Key"):
        Client.from_form(config)
    assert Client.from_form({**config, "api_key": "from-form"}).key == "from-form"
    config["use_system_key"] = True
    assert Client.from_form(config).key == "existing-server-key"
    for destination in [
        "https://api.openai.com.example.invalid/v1",
        OPENAI + "/proxy",
        "http://localhost:1111/v1",
        "https://api.openai.com:8443/v1",
    ]:
        with pytest.raises(ValueError, match="官方"):
            Client.from_form({**config, "base_url": destination})


@pytest.mark.parametrize(
    "url",
    [
        "http://example.invalid/v1",
        "https://name:secret@example.invalid/v1",
        "https://example.invalid/v1?token=secret",
        "https://example.invalid/v1#key",
        "file:///tmp/key",
        "https://example.invalid/v1/../other",
        "https://example.invalid/v1/responses",
    ],
)
def test_reject_bad_config(url):
    with pytest.raises(ValueError):
        Client.from_form({"protocol": "chat", "base_url": url, "model": "abc", "api_key": "tab"})


def test_do_not_follow_redirect_or_relay_error_message(provider):
    root, calls = provider
    for path, status in [("redirect", 302), ("deny", 401)]:
        client = Client.from_form(
            {
                "protocol": "chat",
                "base_url": root + "/" + path,
                "model": "abc",
                "api_key": "test-token",
            }
        )
        with pytest.raises(ValueError, match=f"HTTP {status}") as err:
            client.test()
        assert "test-token" not in str(err.value) and "diagnostic" not in str(err.value)
    assert len(calls) == 2


@pytest.mark.parametrize(
    ("protocol", "reply"),
    [
        ("responses", {"status": "incomplete", "output_text": "partial"}),
        ("chat", {"choices": [{"finish_reason": "length", "message": {"content": "partial"}}]}),
        ("responses", {"output": []}),
        ("chat", {"choices": []}),
    ],
)
def test_missing_or_incomplete_text_is_not_a_note(monkeypatch, protocol, reply):
    monkeypatch.setattr(Client, "_request", lambda *args, **kwargs: reply)
    client = Client(OPENAI, protocol, "test", "")
    with pytest.raises(ValueError, match="未完成|正文"):
        client.complete("", "test", 128)
