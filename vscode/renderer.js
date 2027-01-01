// Draws the outputs of ftlc-kernel in VS Code, with the same code as in JupyterLab (views.js, put beside this file by tools/vsix.py).
// VS Code lets nobody listen to the mouse in the code of a cell. So the numbers of a cell that can be dragged stand below its first output.
// What happens in the kernel and in the code is done by extension.js; the two send each other messages.
import { PIXELS, STYLE, el, handles, views } from "./views.js";

// What JupyterLab calls its colors and fonts
const COLORS = `body { --jp-ui-font-family: var(--vscode-font-family); --jp-ui-font-size1: var(--vscode-font-size, 13px); --jp-ui-font-size0: 11px; --jp-ui-font-color0: var(--vscode-foreground);
  --jp-ui-font-color1: var(--vscode-foreground); --jp-ui-font-color2: var(--vscode-descriptionForeground); --jp-ui-font-color3: var(--vscode-descriptionForeground); --jp-layout-color0: var(--vscode-editor-background);
  --jp-layout-color1: var(--vscode-editor-background); --jp-layout-color2: var(--vscode-editorWidget-background); --jp-layout-color3: var(--vscode-toolbar-hoverBackground); --jp-brand-color1: var(--vscode-focusBorder);
  --jp-warn-color1: #f57c00; --jp-code-font-family: var(--vscode-editor-font-family); --jp-code-font-size: var(--vscode-editor-font-size, 13px); --jp-border-color1: var(--vscode-widget-border, #8886); }`;

class Widget {
  constructor({ node } = {}) { this.node = node ?? document.createElement("div"); }
  addClass(name) { this.node.classList.add(name); }
  removeClass(name) { this.node.classList.remove(name); }
  toggleClass(name, on) { this.node.classList.toggle(name, on); }
  onAfterAttach() {}
  onBeforeDetach() {}
}

export function activate(context) {
  document.head.append(Object.assign(document.createElement("style"), { textContent: COLORS + STYLE }));
  const shown = new Map();                // id of an output -> { widget, mime, element, data, bar, say }
  const post = message => context.postMessage?.(message);
  const idOf = widget => [...shown].find(([, s]) => s.widget === widget)?.[0];
  const host = {
    Widget, dark: () => /vscode-(dark|high-contrast(?!-light))/.test(document.body.className), cell: node => node.closest(".cell_container"),
    slide: (slider, keep) => { slider.held = true, post({ type: "slide", output: idOf(slider), inputs: { [slider.data.label]: Number(slider.input.value) }, keep }); },
    pick() {}, aiming: () => false,
  };
  const kinds = new Map(views(host));

  async function picture(item) {          // the SVG beside our data in the same output
    const other = item._allOutputItems?.find(x => x.mime === "image/svg+xml");
    return other ? (await other.getItem())?.text() : undefined;
  }

  // One handle: drag it sideways, or use the arrow keys. Escape puts everything back.
  function handle(id, n) {
    const value = el("b", { textContent: n.text(0) }), node = el("span", { className: "ftlc-handle", tabIndex: 0, title: "Drag sideways, or use ← and → (with Shift 10 times as far). Escape puts it back" }, n.label, value);
    node.setAttribute("role", "slider"), node.setAttribute("aria-label", n.label), node.setAttribute("aria-valuetext", n.text(0));
    let drag = null, later = 0;
    const set = steps => {
      const text = n.text(steps);
      if (text === drag.now) return;
      post({ type: "drag", output: id, from: n.from, old: drag.now, text });
      value.textContent = drag.now = text, node.setAttribute("aria-valuetext", text);
    };
    const begin = () => { drag ??= { steps: 0, now: n.text(0) }, node.classList.add("ftlc-drag"); };
    const end = back => {
      if (!drag) return;
      clearTimeout(later);
      if (back) set(0);
      const moved = drag.now !== n.text(0);
      drag = null, node.classList.remove("ftlc-drag");
      post({ type: "drop", output: id, moved, back });
    };
    node.onpointerdown = e => { if (e.button) return; node.setPointerCapture(e.pointerId), begin(), drag.x = e.clientX; };
    node.onpointermove = e => {
      if (drag?.x === undefined) return;
      if (!e.buttons) return end(false);  // let go where nobody saw it
      const steps = Math.trunc((e.clientX - drag.x) / PIXELS);
      if (steps) drag.x += steps * PIXELS, drag.steps += steps * (e.shiftKey ? 10 : 1), set(drag.steps);
    };
    node.onpointerup = node.onpointercancel = node.onlostpointercapture = () => end(false);
    node.onkeydown = e => {
      const way = { ArrowLeft: -1, ArrowRight: 1, ArrowDown: -1, ArrowUp: 1 }[e.key];
      if (e.key === "Escape" && drag) end(true);
      else if (way) begin(), drag.steps += way * (e.shiftKey ? 10 : 1), set(drag.steps), clearTimeout(later), later = setTimeout(() => end(false), 700);
      else return;
      e.preventDefault(), e.stopPropagation();
    };
    return node;
  }

  context.onDidReceiveMessage?.(async m => {
    if (m.type === "code") {              // the code of the cell this output is in
      const s = shown.get(m.output), all = s && handles(m.code);
      if (!all?.length) return;
      if (!m.allowed) {                   // VS Code will ask first, and that should not come in the middle of a drag
        s.bar?.remove(), s.bar = el("div", { className: "ftlc-handles" }, el("button", { type: "button", className: "ftlc-handle", textContent: "Drag its numbers …", title: "VS Code asks once whether this extension may run code in the kernel", onclick: () => post({ type: "allow", output: m.output }) }));
        return s.element.append(s.bar);
      }
      s.say = el("output");
      s.bar?.remove(), s.bar = el("div", { className: "ftlc-handles" }, ...all.map(n => handle(m.output, n)), s.say);
      s.element.append(s.bar);
    } else if (m.type === "draft") {      // outputs of a trial: they replace what is shown, but not what the notebook keeps
      for (const { output, data } of m.outputs) {
        const s = shown.get(output), mime = s && Object.keys(data).find(k => k === s.mime);
        if (mime) await s.widget.renderModel({ data: { ...data, [mime]: JSON.parse(data[mime]) } });
      }
      const s = shown.get(m.from);
      if (s && !s.say) s.say = el("output"), s.element.append(el("div", { className: "ftlc-handles" }, s.say));
      if (s) s.say.textContent = m.note;
    }
  });

  return {
    async renderOutputItem(item, element, signal) {
      const data = { [item.mime]: item.json() };
      if (/plot|family/.test(item.mime)) {
        data["image/svg+xml"] = await picture(item);
        if (signal?.aborted) return;
        if (!data["image/svg+xml"]) return void (element.textContent = "The picture of this plot is missing. Run the cell again.");
      }
      let s = shown.get(item.id);
      if (!s || s.mime !== item.mime || s.widget.node.parentNode !== element) {
        s?.widget.onBeforeDetach();
        s = { widget: new (kinds.get(item.mime))(), mime: item.mime, element };
        shown.set(item.id, s);
        element.replaceChildren(s.widget.node);
        await s.widget.renderModel({ data });
        s.widget.onAfterAttach();
      } else await s.widget.renderModel({ data });
      if (!/slider/.test(item.mime)) post({ type: "shown", output: item.id });
    },
    disposeOutputItem(id) {
      for (const [k, s] of shown) if (id === undefined || k === id) s.widget.onBeforeDetach(), shown.delete(k);
    },
  };
}
