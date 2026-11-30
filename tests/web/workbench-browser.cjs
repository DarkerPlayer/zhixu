// Run with Node 20+, Playwright available on NODE_PATH, and Chrome installed.
// CHROME_PATH and ZHIXU_PYTHON can override the browser and project Python binaries.
"use strict";
const assert = require("node:assert/strict");
const { randomBytes } = require("node:crypto");
const fs = require("node:fs/promises");
const os = require("node:os");
const path = require("node:path");
const { spawn } = require("node:child_process");
const { once } = require("node:events");
const { createInterface } = require("node:readline");
const { setTimeout: delay } = require("node:timers/promises");
const { chromium } = require("playwright");

const root = path.resolve(__dirname, "../..");
const defaultPython = process.platform === "win32" ? ".venv/Scripts/python.exe" : ".venv/bin/python";
const python = process.env.ZHIXU_PYTHON || path.join(root, defaultPython);
let browser, base, token;
const cases = [];
function test(name, run) { cases.push({ name, run }); }
function gate() {
  let open;
  const wait = new Promise((resolve) => { open = resolve; });
  return { wait, open };
}
async function launch(page) {
  await page.goto(base + "/#session=" + token);
  await page.waitForFunction(() => !document.querySelector("#save-note").disabled);
}
function file(name, body = name) {
  return { name, mimeType: "text/plain", buffer: Buffer.from(body) };
}

test("delayed launcher handshake preserves stored and browser-restored drafts", async (page) => {
  await launch(page);
  await page.locator("#note").fill("已存草稿");
  const entered = gate(), release = gate();
  await page.route("**/session", async (route) => {
    entered.open();
    await release.wait;
    await route.continue();
  });
  await page.goto(base + "/?launch#session=" + token);
  await entered.wait;
  const note = page.locator("#note");
  const readOnly = await note.evaluate((node) => node.readOnly);
  // Simulate an input value restored by the browser before the asynchronous handshake completes.
  await note.evaluate((node) => { node.value = "窗口恢复的输入"; });
  release.open();
  await page.waitForFunction(() => !document.querySelector("#save-note").disabled);
  const combined = await note.inputValue();
  assert.ok(combined.includes("已存草稿") && combined.includes("窗口恢复的输入"), "both drafts remain");
  assert.ok(readOnly, "normal editing waits for scoped draft recovery");
  await page.reload();
  await page.waitForFunction(() => !document.querySelector("#save-note").disabled);
  assert.equal(await note.inputValue(), combined);
});

test("oversize recovery keeps editable drafts through switches, reload and independent saves", async (page) => {
  await launch(page);
  const first = "A".repeat(524288), second = "B".repeat(524288);
  const note = page.locator("#note");
  await note.fill(first);
  const entered = gate(), release = gate();
  await page.route("**/session", async (route) => {
    entered.open(); await release.wait; await route.continue();
  });
  await page.goto(base + "/?recover#session=" + token);
  await entered.wait;
  await note.evaluate((node, value) => { node.value = value; }, second);
  release.open();
  await page.waitForFunction(() => !document.querySelector("#save-note").disabled);
  const switchDraft = page.getByRole("button", { name: "切换另一份草稿" });
  assert.ok(await switchDraft.isVisible(), "independent recovery draft is reachable");
  assert.ok((await note.inputValue()) === first);
  const edited = first + "edited";
  await note.fill(edited);
  await switchDraft.click();
  assert.ok((await note.inputValue()) === second);
  await page.reload(); await page.waitForFunction(() => !document.querySelector("#save-note").disabled);
  assert.ok((await note.inputValue()) === second);
  await switchDraft.click();
  assert.ok((await note.inputValue()) === edited);
  for (const text of [edited, second]) {
    if (await note.inputValue() !== text) await switchDraft.click();
    const response = page.waitForResponse((r) => r.url() === base + "/api/imports");
    await page.locator("#save-note").click();
    const saved = await response; assert.equal(saved.status(), 201);
    const receipt = await saved.json();
    const readback = await page.request.get(base + "/api/citations/" + receipt.record_id + "/1", {
      headers: { Authorization: "Bearer " + token },
    });
    assert.ok((await readback.json()).body === text, "saved body is complete and unmodified");
    await page.waitForFunction(() => document.querySelector("#notice").dataset.state === "success");
  }
  await page.reload(); await page.waitForFunction(() => !document.querySelector("#save-note").disabled);
  assert.equal(await note.inputValue(), "");
  assert.equal(await switchDraft.isVisible(), false);
});

for (const saveFirst of ["submitted", "edited"]) {
  test("failed in-flight note and new typing both recover; save " + saveFirst + " first", async (page) => {
    await launch(page);
    const first = "提交原文 A " + saveFirst, next = "继续写 B " + saveFirst;
    const note = page.locator("#note"), switchDraft = page.locator("#switch-draft");
    const entered = gate(), release = gate();
    await page.route("**/api/imports", async (route) => {
      entered.open(); await release.wait; await route.fulfill({ status: 503, json: {} });
    });
    await note.fill(first);
    await page.locator("#save-note").click();
    await entered.wait;
    try {
      await note.fill(next);
      assert.ok(await page.evaluate(([a, b]) => {
        const values = Object.values(sessionStorage);
        return values.includes(a) && values.includes(b);
      }, [first, next]), "both texts survive a reload before the reply arrives");
    } finally { release.open(); }
    await page.waitForFunction(() => document.querySelector("#notice").dataset.state === "error");
    assert.equal(await note.inputValue(), next);
    assert.ok(await switchDraft.isVisible(), "submitted original is independently accessible");
    await page.unroute("**/api/imports");
    await page.reload(); await page.waitForFunction(() => !document.querySelector("#save-note").disabled);
    assert.equal(await note.inputValue(), next);
    await switchDraft.click(); assert.equal(await note.inputValue(), first);
    if (saveFirst === "edited") await switchDraft.click();
    const order = saveFirst === "submitted" ? [first, next] : [next, first];
    for (const body of order) {
      assert.equal(await note.inputValue(), body);
      const response = page.waitForResponse((r) => r.url() === base + "/api/imports");
      await page.locator("#save-note").click();
      const receipt = await (await response).json();
      const citation = await page.request.get(base + "/api/citations/" + receipt.record_id + "/1", {
        headers: { Authorization: "Bearer " + token },
      });
      assert.equal((await citation.json()).body, body);
      await page.waitForFunction(() => document.querySelector("#notice").dataset.state === "success");
      await page.reload(); await page.waitForFunction(() => !document.querySelector("#save-note").disabled);
    }
    assert.equal(await note.inputValue(), "");
    assert.equal(await switchDraft.isVisible(), false);
  });
}

test("confirmed in-flight note clears only its submitted draft", async (page) => {
  await launch(page);
  const note = page.locator("#note");
  const entered = gate(), release = gate();
  await page.route("**/api/imports", async (route) => {
    entered.open(); await release.wait; await route.continue();
  });
  await note.fill("确认提交原文");
  const response = page.waitForResponse((r) => r.url() === base + "/api/imports");
  await page.locator("#save-note").click();
  await entered.wait;
  try { await note.fill("回执到达前的新草稿"); } finally { release.open(); }
  const receipt = await (await response).json();
  const citation = await page.request.get(base + "/api/citations/" + receipt.record_id + "/1", {
    headers: { Authorization: "Bearer " + token },
  });
  assert.equal((await citation.json()).body, "确认提交原文");
  await page.waitForFunction(() => document.querySelector("#notice").dataset.state === "success");
  await page.reload(); await page.waitForFunction(() => !document.querySelector("#save-note").disabled);
  assert.equal(await note.inputValue(), "回执到达前的新草稿");
  assert.equal(await page.locator("#switch-draft").isVisible(), false);
});

for (const kind of ["note", "file"]) {
  test(kind + " retains its input until a confirmed import receipt", async (page) => {
    await launch(page);
    const text = "回执验证", name = "回执验证.txt";
    const isNote = kind === "note";
    const submit = isNote ? page.locator("#save-note") : page.locator('#import-file [type="submit"]');
    if (isNote) await page.locator("#note").fill(text);
    else await page.locator("#file").setInputFiles(file(name, text));
    const valid = { task_type: "import", status: "succeeded", record_id: "11111111-1111-4111-8111-111111111111" };
    for (const response of [
      { status: 202, json: valid }, { status: 201, json: { ...valid, status: "queued" } },
      { status: 201, json: { ...valid, record_id: undefined } },
      { status: 201, json: { ...valid, record_id: "invalid" } },
      { status: 201, json: { ...valid, task_type: "parse" } },
      { status: 201, contentType: "application/json", body: "{" },
    ]) {
      await page.route("**/api/imports", (route) => route.fulfill(response), { times: 1 });
      const received = page.waitForResponse((r) => r.url() === base + "/api/imports");
      await submit.click(); await received;
      await page.waitForFunction(() => !document.querySelector("#save-note").disabled);
      assert.equal(await page.locator("#notice").getAttribute("data-state"), "error");
      assert.match(await page.locator("#notice").innerText(), /未确认/);
      assert.equal(isNote ? await page.locator("#note").inputValue() : await page.locator("#file-label").innerText(), isNote ? text : name);
    }
    const received = page.waitForResponse((r) => r.url() === base + "/api/imports");
    await submit.click(); assert.equal((await received).status(), 201);
    await page.waitForFunction(() => document.querySelector("#notice").dataset.state === "success");
    if (isNote) assert.equal(await page.locator("#note").inputValue(), "");
    else assert.equal(await page.locator("#selected-file").isVisible(), false);
  });
}

test("date and weekly insight follow midnight, resume and offset changes exactly once", async (page) => {
  const offsets = [];
  await page.route("**/api/insights/weekly?*", async (route) => {
    offsets.push(new URL(route.request().url()).searchParams.get("offset_minutes"));
    await route.fulfill({ json: {
      week_start: "2026-11-30T00:00:00-05:00", week_end: "2026-12-07T00:00:00-05:00",
      total: 0, previous_total: 0, delta: 0, active_days: 0, streak_days: 0,
      kinds: {}, keywords: [], highlights: [], memory: null, prompt: "合成周报 " + offsets.length,
    } });
  });
  await page.clock.install({ time: new Date("2026-11-30T04:59:35Z") });
  await launch(page);
  const date = page.locator("#today-date");
  const review = page.locator("#weekly-insight");
  const rendered = (n) => page.waitForFunction((i) => document.querySelector("#weekly-insight").textContent.includes("合成周报 " + i), n);
  await rendered(1); assert.equal(await date.getAttribute("datetime"), "2026-11-29");
  await page.clock.fastForward(60000);
  assert.equal(await date.getAttribute("datetime"), "2026-11-30", "foreground midnight updates the home date");
  await rendered(2);
  await page.clock.setSystemTime(new Date("2027-03-14T06:58:00Z"));
  await page.evaluate(() => document.dispatchEvent(new Event("visibilitychange")));
  await rendered(3); assert.equal(await date.getAttribute("datetime"), "2027-03-14");
  // Jump across New York's spring-forward on the same calendar date, without firing the timer.
  await page.clock.setSystemTime(new Date("2027-03-14T07:01:00Z"));
  await page.locator('nav a[href="#review"]').click();
  await rendered(4); assert.ok(await review.isVisible());
  await page.locator('nav a[href="#today"]').click();
  await page.evaluate(() => { window.dispatchEvent(new Event("focus")); document.dispatchEvent(new Event("visibilitychange")); });
  await page.clock.fastForward(120000);
  await page.waitForLoadState("networkidle");
  assert.deepEqual(offsets, ["300", "300", "300", "240"]);
});

test("failure diagnostics redact an intentionally failed launcher navigation before stderr", async (page) => {
  await page.route("**/log-probe", (route) => route.abort("failed"));
  const failing = base + "/log-probe#session=" + token;
  let navigationError;
  try { await page.goto(failing); } catch (error) { navigationError = error; }
  assert.ok(navigationError?.message.includes(token), "the native error contains the test credential");
  const output = [];
  const originalWrite = process.stderr.write;
  process.stderr.write = (chunk) => { output.push(String(chunk)); return true; };
  try { reportFailure("FAIL diagnostic fixture", navigationError); }
  finally { process.stderr.write = originalWrite; }
  const printed = output.join("");
  assert.ok(printed.includes("FAIL diagnostic fixture") && printed.includes("log-probe"));
  assert.ok(printed.includes("[REDACTED]") && !printed.includes(token), "stderr must redact the current session token");
});

test("pending import protects file A against palette, picker and drop; failed A retries", async (page) => {
  await launch(page);
  await page.locator("#file").setInputFiles(file("A.txt"));
  const entered = gate(), release = gate();
  await page.route("**/api/imports", async (route) => {
    entered.open(); await release.wait;
    await route.fulfill({ status: 503, json: {} });
  });
  await page.locator('#import-file [type="submit"]').click();
  await entered.wait;
  try {
    await page.keyboard.press("Control+k");
    const command = page.getByRole("button", { name: "导入文件" });
    let openedPicker = false;
    page.on("filechooser", async (chooser) => { openedPicker = true; await chooser.setFiles(file("B.txt")); });
    if (await command.isEnabled()) await command.click();
    if (await page.locator("#commands").isVisible()) await page.keyboard.press("Escape");
    // Cover a delayed change from a picker which opened before saving started.
    await page.locator("#file").setInputFiles(file("B.txt"));
    const transfer = await page.evaluateHandle(() => {
      const data = new DataTransfer(); data.items.add(new File(["B"], "B.txt")); return data;
    });
    await page.dispatchEvent("#composer", "drop", { dataTransfer: transfer });
    assert.equal(await page.locator("#file-label").textContent(), "A.txt");
    assert.equal(openedPicker, false);
  } finally { release.open(); }
  await page.waitForFunction(() => document.querySelector("#notice").dataset.state === "error");
  await page.unroute("**/api/imports");
  const saved = page.waitForResponse((response) => response.url() === base + "/api/imports");
  await page.locator('#import-file [type="submit"]').click();
  const receipt = await (await saved).json();
  const original = await page.request.get(base + "/api/records/" + receipt.record_id + "/original", {
    headers: { Authorization: "Bearer " + token },
  });
  assert.match(original.headers()["content-disposition"], /A\.txt/);
  assert.equal(await original.text(), "A.txt");
  await page.waitForFunction(() => document.querySelector("#notice").dataset.state === "success");
});

test("skip preserves library/review, keyboard focus, URL and back history", async (page) => {
  await launch(page);
  for (const view of ["library", "review"]) {
    await page.locator('nav a[href="#' + view + '"]').click();
    const before = await page.evaluate(() => [location.href, history.length]);
    await page.locator(".skip").focus(); await page.keyboard.press("Enter");
    assert.deepEqual(await page.evaluate(() => [location.href, history.length]), before);
    assert.equal(await page.evaluate(() => document.activeElement.id), "main");
    assert.ok(await page.locator("#" + view).isVisible());
  }
  await page.goBack(); await page.locator("#library").waitFor();
  await page.goBack(); await page.locator("#today").waitFor();
});

for (const offset of ["-05:00", "-04:00"]) {
  test("New York spring DST calendar dates from API " + offset, async (page) => {
    await page.route("**/api/insights/weekly?*", (route) => route.fulfill({ json: {
      week_start: "2026-03-02T00:00:00" + offset, week_end: "2026-03-09T00:00:00" + offset,
      total: 0, previous_total: 0, delta: 0, active_days: 0, streak_days: 0,
      kinds: {}, keywords: [], highlights: [], memory: null, prompt: "",
    } }));
    await launch(page); await page.waitForFunction(() => document.querySelector("#glance-dates").textContent);
    assert.equal(await page.locator("#glance-dates").textContent(), "3月2日 — 3月8日");
  });
}

test("late original download for A cannot write into open record B", async (page) => {
  for (const name of ["first", "second"]) {
    await page.request.post(base + "/api/imports", {
      headers: { Authorization: "Bearer " + token }, multipart: { file: file(name + ".txt", name) },
    });
  }
  await launch(page);
  const entered = gate(), release = gate();
  await page.route("**/api/records/*/original", async (route) => {
    entered.open(); await release.wait; await route.continue();
  });
  await page.locator("#records button").filter({ hasText: "first" }).click();
  await page.locator("#detail-actions a").click();
  await entered.wait;
  await page.keyboard.press("Escape");
  await page.locator("#records button").filter({ hasText: "second" }).click();
  const downloaded = page.waitForEvent("download");
  release.open(); await downloaded;
  assert.equal(await page.locator("#detail-download-status").textContent(), "");
});

test("double click and palette share the native export gate, then a new export is possible", async (page) => {
  await launch(page);
  const context = page.context();
  const entered = gate(), release = gate();
  let posts = 0;
  await context.route("**/api/export", async (route) => {
    if (route.request().method() === "POST") posts++;
    entered.open(); await release.wait; await route.continue();
  });
  const firstResponse = context.waitForEvent("response", (r) => r.url() === base + "/api/export");
  try {
    await page.locator("#export").dblclick();
    await entered.wait;
    await page.keyboard.press("Control+k");
    const command = page.getByRole("button", { name: "导出工作空间" });
    const blocked = await command.isDisabled();
    if (!blocked) await command.click();
    assert.equal(posts, 1, "only one native ZIP request before response");
    assert.ok(blocked, "palette blocks export during the same activation");
  } finally { release.open(); }
  assert.equal((await firstResponse).status(), 200);
  await page.waitForFunction(() => document.querySelector("#export").getAttribute("aria-disabled") !== "true");
  const next = context.waitForEvent("request", (r) => r.url() === base + "/api/export");
  const response = context.waitForEvent("response", (r) => r.url() === base + "/api/export");
  await page.getByRole("button", { name: "导出工作空间" }).click();
  assert.equal((await next).method(), "POST");
  assert.equal((await response).status(), 200);
  assert.equal(posts, 2, "a later intentional export is accepted");
});

test("large protected ZIP goes directly to the native browser download", async (page) => {
  for (let i = 0; i < 5; i++) {
    const saved = await page.request.post(base + "/api/imports", {
      headers: { Authorization: "Bearer " + token },
      multipart: { file: { name: "synthetic-" + i + ".bin", mimeType: "application/octet-stream", buffer: randomBytes(8 * 1024 * 1024) } },
    });
    assert.equal(saved.status(), 201);
  }
  const context = page.context();
  const cdp = await context.newCDPSession(page);
  await cdp.send("Network.enable");
  const policy = gate();
  cdp.on("Network.requestWillBeSent", (event) => {
    if (event.request.url === base + "/api/records") policy.open(event.request.referrerPolicy);
  });
  const mainResponse = await page.goto(base + "/#session=" + token);
  assert.equal(mainResponse.headers()["referrer-policy"], "no-referrer");
  assert.equal(await policy.wait, "same-origin");
  await page.waitForFunction(() => !document.querySelector("#save-note").disabled);
  // Make Blob-based export fail immediately. Browser-managed attachment navigation still works.
  await page.evaluate(() => { Response.prototype.blob = () => { throw new Error("unexpected full ZIP Blob"); }; });
  const attachment = gate();
  const listen = (target) => target.on("download", (download) => attachment.open(download));
  listen(page);
  context.on("page", listen);
  const sent = context.waitForEvent("request", (request) => request.url() === base + "/api/export");
  const received = context.waitForEvent("response", (response) => response.url() === base + "/api/export");
  await page.locator("#export").click();
  const request = await sent;
  const headers = await request.allHeaders();
  console.log("Native export", { origin: headers.origin, host: headers.host, site: headers["sec-fetch-site"], mode: headers["sec-fetch-mode"] });
  assert.equal(request.method(), "POST");
  assert.equal(headers.origin, base);
  assert.equal(headers.host, new URL(base).host);
  assert.equal(headers.referer, base + "/");
  assert.equal(headers["sec-fetch-site"], "same-origin");
  assert.equal(headers["sec-fetch-mode"], "navigate");
  assert.equal((await received).status(), 200);
  const download = await attachment.wait;
  assert.equal(download.suggestedFilename(), "zhixu-workspace.zip");
  const savedPath = await download.path();
  assert.ok((await fs.stat(savedPath)).size > 40 * 1024 * 1024);
  const zip = await fs.open(savedPath, "r");
  try {
    const magic = Buffer.alloc(4); await zip.read(magic, 0, 4, 0);
    assert.deepEqual(Array.from(magic), [80, 75, 3, 4]);
  } finally { await zip.close(); }
});

function redact(message) {
  const safe = token ? String(message).replaceAll(token, "[REDACTED]") : String(message);
  return safe.replace(/([#?&]session=)[^\s&"'<>)]*/gi, "$1[REDACTED]");
}

function reportFailure(label, error) {
  console.error(redact(label + " " + error.message));
}

async function main() {
  const temp = await fs.mkdtemp(path.join(os.tmpdir(), "zhixu-browser-"));
  const ready = path.join(temp, "ready.json");
  const server = spawn(python, [path.join(root, "apps/desktop/local_app.py"), "--workspace", path.join(temp, "workspace"), "--ready-file", ready, "--watch-stdin"], { stdio: ["pipe", "ignore", "pipe"] });
  createInterface({ input: server.stderr }).on("line", (line) => console.error(redact(line)));
  const stopped = once(server, "exit");
  try {
    const deadline = Date.now() + 10000;
    while (true) {
      try { const info = JSON.parse(await fs.readFile(ready)); base = "http://127.0.0.1:" + info.port; token = info.session_token; break; }
      catch (error) { if (Date.now() > deadline || server.exitCode !== null) throw error; await delay(50); }
    }
    browser = await chromium.launch(process.env.CHROME_PATH ? { executablePath: process.env.CHROME_PATH } : { channel: "chrome" });
    for (const { name, run } of cases) {
      const context = await browser.newContext({ timezoneId: "America/New_York", acceptDownloads: true });
      context.setDefaultTimeout(8000);
      const page = await context.newPage();
      let timeout;
      const limit = new Promise((_, reject) => {
        timeout = setTimeout(() => reject(new Error("browser case timed out")), 30000);
      });
      try { await Promise.race([run(page), limit]); console.log("PASS", name); }
      catch (error) { process.exitCode = 1; reportFailure("FAIL " + name, error); }
      finally { clearTimeout(timeout); await context.close(); }
    }
  } finally {
    if (browser) await browser.close();
    server.stdin.end(); await stopped;
    await fs.rm(temp, { recursive: true, force: true });
  }
}
main().catch((error) => { reportFailure("FAIL", error); process.exitCode = 1; });
