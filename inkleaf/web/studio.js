"use strict";
const $ = (id) => document.getElementById(id),
  all = (sel) => Array.from(document.querySelectorAll(sel));
const text = $("text"),
  area = $("workspace"),
  overlay = $("overlay"),
  palette = $("palette");
const paths = {
  pencil: "M4 16 16 4q2-2 4 0t0 4L8 20l-5 1z M14 6l4 4 M14 20h7",
  spark: "M10 4Q10 12 2 13Q10 14 10 22Q11 14 18 13Q11 12 10 4Z M19 2v6 M16 5h6",
  file: "M5 3h9l5 5v13H5z M14 3v6h5 M8 13h8 M8 17h6",
  folder: "M3 6h7l2 2h9v12H3z M3 11h18",
  save: "M3 3h15l3 4v14H3z M7 3v6h9V3 M7 21v-7h10v7",
  photo: "M3 4h18v16H3z M3 17l5-6 5 5 3-3 5 5 M16 8a1.3 1.3 0 1 0 0 .1",
  download: "M12 3v12 M7 10l5 5 5-5 M4 14v6h16v-6",
  upload: "M12 16V4 M7 9l5-5 5 5 M4 14v6h16v-6",
  prev: "M15 5l-7 7 7 7",
  next: "M9 5l7 7-7 7",
  down: "M6 9l6 6 6-6",
  info: "M3 12a9 9 0 1 0 18 0 9 9 0 1 0-18 0M12 11v5M12 8v.4",
  highlight: "M4 14 15 3l6 6-11 11z M6 16l-3 4h5 M12 20h9",
  underline: "M6 4v7a6 6 0 0 0 12 0V4 M4 21h16",
  wave: "M2 14q2-8 5-2t5 0t5 0t5-2",
  strike: "M6 7q1-6 10-3l1 2M3 12h18 M16 12q6 8-4 9-6 0-7-4",
  circle: "M16 4C7 1 0 10 4 17s17 4 17-5Q21 3 12 5",
  box: "M3 5h18v14H3z",
  table: "M3 4h18v16H3z M3 10h18 M3 15h18 M10 10v10",
  flow: "M8 3h8v5H8zM3 16h6v5H3zM15 16h6v5h-6zM12 8v4M6 16v-4h12v4",
  eraser: "M3 14 14 3l7 7-11 11H9zM8 9l7 7 M10 21h11",
  undo: "M9 5 3 11l6 6M3 11h11q7 0 7 8",
  redo: "M15 5l6 6-6 6M21 11H10q-7 0-7 8",
  sliders:
    "M4 7h4m4 0h8M4 17h9m4 0h3M10 5a2 2 0 1 0 .01 4 2 2 0 1 0-.01-4M15 15a2 2 0 1 0 .01 4 2 2 0 1 0-.01-4",
  cursor: "M5 3l15 10-7 1 4 7-3 1-4-7-5 5z",
  line: "M4 20 20 4",
  dash: "M3 20l4-4m3-3 4-4m3-3 4-4",
  arrow: "M4 20 20 4M8 4h12v12",
  note: "M3 4h18v12l-6 5H3z M15 21v-6h6 M7 9h10 M7 13h5",
  minus: "M5 12h14",
  plus: "M5 12h14 M12 5v14",
  close: "M6 6l12 12M18 6 6 18",
  trash: "M3 6h18M9 6V3h6v3M6 6l1 15h10l1-15M10 10v7M14 10v7",
  shuffle: "M3 6h3c5 0 7 12 12 12h3m-3-3 3 3-3 3M3 18h3q2 0 4-3M14 9l3-3h4m-3-3 3 3-3 3",
};
function icon(name) {
  return (
    '<svg class="ico" aria-hidden="true" viewBox="0 0 24 24" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" fill="none"><path d="' +
    paths[name] +
    '"/></svg>'
  );
}
all("[data-icon]").forEach((el) => el.insertAdjacentHTML("afterbegin", icon(el.dataset.icon)));
all("button[title]").forEach((el) => el.setAttribute("aria-label", el.title));
const colors = {
  yellow: "#fff0a2",
  pink: "#f9cbda",
  sky: "#c7dff7",
  mint: "#bee9d9",
  blue: "#24538d",
  red: "#bd4247",
  green: "#23624c",
  black: "#11151b",
};
const tints = ["yellow", "sky", "pink", "mint"];
const defaults = {
  seed: 42,
  em: 51,
  paper: "lined",
  background: "print",
  ink: "black",
  size: "note",
  heading: true,
  position: 10,
  mistake: 0,
  roughness: 0,
  dpi: 200,
};
let options = { ...defaults },
  marks = [],
  objects = [],
  undo = [],
  redo = [],
  last = "",
  lastAt = 0;
let meta = null,
  urls = [],
  pages = [],
  page = 0,
  zoom = 1,
  editing = true,
  working = false,
  revision = 0,
  done = -1;
let color = "blue",
  tool = "move",
  chosen = -1,
  drag = null,
  selection = [0, 0],
  timer,
  initial = true;
const $msg = $("status");
function message(s, error = false) {
  $msg.textContent = s;
  $msg.className = error ? "error" : "";
}
function wait(s) {
  working = !!s;
  $("busy").hidden = !s;
  $("busy").lastElementChild.textContent = s || "";
  for (const id of [
    "llmSettings",
    "fromText",
    "arrange",
    "submit",
    "shuffle",
    "aiImport",
    "import-button",
    "open",
    "newdoc",
    "undo",
    "redo",
    "manual",
    "ai",
  ])
    $(id).disabled = working;
  $("source").readOnly = $("instruction").readOnly = working;
  if (!s) refresh();
}
async function request(path, data) {
  const res = await fetch(
    "/" + path,
    data === undefined
      ? {}
      : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(data) },
  );
  const reply = await res.json();
  if (!res.ok) throw Error(reply.error || "本机服务暂时不可用");
  return reply;
}
function urlOf(str, type) {
  const u = URL.createObjectURL(
    new Blob([Uint8Array.from(atob(str), (s) => s.charCodeAt(0))], { type }),
  );
  urls.push(u);
  return u;
}
function fileData(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result).split(",")[1]);
    reader.onerror = () => reject(Error("文件读取失败"));
    reader.readAsDataURL(file);
  });
}
function snapshot() {
  return {
    text: last,
    options: { ...options },
    marks: marks.map((m) => ({ ...m })),
    objects: objects.map((o) => ({ ...o })),
  };
}
function remember(typing = false) {
  const now = Date.now();
  if (!typing || now - lastAt > 800) {
    undo.push(snapshot());
    if (undo.length > 40) undo.shift();
  }
  lastAt = typing ? now : 0;
  redo = [];
}
function restore(s) {
  last = text.value = s.text;
  options = { ...defaults, ...s.options };
  marks = s.marks;
  objects = s.objects;
  chosen = -1;
  page = 0;
  $("em").value = options.em;
  dirty();
  schedule();
}
function historyStep(from, to) {
  if (!from.length || working) return;
  to.push(snapshot());
  lastAt = 0;
  restore(from.pop());
}
$("undo").onclick = () => historyStep(undo, redo);
$("redo").onclick = () => historyStep(redo, undo);
function moveIndex(i, a, b, n, end) {
  if (i < a || (end && i === a)) return i;
  if (i >= b) return i + n - (b - a);
  return end ? a + n : a;
}
function remap(old, value) {
  let a = 0,
    b = old.length,
    c = value.length;
  while (a < b && a < c && old[a] === value[a]) a++;
  while (b > a && c > a && old[b - 1] === value[c - 1]) {
    b--;
    c--;
  }
  for (const m of marks) {
    m.start = moveIndex(m.start, a, b, c - a, false);
    m.end = moveIndex(m.end, a, b, c - a, true);
  }
  marks = marks.filter((m) => m.end > m.start);
  for (const obj of objects)
    for (const key of ["anchor", "anchor2"]) {
      if (Number.isInteger(obj[key])) obj[key] = moveIndex(obj[key], a, b, c - a, false);
    }
}
function edit(value, typing = false) {
  remember(typing);
  remap(last, value);
  last = value;
  if (text.value !== value) text.value = value;
  dirty();
  if (!typing) schedule();
}
text.oninput = () => edit(text.value, true);
function replaceBlock(value, a = text.selectionStart, b = text.selectionEnd) {
  edit(last.slice(0, a) + value + last.slice(b));
  text.focus();
  text.setSelectionRange(a + value.length, a + value.length);
}
function renderMirror() {
  const mirror = $("mirror");
  mirror.replaceChildren();
  mirror.style.width = text.clientWidth + "px";
  let offsets = Array.from(new Set([0, last.length, ...marks.flatMap((m) => [m.start, m.end])])).sort(
    (a, b) => a - b,
  );
  for (let i = 1; i < offsets.length; i++) {
    const start = offsets[i - 1],
      end = offsets[i],
      span = document.createElement("span");
    span.textContent = last.slice(start, end);
    for (const m of marks)
      if (m.start <= start && m.end >= end) {
        if (tints.includes(m.style)) span.style.background = colors[m.style];
        else if (m.style === "circle") span.style.outline = "1px solid #bc5260";
        else if (colors[m.style]) span.style.color = colors[m.style];
        else
          span.style.textDecoration =
            m.style === "wave"
              ? "underline wavy #c55"
              : m.style === "strike"
                ? "line-through #224"
                : "underline #346";
      }
    mirror.append(span);
  }
  mirror.append(document.createTextNode("\n"));
  mirror.scrollTop = text.scrollTop;
}
text.onscroll = () => {
  $("mirror").scrollTop = text.scrollTop;
  palette.hidden = true;
};
function refresh() {
  $("count").textContent = Array.from(last).length + " 字";
  $("emval").textContent = options.em;
  $("undo").disabled = !undo.length || working;
  $("redo").disabled = !redo.length || working;
  all("[data-paper],[data-ink]").forEach((el) =>
    el.classList.toggle("active", el.dataset.paper === options.paper || el.dataset.ink === options.ink),
  );
  for (const id of ["pdf", "png", "manifest"]) {
    $(id).setAttribute("aria-disabled", String(done !== revision));
    if (done !== revision) $(id).removeAttribute("href");
  }
  renderMirror();
}
function clearPreview() {
  meta = null;
  pages = [];
  chosen = -1;
  drag = null;
  urls.forEach((u) => URL.revokeObjectURL(u));
  urls = [];
  $("page").removeAttribute("src");
  overlay.replaceChildren();
  $("pager").hidden = $("objectbar").hidden = true;
  $("capture").href = "/capture";
  $("capture").textContent = "补写笔迹 ↗";
}
function dirty() {
  revision++;
  palette.hidden = true;
  chosen = -1;
  clearTimeout(timer);
  refresh();
  if (!last.trim()) {
    clearPreview();
    message("");
    return;
  }
  message("已修改，生成后更新预览");
  if (meta) drawTools();
}
function schedule() {
  clearTimeout(timer);
  timer = setTimeout(() => {
    if (!working && last.trim()) render();
  }, 320);
}
// Turn the model's formatting into the same editable spans as hand-applied marks.
// Textarea offsets stay in UTF-16 for typing, selection, undo and saved drafts.
function unpackInline(value) {
  const pattern = /(\$[^$\n]+\$)|(==|\*\*|__|~~)(.+?)\2|\[\[(.+?)\]\]/g;
  const kinds = { "==": "yellow", "**": "pink", __: "underline", "~~": "wave" };
  let output = "",
    cursor = 0;
  for (const m of value.matchAll(pattern)) {
    if (m[1]) continue;
    output += value.slice(cursor, m.index);
    const start = output.length;
    output += m[3] || m[4];
    marks.push({ start, end: output.length, style: kinds[m[2]] || "sky" });
    cursor = m.index + m[0].length;
  }
  return output + value.slice(cursor);
}
function applySource(value, formatted = false) {
  remember();
  marks = [];
  objects = [];
  last = text.value = formatted ? unpackInline(value) : value;
  page = 0;
  zoom = 1;
  text.scrollTop = 0;
  dirty();
}
function showPage(n, reset = false) {
  if (!meta) return;
  page = Math.min(Math.max(0, n), pages.length - 1);
  $("page").src = pages[page];
  if (done === revision) $("png").href = pages[page];
  $("png").download = "墨页-" + (page + 1) + ".png";
  $("pager").hidden = pages.length < 2;
  $("prev").disabled = !page;
  $("next").disabled = page === pages.length - 1;
  $("which").textContent = page + 1 + " / " + pages.length;
  if (reset) {
    area.scrollTop = 0;
    area.scrollLeft = 0;
    chosen = -1;
  }
  resize();
  drawTools();
}
function resize() {
  if (!meta) return;
  const padding = getComputedStyle($("surface"));
  const spaceX = area.clientWidth - parseFloat(padding.paddingLeft) - parseFloat(padding.paddingRight);
  const spaceY = area.clientHeight - parseFloat(padding.paddingTop) - (pages.length > 1 ? 63 : 24);
  const base = Math.min(spaceX, (spaceY * 1654) / meta.heights[page]);
  const width = Math.min(2400, Math.max(220, base) * zoom);
  $("paper").style.width = width + "px";
  $("fit").textContent = zoom === 1 ? "适应" : Math.round(zoom * 100) + "%";
}
new ResizeObserver(resize).observe(area);
new ResizeObserver(renderMirror).observe(text);
$("in").onclick = () => {
  zoom = Math.min(3, zoom + 0.2);
  resize();
};
$("out").onclick = () => {
  zoom = Math.max(0.5, zoom - 0.2);
  resize();
};
$("fit").onclick = () => {
  zoom = 1;
  resize();
};
$("next").onclick = () => showPage(page + 1, true);
$("prev").onclick = () => showPage(page - 1, true);
async function render(scroll = false) {
  if (working) return;
  clearTimeout(timer);
  if (!last.trim()) return message("请先写一段正文", true);
  if (last.length > 8000 || last.split("\n").length > 601)
    return message("本次最多生成 8000 字、600 个换行，请分段书写或用 AI 整理。", true);
  const target = revision;
  // The server uses Unicode character offsets. Compute the mapping once for each render.
  const toChar = [],
    toUnit = [];
  let unit = 0;
  for (const ch of last) {
    toChar[unit] = toUnit.length;
    toUnit.push(unit);
    unit += ch.length;
  }
  toChar[unit] = toUnit.length;
  const ranges = marks.map((m) => ({ ...m, start: toChar[m.start], end: toChar[m.end] }));
  const drawings = objects.map((o) => {
    const obj = { ...o };
    for (const key of ["anchor", "anchor2"]) if (Number.isInteger(o[key])) obj[key] = toChar[o[key]];
    return obj;
  });
  wait("正在书写…");
  message("");
  try {
    const response = await request("studio", { text: last, options, marks: ranges, objects: drawings });
    if (target !== revision) return;
    meta = response.meta;
    urls.forEach((u) => URL.revokeObjectURL(u));
    urls = [];
    pages = response.png.map((s) => urlOf(s, "image/png"));
    $("pdf").href = urlOf(response.pdf, "application/pdf");
    $("manifest").href = URL.createObjectURL(
      new Blob([JSON.stringify(meta)], { type: "application/json" }),
    );
    urls.push($("manifest").href);
    for (const g of meta.glyphs) g.index = toUnit[g.index];
    const missing = meta.missing + meta.missing_notation;
    $("capture").href = "/capture" + (missing ? "#" + encodeURIComponent(missing) : "");
    $("capture").textContent = missing
      ? "补写 " + Array.from(missing).length + " 字 ↗"
      : "补写笔迹 ↗";
    done = target;
    showPage(page);
    message(
      pages.length +
        " 页 · " +
        options.dpi +
        " dpi" +
        (meta.formulas ? " · " + meta.formulas + " 个公式" : ""),
    );
    if (scroll && innerWidth <= 835)
      document.querySelector(".desk").scrollIntoView({ behavior: "smooth" });
  } catch (e) {
    message(e.message, true);
  } finally {
    wait("");
    if (target !== revision) schedule();
  }
}
$("submit").onclick = () => render(true);
$("shuffle").onclick = () => {
  remember();
  options.seed = crypto.getRandomValues(new Uint32Array(1))[0];
  dirty();
  render();
};
$("em").onpointerdown = () => remember();
$("em").oninput = () => {
  options.em = +$("em").value;
  dirty();
};
$("em").onchange = schedule;
function mode(manual) {
  editing = manual;
  $("editPane").hidden = !manual;
  $("aiPane").hidden = manual;
  for (const id of ["manual", "ai"]) {
    const on = (id === "manual") === manual;
    $(id).classList.toggle("active", on);
    $(id).setAttribute("aria-pressed", String(on));
  }
  palette.hidden = true;
  message("");
}
$("manual").onclick = () => mode(true);
$("ai").onclick = () => mode(false);
$("fromText").onclick = () => {
  $("source").value = last;
  $("sourcefile").textContent = "已使用当前正文";
};
const prompts = [
  "整理成考前复习提纲，关键概念用蓝色荧光，重要结论画下划线。",
  "用表格比较容易混淆的概念，最后加一条记忆提示。",
  "梳理核心步骤并画流程图，每步再用一句话解释。",
];
all(".chips button").forEach(
  (button, i) =>
    (button.onclick = () => {
      $("instruction").value = prompts[i];
    }),
);
$("arrange").onclick = async () => {
  if (working) return;
  const start = Date.now();
  const llm = modelSettings.current();
  if (!llm) return;
  wait("正在整理…");
  message("正在使用 " + llm.model);
  const t = setInterval(() => {
    $("busy").lastElementChild.textContent =
      "整理中 · " + Math.floor((Date.now() - start) / 1000) + " 秒";
  }, 1000);
  let note;
  try {
    note = await request("arrange", {
      llm,
      source: $("source").value,
      instruction: $("instruction").value,
      pages: +$("goal").value,
    });
  } catch (e) {
    message(e.message, true);
  } finally {
    clearInterval(t);
    wait("");
  }
  if (note) {
    mode(true);
    applySource(note.text, true);
    await render(true);
  }
};
async function loadFile(file, toAI) {
  if (!file || working) return;
  if (file.size > 20 * 1024 * 1024) return message("文件超过 20 MB", true);
  wait("正在本机读取文件…");
  const original = last;
  let result;
  try {
    result = await request("import", { name: file.name, data: await fileData(file) });
  } catch (e) {
    message(e.message, true);
  } finally {
    wait("");
  }
  if (!result) return;
  if (toAI) {
    $("source").value = result.text;
    $("sourcefile").textContent = file.name + " · " + result.text.length + " 字";
    message("材料已导入，可以修改整理要求");
    return;
  }
  if (last !== original && !confirm("导入期间正文已改动，继续替换？")) return;
  applySource(result.text, /\.md$/i.test(file.name) && result.text.length <= 8000);
  if (result.text.length > 8000 || result.text.split("\n").length > 601)
    message("原文已完整导入。请分段书写或用 AI 整理。", true);
  else await render();
}
let importAI = false;
$("import-button").onclick = () => {
  importAI = false;
  $("file").click();
};
$("aiImport").onclick = () => {
  importAI = true;
  $("file").click();
};
$("file").onchange = () => {
  loadFile($("file").files[0], importAI);
  $("file").value = "";
};
$("drop").ondragover = (e) => {
  e.preventDefault();
  $("drop").classList.add("over");
};
$("drop").ondragleave = () => $("drop").classList.remove("over");
$("drop").ondrop = (e) => {
  e.preventDefault();
  $("drop").classList.remove("over");
  loadFile(e.dataTransfer.files[0], true);
};
function saveDraft() {
  const a = document.createElement("a");
  a.href = URL.createObjectURL(
    new Blob([JSON.stringify({ version: "inkleaf-1", ...snapshot() })], { type: "application/json" }),
  );
  a.download = "墨页草稿.ink.json";
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 10000);
}
$("save").onclick = saveDraft;
$("open").onclick = () => $("draft").click();
$("draft").onchange = async () => {
  const file = $("draft").files[0];
  $("draft").value = "";
  if (!file || working) return;
  try {
    if (file.size > 24000000) throw Error("草稿文件过大");
    const d = JSON.parse(await file.text());
    if (
      d.version !== "inkleaf-1" ||
      typeof d.text !== "string" ||
      !Array.isArray(d.objects) ||
      !Array.isArray(d.marks) ||
      !d.options
    )
      throw Error("请选择墨页草稿");
    if (
      d.text.length > 200000 ||
      d.marks.length > 1500 ||
      d.objects.length > 80 ||
      d.marks.some(
        (m) =>
          !m ||
          !Number.isInteger(m.start) ||
          !Number.isInteger(m.end) ||
          m.start < 0 ||
          m.end > d.text.length ||
          m.start >= m.end ||
          typeof m.style !== "string",
      ) ||
      d.objects.some((o) => !o || typeof o.kind !== "string")
    )
      throw Error("草稿格式错误或超过编辑限制");
    remember();
    mode(true);
    restore(d);
  } catch (e) {
    message(e.message, true);
  }
};
$("newdoc").onclick = () => {
  mode(true);
  applySource("");
  text.focus();
};
async function example(key) {
  const rev = revision;
  try {
    const data = await request(["example", "formulas"].includes(key) ? key : "samples");
    if (rev !== revision) return;
    applySource(data.text || data[key], key === "example");
    if (initial) {
      undo = [];
      initial = false;
    }
    await render();
  } catch (e) {
    message(e.message, true);
  }
}
all("[data-example]").forEach((el) => (el.onclick = () => example(el.dataset.example)));
function closeMenus() {
  all(".pop").forEach((el) => (el.hidden = true));
}
document.addEventListener("click", (e) => {
  const btn = e.target.closest("[data-menu]"),
    menu = btn && $(btn.dataset.menu),
    closed = menu?.hidden;
  closeMenus();
  if (closed) menu.hidden = false;
  if (!e.target.closest("#palette,#highlight,#text")) palette.hidden = true;
});
all("[data-ink],[data-paper]").forEach(
  (el) =>
    (el.onclick = () => {
      remember();
      Object.assign(options, el.dataset.ink ? { ink: el.dataset.ink } : { paper: el.dataset.paper });
      dirty();
      schedule();
    }),
);
function showPalette() {
  selection = [text.selectionStart, text.selectionEnd];
  if (selection[0] === selection[1] || !editing || !last.slice(...selection).trim()) {
    palette.hidden = true;
    return;
  }
  const r = document.querySelector(".box").getBoundingClientRect();
  palette.hidden = false;
  palette.style.left = Math.max(7, Math.min(innerWidth - palette.offsetWidth - 8, r.left)) + "px";
  palette.style.top =
    Math.min(innerHeight - palette.offsetHeight - 12, Math.max(8, r.top - palette.offsetHeight - 6)) +
    "px";
}
text.onmouseup = text.onkeyup = text.onselect = showPalette;
document.querySelector("aside").addEventListener("scroll", () => {
  palette.hidden = true;
});
function styleSelection(style) {
  const a = text.selectionStart,
    b = text.selectionEnd;
  if (a === b) {
    text.focus();
    message("先选中要标记的文字");
    return;
  }
  remember();
  const family = (s) => (tints.includes(s) ? "tint" : colors[s] ? "color" : s);
  marks = marks.flatMap((m) => {
    if (m.end <= a || m.start >= b || (style !== "clear" && family(m.style) !== family(style)))
      return [m];
    const pieces = [];
    if (m.start < a) pieces.push({ ...m, end: a });
    if (m.end > b) pieces.push({ ...m, start: b });
    return pieces;
  });
  if (style !== "clear") marks.push({ start: a, end: b, style });
  text.setSelectionRange(b, b);
  dirty();
  schedule();
}
all("[data-style]").forEach((el) => {
  const style = el.dataset.style;
  if (tints.includes(style)) {
    el.classList.add("sw");
    el.style.background = colors[style];
  }
  el.onmousedown = (e) => e.preventDefault();
  el.onclick = () => styleSelection(style);
});
$("highlight").onmousedown = (e) => e.preventDefault();
$("highlight").onclick = () => {
  if (text.selectionStart === text.selectionEnd) {
    message("先选中要涂荧光的文字");
    text.focus();
  } else showPalette();
};
all("[data-prefix]").forEach(
  (el) =>
    (el.onclick = () => {
      const a = last.lastIndexOf("\n", Math.max(-1, text.selectionStart - 1)) + 1;
      const n = (last.slice(a).match(/^(#{1,3}|[-*>])\s+/) || [""])[0].length;
      replaceBlock(el.dataset.prefix, a, a + n);
    }),
);

function dialog(title, build, accept = "确定") {
  const body = $("dialogBody");
  body.replaceChildren();
  $("dialogTitle").textContent = title;
  $("accept").textContent = accept;
  const commit = build(body);
  $("modal").onsubmit = (e) => {
    e.preventDefault();
    if (commit() !== false) $("dialog").close();
  };
  $("dialog").showModal();
}
$("cancel").onclick = $("close").onclick = () => $("dialog").close();
function element(tag, value, css) {
  const el = document.createElement(tag);
  if (value) el.textContent = value;
  if (css) el.className = css;
  return el;
}
function row(label, input) {
  const el = element("div", "", "row"),
    name = element("label", label);
  input.setAttribute("aria-label", label);
  name.onclick = () => input.focus();
  el.append(name, input);
  return el;
}
function select(list, value) {
  const el = element("select");
  for (const [v, t] of list) el.add(new Option(t, v));
  el.value = value;
  return el;
}
$("options").onclick = () =>
  dialog(
    "纸张与笔迹",
    (body) => {
      const inputs = {};
      for (const [key, name, choices] of [
        [
          "background",
          "背景",
          [
            ["print", "打印版"],
            ["photo", "实拍版"],
            ["ink", "仅笔迹 · 透明 PNG"],
          ],
        ],
        [
          "size",
          "页面",
          [
            ["note", "随内容"],
            ["a4", "A4"],
          ],
        ],
        [
          "dpi",
          "导出清晰度",
          [
            [200, "200 dpi"],
            [300, "300 dpi"],
            [600, "600 dpi"],
          ],
        ],
      ]) {
        const input = (inputs[key] = select(choices, options[key]));
        input.id = key;
        body.append(row(name, input));
      }
      const check = element("input");
      check.type = "checkbox";
      check.id = "heading";
      check.checked = options.heading;
      body.append(row("首行高亮", check));
      for (const [key, label] of [
        ["position", "位置起伏"],
        ["roughness", "笔画扰动"],
        ["mistake", "随机划掉文字"],
      ]) {
        const el = (inputs[key] = element("input")),
          out = element("output");
        el.type = "range";
        el.id = key;
        el.min = 0;
        el.max = 100;
        el.value = options[key];
        el.oninput = () => (out.textContent = el.value + "%");
        el.oninput();
        const r = row(label, el);
        r.append(out);
        body.append(r);
      }
      body.append(element("p", "稿纸每页 400 格。随机划掉文字会直接涂划正文，默认关闭。", "helper"));
      return () => {
        if (inputs.mistake.value > 0 && !confirm("会在正确的文字上随机画删除线，确定使用？"))
          return false;
        remember();
        options.heading = check.checked;
        for (const [k, input] of Object.entries(inputs))
          options[k] = typeof defaults[k] === "number" ? +input.value : input.value;
        dirty();
        schedule();
      };
    },
    "应用",
  );
$("guide").onclick = () =>
  dialog(
    "编辑用法",
    (body) => {
      for (const t of [
        "选中文字可添加荧光、下划线、波浪线和圈画，橡皮擦清除选区标记。",
        "在行首用 # 和 ## 加空格写标题，用 > 写旁注。单独一行 --- 可以分页。",
        "公式用一对 $ 包起来，例如 $E=mc^2$。点正文中的表格，再按表格图标可编辑单元格。",
        "选预览上方的工具，在纸上拖动绘制。选中批注后可移动或删除，箭头两端能单独调整。",
        "点「文件」保存草稿。草稿不包含密钥或 AI 原材料。只有点「整理成笔记」才会把材料文字和整理要求发送到所选接口。",
      ])
        body.append(element("p", t));
      return () => {};
    },
    "知道了",
  );
function insertBlock(value, a, b) {
  const left = a > 0 && last[a - 1] !== "\n" ? "\n" : "",
    right = last[b] === "\n" ? "" : "\n";
  replaceBlock(left + value + right, a, b);
}
function gridDialog(a, b) {
  let lines = last.split("\n"),
    i = last.slice(0, a).split("\n").length - 1,
    j = i;
  const splitCells = (line) =>
    line
      .trim()
      .slice(1, -1)
      .replace(/\$[^$\n]+\$/g, (s) => s.replaceAll("|", "\u0000"))
      .split("|")
      .map((x) => x.trim().replaceAll("\u0000", "|"));
  const isRow = (k) => /^\s*\|.*\|\s*$/.test(lines[k] || "");
  let rows = [
    ["概念", "含义"],
    ["", ""],
    ["", ""],
  ];
  if (isRow(i)) {
    while (isRow(i - 1)) i--;
    while (isRow(j + 1)) j++;
    rows = lines
      .slice(i, j + 1)
      .filter((l) => !/^[-\s|:]+$/.test(l))
      .map(splitCells);
    a = lines.slice(0, i).join("\n").length + (i ? 1 : 0);
    b = a + lines.slice(i, j + 1).join("\n").length;
  } else if (a !== b) {
    const selected = last
      .slice(a, b)
      .split("\n")
      .map((l) => l.split(/\t|,|，/));
    if (selected[0].length >= 2) rows = selected;
  }
  const w = Math.max(2, ...rows.map((r) => r.length));
  if (!rows.length) rows = [["", ""]];
  rows.forEach((r) => {
    while (r.length < w) r.push("");
  });
  dialog(
    "手绘表格",
    (body) => {
      const controls = element("div", "", "row"),
        grid = element("div", "", "grid");
      function fill() {
        grid.replaceChildren();
        grid.style.gridTemplateColumns = "repeat(" + rows[0].length + ",minmax(90px,1fr))";
        rows.forEach((r, i) =>
          r.forEach((v, j) => {
            const c = element("input");
            c.value = v;
            c.type = "text";
            c.className = i ? "" : "head";
            c.placeholder = i ? "内容" : "列名";
            c.setAttribute("aria-label", "第" + (i + 1) + "行第" + (j + 1) + "列");
            c.oninput = () => (r[j] = c.value);
            grid.append(c);
          }),
        );
      }
      for (const [label, fn] of [
        [
          "＋ 行",
          () => {
            if (rows.length < 80) rows.push(rows[0].map(() => ""));
          },
        ],
        [
          "− 行",
          () => {
            if (rows.length > 1) rows.pop();
          },
        ],
        [
          "＋ 列",
          () => {
            if (rows[0].length < 12) rows.forEach((r) => r.push(""));
          },
        ],
        [
          "− 列",
          () => {
            if (rows[0].length > 2) rows.forEach((r) => r.pop());
          },
        ],
      ]) {
        const el = element("button", label, "soft");
        el.type = "button";
        el.onclick = () => {
          fn();
          fill();
        };
        controls.append(el);
      }
      body.append(controls, grid);
      fill();
      return () => {
        if (!rows.some((r) => r.some((v) => v.trim()))) return false;
        const lines = rows.map(
          (r) =>
            "| " +
            r
              .map((s) => s.trim().replace(/\$[^$\n]+\$|\|/g, (m) => (m === "|" ? "｜" : m)))
              .join(" | ") +
            " |",
        );
        lines.splice(1, 0, "| " + rows[0].map(() => "---").join(" | ") + " |");
        insertBlock(lines.join("\n"), a, b);
      };
    },
    "应用表格",
  );
}
function askText(title, value, placeholder, commit, limit = 1000) {
  dialog(title, (body) => {
    const input = element("textarea");
    input.value = value;
    input.placeholder = placeholder;
    input.required = true;
    input.maxLength = limit;
    input.setAttribute("aria-label", title);
    body.append(input, element("p", placeholder, "helper"));
    setTimeout(() => {
      input.focus();
      input.select();
    }, 25);
    return () => (input.value.trim() ? commit(input.value.trim()) : false);
  });
}
all("[data-insert]").forEach(
  (el) =>
    (el.onclick = () => {
      const a = text.selectionStart,
        b = text.selectionEnd,
        k = el.dataset.insert,
        src = last.slice(a, b);
      if (k === "table") return gridDialog(a, b);
      if (k === "break") return replaceBlock("\n---\n", a, b);
      if (k === "formula")
        return askText(
          "插入公式",
          src.replace(/^\$|\$$/g, "") || "E(k)=\\frac{\\hbar^2 k^2}{2m}",
          "输入常用 LaTeX 写法，例如 x_1^2 或 \\sqrt{a+b}",
          (s) => replaceBlock("$" + s.replace(/^\$+|\$+$/g, "").replace(/\n/g, " ") + "$", a, b),
        );
      const [label, title, hint] = {
        flow: ["流程", "流程图", "输入 | 处理 | 输出"],
        tree: ["分组", "大括号分组", "总称 | 第一类 | 第二类"],
        class: ["类图", "UML 类图", "类名 | 属性 | 方法()"],
      }[k];
      askText(title, src || hint, "用竖线或换行分隔各项", (s) =>
        insertBlock(
          label +
            "：" +
            s
              .split(/[|\n]/)
              .map((v) => v.trim())
              .filter(Boolean)
              .join(" | "),
          a,
          b,
        ),
      );
    }),
);
function setTool(next) {
  tool = next;
  chosen = -1;
  all("[data-tool]").forEach((el) => el.classList.toggle("active", el.dataset.tool === next));
  overlay.classList.toggle("drawing", next !== "move");
  drawTools();
  if (tool !== "move") message(tool === "note" ? "在纸上点击，写下批注" : "在纸上拖动绘制");
}
all("[data-tool]").forEach(
  (el) => (el.onclick = () => setTool(tool === el.dataset.tool ? "move" : el.dataset.tool)),
);
all("[data-color]").forEach(
  (el) =>
    (el.onclick = () => {
      color = el.dataset.color;
      $("penColor").firstElementChild.style.backgroundColor = colors[color];
      if (chosen >= 0 && objects[chosen].kind !== "image") {
        remember();
        objects[chosen].color = color;
        dirty();
        render();
      }
    }),
);
function svg(name, attrs) {
  const el = document.createElementNS("http://www.w3.org/2000/svg", name);
  for (const [k, v] of Object.entries(attrs)) el.setAttribute(k, v);
  return el;
}
const isLine = (kind) => ["line", "arrow", "dash"].includes(kind);
function paintShape(group, i, kind, p, active, ghost = false) {
  const { x, y, x2, y2 } = p;
  const stroke = ghost ? colors[color] : active ? "#368362" : "transparent";
  const base = {
    class: "hit",
    stroke,
    "stroke-width": ghost ? 4 : active ? 3 : 18,
    fill: ghost ? "none" : "transparent",
    "data-i": i,
  };
  if (!ghost && active) base["stroke-dasharray"] = "9 6";
  let shape;
  if (isLine(kind)) {
    shape = svg("line", { ...base, x1: x, y1: y, x2, y2 });
    if (kind === "arrow" && ghost) {
      const angle = Math.atan2(y2 - y, x2 - x);
      for (const d of [-0.5, 0.5])
        group.append(
          svg("line", {
            x1: x2 - 22 * Math.cos(angle + d),
            y1: y2 - 22 * Math.sin(angle + d),
            x2,
            y2,
            stroke,
            "stroke-width": 4,
          }),
        );
    }
  } else
    shape = svg("rect", {
      ...base,
      x: Math.min(x, x2),
      y: Math.min(y, y2),
      width: Math.abs(x2 - x),
      height: Math.abs(y2 - y),
    });
  group.append(shape);
  if (active && !ghost)
    for (const [cx, cy, end] of [
      [x, y, "a"],
      [x2, y2, "b"],
    ])
      group.append(
        svg("circle", {
          cx,
          cy,
          r: 12,
          fill: "white",
          stroke,
          "stroke-width": 4,
          class: "handle",
          "data-i": i,
          "data-end": end,
        }),
      );
}
function drawTools() {
  overlay.replaceChildren();
  $("objectbar").hidden = chosen < 0 || done !== revision;
  if (!meta) return;
  const h = meta.heights[page];
  overlay.setAttribute("viewBox", "0 0 1654 " + h);
  const group = svg("g", { transform: "rotate(" + (meta.angles[page] || 0) + " 827 " + h / 2 + ")" });
  overlay.append(group);
  if (done !== revision) return;
  meta.objects.forEach((p, i) => {
    if (p.page === page + 1 && i !== drag?.index && tool === "move")
      paintShape(group, i, objects[i].kind, p, chosen === i);
  });
  if (drag) paintShape(group, -1, drag.kind, drag.pos, true, true);
  if (chosen >= 0) {
    $("editnote").hidden = objects[chosen].kind !== "note";
    $("smaller").hidden = $("bigger").hidden = isLine(objects[chosen].kind);
  }
}
const clamp = (n, lo, hi) => Math.min(hi, Math.max(lo, n));
function point(ev) {
  const local = new DOMPoint(ev.clientX, ev.clientY).matrixTransform(
    overlay.firstChild.getScreenCTM().inverse(),
  );
  return { x: clamp(local.x, 9, 1645), y: clamp(local.y, 9, meta.heights[page] - 9) };
}
function anchor(x, y, suffix = "") {
  let dist = Infinity,
    nearest = null;
  for (const g of meta.glyphs) {
    if (g.page !== page + 1) continue;
    const d = Math.hypot(g.x - x, g.y - y);
    if (d < dist) {
      nearest = g;
      dist = d;
    }
  }
  if (nearest)
    return {
      ["anchor" + suffix]: nearest.index,
      ["x" + suffix]: x - nearest.x,
      ["y" + suffix]: y - nearest.y,
    };
  return { ["x" + suffix]: x, ["y" + suffix]: y };
}
function put(obj, pos, index = -1) {
  remember();
  obj = { ...obj, page: page + 1, ...anchor(pos.x, pos.y) };
  if (isLine(obj.kind))
    Object.assign(obj, anchor(pos.x2, pos.y2, "2"), { spanX: pos.x2 - pos.x, spanY: pos.y2 - pos.y });
  else Object.assign(obj, { w: pos.x2 - pos.x, h: pos.y2 - pos.y });
  if (index < 0) objects.push(obj);
  else objects[index] = obj;
  drag = null;
  setTool("move");
  dirty();
  render();
}
function canAnnotate() {
  if (working) return false;
  if (!meta || done !== revision) {
    message("请先生成当前手写页，再添加批注");
    return false;
  }
  return true;
}
overlay.onpointerdown = (e) => {
  if (e.button !== 0 || !canAnnotate()) return;
  const { x, y } = point(e);
  if (tool === "note") {
    askText(
      "手写批注",
      "",
      "输入一行批注，添加后可拖动位置",
      (s) => {
        s = s.replace(/\n/g, " ");
        const w = clamp(s.length * 37, 86, 1120),
          left = Math.min(x, 1630 - w);
        put({ kind: "note", text: s, color }, { x: left, y, x2: left + w, y2: y + 46 });
      },
      120,
    );
    return;
  }
  if (tool === "move") {
    chosen = e.target.hasAttribute("data-i") ? +e.target.dataset.i : -1;
    if (chosen < 0) {
      drawTools();
      return;
    }
    const orig = meta.objects[chosen];
    drag = {
      index: chosen,
      kind: objects[chosen].kind,
      orig,
      start: { x, y },
      pos: { ...orig },
      handle: e.target.dataset.end,
      moved: false,
    };
  } else drag = { index: -1, kind: tool, start: { x, y }, pos: { x, y, x2: x, y2: y } };
  overlay.setPointerCapture(e.pointerId);
};
overlay.onpointermove = (e) => {
  if (!drag) return;
  const { x, y } = point(e);
  if (Math.hypot(x - drag.start.x, y - drag.start.y) < 4 && !drag.moved) return;
  drag.moved = true;
  const p = drag.pos,
    orig = drag.orig,
    h = meta.heights[page];
  if (!orig || drag.handle === "b") {
    p.x2 = x;
    p.y2 = y;
  } else if (drag.handle === "a") {
    p.x = x;
    p.y = y;
  } else {
    const dx = clamp(x - drag.start.x, 8 - Math.min(orig.x, orig.x2), 1646 - Math.max(orig.x, orig.x2));
    const dy = clamp(
      y - drag.start.y,
      8 - Math.min(orig.y, orig.y2),
      h - 8 - Math.max(orig.y, orig.y2),
    );
    Object.assign(p, { x: orig.x + dx, y: orig.y + dy, x2: orig.x2 + dx, y2: orig.y2 + dy });
  }
  drawTools();
};
overlay.onpointercancel = () => {
  drag = null;
  drawTools();
};
overlay.onpointerup = () => {
  if (!drag) return;
  const { pos: p, moved, kind, index } = drag;
  drag = null;
  if (!moved) {
    drawTools();
    return;
  }
  if (!isLine(kind)) {
    if (p.x2 < p.x) [p.x2, p.x] = [p.x, p.x2];
    if (p.y2 < p.y) [p.y2, p.y] = [p.y, p.y2];
    if (p.x2 - p.x < 12 || p.y2 - p.y < 12) {
      drawTools();
      return;
    }
    if (kind === "image" && index >= 0)
      p.y2 = p.y + ((p.x2 - p.x) * objects[index].h) / objects[index].w;
  }
  put(index < 0 ? { kind, color } : objects[index], p, index);
};
$("addimage").onclick = () => {
  if (canAnnotate()) $("imagefile").click();
};
$("imagefile").onchange = async () => {
  const file = $("imagefile").files[0];
  $("imagefile").value = "";
  if (!file) return;
  try {
    if (file.size > 6 * 1024 * 1024) throw Error("插图最大 6 MB");
    const image = await createImageBitmap(file),
      data = await fileData(file);
    if (image.width * image.height > 16000000) throw Error("请选择小于 1600 万像素的图片");
    const ratio = Math.min(620 / image.width, (meta.heights[page] * 0.55) / image.height);
    const w = ratio * image.width,
      h = image.height * ratio;
    image.close();
    const x = 1600 - w,
      y = (meta.heights[page] - h) / 2;
    put({ kind: "image", data }, { x, y, x2: x + w, y2: y + h });
  } catch (e) {
    message(e.message, true);
  }
};
$("remove").onclick = () => {
  if (chosen < 0) return;
  remember();
  objects.splice(chosen, 1);
  dirty();
  render();
};
$("editnote").onclick = () => {
  const obj = objects[chosen];
  askText(
    "手写批注",
    obj.text,
    "修改文字",
    (s) => put({ ...obj, text: s }, meta.objects[chosen], chosen),
    120,
  );
};
for (const [id, f] of [
  ["smaller", 0.84],
  ["bigger", 1.18],
])
  $(id).onclick = () => {
    const p = meta.objects[chosen],
      obj = objects[chosen];
    put(obj, { ...p, x2: p.x + obj.w * f, y2: p.y + obj.h * f }, chosen);
  };
document.addEventListener("keydown", (e) => {
  if ($("dialog").open || $("llmDialog").open) return;
  if (e.key === "Escape") {
    closeMenus();
    palette.hidden = true;
    drag = null;
    setTool("move");
  }
  if (["source", "instruction"].includes(e.target.id)) return;
  if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "s") {
    e.preventDefault();
    saveDraft();
  }
  if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "z") {
    e.preventDefault();
    if (e.shiftKey) historyStep(redo, undo);
    else historyStep(undo, redo);
  }
  if (
    chosen >= 0 &&
    !["INPUT", "TEXTAREA"].includes(e.target.tagName) &&
    ["Delete", "Backspace"].includes(e.key)
  )
    $("remove").click();
});
if (window.BroadcastChannel) new BroadcastChannel("inkleaf-notebook").onmessage = () => render();
refresh();
Promise.all([modelSettings.init(request), example("example")]).then(() => {
  if (location.hash === "#models") {
    mode(false);
    modelSettings.open();
    history.replaceState(null, "", location.pathname);
  }
});
