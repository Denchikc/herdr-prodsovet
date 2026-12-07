import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import vm from "node:vm";

const layout = JSON.parse(readFileSync(new URL("../layouts/PA-Advanced.json", import.meta.url), "utf8"));
const source = readFileSync(new URL("../mods/prodsovet/browser.js", import.meta.url), "utf8");
const viewport = { width: 1200, height: 800 };
const size = { width: 294, height: 688 };
const calls = [];
let checking = false;
let openTrigger;
let nextResponse;
const imports = {
  "gpui-kit": { div: null },
  "gpui-base": { Button: null, Input: null, InputState: { new: () => ({ on() {} }) }, h_flex: null, v_flex: null },
  herdr: { checking: () => checking, appHome: () => "C:/Herdr", layout: () => layout, props: () => ({}),
    settings: () => ({ zoom: 1 }), shared: () => openTrigger, theme: null, window: () => ({ platform: "windows", visible: true }) },
  "./appearance.js": { L: en => en },
  "./filesystem.js": { python: async ([, request]) => {
    const body = JSON.parse(request);
    calls.push(body);
    const response = nextResponse ?? { ok: true, state: body.cmd === "close" ? "closed" : "ready" };
    nextResponse = undefined;
    return { code: 0, stdout: JSON.stringify(response) };
  } },
};
const context = vm.createContext({ window: { viewport_size: () => viewport, bounds: () => ({ x: 0, y: 0, ...viewport }) } });
const script = new vm.SourceTextModule(source, { context });
await script.link(name => new vm.SyntheticModule(Object.keys(imports[name]), function () {
  for (const [key, value] of Object.entries(imports[name])) this.setExport(key, value);
}, { context }));
await script.evaluate();
const { Browser, browserUrl, dockBounds } = script.namespace;
const work = layout.children.find(node => node.id === "work");
const panel = work.children.find(node => node.id === "work-body").children.find(node => node.id === "panel");
const stack = panel.children[0];

test("addresses default to HTTPS for domains and HTTP for development hosts", () => {
  assert.equal(browserUrl(" example.com/path "), "https://example.com/path");
  assert.equal(browserUrl("localhost:3000"), "http://localhost:3000");
  assert.equal(browserUrl("127.0.0.1:8080/#demo"), "http://127.0.0.1:8080/#demo");
  assert.equal(browserUrl("[::1]:8080/"), "http://[::1]:8080/");
  assert.equal(browserUrl("http://example.com"), "http://example.com");
  for (const url of ["", "javascript:alert(1)", "file:///C:/", "https://", "chrome://settings", "example.com\tfoo"]) {
    assert.equal(browserUrl(url), null, url);
  }
});

test("the anchor follows measured size, zoom and panel visibility", () => {
  stack.active = "browser";
  assert.deepEqual({ ...dockBounds(layout, viewport, size, 1) }, { x: 898, y: 84, ...size });
  assert.deepEqual({ ...dockBounds(layout, viewport, size, 1.5) }, { x: 894, y: 70, ...size });
  panel.hidden = true;
  assert.equal(dockBounds(layout, viewport, size, 1), null);
  delete panel.hidden;
  stack.active = "files";
  assert.equal(dockBounds(layout, viewport, size, 1), null);
});

test("the same Chrome session is hidden on Files and restored on Browser", async () => {
  const cx = { timer: { every() {} }, notify() {}, spawn: callback => callback(cx) };
  const browser = new Browser();
  checking = true;
  browser.init({}, cx);
  browser.request(cx, "open", {}, "https://example.com");
  await browser.close();
  assert.equal(calls.length, 0);

  checking = false;
  const live = new Browser();
  live.init({}, cx);
  live.state = "ready";
  live.size = size;
  stack.active = "files";
  live.sync(cx);
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(calls[0].cmd, "sync");
  assert.equal(calls[0].visible, false);
  assert.equal("bounds" in calls[0], false);
  stack.active = "browser";
  live.sync(cx);
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(calls[1].browserId, calls[0].browserId);
  assert.equal(calls[1].visible, true);
  assert.deepEqual(calls[1].bounds, { x: 898, y: 84, ...size });
  await live.close();
  assert.equal(calls[2].cmd, "close");
});

test("an automation trigger opens Chrome once its panel becomes visible", async () => {
  const cx = { timer: { every() {} }, notify() {}, spawn: callback => callback(cx) };
  const live = new Browser();
  live.init({}, cx);
  live.size = size;
  stack.active = "files";
  openTrigger = Date.now();
  const before = calls.length;
  live.sync(cx);
  assert.equal(calls.length, before);
  stack.active = "browser";
  live.sync(cx);
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(calls[before].cmd, "open");
  assert.equal(calls[before].url, "about:blank");
  await live.close();
  openTrigger = undefined;
});

test("a failed startup permits a new open while a transient sync error stays retryable", async () => {
  const cx = { timer: { every() {} }, notify() {}, spawn: callback => callback(cx) };
  const live = new Browser();
  live.init({}, cx);
  live.state = "starting";
  live.size = size;
  stack.active = "browser";
  nextResponse = { ok: false, state: "error", error: "Temporary pipe timeout" };
  live.sync(cx);
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(live.state, "starting");

  nextResponse = { ok: false, state: "error", startupFailed: true, error: "Chrome launch failed" };
  live.renewed = 0;
  live.sync(cx);
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(live.state, "error");

  openTrigger = Date.now();
  const before = calls.length;
  live.sync(cx);
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(calls[before].cmd, "open");
  assert.equal(live.state, "ready");
  await live.close();
  openTrigger = undefined;
});
