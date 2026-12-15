"use strict";

// Only an explicit test, model lookup or arrange action contacts the provider.
// This state is independent of document snapshots, undo and exported drafts.
const modelSettings = (() => {
  const el = (id) => document.getElementById(id);
  const ui = Object.fromEntries(
    Array.from(document.querySelectorAll("[id^=llm]"), (node) => [node.id.slice(3), node]),
  );
  const official = "https://api.openai.com/v1";
  const defaultModel = "gpt-6.2-sol";
  const prefsName = "inkleaf.llm.v1";
  const tabName = "inkleaf.llm.tab.v1";
  let request,
    hasKey = false,
    settings,
    pending = 0;

  function parseBase(input, protocol) {
    let url;
    try {
      url = new URL(input);
    } catch {
      throw Error("请填写完整的接口地址");
    }
    if (!url.hostname || url.username || url.password || /[\\?#@]/.test(input)) {
      throw Error("接口地址不能含密钥、查询参数或片段");
    }
    const local = ["127.0.0.1", "localhost", "[::1]"].includes(url.hostname);
    if (url.protocol !== "https:" && !(url.protocol === "http:" && local)) {
      throw Error("远程接口请使用 HTTPS，本机接口可使用 HTTP");
    }
    let path = url.pathname.replace(/\/+$/, "") || "/v1";
    const suffix = path.match(/\/(responses|chat\/completions)$/);
    if (suffix) {
      if ((suffix[1] === "responses") !== (protocol === "responses"))
        throw Error("接口地址与请求协议不一致");
      path = path.slice(0, -suffix[0].length);
      if (!path) return { base: url.origin + suffix[0], local };
    }
    if (!/^[/a-zA-Z0-9_~.\-]+$/.test(path)) throw Error("请检查接口路径");
    return { base: url.origin + path, local };
  }

  function restore() {
    const defaults = {
      provider: "openai",
      base_url: official,
      protocol: "responses",
      model: defaultModel,
      use_system_key: hasKey,
      api_key: "",
    };
    try {
      const saved = JSON.parse(localStorage.getItem(prefsName));
      if (
        !saved ||
        !["responses", "chat"].includes(saved.protocol) ||
        typeof saved.model !== "string" ||
        !saved.model.trim()
      )
        return defaults;
      const { base } = parseBase(saved.base_url, saved.protocol);
      const provider = saved.provider === "openai" && base === official ? "openai" : "custom";
      const useExisting = provider === "openai" && saved.use_system_key === true && hasKey;
      const tab = JSON.parse(sessionStorage.getItem(tabName));
      return {
        provider,
        base_url: base,
        protocol: saved.protocol,
        model: saved.model,
        use_system_key: useExisting,
        api_key: !useExisting && tab?.base === base && typeof tab.key === "string" ? tab.key : "",
      };
    } catch {
      return defaults;
    }
  }

  function persist(config) {
    // A key entered for one endpoint must never follow a URL change.
    const { api_key, ...prefs } = config;
    try {
      sessionStorage.removeItem(tabName);
      localStorage.setItem(prefsName, JSON.stringify(prefs));
      if (api_key)
        sessionStorage.setItem(tabName, JSON.stringify({ base: config.base_url, key: api_key }));
    } catch {
      // In-memory settings still work with browser storage disabled.
    }
  }

  function needsKey(config) {
    return (
      !config.api_key && !config.use_system_key && !parseBase(config.base_url, config.protocol).local
    );
  }

  function summary() {
    const url = new URL(settings.base_url);
    const missing = needsKey(settings);
    el("model").textContent = settings.model;
    el("model").title = settings.model;
    ui.Notice.textContent = missing
      ? "请先在模型设置里填写 API Key。"
      : "整理时将材料文字和要求发送至 " + url.host + "，可能产生费用。";
    el("arrangeLabel").textContent = missing ? "配置模型" : "整理成笔记";
  }

  function feedback(value = "", error = false) {
    ui.Feedback.textContent = value;
    ui.Feedback.classList.toggle("error", error);
  }

  function resetList() {
    ui.Choices.replaceChildren();
    ui.Choices.hidden = true;
  }

  function keyState() {
    const allow = ui.Provider.value === "openai" && hasKey;
    ui.SystemRow.hidden = !allow;
    if (!allow) ui.System.checked = false;
    const existing = ui.System.checked;
    ui.Key.type = "password";
    ui.Key.disabled = existing;
    ui.Reveal.hidden = existing;
    ui.Forget.hidden = existing || !settings.api_key || settings.provider !== ui.Provider.value;
    ui.Reveal.textContent = "显示";
    ui.Key.placeholder = existing
      ? "使用已配置的密钥"
      : ui.Provider.value === "openai"
        ? "输入 OpenAI API Key"
        : "填写接口密钥，本机免密接口可留空";
  }

  function populate(fields) {
    ui.Provider.value = fields.provider;
    ui.Protocol.value = fields.protocol;
    ui.Url.readOnly = fields.provider === "openai";
    ui.Url.value = fields.base_url;
    ui.Model.value = fields.model;
    ui.System.checked = fields.use_system_key;
    ui.Key.value = fields.api_key;
    keyState();
    resetList();
    feedback();
  }

  function open() {
    if (!settings) return;
    populate(settings);
    ui.Dialog.showModal();
    if (needsKey(settings)) ui.Key.focus();
  }

  function readForm(listing = false) {
    const protocol = ui.Protocol.value;
    const { base, local } = parseBase(ui.Url.value.trim(), protocol);
    const provider = ui.Provider.value;
    const use_system_key = provider === "openai" && ui.System.checked && base === official;
    const api_key = use_system_key ? "" : ui.Key.value.trim();
    const model = ui.Model.value.trim();
    if (!local && !use_system_key && !api_key) throw Error("请填写 API Key");
    if (api_key && !/^[!-~]+$/.test(api_key)) throw Error("API Key 中不能有空格或换行");
    if (!listing && !model) throw Error("请输入或选择模型名");
    return { base_url: base, provider, protocol, model, api_key, use_system_key };
  }

  function busy(value) {
    for (const field of [
      ui.Test,
      ui.Save,
      ui.List,
      ui.Provider,
      ui.Protocol,
      ui.Url,
      ui.Model,
      ui.Key,
      ui.System,
      ui.Reveal,
      ui.Forget,
      ui.Choices,
    ])
      field.disabled = value;
    if (!value) keyState();
  }

  async function check(listing) {
    const id = ++pending;
    try {
      const llm = readForm(listing);
      busy(true);
      feedback(listing ? "正在读取模型…" : "正在测试连接…");
      const reply = await request(listing ? "llm/models" : "llm/test", { llm });
      if (id !== pending) return;
      if (listing) {
        const names = reply.models;
        ui.Choices.replaceChildren(new Option("选择模型（" + names.length + " 个）", ""));
        for (const name of names) ui.Choices.add(new Option(name, name));
        if (names.includes(ui.Model.value)) ui.Choices.value = ui.Model.value;
        ui.Choices.hidden = false;
        feedback("已读取模型，可从列表选择或手动输入。");
      } else {
        feedback("连接成功，" + reply.model + " 已响应。");
      }
    } catch (err) {
      if (id === pending) feedback(err.message, true);
    } finally {
      if (id === pending) busy(false);
    }
  }

  function init(call) {
    request = call;
    ui.Settings.onclick = open;
    ui.Provider.onchange = () => {
      const preset = ui.Provider.value === "openai";
      populate({
        provider: ui.Provider.value,
        base_url: preset ? official : "",
        protocol: preset ? "responses" : "chat",
        model: preset ? defaultModel : "",
        api_key: "",
        use_system_key: preset && hasKey,
      });
      if (!preset) ui.Url.focus();
    };
    ui.System.onchange = () => {
      ui.Key.value = "";
      keyState();
      resetList();
      feedback();
    };
    ui.Forget.onclick = () => {
      settings = { ...settings, api_key: "" };
      persist(settings);
      populate(settings);
      summary();
      feedback("已清除当前标签页保存的密钥。");
      ui.Key.focus();
    };
    ui.Reveal.onclick = () => {
      ui.Key.type = ui.Key.type === "password" ? "text" : "password";
      ui.Reveal.textContent = ui.Key.type === "text" ? "隐藏" : "显示";
    };
    ui.Url.oninput = () => {
      ui.Forget.hidden = true;
      const cleared = !!ui.Key.value;
      ui.Key.value = "";
      resetList();
      feedback(cleared ? "接口地址已变更，请重新填写密钥。" : "");
    };
    ui.Key.oninput = () => {
      resetList();
      feedback();
    };
    ui.Protocol.onchange = () => {
      feedback();
      resetList();
    };
    ui.Model.oninput = () => {
      ui.Choices.value = ui.Model.value;
      feedback();
    };
    ui.Choices.onchange = () => {
      if (ui.Choices.value) ui.Model.value = ui.Choices.value;
      feedback();
    };
    ui.List.onclick = () => check(true);
    ui.Test.onclick = () => check(false);
    function dismiss() {
      pending++;
      ui.Key.value = "";
      busy(false);
      resetList();
      ui.Dialog.close();
    }
    ui.Cancel.onclick = ui.Close.onclick = dismiss;
    ui.Dialog.oncancel = (event) => {
      event.preventDefault();
      dismiss();
    };
    ui.Form.onsubmit = (ev) => {
      ev.preventDefault();
      if (ui.Save.disabled) return;
      try {
        settings = readForm();
        persist(settings);
        summary();
        dismiss();
      } catch (err) {
        feedback(err.message, true);
      }
    };
    return request("notebook")
      .then((info) => {
        hasKey = info.has_openai_key === true;
      })
      .catch(() => {})
      .finally(() => {
        settings = restore();
        summary();
      });
  }

  function current() {
    if (!settings) return null;
    if (needsKey(settings)) {
      open();
      return null;
    }
    return { ...settings };
  }
  return { init, current, open };
})();
