// SPDX-License-Identifier: Apache-2.0
import { div, svg } from "gpui-kit";
import { h_flex, v_flex } from "gpui-base";
import { appHome, notify, panes, run, spaces, terminals } from "herdr";
import { fontSize, L } from "./appearance.js";
import { hovered, px } from "./agency.js";
import { artKind } from "./creatures.js";
import { isAbsolute, native, python, samePath } from "./filesystem.js";
import { checkoutIdentity, preferredSpace } from "./project-context.js";
import { mono } from "./project-ui.js";

const UUID = /^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i;
const REFRESH = 60000;
const AGENTS = [
  { command: "codex", kind: "codex", name: "Codex", resume: ["resume"] },
  { command: "agy", kind: "antigravity", name: "Antigravity", resume: ["--conversation", "--resume", "-r"] },
];
// Codex can persist Windows extended paths, while Herdr uses ordinary drive and UNC paths.
const folderPath = path => native(path?.replace(/^\\\\\?\\UNC\\/i, "\\\\").replace(/^\\\\\?\\(?=[a-z]:\\)/i, ""));

function focusLive(agent, thread, rows) {
  const localTabs = new Set(spaces().filter(s => !s.machine).flatMap(s => s.tabs.map(t => t.id)));
  const live = new Map(terminals().filter(t => t.state === "live" && !t.address.includes("/")).map(t => [t.address, t]));
  const pane = panes().find(p => {
    const term = live.get(p.terminal);
    if (!term || !localTabs.has(p.tab) || ![p.app, p.program?.key, term.program?.key].some(key => artKind(key) === agent.kind)) return false;
    const first = (p.title || term.title || "").split(" | ", 1)[0].trim()
      .replace(/^[^\p{L}\p{N}]+/u, "").replace(/^Thread(?: ID)?[: ]+/i, "").toLowerCase();
    if (UUID.test(first)) return first === thread.id;
    const prefix = first.match(/^([0-9a-f-]{20,35})(?:\.\.\.|…)$/)?.[1];
    if (prefix) {
      return samePath(folderPath(p.cwd), thread.cwd) && thread.id.startsWith(prefix)
        && rows.filter(row => row.id.startsWith(prefix)).length === 1;
    }
    const [cmd, flag, id] = Array.isArray(term.argv) ? term.argv : [];
    const bin = typeof cmd === "string" && cmd.split(/[/\\]/).pop()?.replace(/\.(?:exe|cmd|ps1)$/i, "").toLowerCase();
    return bin === agent.command && agent.resume.includes(flag) && typeof id === "string" && id.toLowerCase() === thread.id;
  });
  if (!pane) return false;
  run("pane.focus", { pane: pane.pane });
  return true;
}

function control(el, label, action) {
  const activate = (_event, cx) => { cx.stop_propagation(); action(cx); };
  return el.role("button").tab_index(0).accessibility_label(label).cursor_pointer()
    .on_click(activate).on_key_down((event, cx) => {
      if (event.key === "enter" || event.key === "space") activate(event, cx);
    });
}

export class ProjectHistory {
  sections = new Map();
  visible = new Set();
  opening = new Set();

  refresh(cx) {
    for (const key of this.visible) {
      const section = this.sections.get(key);
      if (section?.open && Date.now() - section.checked >= REFRESH) this.load(section, cx);
    }
  }

  load(section, cx) {
    if (section.loading) return;
    section.loading = true;
    section.error = false;
    cx.notify();
    cx.spawn(async cx => {
      try {
        const r = await python([`${appHome()}/mods/prodsovet/${section.agent.command}-history.py`, section.root], { timeout: 15000 });
        if (r.code !== 0) throw Error();
        const data = JSON.parse(r.stdout);
        if (!Array.isArray(data)) throw Error();
        const rows = new Map();
        for (const row of data) {
          if (typeof row?.id !== "string" || !UUID.test(row.id) || !isAbsolute(row.cwd) || /^[A-Za-z]:$/.test(row.cwd) || row.cwd.includes("\0")) continue;
          const id = row.id.toLowerCase();
          if (!rows.has(id)) rows.set(id, { id, title: typeof row.title === "string" ? row.title.trim() : "", cwd: folderPath(row.cwd), resumable: row.resumable !== false });
        }
        section.rows = [...rows.values()];
      } catch {
        section.error = true;
      } finally {
        section.loading = false;
        section.checked = Date.now();
        cx.notify();
      }
    });
  }

  resume(key, section, thread, cx) {
    const { agent, rows } = section, launch = `${agent.command}:${thread.id}`;
    if (focusLive(agent, thread, rows) || this.opening.has(launch)) return;
    this.opening.add(launch);
    cx.spawn(async cx => {
      let launched = false;
      const error = body => notify({ title: L(`Could not open the ${agent.name} conversation`, `Не удалось открыть диалог ${agent.name}`), body, level: "error" });
      try {
        // Herdr rejects an unavailable cwd before starting a helper or terminal.
        const r = await python(["-c", "pass"], { cwd: thread.cwd, timeout: 8000 });
        if (r.code !== 0) throw Error();
        if (focusLive(agent, thread, rows)) return;
        const space = preferredSpace(spaces().filter(s => !s.machine && checkoutIdentity(s) === key));
        if (!space) { error(L("The project is already closed.", "Проект уже закрыт.")); return; }
        run("tab.new", { space: space.id, folder: thread.cwd, name: agent.name, argv: [agent.command, agent.resume[0], thread.id] });
        launched = true;
      } catch {
        error(L(`Could not access the conversation folder. ${thread.cwd}`, `Не удалось открыть папку диалога. ${thread.cwd}`));
      } finally {
        // A second click can arrive before Herdr publishes the new pane.
        if (launched) cx.timer.after(2000, () => this.opening.delete(launch));
        else this.opening.delete(launch);
      }
    });
  }

  render(checkout, t) {
    return AGENTS.map(agent => this.section(checkout, agent, t));
  }

  section(checkout, agent, t) {
    const { key, root } = checkout, id = `${agent.command}-history-${key}`;
    this.visible.add(id);
    if (!this.sections.has(id)) this.sections.set(id, { root, agent, open: false, rows: [], checked: 0 });
    const section = this.sections.get(id);
    const label = L(`${agent.name} history`, `История ${agent.name}`);
    const refresh = L(`Refresh ${agent.name} history`, `Обновить историю ${agent.name}`);
    const status = section.loading ? L("Loading conversations…", "Загружаю диалоги…")
      : section.error ? L(`Could not load ${agent.name} history`, `Не удалось загрузить историю ${agent.name}`)
      : !section.rows.length ? L("No saved conversations", "Сохранённых диалогов нет") : null;
    return v_flex().id(`${id}-section`).min_w(0).flex_none().pl(4)
      .child(h_flex().h(26).items_center().gap(2)
        .child(control(hovered(h_flex().id(id).h_full().flex_1().min_w(0).px(4).gap(6).items_center(), t),
          section.open ? L(`Collapse ${agent.name} history`, `Свернуть историю ${agent.name}`) : L(`Expand ${agent.name} history`, `Развернуть историю ${agent.name}`), cx => {
            section.open = !section.open;
            if (section.open) this.load(section, cx);
            cx.notify();
          })
          .child(svg(px(section.open ? "fold-down" : "fold-right")).size(13).flex_none().text_color(t.dim))
          .child(svg(px("clock")).size(13).flex_none().text_color(t.dim))
          .child(div().truncate().font_family(mono()).text_size(fontSize("agents.meta")).text_color(t.muted).child(label)))
        .when(section.open, el => el.child(control(hovered(div().id(`${id}-refresh`).size(22).flex_none().flex().items_center().justify_center(), t),
          refresh, cx => this.load(section, cx)).tooltip(refresh).child(svg(px("refresh")).size(13).text_color(t.dim)))))
      .when(section.open, el => el
        .when(Boolean(status), body => body.child(div().id(`${id}-status`).pl(25).py(3).text_size(fontSize("agents.meta"))
          .text_color(section.error ? t.blocked : t.dim).child(status)))
        .children(section.rows.map(thread => {
          const name = thread.title || L("Untitled conversation", "Диалог без названия");
          const hint = thread.resumable ? thread.cwd : L(`Open this conversation in ${agent.name} Desktop`, `Откройте этот диалог в ${agent.name} Desktop`);
          const row = h_flex().id(`${id}-${thread.id}`).h(26).pl(25).pr(4).gap(6).items_center().flex_none().tooltip(`${name}\n${hint}`)
            .child(svg(px("terminal")).size(12).flex_none().text_color(t.dim))
            .child(div().min_w(0).truncate().text_size(fontSize("agents.secondary")).text_color(thread.resumable ? t.muted : t.dim).child(name));
          return thread.resumable ? control(hovered(row, t), name, cx => this.resume(key, section, thread, cx)) : row;
        })));
  }
}
