// SPDX-License-Identifier: Apache-2.0
import { div, svg } from "gpui-kit";
import { Button, h_flex, Scrollbar, v_flex } from "gpui-base";
import { agents, appHome, focused, layout, settings, theme } from "herdr";
import { px } from "./agency.js";
import { appearance, fontSize, L, metric, radius } from "./appearance.js";
import { python } from "./filesystem.js";

function shown(node) {
  if (!node || node.hidden) return false;
  if (node.id === "commands") return true;
  return node.children?.some(child => (node.type !== "stack" || child.id === node.active) && shown(child)) ?? false;
}

function localAddress() {
  const focus = focused(), address = focus?.shown ?? focus?.terminal;
  return address && !address.includes("/") ? address : null;
}

function iconButton(id, icon, label, t, action) {
  return Button.new(id).size(26).flex_none().flex().items_center().justify_center().rounded(radius(5))
    .cursor_pointer().text_color(t.muted).hover(s => s.bg(t.hover).text_color(t.foreground))
    .tab_index(0).accessibility_label(label).tooltip(label)
    .on_click((_event, cx) => { cx.stop_propagation(); action(cx); })
    .child(svg(px(icon)).size(15));
}

export class Commands {
  result = null;
  working = false;
  copied = null;

  load(address, cx) {
    const cards = this.result?.address === address ? this.result.cards : [];
    const result = this.result = { address, cards, loading: Boolean(address), error: false };
    this.copied = null;
    if (!address) return;
    cx.spawn(async cx => {
      try {
        const response = await python([`${appHome()}/mods/prodsovet/command-cards.py`, address], { timeout: 8000 });
        if (response.code !== 0) throw Error();
        const data = JSON.parse(response.stdout);
        if (!Array.isArray(data)) throw Error();
        result.cards = data.filter(card => typeof card?.language === "string" && typeof card.code === "string" && card.code.trim());
      } catch {
        result.error = true;
      } finally {
        result.loading = false;
        if (this.result === result) cx.notify();
      }
    });
  }

  copy(result, card, cx) {
    if (result !== this.result || localAddress() !== result.address || !shown(layout())) return;
    cx.write_to_clipboard(card.code);
    const copied = this.copied = { card };
    cx.notify();
    cx.timer.after(1600, cx => {
      if (this.copied !== copied) return;
      this.copied = null;
      cx.notify();
    });
  }

  card(result, card, index, t) {
    const copied = this.copied?.card === card;
    const label = L(`Copy code block ${index + 1}`, `Скопировать блок кода ${index + 1}`);
    const feedback = L("Copied", "Скопировано");
    return v_flex().id(`command-card-${index}`).flex_none().min_w(0)
      .rounded(radius(8)).overflow_hidden().bg(t.surface).border_1().border_color(t.border)
      .child(h_flex().pl(9).pr(4).h(32).gap(6).items_center().bg(t.raised).border_b(1).border_color(t.border)
        .child(div().flex_1().min_w(0).truncate().text_size(11).text_color(t.muted).child(card.language || L("Code", "Код")))
        .when(copied, el => el.child(div().text_size(11).text_color(t.done).child(feedback)))
        .child(iconButton(`copy-command-${index}`, copied ? "check" : "copy", copied ? feedback : label, t,
          cx => this.copy(result, card, cx))))
      .child(div().px(9).py(7).min_w(0).font_family(settings().font_family ?? appearance().fonts.mono)
        .text_size(12).line_height("17px").whitespace_normal().child(card.code.replace(/\t/g, "    ")));
  }

  render(cx) {
    if (!shown(layout())) {
      this.result = null;
      this.working = false;
      this.copied = null;
      return div();
    }
    const address = localAddress();
    const working = address != null && agents().some(a => a.address === address && a.status === "working");
    if (!this.result || address !== this.result.address || (this.working && !working)) this.load(address, cx);
    this.working = working;
    const result = this.result, t = theme();
    const status = result.loading ? L("Loading code blocks…", "Загружаю блоки кода…")
      : result.error ? L("Could not load code blocks", "Не удалось загрузить блоки кода")
      : !result.cards.length ? L("No code blocks in the current Codex session", "В текущей сессии Codex нет блоков кода")
      : null;
    const refresh = L("Refresh code blocks", "Обновить блоки кода");
    return v_flex().id("commands").size_full().min_h(0).rounded(radius(10)).overflow_hidden()
      .bg(t.background).border_1().border_color(t.border).text_color(t.foreground)
      .child(h_flex().h(metric("files.toolbar")).flex_none().px(10).gap(8).items_center().border_b(1).border_color(t.border)
        .child(div().flex_1().text_size(fontSize("tabs.body")).font_weight(appearance().weights.semibold).child(L("Commands", "Команды")))
        .when(Boolean(address), el => el.child(iconButton("refresh-commands", "refresh", refresh, t, cx => {
          if (!this.result?.loading) { this.load(localAddress(), cx); cx.notify(); }
        }))))
      .child(div().flex_1().min_h(0).relative()
        .child(v_flex().id("command-cards").absolute().inset_0().overflow_y_scroll().p(8).gap(8)
          .when(Boolean(status), el => el.child(div().px(2).text_size(12).text_color(result.error ? t.blocked : t.muted).child(status)))
          .children(result.cards.map((card, i) => this.card(result, card, i, t))))
        .child(Scrollbar.vertical("command-cards").absolute().inset_0()));
  }
}
