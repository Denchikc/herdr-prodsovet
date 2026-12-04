import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import vm from "node:vm";

const source = readFileSync(new URL("../mods/prodsovet/smart-paste.js", import.meta.url), "utf8");

async function fixture({ windows = true, address = "t4", codex = true, state = "live", probe } = {}) {
  let terminal = address;
  const calls = [];
  const host = {
    agents: () => codex ? [{ address, program: { key: "codex" } }] : [],
    appHome: () => "C:/Herdr",
    focused: () => ({ terminal }),
    run: (name, args) => calls.push({ name, ...args }),
    terminals: () => [{ address, state }],
  };
  const focus = address => { terminal = address; };
  const filesystem = { onWindows: () => windows, python: async () => probe(focus) };
  const module = new vm.SourceTextModule(source);
  await module.link(specifier => {
    const exports = specifier === "herdr" ? host : filesystem;
    return new vm.SyntheticModule(Object.keys(exports), function () {
      for (const [name, value] of Object.entries(exports)) this.setExport(name, value);
    });
  });
  await module.evaluate();
  return { calls, smartPaste: module.namespace.smartPaste };
}

test("only Windows local Codex probes for an image", async () => {
  for (const options of [{ windows: false }, { address: "vps/t4" }, { codex: false }, { state: "exited" }]) {
    let probed = false;
    const { calls, smartPaste } = await fixture({ ...options, probe: () => { probed = true; } });
    await smartPaste();
    assert.equal(probed, false);
    assert.deepEqual(calls, [{ name: "terminal.paste" }]);
  }
});

test("an image is sent to the original Codex terminal after focus changes", async () => {
  const { calls, smartPaste } = await fixture({ probe: focus => {
    focus("t5");
    return { code: 0, stdout: '{"image":true}' };
  } });
  await smartPaste();
  assert.deepEqual(calls, [{ name: "terminal.send_key", terminal: "t4", keys: "alt-v" }]);
});

test("non-images and failed probes use native paste while the original terminal is focused", async () => {
  for (const result of [{ code: 0, stdout: '{"image":false}' }, { code: 1, stdout: '{"image":true}' }, { code: 0, stdout: 'invalid' }]) {
    const { calls, smartPaste } = await fixture({ probe: () => result });
    await smartPaste();
    assert.deepEqual(calls, [{ name: "terminal.paste" }]);
  }
  const { calls, smartPaste } = await fixture({ probe: focus => {
    focus("t5");
    return { code: 0, stdout: '{"image":false}' };
  } });
  await smartPaste();
  assert.deepEqual(calls, []);
});
