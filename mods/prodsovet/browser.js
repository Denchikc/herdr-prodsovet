import { div } from "gpui-kit";
import { Button, Input, InputState, h_flex, v_flex } from "gpui-base";
import { appHome, checking, layout, props, settings, shared, theme, window as herdrWindow } from "herdr";
import { L } from "./appearance.js";
import { python } from "./filesystem.js";

export function browserUrl(value) {
  const url = String(value ?? "").trim();
  if (!url || /[\s\\\u0000-\u001f\u007f]/.test(url)) return null;
  const explicit = url.match(/^https?:\/\/([^/?#]+)/i);
  if (explicit) return url;
  const address = url.match(/^(\[[\da-f:.]+\]|[^:/?#@]+)(?::\d+)?(?:[/?#]|$)/i);
  if (!address || url.includes("://")) return null;
  const host = address[1].toLowerCase();
  const local = host === "localhost" || host.startsWith("[") || /^\d+(?:\.\d+){3}$/.test(host);
  return `${local ? "http" : "https"}://${url}`;
}

export function dockBounds(root, viewport, size, zoom) {
  const work = root?.children?.find(node => node.id === "work");
  const body = work?.children?.find(node => node.id === "work-body");
  const panel = body?.children?.find(node => node.id === "panel");
  const stack = panel?.children?.find(node => node.id === "panel-body");
  const browser = stack?.children?.find(node => node.id === "browser");
  if (!browser || browser.content?.props?.role !== "browser" || stack.active !== "browser" ||
      [root, work, body, panel, stack, browser].some(node => node.hidden) || !viewport || !size?.width || !size.height) return null;
  const status = work.children.find(node => node.id === "status");
  const pad = (node, axis) => (Array.isArray(node.padding) ? node.padding[axis] : node.padding ?? 0) + (node.border?.width ?? 0);
  // The PA-Advanced browser is the rightmost content. Its measured body ends
  // above the work footer and the containing nodes' padding.
  const chain = [root, work, body, panel, stack, browser];
  const right = chain.reduce((sum, node) => sum + pad(node, 1), 0);
  const bottom = chain.reduce((sum, node) => sum + pad(node, 0), 0) +
    (status && !status.hidden ? (status.size?.px ?? 0) + (work.gap ?? 0) + (work.divider?.width ?? 0) : 0);
  return {
    x: viewport.width - right * zoom - size.width,
    y: viewport.height - bottom * zoom - size.height,
    width: size.width,
    height: size.height,
  };
}

export class Browser {
  init(_props, cx) {
    this.newId();
    this.initial = browserUrl(props()?.url);
    this.input = InputState.new({ value: this.initial ?? "", placeholder: "localhost:3000" });
    this.input.on("submit", (_e, cx) => this.go(cx));
    this.state = "closed";
    if (!checking() && herdrWindow()?.platform === "windows") cx.timer.every(220, cx => this.sync(cx));
  }

  newId() {
    this.browserId = `pa-${Date.now().toString(36)}-${Math.random().toString(36).slice(2)}`;
  }

  geometry() {
    if (herdrWindow()?.visible !== true) return null;
    this.viewport = globalThis.window.viewport_size();
    this.hostBounds = globalThis.window.bounds();
    return dockBounds(layout(), this.viewport, this.size, settings().zoom ?? 1);
  }

  async send(cmd, bounds, url, timeout = 12000) {
    const result = await python([appHome() + "/mods/prodsovet/browser-dock.py", JSON.stringify({
      cmd, browserId: this.browserId, bounds: bounds ?? undefined, url, visible: Boolean(bounds), hostBounds: this.hostBounds, viewport: this.viewport,
    })], { timeout });
    const response = JSON.parse(result.stdout || "{}");
    const startupFailed = cmd === "sync" && response.startupFailed === true;
    if ((!response.ok && !startupFailed) || result.code !== 0) throw new Error(response.error || result.stderr?.trim() || L("Chrome helper failed", "Ошибка помощника Chrome"));
    return response;
  }

  request(cx, cmd, bounds, url) {
    if (checking() || this.disposed || herdrWindow()?.platform !== "windows") return;
    if (this.pending) {
      if (cmd !== "sync") this.queued = { cmd, url };
      return;
    }
    const previousState = this.state;
    const previousError = this.error;
    this.pending = true;
    if (cmd === "open" || cmd === "navigate") this.state = "starting";
    if (cmd !== "sync") {
      this.error = this.addressError = "";
      cx.notify();
    }
    cx.spawn(async cx => {
      try {
        const response = await this.send(cmd, bounds, url);
        if (this.disposed) return;
        this.state = response.state ?? (cmd === "close" ? "closed" : this.state);
        this.error = response.error ?? "";
        if (this.state === "closed") this.newId();
      } catch (error) {
        if (this.disposed) return;
        this.state = cmd === "open" ? "error" : previousState;
        this.error = error.message;
      } finally {
        this.pending = false;
      }
      if (previousState !== this.state || previousError !== this.error || cmd !== "sync") cx.notify();
      if (this.queued) {
        const { cmd, url } = this.queued;
        this.queued = null;
        const nextBounds = cmd === "close" ? null : this.geometry();
        if (nextBounds || cmd === "close") this.request(cx, cmd, nextBounds, url);
      } else if (cmd !== "sync" && cmd !== "close") {
        this.renewed = 0;
        this.sync(cx);
      }
    });
  }

  sync(cx) {
    if (this.pending || this.disposed) return;
    const bounds = this.geometry();
    const trigger = shared("browser.open");
    if (bounds && typeof trigger === "number" && trigger !== this.openTrigger && Date.now() - trigger < 10000) {
      this.openTrigger = trigger;
      if (this.state === "closed" || this.state === "error") this.initial ??= "about:blank";
    }
    if (this.initial && bounds) {
      const url = this.initial;
      this.initial = null;
      this.request(cx, "open", bounds, url);
      return;
    }
    if (this.state !== "starting" && this.state !== "ready") return;
    const signature = JSON.stringify(bounds);
    const now = Date.now();
    if (signature === this.signature && now - this.renewed < (this.state === "starting" ? 500 : 2500)) return;
    this.signature = signature;
    this.renewed = now;
    this.request(cx, "sync", bounds);
  }

  go(cx) {
    const url = browserUrl(this.input.value());
    if (!url) {
      this.addressError = L("Enter an HTTP or HTTPS address.", "Введите адрес HTTP или HTTPS.");
      cx.notify();
      return;
    }
    const bounds = this.geometry();
    if (!bounds || this.state === "starting") return;
    const cmd = this.state === "ready" ? "navigate" : "open";
    this.initial = null;
    this.input.set_value(url);
    this.request(cx, cmd, bounds, url);
  }

  async close() {
    this.disposed = true;
    if (checking() || (this.state === "closed" && !this.pending)) return;
    await this.send("close", null, undefined, 200).catch(() => {});
  }

  render() {
    const t = theme();
    const win = herdrWindow();
    const enabled = win?.platform === "windows";
    const open = this.state === "starting" || this.state === "ready";
    const error = this.addressError || this.error;
    const status = error || (this.state === "ready" ? "Google Chrome" :
      this.state === "starting" ? L("Starting Google Chrome…", "Запуск Google Chrome…") : L("Chrome is closed", "Chrome закрыт"));
    const button = (id, symbol, label, action) => Button.new(`browser-${id}`).w(26).h(24)
      .flex_none().tab_index(0).accessibility_label(label).tooltip(label)
      .on_click((_e, cx) => action(cx)).child(symbol);
    return v_flex().size_full().min_h(0).bg(t.background)
      .child(v_flex().h(42).flex_none().px(4).bg(t.chrome).border_b(1).border_color(t.border)
        .child(h_flex().h(26).gap(3).items_center()
          .child(Input.new(this.input).flex_1().min_w(0).h(24).text_size(11))
          .child(button("go", "→", L("Open address", "Открыть адрес"), cx => this.go(cx)))
          .child(button("show", "↻", L("Show Chrome", "Показать Chrome"), cx => {
            if (open) this.request(cx, "focus", this.geometry());
            else this.go(cx);
          }))
          .child(button("close", "×", L("Close Chrome", "Закрыть Chrome"), cx => {
            if (open || this.state === "error") this.request(cx, "close", null);
          })))
        .child(div().min_w(0).truncate().text_size(10).text_color(error ? t.blocked : t.muted).tooltip(status).child(status)))
      .child(div().id("browser-dock-anchor").flex_1().min_h(0).w_full()
        .on_size_change(size => { this.size = size; })
        .when(!open, el => el.p(10).text_size(12).text_color(t.muted).child(enabled
          ? L("Enter an address to open Chrome here.", "Введите адрес, чтобы открыть Chrome здесь.")
          : L("This browser panel is available on Windows.", "Панель браузера доступна в Windows."))));
  }
}
