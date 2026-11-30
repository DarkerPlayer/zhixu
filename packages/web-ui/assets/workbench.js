"use strict";

const $ = (id) => document.getElementById(id);
const kinds = { note: "笔记", document: "文档", audio: "音频", image: "图片", video: "视频", metric: "指标" };
const viewNames = { today: "今天", library: "资料库", review: "回顾" };
const taskLabels = {
  import: "导入", parse: "解析", succeeded: "已完成", blocked: "待处理",
  failed: "失败", queued: "排队中", running: "运行中", cancelled: "已取消",
};
const taskErrors = {
  "No parser is configured for this file type.": "当前文件类型尚无可用的解析器。",
  "The original could not be decoded as UTF-8.": "无法按 UTF-8 读取原件。",
  "The file exceeds the local text parser size limit.": "文件超出本机文本解析大小限制。",
  "The local text parser failed.": "本机文本解析失败。",
};
const recordDate = new Intl.DateTimeFormat("zh-CN", { dateStyle: "medium", timeStyle: "short" });
const shortDate = new Intl.DateTimeFormat("zh-CN", { month: "long", day: "numeric", timeZone: "UTC" });
const viewScroll = { today: 0, library: 0, review: 0 };
const PAGE_SIZE = 40;
let view = "today";
let session = "";
let records = [];
let recordById = new Map();
let recordsError = "";
let recordsLoaded = false;
let kindFilter = "all";
let query = "";
let hits = [];
let searchError = "";
let searchPending = false;
let searchRequest = 0;
let searchTimer;
let downloadNoticeTimer;
const downloadOwners = new WeakMap();
let visibleCount = PAGE_SIZE;
let detailRequest = 0;
let refreshRequest = 0;
let weekRequest = 0;
let weekContext = "";
let calendarTimer;
let selectedFile = null;
let saving = false;
let draftKey = "";
let editingDraftKey = "";
let submittedDraftKey = "";
const draftTexts = new Map();
let exportCooldown = false;
const EXPORT_COOLDOWN_MS = 5000;
let returnFocus = null;

function element(tag, text, className) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (className) node.className = className;
  return node;
}

function icon(name) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("class", "icon");
  svg.setAttribute("aria-hidden", "true");
  const use = document.createElementNS(svg.namespaceURI, "use");
  use.setAttribute("href", "#i-" + name);
  svg.append(use);
  return svg;
}

function button(label, handler, className = "text-action", symbol) {
  const control = element("button", undefined, className);
  control.type = "button";
  if (symbol) control.append(icon(symbol));
  control.append(document.createTextNode(label));
  control.addEventListener("click", handler);
  return control;
}

function emptyState(tag, symbol, title, description, action, handler) {
  const box = element(tag, undefined, "empty");
  const tile = element("span", undefined, "icon-tile");
  tile.append(icon(symbol));
  box.append(tile, element("h3", title), element("p", description));
  if (action) box.append(button(action, handler));
  return box;
}

function formatDate(value) {
  const date = new Date(value);
  return Number.isNaN(date.valueOf()) ? "" : recordDate.format(date);
}

function displayKind(kind) {
  return kinds[kind] || "资料";
}

function showNotice(message, state = "") {
  $("notice").dataset.state = state;
  $("notice").textContent = message;
}

function readSession(key) {
  try { return sessionStorage.getItem(key) || ""; }
  catch { return ""; }
}

async function authorizedFetch(path, options = {}) {
  const headers = new Headers(options.headers);
  if (session) headers.set("Authorization", "Bearer " + session);
  let response;
  try { response = await fetch(path, { cache: "no-store", ...options, headers }); }
  catch { throw new Error("无法连接本机工作台，请检查桌面服务后重试。"); }
  if (response.status === 401) throw new Error("请从桌面启动器重新打开工作台。");
  if (response.status === 413) throw new Error("内容超过本机导入大小限制。");
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    throw new Error(typeof body.detail === "string" ? body.detail : "本机请求失败，请重试。");
  }
  return response;
}

async function api(path, options = {}) {
  const response = await authorizedFetch(path, options);
  return response.json();
}

async function confirmImport(options) {
  const response = await authorizedFetch("/api/imports", options);
  if (response.status !== 201) return false;
  const receipt = await response.json().catch(() => null);
  return receipt?.task_type === "import" && receipt.status === "succeeded" &&
    typeof receipt.record_id === "string" &&
    /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(receipt.record_id);
}

function downloadFilename(response, fallback) {
  const header = response.headers.get("Content-Disposition") || "";
  const encoded = /filename\*=UTF-8''([^;]+)/i.exec(header);
  if (encoded) {
    try { return decodeURIComponent(encoded[1]); } catch { /* Try the plain filename below. */ }
  }
  return /filename="([^"]+)"/i.exec(header)?.[1] || fallback;
}

function bindDownload(link) {
  link.addEventListener("click", async (event) => {
    event.preventDefault();
    if (link.hasAttribute("aria-busy")) return;
    const inDetail = link.closest("dialog") === $("detail");
    const status = inDetail ? $("detail-download-status") : $("download-status");
    const detailVersion = detailRequest;
    const owner = Symbol();
    downloadOwners.set(status, owner);
    const current = () => downloadOwners.get(status) === owner &&
      (!inDetail || ($("detail").open && detailRequest === detailVersion));
    link.setAttribute("aria-busy", "true");
    if (status === $("download-status")) clearTimeout(downloadNoticeTimer);
    status.textContent = "正在准备下载…";
    try {
      const response = await authorizedFetch(link.href);
      const filename = downloadFilename(response, "知序原件");
      const url = URL.createObjectURL(await response.blob());
      const anchor = element("a");
      anchor.href = url;
      anchor.download = filename;
      document.body.append(anchor);
      anchor.click();
      anchor.remove();
      setTimeout(() => URL.revokeObjectURL(url), 60000);
      if (current()) status.textContent = "已交给浏览器下载。" + filename;
    } catch (error) {
      if (current()) status.textContent = "下载失败。 " + error.message;
    } finally {
      link.removeAttribute("aria-busy");
      if (current() && !inDetail) {
        clearTimeout(downloadNoticeTimer);
        downloadNoticeTimer = setTimeout(() => { status.textContent = ""; }, 6000);
      }
    }
  });
}

function downloadLink(record) {
  const link = element("a", undefined, "text-action");
  link.append(icon("download"), document.createTextNode("下载原件"));
  link.href = "/api/records/" + encodeURIComponent(record.record_id) + "/original";
  bindDownload(link);
  return link;
}

function navigate(next, push = true, moveFocus = true) {
  void refreshWeek();
  if (!Object.hasOwn(viewNames, next)) next = "today";
  if (next !== view) {
    viewScroll[view] = window.scrollY;
    view = next;
    for (const section of document.querySelectorAll("main [data-view]")) section.hidden = section.id !== view;
    for (const link of document.querySelectorAll("nav a")) {
      if (link.hash === "#" + view) link.setAttribute("aria-current", "page");
      else link.removeAttribute("aria-current");
    }
    $("current-view").textContent = viewNames[view];
    $("week-card").hidden = view === "review";
    document.title = viewNames[view] + " · 知序";
    window.scrollTo(0, viewScroll[view]);
    if (view === "today") sizeNote();
  }
  if (push && location.hash !== "#" + view) history.pushState(null, "", "#" + view);
  if (moveFocus) $(view + "-heading").focus({ preventScroll: true });
}

function writeNote() {
  navigate("today", true, false);
  $("note").focus();
}

function pickFile() {
  if (saving) return;
  navigate("today", true, false);
  $("file").click();
}

function focusSearch() {
  navigate("library", true, false);
  $("query").focus();
}

function openDialog(dialog) {
  if (dialog.open) return;
  returnFocus = document.activeElement;
  dialog.showModal();
}

function closeDialog(dialog) {
  dialog.close();
}

for (const dialog of document.querySelectorAll("dialog")) {
  dialog.querySelector("[data-close]").addEventListener("click", () => closeDialog(dialog));
  dialog.addEventListener("click", (event) => {
    if (event.target !== dialog) return;
    const bounds = dialog.getBoundingClientRect();
    if (event.clientX < bounds.left || event.clientX > bounds.right ||
        event.clientY < bounds.top || event.clientY > bounds.bottom) closeDialog(dialog);
  });
  dialog.addEventListener("close", () => {
    if (dialog === $("detail")) detailRequest++;
    if (document.activeElement === document.body) {
      if (returnFocus?.isConnected && returnFocus.getClientRects().length) returnFocus.focus();
      else $(view + "-heading").focus({ preventScroll: true });
    }
  });
}

function sizeNote() {
  const note = $("note");
  if (!note.clientWidth) return;
  note.style.height = "auto";
  note.style.height = note.scrollHeight + "px";
}

function updateComposer() {
  const note = $("note");
  $("word-count").textContent = Array.from(note.value).length + " 字";
  sizeNote();
}

function showDraftSwitch() {
  const others = draftTexts.size - Number(draftTexts.has(editingDraftKey));
  $("draft-recovery").hidden = others === 0;
  $("draft-info").textContent = others ? "另有 " + others + " 份草稿待保存" : "";
}

function storeDraft(key, value) {
  if (value) draftTexts.set(key, value);
  else draftTexts.delete(key);
  try {
    if (value) sessionStorage.setItem(key, value);
    else sessionStorage.removeItem(key);
  } catch { showNotice("此窗口无法暂存草稿，请在关闭前保存笔记。", "error"); }
}

function persistDraft() {
  if (!editingDraftKey) return;
  const value = $("note").value;
  // Keep the submitted key frozen while subsequent edits get their own recovery slot.
  if (editingDraftKey === submittedDraftKey && value !== draftTexts.get(submittedDraftKey)) {
    selectDraftKey(draftKey + "-recovery-" + crypto.randomUUID());
  }
  storeDraft(editingDraftKey, value);
  showDraftSwitch();
}

function selectDraftKey(key) {
  editingDraftKey = key;
  try {
    if (key === draftKey) sessionStorage.removeItem(draftKey + "-selected");
    else sessionStorage.setItem(draftKey + "-selected", key);
  } catch { /* The drafts remain available in this open window. */ }
}

function activateDraft(key) {
  selectDraftKey(key);
  $("note").value = draftTexts.get(key) || "";
  updateComposer();
  showDraftSwitch();
}

function restoreDrafts() {
  const note = $("note");
  const browserText = note.value;
  const prefix = draftKey + "-recovery-";
  const primary = readSession(draftKey);
  if (primary) draftTexts.set(draftKey, primary);
  try {
    for (const key of Object.keys(sessionStorage)) {
      if (!key.startsWith(prefix)) continue;
      const text = readSession(key);
      if (text) draftTexts.set(key, text);
    }
  } catch { /* Storage may be unavailable in a restricted browser. */ }
  const selected = readSession(draftKey + "-selected");
  const current = draftTexts.has(selected) ? selected : draftTexts.keys().next().value || draftKey;
  const saved = draftTexts.get(current);
  if (saved) showNotice("已恢复此窗口的草稿。");
  if (browserText && !Array.from(draftTexts.values()).includes(browserText)) {
    const merged = saved ? saved + "\n\n" + browserText : browserText;
    // The desktop endpoint limits the encoded JSON body as well as the note length.
    if (!saved || (merged.length <= note.maxLength &&
        new Blob([JSON.stringify({ text: merged })]).size <= 2 * 1024 * 1024)) {
      if (saved) showNotice("已恢复暂存草稿，并保留窗口中的输入。");
      storeDraft(current, merged);
    } else {
      showNotice("两份草稿已分别恢复，可切换查看和保存。");
      storeDraft(prefix + crypto.randomUUID(), browserText);
    }
  }
  activateDraft(current);
}

$("switch-draft").addEventListener("click", () => {
  if (saving) return;
  persistDraft();
  const keys = Array.from(draftTexts.keys());
  if (!keys.length) return;
  const next = keys[(keys.indexOf(editingDraftKey) + 1) % keys.length];
  activateDraft(next);
  $("note").focus();
});

function chooseFile(file) {
  selectedFile = file;
  $("selected-file").hidden = !file;
  $("file-label").textContent = file ? file.name : "";
  if (!file) $("file").value = "";
}

$("note").addEventListener("input", () => {
  if (!saving) showNotice("");
  updateComposer();
  persistDraft();
});
window.addEventListener("resize", sizeNote);
$("file").addEventListener("change", (event) => {
  const file = event.currentTarget.files[0];
  event.currentTarget.value = "";
  if (!file || saving) return;
  chooseFile(file);
  showNotice("已选择文件，点击“导入原件”保存。");
});
let dragDepth = 0;
const composer = $("composer");
function hasFiles(event) { return Array.from(event.dataTransfer?.types || []).includes("Files"); }
composer.addEventListener("dragenter", (event) => {
  if (!hasFiles(event)) return;
  event.preventDefault();
  if (!saving) { dragDepth++; composer.classList.add("dropping"); }
});
composer.addEventListener("dragleave", () => {
  dragDepth = Math.max(0, dragDepth - 1);
  if (!dragDepth) composer.classList.remove("dropping");
});
window.addEventListener("dragover", (event) => {
  if (!hasFiles(event)) return;
  event.preventDefault();
  event.dataTransfer.dropEffect = !saving && composer.contains(event.target) ? "copy" : "none";
});
window.addEventListener("drop", (event) => {
  if (!hasFiles(event)) return;
  event.preventDefault();
  dragDepth = 0;
  composer.classList.remove("dropping");
  if (!composer.contains(event.target) || saving) return;
  const files = event.dataTransfer.files;
  if (files.length !== 1) { showNotice("每次可导入一个文件，请重新选择。", "error"); return; }
  chooseFile(files[0]);
  showNotice("已选择文件，点击“导入原件”保存。");
});

async function save(event) {
  event.preventDefault();
  if (saving || $("note").readOnly) return;
  const isFile = event.currentTarget === $("import-file");
  const originalText = $("note").value;
  if (isFile && !selectedFile) { pickFile(); return; }
  if (!isFile && !originalText.trim()) {
    showNotice("写下一点内容后就可以保存。");
    $("note").focus();
    return;
  }
  const file = selectedFile;
  const payload = new FormData();
  if (isFile) payload.append("file", file, file.name);
  else {
    submittedDraftKey = editingDraftKey;
    storeDraft(submittedDraftKey, originalText);
  }
  saving = true;
  const controls = Array.from(composer.querySelectorAll("button, input[type=file]"));
  controls.forEach((control) => { control.disabled = true; });
  showNotice(isFile ? "正在保存原件…" : "正在保存笔记…");
  try {
    const confirmed = await confirmImport(isFile ? { method: "POST", body: payload } : {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text: originalText }),
    });
    if (!confirmed) {
      showNotice("本机未确认入库。输入已保留，可先检查最近资料。", "error");
      return;
    }
    if (isFile && selectedFile === file) chooseFile(null);
    if (!isFile) {
      storeDraft(submittedDraftKey, "");
      if (editingDraftKey === submittedDraftKey) activateDraft(draftTexts.keys().next().value || draftKey);
      else showDraftSwitch();
    }
    const noteMessage = $("note").value && $("note").value !== originalText
      ? "笔记已保存到本机，编辑区中的草稿仍可继续保存。" : "笔记已保存到本机。";
    showNotice(isFile ? "原件已保存到本机。" : noteMessage, "success");
    void refresh();
    if (query) scheduleSearch(true);
  } catch (error) {
    showNotice("保存失败。 " + error.message, "error");
  } finally {
    submittedDraftKey = "";
    saving = false;
    controls.forEach((control) => { control.disabled = false; });
    $("command-list").querySelector("[data-pick-file]")?.removeAttribute("disabled");
  }
}
$("import-note").addEventListener("submit", save);
$("import-file").addEventListener("submit", save);

function markText(container, text, terms) {
  const words = terms.match(/[\p{L}\p{N}]+/gu);
  if (!words?.length) { container.textContent = text; return; }
  const matcher = new RegExp(words.sort((a,b) => b.length - a.length).join("|"), "giu");
  let start = 0;
  for (const match of text.matchAll(matcher)) {
    container.append(document.createTextNode(text.slice(start, match.index)), element("mark", match[0]));
    start = match.index + match[0].length;
  }
  container.append(document.createTextNode(text.slice(start)));
}

function renderRecord(record, hit) {
  const li = element("li", undefined, "record");
  const kind = Object.hasOwn(kinds, record?.kind) ? record.kind : "";
  const tile = element("span", undefined, "kind-icon kind-" + kind);
  tile.append(icon(kind || "document"));
  const body = element("div", undefined, "record-main");
  const meta = element("div", undefined, "result-meta");
  meta.append(element("strong", displayKind(kind)));
  if (record?.occurred_at) {
    const time = element("time", formatDate(record.occurred_at));
    time.dateTime = record.occurred_at;
    meta.append(time);
  }
  const excerpt = hit ? hit.quote : record.body;
  const preview = element("span", undefined, "preview");
  const previewText = excerpt ? excerpt.slice(0, 320) : "尚无文字正文";
  markText(preview, previewText, hit ? query : "");
  const open = () => showDetail(record, hit);
  const entry = button("", open, "entry-button");
  entry.setAttribute("aria-haspopup", "dialog");
  entry.append(preview);
  body.append(meta, entry);
  if (hit) {
    const citation = button("查看第 " + hit.local_revision + " 版原文", open);
    citation.dataset.citation = "";
    citation.setAttribute("aria-haspopup", "dialog");
    body.append(citation);
  } else if (kind && kind !== "note") body.append(downloadLink(record));
  li.append(tile, body);
  return li;
}

function renderRecent() {
  if (recordsError) {
    $("records").replaceChildren(emptyState("li", "library", "暂时无法读取最近资料", recordsError, "重新读取", refresh));
  } else if (!records.length) {
    $("records").replaceChildren(emptyState("li", "review", "还没有资料", "写下第一条笔记，或将一个文件拖入上方记录区。", "写一条笔记", writeNote));
  } else $("records").replaceChildren(...records.slice(0, 5).map((record) => renderRecord(record)));
}

async function showDetail(record, hit) {
  const request = ++detailRequest;
  const revision = hit?.local_revision ?? record?.local_revision;
  const recordId = hit?.record_id ?? record?.record_id;
  $("detail-heading").textContent = hit ? "引用原文" : "记录详情";
  $("detail-meta").textContent = record ? [displayKind(record.kind), formatDate(record.occurred_at)].filter(Boolean).join(" · ") : "";
  $("citation-title").textContent = revision ? "第 " + revision + " 版原文" : "原文";
  $("detail-actions").replaceChildren();
  $("detail-download-status").textContent = "";
  if (record?.kind && record.kind !== "note") $("detail-actions").append(downloadLink(record));
  $("citation-body").textContent = hit ? "正在读取此版本…" : record?.body || "暂无文字正文。";
  openDialog($("detail"));
  if (!hit) return;
  try {
    const version = await api("/api/citations/" + encodeURIComponent(recordId) + "/" + encodeURIComponent(revision));
    if (request === detailRequest) $("citation-body").textContent = version.body || "此版本暂无文字正文。";
  } catch (error) {
    if (request === detailRequest) {
      $("citation-body").textContent = "无法回读此版本。 " + error.message;
      $("detail-actions").append(button("重新读取", () => showDetail(record, hit)));
    }
  }
}

function renderLibrary() {
  const list = $("matches");
  const status = $("search-status");
  $("library-more")?.remove();
  if (searchPending) {
    status.textContent = "正在搜索原文…";
    list.replaceChildren();
    return;
  }
  const error = query ? (searchError || (kindFilter !== "all" && recordsError)) : recordsError;
  if (error) {
    status.textContent = "";
    list.replaceChildren(emptyState("li", "search", "暂时无法读取资料", error, "重新读取", () => {
      void refresh();
      if (query) scheduleSearch(true);
    }));
    return;
  }
  if (!query && !recordsLoaded) {
    status.textContent = "正在读取资料…";
    return;
  }
  const rows = query ? hits.filter((hit) => kindFilter === "all" || recordById.get(hit.record_id)?.kind === kindFilter)
    : records.filter((record) => kindFilter === "all" || record.kind === kindFilter);
  const capped = query && hits.length === 200;
  status.textContent = rows.length ? (capped ? "前 200 条匹配中，" : "") + "共 " + rows.length + (query ? " 条引用" : " 条资料") : "";
  if (!rows.length) {
    const filtering = !!query || kindFilter !== "all";
    const description = capped ? "前 200 条搜索结果中没有此类型，可以缩小关键词范围。" : filtering ? "试试其他关键词，或清除当前筛选条件。" : "写一条笔记或导入文件，就可以在这里回读原文。";
    list.replaceChildren(emptyState("li", filtering ? "search" : "library", filtering ? "没有匹配的资料" : "资料库还是空的", description, filtering ? "清除筛选" : "写一条笔记", filtering ? resetSearch : writeNote));
    return;
  }
  list.replaceChildren(...rows.slice(0, visibleCount).map((row) => query ? renderRecord(recordById.get(row.record_id), row) : renderRecord(row)));
  if (rows.length > visibleCount) {
    const more = button("显示更多资料", () => {
      const start = visibleCount;
      visibleCount += PAGE_SIZE;
      renderLibrary();
      list.children[start]?.querySelector("button")?.focus();
    }, "outline");
    more.id = "library-more";
    list.after(more);
  }
}

function setKind(kind) {
  kindFilter = kind;
  for (const filter of $("kind-filters").children) filter.setAttribute("aria-pressed", String(filter.dataset.kind === kind));
  visibleCount = PAGE_SIZE;
  renderLibrary();
}

function resetSearch() {
  $("query").value = "";
  setKind("all");
  scheduleSearch(true);
  $("query").focus();
}

for (const [kind, label] of Object.entries({ all: "全部", ...kinds })) {
  const filter = button(label, () => setKind(kind), "filter");
  filter.dataset.kind = kind;
  filter.setAttribute("aria-pressed", String(kind === "all"));
  $("kind-filters").append(filter);
}

function scheduleSearch(immediate = false) {
  clearTimeout(searchTimer);
  const request = ++searchRequest;
  query = $("query").value.trim();
  hits = [];
  searchError = "";
  visibleCount = PAGE_SIZE;
  searchPending = Boolean(query);
  renderLibrary();
  if (!query) return;
  const params = new URLSearchParams({ q: query, limit: "200" });
  async function search() {
    try {
      const result = await api("/api/search?" + params);
      if (request === searchRequest) hits = result;
    } catch (error) {
      if (request === searchRequest) searchError = error.message;
    } finally {
      if (request === searchRequest) { searchPending = false; renderLibrary(); }
    }
  }
  if (immediate) void search();
  else searchTimer = setTimeout(search, 220);
}
$("search").addEventListener("submit", (event) => { event.preventDefault(); scheduleSearch(true); });
$("query").addEventListener("input", () => scheduleSearch());

function reviewCard(title) {
  const section = element("section", undefined, "paper review-card");
  section.append(element("h2", title));
  return section;
}

function insightFragment(item) {
  const fragment = element("div", undefined, "fragment");
  const meta = element("p", [displayKind(item.kind), formatDate(item.occurred_at)].filter(Boolean).join(" · "), "result-meta");
  const entry = button(item.excerpt, async () => {
    const record = recordById.get(item.record_id);
    if (record) { void showDetail(record); return; }
    const request = ++detailRequest;
    $("detail-heading").textContent = "记录详情";
    $("detail-meta").textContent = meta.textContent;
    $("citation-title").textContent = "原文";
    $("citation-body").textContent = "正在读取资料…";
    $("detail-actions").replaceChildren();
    $("detail-download-status").textContent = "";
    openDialog($("detail"));
    try {
      const rows = await api("/api/records");
      if (request !== detailRequest) return;
      const found = rows.find((row) => row.record_id === item.record_id);
      if (found) void showDetail(found);
      else $("citation-body").textContent = "本机资料库中已找不到这条记录。";
    } catch (error) {
      if (request === detailRequest) $("citation-body").textContent = "原文暂时无法读取。 " + error.message;
    }
  }, "entry-button");
  entry.setAttribute("aria-haspopup", "dialog");
  fragment.append(meta, entry);
  return fragment;
}

function stat(value, label, className) {
  const group = element("div", undefined, className);
  group.append(element("strong", value), element("span", label));
  return group;
}

function calendarDate(iso) {
  // The API sends fixed-offset boundaries. Preserve their civil dates across DST.
  return new Date(iso.slice(0, 10) + "T00:00:00Z");
}

function renderWeek(data) {
  const lastDay = calendarDate(data.week_end);
  lastDay.setUTCDate(lastDay.getUTCDate() - 1);
  const range = shortDate.format(calendarDate(data.week_start)) + " — " + shortDate.format(lastDay);
  $("glance-dates").textContent = range;
  $("review-dates").textContent = range;
  const sections = [];
  if (data.total) {
    const glance = element("div", undefined, "glance-numbers");
    glance.append(stat(data.total, "条资料"), stat(data.active_days, "个活跃日"));
    $("glance").replaceChildren(glance);
    const overview = reviewCard("记录概览");
    const stats = element("div", undefined, "stats");
    stats.append(stat(data.total, "本周资料", "stat"), stat(data.active_days, "活跃天数", "stat"), stat(data.streak_days, "连续记录天数", "stat"));
    overview.append(stats);
    const change = data.delta === 0 ? "与上周持平" : "比上周" + (data.delta > 0 ? "多 " : "少 ") + Math.abs(data.delta) + " 条";
    overview.append(element("p", "上周 " + data.previous_total + " 条，" + change + "。", "review-caption"));
    sections.push(overview);
    const types = reviewCard("类型构成");
    const lines = element("div", undefined, "kind-lines");
    for (const [kind, label] of Object.entries(kinds)) {
      const count = data.kinds[kind];
      if (!count) continue;
      const line = element("div", undefined, "kind-line");
      const meter = element("meter");
      meter.setAttribute("aria-label", label + "占本周资料的比例");
      meter.max = data.total;
      meter.value = count;
      line.append(element("span", label), meter, element("span", count + " 条"));
      lines.append(line);
    }
    types.append(lines);
    sections.push(types);
  } else {
    $("glance").replaceChildren(element("p", "这一周还没有新资料。"));
    const empty = emptyState("section", "review", "本周还没有记录", "在今天写下一条笔记，就能在这里看见它。", "写一条笔记", writeNote);
    if (data.previous_total) empty.append(element("p", "上周共有 " + data.previous_total + " 条资料，本周少 " + Math.abs(data.delta) + " 条。"));
    if (data.streak_days) empty.append(element("p", "连续记录 " + data.streak_days + " 天。"));
    sections.push(empty);
  }
  if (data.keywords.length) {
    const card = reviewCard("本周词迹");
    const list = element("ul", undefined, "keywords");
    for (const keyword of data.keywords.slice(0, 8)) {
      const li = element("li", undefined, "keyword");
      li.append(element("span", keyword.text), element("small", keyword.count + " 次"));
      list.append(li);
    }
    card.append(list);
    sections.push(card);
  }
  if (data.highlights.length) {
    const card = reviewCard("本周片段");
    card.append(...data.highlights.slice(0, 3).map(insightFragment));
    sections.push(card);
  }
  const memory = element("section", undefined, "memory-card");
  const heading = element("h2");
  heading.append(icon("memory"), document.createTextNode("往日回响"));
  memory.append(heading, data.memory ? insightFragment(data.memory) : element("p", "七天以前的文字记录会在这里重现，每天一条。"));
  sections.push(memory);
  if (data.prompt) {
    const prompt = reviewCard("记录提示");
    prompt.append(element("p", data.prompt), button("写一条笔记", writeNote));
    sections.push(prompt);
  }
  $("weekly-insight").replaceChildren(...sections);
}

function renderWeekError(error) {
  $("glance-dates").textContent = "";
  $("review-dates").textContent = "本周";
  $("glance").replaceChildren(element("p", "周报暂时无法读取。"));
  $("weekly-insight").replaceChildren(emptyState("section", "review", "暂时无法读取周报", error.message, "重新读取", refresh));
}

function renderJobs(rows, error) {
  const count = $("task-count");
  const trigger = document.querySelector('[data-action="jobs"]');
  count.hidden = true;
  if (error) {
    trigger.setAttribute("aria-label", "查看本机任务，暂时无法读取状态");
    $("job-status").textContent = "";
    $("jobs").replaceChildren(emptyState("li", "jobs", "暂时无法读取任务", error.message, "重新读取", refresh));
    return;
  }
  const active = rows.filter((job) => ["queued", "running"].includes(job.status)).length;
  const failed = rows.filter((job) => job.status === "failed").length;
  const status = active + " 项进行中，" + failed + " 项失败";
  trigger.setAttribute("aria-label", "查看本机任务，" + status);
  if (active || failed) {
    count.textContent = [active && active + " 进行中", failed && failed + " 失败"].filter(Boolean).join(" · ");
    count.hidden = false;
  }
  $("job-status").textContent = rows.length ? status + "，共 " + rows.length + " 项任务。" : "";
  if (!rows.length) {
    $("jobs").replaceChildren(emptyState("li", "jobs", "还没有本机任务", "保存笔记或导入原件后，可以在这里查看处理状态。"));
    return;
  }
  $("jobs").replaceChildren(...rows.map((job) => {
    const li = element("li", undefined, "job");
    li.append(element("strong", (taskLabels[job.task_type] || job.task_type) + " · " + (taskLabels[job.status] || job.status)));
    if (job.error) li.append(element("p", taskErrors[job.error] || job.error));
    return li;
  }));
}

async function refresh() {
  const request = ++refreshRequest;
  const current = () => request === refreshRequest;
  await Promise.allSettled([
    api("/api/records").then((rows) => {
      if (!current()) return;
      records = rows;
      recordById = new Map(rows.map((record) => [record.record_id, record]));
      recordsError = "";
      recordsLoaded = true;
      renderRecent();
      renderLibrary();
    }).catch((error) => {
      if (!current()) return;
      recordsError = error.message;
      renderRecent();
      renderLibrary();
    }),
    api("/api/jobs").then((rows) => { if (current()) renderJobs(rows); })
      .catch((error) => { if (current()) renderJobs([], error); }),
    refreshWeek(true),
  ]);
}

const commands = [
  { label: "写一条笔记", icon: "pencil", run: writeNote },
  { label: "导入文件", icon: "clip", run: pickFile },
  { label: "搜索资料库", icon: "search", run: focusSearch },
  { label: "打开本周周报", icon: "review", run: () => navigate("review") },
  { label: "导出工作空间", icon: "download", run: requestExport },
];

function commandButtons() {
  const text = $("command-query").value.trim();
  const items = commands.filter((command) => command.label.includes(text)).map((command) => {
    const action = button(command.label, () => {
      closeDialog($("commands"));
      command.run();
    }, "command-option", command.icon);
    if (command.run === pickFile) {
      action.dataset.pickFile = "";
      action.disabled = saving;
    } else if (command.run === requestExport) {
      action.dataset.exportCommand = "";
      action.disabled = exportCooldown;
    }
    action.append(icon("chevron"));
    return action;
  });
  $("command-list").replaceChildren(...items);
  $("command-status").textContent = items.length ? "" : "没有匹配的命令。";
}

function openCommands() {
  $("command-query").value = "";
  commandButtons();
  openDialog($("commands"));
  $("command-query").focus();
}

$("commands").addEventListener("keydown", (event) => {
  if (event.isComposing) return;
  const options = Array.from($("command-list").querySelectorAll("button:enabled"));
  if (!options.length) return;
  if (event.key === "Enter" && document.activeElement === $("command-query")) {
    event.preventDefault();
    options[0].click();
  } else if (event.key === "ArrowDown" || event.key === "ArrowUp") {
    event.preventDefault();
    const index = options.indexOf(document.activeElement);
    const next = event.key === "ArrowDown" ? (index + 1) % options.length : (index <= 0 ? options.length - 1 : index - 1);
    options[next].focus();
  }
});
$("command-query").addEventListener("input", commandButtons);

document.querySelector(".skip").addEventListener("click", (event) => {
  event.preventDefault();
  $("main").focus();
});

document.addEventListener("click", (event) => {
  const control = event.target.closest("[data-action]");
  if (control) {
    switch (control.dataset.action) {
      case "commands": openCommands(); break;
      case "jobs": openDialog($("activity")); void refresh(); break;
      case "pick": pickFile(); break;
      case "remove-file": chooseFile(null); showNotice(""); composer.querySelector('[data-action="pick"]').focus(); break;
    }
    return;
  }
  const link = event.target.closest("a");
  if (link && !event.ctrlKey && !event.metaKey && !event.shiftKey && !event.altKey &&
      link.origin === location.origin && Object.hasOwn(viewNames, link.hash.slice(1))) {
    event.preventDefault();
    navigate(link.hash.slice(1));
  }
});

document.addEventListener("keydown", (event) => {
  if (event.isComposing || !(event.ctrlKey || event.metaKey) || event.altKey) return;
  if (event.key.toLowerCase() === "k") {
    event.preventDefault();
    if ($("commands").open) closeDialog($("commands"));
    else if (!document.querySelector("dialog[open]")) openCommands();
  } else if (event.key === "Enter" && view === "today" && !document.querySelector("dialog[open]") && !saving) {
    event.preventDefault();
    $("import-note").requestSubmit();
  }
});

function localDay(now) {
  return [now.getFullYear(), String(now.getMonth() + 1).padStart(2, "0"), String(now.getDate()).padStart(2, "0")].join("-");
}

function updateCalendar(now, day) {
  const hour = now.getHours();
  $("today-date").textContent = new Intl.DateTimeFormat("zh-CN", { year: "numeric", month: "long", day: "numeric", weekday: "long" }).format(now);
  $("today-date").dateTime = day;
  $("today-heading").textContent = hour < 6 ? "夜深了。" : hour < 11 ? "早上好。" : hour < 14 ? "中午好。" : hour < 18 ? "下午好。" : "晚上好。";
}

async function refreshWeek(force = false) {
  const now = new Date();
  const day = localDay(now);
  const offset = now.getTimezoneOffset();
  const context = day + "/" + offset;
  // The initial full refresh follows the session handshake.
  if (!force && (!weekContext || context === weekContext)) return;
  weekContext = context;
  updateCalendar(now, day);
  const request = ++weekRequest;
  try {
    const data = await api("/api/insights/weekly?" + new URLSearchParams({ offset_minutes: String(offset) }));
    if (request === weekRequest) renderWeek(data);
  } catch (error) {
    if (request === weekRequest) renderWeekError(error);
  }
}

function watchCalendar() {
  clearTimeout(calendarTimer);
  if (document.hidden) return;
  void refreshWeek();
  calendarTimer = setTimeout(watchCalendar, 60000 - Date.now() % 60000);
}

async function initialize() {
  const now = new Date();
  updateCalendar(now, localDay(now));
  const shortcut = /Mac|iPhone|iPad/.test(navigator.platform) ? "⌘" : "Ctrl";
  $("command-shortcut").textContent = shortcut + " K";
  $("save-note").title = shortcut + " + Enter 保存";
  $("save-note").setAttribute("aria-keyshortcuts", "Control+Enter Meta+Enter");
  document.querySelector('[data-action="commands"]').setAttribute("aria-keyshortcuts", "Control+K Meta+K");
  history.scrollRestoration = "manual";
  const parameters = new URLSearchParams(location.hash.slice(1));
  const token = parameters.get("session");
  session = readSession("zhixuSession");
  if (token) {
    history.replaceState(null, "", location.pathname + location.search);
    session = "";
    try { sessionStorage.removeItem("zhixuSession"); } catch { /* Storage is optional. */ }
    try {
      const response = await fetch("/session", { method: "POST", headers: { Authorization: "Bearer " + token }, cache: "no-store" });
      if (!response.ok) throw new Error();
      session = token;
      try { sessionStorage.setItem("zhixuSession", token); }
      catch { $("session-status").textContent = "此窗口无法记住桌面会话，刷新后请从启动器重新打开。"; }
    } catch { $("session-status").textContent = "无法建立本机会话，请从桌面启动器重新打开工作台。"; }
  } else if (!session) $("session-status").textContent = "请从桌面启动器打开工作台，以读取和保存本机资料。";
  // Keep restored drafts isolated when the same loopback port is reused by another session.
  if (session) {
    const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(session));
    draftKey = "zhixuDraft-" + Array.from(new Uint8Array(digest), (part) => part.toString(16).padStart(2, "0")).join("");
  } else draftKey = "zhixuDraft-offline";
  restoreDrafts();
  $("note").readOnly = false;
  $("save-note").disabled = false;
  $("import-file").querySelector('[type="submit"]').disabled = false;
  navigate(location.hash.slice(1), false, false);
  window.addEventListener("popstate", () => navigate(location.hash.slice(1), false));
  document.addEventListener("visibilitychange", watchCalendar);
  window.addEventListener("pageshow", watchCalendar);
  window.addEventListener("focus", watchCalendar);
  watchCalendar();
  await refresh();
}
$("export-form").addEventListener("formdata", (event) => {
  event.formData.set("session", session);
});
function setExportCooldown(active) {
  exportCooldown = active;
  if (active) $("export").setAttribute("aria-disabled", "true");
  else $("export").removeAttribute("aria-disabled");
  const command = $("command-list").querySelector("[data-export-command]");
  if (command) command.disabled = active;
}

function requestExport() {
  if (exportCooldown) return;
  const status = $("download-status");
  downloadOwners.delete(status);
  clearTimeout(downloadNoticeTimer);
  if (!session) {
    status.textContent = "请从桌面启动器重新打开工作台以导出资料。";
    return;
  }
  // Native attachment navigations have no completion event in the source document.
  setExportCooldown(true);
  try {
    $("export-form").requestSubmit();
  } catch {
    setExportCooldown(false);
    status.textContent = "浏览器未能提交导出请求，请重试。";
    return;
  }
  setTimeout(() => setExportCooldown(false), EXPORT_COOLDOWN_MS);
  status.textContent = "已提交导出请求，请在浏览器下载列表查看进度。5 秒后可再次发起。";
  downloadNoticeTimer = setTimeout(() => { status.textContent = ""; }, 6000);
}

$("export").addEventListener("click", (event) => {
  event.preventDefault();
  requestExport();
});
void initialize();
