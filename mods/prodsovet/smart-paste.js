// SPDX-License-Identifier: Apache-2.0
import { agents, appHome, focused, run, terminals } from "herdr";
import { onWindows, python } from "./filesystem.js";

const localCodex = terminal =>
  !terminal.includes("/") &&
  terminals().some(t => t.address === terminal && t.state === "live") &&
  agents().some(a => a.address === terminal && a.program?.key === "codex");

export async function smartPaste() {
  const terminal = focused()?.terminal;
  if (!terminal || !onWindows() || !localCodex(terminal)) {
    run("terminal.paste");
    return;
  }

  let image = false;
  try {
    const result = await python([appHome() + "/mods/my-files/system.py", '{"action":"clipboard-image"}'], { timeout: 3000 });
    image = result.code === 0 && JSON.parse(result.stdout).image === true;
  } catch {}

  if (image && localCodex(terminal)) {
    run("terminal.send_key", { terminal, keys: "alt-v" });
  } else if (focused()?.terminal === terminal) {
    run("terminal.paste");
  }
}
