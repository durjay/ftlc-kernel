// Draws the outputs of ftlc-kernel in VS Code, with the same code as in JupyterLab (views.js, put beside this file by tools/vsix.py).
// VS Code lets nobody listen to the mouse in the code of a cell. So the numbers of a cell that can be dragged stand below its first output.
// What happens in the kernel and in the code is done by extension.js; the two send each other messages.
import { PIXELS, STYLE, el, handles, pull, views } from "./views.js";
import { COLORS } from "./colors.js";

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
  const shown = new Map();                // id of an output -> { name, widget, mime, element, bar, say, range }
  // An output that replaces another keeps its id here but not in extension.js. So they talk about it by the name the kernel gave it.
  const nameOf = item => item.metadata?.transient?.ftlc ?? item.id, named = name => [...shown.values()].find(s => s.name === name);
  const post = message => context.postMessage?.(message);
  const idOf = widget => [...shown.values()].find(s => s.widget === widget)?.name;
  let allowed = false, aim = null;        // may we use the kernel? the stat() that is pulled
  const host = {
    Widget, dark: () => /vscode-(dark|high-contrast(?!-light))/.test(document.body.className), cell: node => node.closest(".cell_container"),
    slide: (slider, keep) => { slider.held = true, post({ type: "slide", output: idOf(slider), inputs: { [slider.data.label]: Number(slider.input.value) }, keep }); },
    pick(node, text) { for (const s of shown.values()) if (s.range?.node.contains(node)) s.range.take(s.name, text); },
    aiming: stat => aim?.stat === stat,
    aim(stat, e) {
      if (!allowed) return post({ type: "allow", output: idOf(stat) });
      aim = Object.assign(pull(stat, e.clientX), { stat, output: idOf(stat) }), stat.addClass("ftlc-aim");
    },
  };
  const kinds = new Map(views(host));

  async function picture(item) {          // the SVG beside our data in the same output
    const other = item._allOutputItems?.find(x => x.mime === "image/svg+xml");
    return other ? (await other.getItem())?.text() : undefined;
  }

  // The number of a stat() follows the mouse, and the kernel looks for the input that gives it. Escape puts everything back.
  const drop = back => {
    const { stat, output, moved } = aim;
    aim = null, stat.removeClass("ftlc-aim");
    if (moved) post({ type: "aimed", output, back });
    if (back) stat.value.textContent = stat.data.value;
  };
  addEventListener("mousemove", e => {
    if (!aim) return;
    e.preventDefault();
    if (!e.buttons) return drop(false);   // let go where nobody saw it
    if (aim.to(e.clientX)) post({ type: "aim", output: aim.output, target: aim.target, which: aim.which });
  }, true);
  addEventListener("mouseup", () => aim && drop(false), true);
  addEventListener("keydown", e => {
    if (e.key !== "Escape") return;
    const open = [...shown.values()].find(s => s.range);
    if (aim) drop(true); else if (open) open.range.close(open.name); else return;
    e.preventDefault(), e.stopPropagation();
  }, true);

  // A whole range of values: the cell runs for each, and its pictures take the place of the output until one is chosen.
  function openRange(id, n) {
    const v = parseFloat(n.text(0)), ends = v ? [0, 2 * v].sort((a, b) => a - b) : [-10, 10];      // as in explore.py, which has the last word
    const s = named(id), lo = el("input", { ariaLabel: "from", value: ends[0] }), hi = el("input", { ariaLabel: "to", value: ends[1] }), say = el("output", { textContent: "running" });
    for (const [, other] of shown) other.range?.close();
    const close = () => range.close(id);
    const bar = el("form", { className: "ftlc-handles" }, el("b", { textContent: n.label }), lo, "to", hi, el("button", { className: "ftlc-handle", textContent: "Try" }), say, el("button", { type: "button", className: "ftlc-handle", textContent: "Close", title: "Put everything back (Escape)", onclick: close }));
    const node = el("div"), widgets = [];
    const range = s.range = {
      node, turn: 0,
      run(ends = {}) { say.textContent = "running", post({ type: "range", output: id, turn: ++range.turn, from: n.from, to: n.to, ...ends }); },
      async draw(all) {
        for (const [k, data] of all.entries()) {
          const mime = Object.keys(data).find(m => kinds.has(m));
          if (widgets[k]?.mime !== mime) {
            const w = { mime, widget: new (kinds.get(mime))() };
            widgets[k] ? widgets[k].widget.node.replaceWith(w.widget.node) : node.append(w.widget.node), widgets[k] = w;
          }
          await widgets[k].widget.renderModel({ data });
        }
        s.widget.node.style.display = "none";
      },
      said(m) {
        if (m.trouble) return void (say.textContent = m.trouble);
        const f = m.done;
        if (range.turn === 1) lo.value = f.lo, hi.value = f.hi;
        say.textContent = `${f.runs} runs, ${f.ms} ms${f.failed ? `, ${f.failed} failed` : ""}${f.runs < f.planned ? `, stopped before the last ${f.planned - f.runs}` : ""} · click a curve to take its value`;
      },
      close(id) { s.range = null, node.remove(), bar.remove(), s.widget.node.style.display = "", s.bar.style.display = ""; if (id) post({ type: "range-over", output: id }); },
      take(id, text) { range.close(), post({ type: "pick", output: id, from: n.from, old: n.text(0), text }); },
    };
    bar.onsubmit = e => {
      e.preventDefault();
      const ends = [lo.value, hi.value].map(v => v.trim() ? Number(v) : NaN);
      if (ends.every(isFinite)) range.run({ lo: ends[0], hi: ends[1] }); else say.textContent = "the ends have to be numbers";
    };
    s.bar.style.display = "none", s.element.prepend(bar, node), range.run();
  }

  function curves() {                     // the icon of a range. VS Code allows no innerHTML here
    const [svg, path] = ["svg", "path"].map(n => document.createElementNS("http://www.w3.org/2000/svg", n));
    svg.setAttribute("viewBox", "0 0 15 13"), path.setAttribute("d", "M1 11.5Q7 11 14 8.5M1 11.5Q7 9 14 4.5M1 11.5Q6 7 14 1"), svg.append(path);
    return svg;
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
    const fan = el("button", { type: "button", className: "ftlc-handle ftlc-fan", title: `Try a whole range of values for ${n.label}`, onclick: () => openRange(id, n) });
    fan.setAttribute("aria-label", fan.title), fan.append(curves());
    node.oncontextmenu = e => { e.preventDefault(), e.stopPropagation(), openRange(id, n); };
    return el("span", { className: "ftlc-grip" }, node, fan);
  }

  context.onDidReceiveMessage?.(async m => {
    if (m.type === "code") {              // the code of the cell this output is in
      allowed = m.allowed;
      const s = named(m.output), all = s && handles(m.code);
      if (!all) return;
      if (s.range) return;                // it closes when the code changes, and then this comes again
      if (!all.length) return void (s.bar?.remove(), s.bar = s.say = null);
      if (!m.allowed) {                   // VS Code will ask first, and that should not come in the middle of a drag
        s.bar?.remove(), s.bar = el("div", { className: "ftlc-handles" }, el("button", { type: "button", className: "ftlc-handle", textContent: "Drag its numbers …", title: "VS Code asks once whether this extension may run code in the kernel", onclick: () => post({ type: "allow", output: m.output }) }));
        return s.element.append(s.bar);
      }
      s.say = el("output");
      s.bar?.remove(), s.bar = el("div", { className: "ftlc-handles" }, ...all.map(n => handle(m.output, n)), s.say);
      s.element.append(s.bar);
    } else if (m.type === "range") {
      const range = named(m.output)?.range;
      if (range?.turn !== m.turn) return;
      if (m.pictures) await range.draw(m.pictures); else range.said(m);
    } else if (m.type === "range-over") named(m.output)?.range?.close();
    else if (m.type === "draft") {      // outputs of a trial: they replace what is shown, but not what the notebook keeps
      for (const { output, data } of m.outputs) {
        const s = named(output), mime = s && Object.keys(data).find(k => k === s.mime);
        if (mime) await s.widget.renderModel({ data: { ...data, [mime]: JSON.parse(data[mime]) } });
      }
      const s = named(m.from);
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
      if (s) s.name = nameOf(item);
      if (!s || s.mime !== item.mime || s.widget.node.parentNode !== element) {
        s?.widget.onBeforeDetach();
        s = { name: nameOf(item), widget: new (kinds.get(item.mime))(), mime: item.mime, element };
        shown.set(item.id, s);
        element.replaceChildren(s.widget.node);
        await s.widget.renderModel({ data });
        s.widget.onAfterAttach();
      } else await s.widget.renderModel({ data });
      if (!/slider/.test(item.mime)) post({ type: "shown", output: nameOf(item) });
    },
    disposeOutputItem(id) {
      for (const [k, s] of shown) if (id === undefined || k === id) s.widget.onBeforeDetach(), shown.delete(k);
    },
  };
}
