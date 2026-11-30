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

async function main() {
  const temp = await fs.mkdtemp(path.join(os.tmpdir(), "zhixu-browser-"));
  const ready = path.join(temp, "ready.json");
  const server = spawn(python, [path.join(root, "apps/desktop/local_app.py"), "--workspace", path.join(temp, "workspace"), "--ready-file", ready, "--watch-stdin"], { stdio: ["pipe", "ignore", "inherit"] });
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
      catch (error) { process.exitCode = 1; console.error("FAIL", name, error.message); }
      finally { clearTimeout(timeout); await context.close(); }
    }
  } finally {
    if (browser) await browser.close();
    server.stdin.end(); await stopped;
    await fs.rm(temp, { recursive: true, force: true });
  }
}
main().catch((error) => { console.error(error.message); process.exitCode = 1; });
