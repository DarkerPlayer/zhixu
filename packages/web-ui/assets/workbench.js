"use strict";

const $ = (id) => document.getElementById(id);
let session = sessionStorage.getItem("zhixuSession");

function element(tag, text, className) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (className) node.className = className;
  return node;
}

async function api(path, options = {}) {
  const headers = new Headers(options.headers);
  if (session) headers.set("Authorization", `Bearer ${session}`);
  const response = await fetch(path, { cache: "no-store", ...options, headers });
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    throw new Error(typeof body.detail === "string" ? body.detail : "工作台请求失败");
  }
  return response.json();
}

function bindDownload(link) {
  link.addEventListener("click", (event) => {
    if (!session) return;
    event.preventDefault();
    const form = element("form");
    form.method = "POST";
    form.action = link.href;
    form.hidden = true;
    const input = element("input");
    input.type = "hidden";
    input.name = "session";
    input.value = session;
    form.append(input);
    document.body.append(form);
    form.submit();
    form.remove();
  });
}

function list(target, rows, empty, render) {
  $(target).replaceChildren(...(rows.length
    ? rows.map(render)
    : [element("li", empty, "meta")]));
}

const labels = {
  note: "笔记", document: "文档", audio: "音频", image: "图片", video: "视频", metric: "指标",
  import: "导入", parse: "解析",
  succeeded: "完成", blocked: "待处理", failed: "失败", queued: "排队中",
  running: "运行中", cancelled: "已取消",
};
const recordDate = new Intl.DateTimeFormat("zh-CN", { dateStyle: "medium", timeStyle: "short" });
const taskMessages = {
  "No parser is configured for this file type.": "当前没有适用的解析器。",
  "The original could not be decoded as UTF-8.": "无法按 UTF-8 读取原件。",
  "The file exceeds the local text parser size limit.": "文件超出本机文本解析大小限制。",
};

function showRecord(record) {
  const li = element("li");
  const head = element("div", undefined, "item-head");
  head.append(
    element("strong", labels[record.kind] || record.kind),
    element("span", recordDate.format(new Date(record.occurred_at)), "meta"),
  );
  if (record.kind !== "note") {
    const download = element("a", "下载原件", "meta");
    download.href = `/api/records/${encodeURIComponent(record.record_id)}/original`;
    bindDownload(download);
    head.append(download);
  }
  li.append(head);
  if (record.body) {
    const summary = record.body.length > 300 ? `${record.body.slice(0, 300)}…` : record.body;
    li.append(element("p", summary, "body-text excerpt"));
  }
  return li;
}

function showJob(job) {
  const li = element("li");
  li.append(
    element("strong", labels[job.task_type] || job.task_type),
    element("span", ` · ${labels[job.status] || job.status}`, "meta"),
  );
  if (job.error) li.append(element("p", taskMessages[job.error] || job.error, "meta"));
  return li;
}

async function refresh() {
  await Promise.allSettled([
    api("/api/records").then(
      (rows) => list("records", rows, "还没有资料。", showRecord),
      () => list("records", [], "暂时无法读取资料。", showRecord),
    ),
    api("/api/jobs").then(
      (rows) => list("jobs", rows, "还没有任务。", showJob),
      () => list("jobs", [], "暂时无法读取任务。", showJob),
    ),
  ]);
}

function bindImport(formId, options, message) {
  const form = $(formId);
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const submit = form.querySelector('button[type="submit"]');
    submit.disabled = true;
    $("notice").textContent = "正在保存…";
    try {
      await api("/api/imports", { method: "POST", ...options(form) });
      form.reset();
      $("notice").textContent = message;
      await refresh();
    } catch (error) {
      $("notice").textContent = `保存失败。 ${error.message}`;
    } finally {
      submit.disabled = false;
    }
  });
}

bindImport("import-note", (form) => ({
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify({ text: new FormData(form).get("text") }),
}), "笔记已保存。");
bindImport("import-file", (form) => ({ body: new FormData(form) }), "原件已保存。");

let citationRequest = 0;

function showMatch(hit) {
  const li = element("li");
  li.append(element("p", hit.quote, "body-text excerpt"));
  const link = element("a", `查看原文第 ${hit.local_revision} 版`, "meta");
  link.href = `/api/citations/${encodeURIComponent(hit.record_id)}/${hit.local_revision}`;
  link.addEventListener("click", async (event) => {
    event.preventDefault();
    const request = ++citationRequest;
    try {
      const version = await api(link.href);
      if (request !== citationRequest) return;
      $("citation-title").textContent = `引用原文 · 第 ${version.local_revision} 版`;
      $("citation-body").textContent = version.body;
      $("citation").hidden = false;
      $("citation").open = true;
      $("citation-title").focus();
    } catch (error) {
      if (request === citationRequest) {
        $("search-status").textContent = `无法回读原文。 ${error.message}`;
      }
    }
  });
  li.append(link);
  return li;
}

$("search").addEventListener("submit", async (event) => {
  event.preventDefault();
  const submit = event.currentTarget.querySelector('button[type="submit"]');
  submit.disabled = true;
  citationRequest++;
  $("citation").hidden = true;
  $("matches").replaceChildren();
  $("search-status").textContent = "正在搜索…";
  try {
    const params = new URLSearchParams({ q: $("query").value.trim() });
    const matches = await api(`/api/search?${params}`);
    $("search-status").textContent = matches.length ? `找到 ${matches.length} 条引用。` : "未找到相关原文。";
    list("matches", matches, "", showMatch);
  } catch (error) {
    $("search-status").textContent = `搜索失败。 ${error.message}`;
  } finally {
    submit.disabled = false;
  }
});

async function initialize() {
  const parameters = new URLSearchParams(location.hash.slice(1));
  const token = parameters.get("session");
  if (token) {
    history.replaceState(null, "", location.pathname + location.search);
    try {
      const response = await fetch("/session", {
        method: "POST",
        headers: { Authorization: `Bearer ${token}` },
        cache: "no-store",
      });
      if (!response.ok) throw new Error("会话已失效");
      session = token;
      sessionStorage.setItem("zhixuSession", session);
    } catch {
      $("notice").textContent = "请从桌面启动器重新打开工作台。";
    }
  }
  await refresh();
}

bindDownload($("export"));
void initialize();
