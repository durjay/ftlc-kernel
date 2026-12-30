// Drag a number in a C++ cell: every change is compiled and run, and the output follows.
//
// While dragging, the kernel runs the cell as a trial (metadata ftlc_trial) and rolls the session back, so nothing piles up.
// Letting go runs the cell for real. Escape puts everything back.
//
// This file is a JupyterLab extension as it is, without a build: JupyterLab calls init() with the packages it shares, then get().
(() => {
  let shared;
  const load = async name => {
    const found = Object.values(shared[name]);
    return (await (found.find(v => v.loaded) ?? found[0]).get())();
  };

  const NUMBER = /(?<![\w.'])(\d+\.?\d*|\.\d+)([eE][+-]?\d+)?([a-zA-Z]*)(?![\w.'])/g;
  const PIXELS = 4;                      // per step; a step is 1 in the last digit, or 10 with Shift

  // The number at a position of the document: where it is, and its text after any number of steps.
  function numberAt(state, tree, pos) {
    const line = state.doc.lineAt(pos);
    for (const m of line.text.matchAll(NUMBER)) {
      const [all, digits, exponent = "", suffix] = m;
      let from = line.from + m.index;
      const to = from + all.length;
      if (pos < from || pos > to) continue;
      if (/^0\d/.test(digits) || !/^([fFlLzZ]|[uU]|[uU](l|L|ll|LL|z|Z)|(l|L|ll|LL|z|Z)[uU]|LL|ll)?$/.test(suffix)) return null;
      for (let n = tree.resolveInner(from, 1); n; n = n.parent) if (/string|comment|char|include|preproc/i.test(n.name)) return null;
      const before = line.text.slice(0, m.index);
      const minus = /(^|[(\[{,=*\/%+\-<>!&|?:;]|\breturn)\s*-$/.test(before);
      const places = (digits.split(".")[1] ?? "").length;
      const start = Number(digits.replace(".", "")) * (minus ? -1 : 1);
      if (!Number.isSafeInteger(start * 10)) return null;
      if (minus) from -= 1;
      const glue = !minus && before.endsWith("-") ? " " : "";       // never turn x-1 into x--1
      const text = steps => {
        let v = start + steps;
        if (/u/i.test(suffix)) v = Math.max(0, v);
        if (v === start) return state.sliceDoc(from, to);
        let s = String(Math.abs(v)).padStart(places + 1, "0");
        if (digits.includes(".")) s = s.slice(0, s.length - places) + "." + s.slice(s.length - places);
        return (v < 0 ? glue + "-" : "") + s + exponent + suffix;
      };
      return { from, to, text };
    }
    return null;
  }

  async function activate(app, tracker) {
    const [{ CodeCell }, { EditorView }, { syntaxTree }] = await Promise.all(["@jupyterlab/cells", "@codemirror/view", "@codemirror/language"].map(load));
    const ours = new WeakMap();          // kernel connection -> is it ftlc-kernel?
    const mark = document.createElement("div"), label = document.createElement("div");
    mark.className = "ftlc-number", label.className = "ftlc-status";
    const style = document.createElement("style");
    style.textContent = `
      .ftlc-number, .ftlc-status { position: fixed; pointer-events: none; z-index: 1000; display: none; }
      .ftlc-number { border-radius: 4px; background: var(--jp-warn-color1, #f57c00); opacity: .25; }
      .ftlc-number.ftlc-drag { opacity: .45; }
      .ftlc-status { padding: 0 6px; font: var(--jp-ui-font-size1, 13px) var(--jp-ui-font-family, sans-serif); font-variant-numeric: tabular-nums;
                     color: var(--jp-ui-font-color1); background: var(--jp-layout-color1); border-radius: 4px; }
      .ftlc-over .cm-content, .ftlc-over .cm-content * { cursor: ew-resize !important; }`;
    document.head.append(style);
    document.body.append(mark, label);
    let drag = null;

    // Cells in another language get its colors.
    const CPP = "text/x-c++src", MIME = { sql: "text/x-sql", js: "text/javascript", javascript: "text/javascript", lua: "text/x-lua" };
    const color = panel => {
      if (!isOurs(panel.sessionContext.session?.kernel, () => color(panel)) || panel.isDisposed) return;
      for (const { model } of panel.content.widgets) {
        if (model.type !== "code") continue;
        const mime = MIME[/^\s*%%(\w+)/.exec(model.sharedModel.getSource().slice(0, 100))?.[1]] ?? CPP;
        if (model.mimeType !== mime && (mime !== CPP || Object.values(MIME).includes(model.mimeType))) model.mimeType = mime;
      }
    };
    const watch = panel => {
      panel.content.modelContentChanged.connect(() => color(panel));
      panel.sessionContext.statusChanged.connect(() => color(panel));
    };
    tracker.forEach(watch), tracker.widgetAdded.connect((_, panel) => watch(panel));

    function isOurs(kernel, then) {      // known a moment after the first question
      if (kernel && !ours.has(kernel)) {
        ours.set(kernel, false);
        kernel.info.then(i => { ours.set(kernel, i.implementation === "ftlc-kernel"); then?.(); }, () => {});
      }
      return kernel && ours.get(kernel);
    }

    // The number under the mouse, if its cell may be dragged: one that shows a plot, or any with Alt.
    function target(e) {
      const content = e.target instanceof Element && e.target.closest(".jp-CodeCell .cm-content");
      const panel = content && tracker.find(p => p.node.contains(content));
      const kernel = panel?.sessionContext.session?.kernel;
      if (!isOurs(kernel)) return null;
      const cell = panel.content.widgets.find(c => c.node.contains(content));
      const plots = o => o.output_type === "display_data" && o.metadata?.ftlc_plot;
      if (!cell || !(e.altKey || cell.model.outputs.toJSON().some(plots))) return null;
      const view = EditorView.findFromDOM(content);
      const pos = view && !view.state.readOnly ? view.posAtCoords({ x: e.clientX, y: e.clientY }) : null;
      const number = pos === null ? null : numberAt(view.state, syntaxTree(view.state), pos);
      if (!number) return null;
      const a = view.coordsAtPos(number.from, 1), b = view.coordsAtPos(number.to, -1);
      if (!a || !b || e.clientX < a.left - 2 || e.clientX > b.right + 2 || e.clientY < a.top || e.clientY > b.bottom) return null;
      return { panel, kernel, cell, view, number };
    }

    function highlight(view, from, to) {
      const a = view && view.coordsAtPos(from, 1), b = view && view.coordsAtPos(to, -1);
      mark.style.display = a && b ? "block" : "none";
      if (a && b) Object.assign(mark.style, { left: a.left - 2 + "px", top: a.top + "px", width: b.right - a.left + 4 + "px", height: b.bottom - a.top + "px" });
      document.body.classList.toggle("ftlc-over", !!(a && b));
    }

    function show(cell, outputs) {
      const now = cell.model.outputs;
      const same = now.length === outputs.length && outputs.every((o, k) => o.output_type === now.get(k).type && o.output_type !== "stream");
      if (same) outputs.forEach((o, k) => now.set(k, o));          // draws in place, without a flash
      else {
        now.clear(outputs.length > 0);
        outputs.forEach(o => now.add(o));
      }
    }

    function write(d, text) {
      if (d.view.state.sliceDoc(d.from, d.from + d.now.length) !== d.now) return false;     // somebody else changed it
      d.view.dispatch({ changes: { from: d.from, to: d.from + d.now.length, insert: text }, userEvent: "input.drag" });
      d.now = text;
      return true;
    }

    // One trial at a time, always of the newest text.
    async function pump(d) {
      if (d.running || !d.dirty) return;
      d.dirty = false;
      const outputs = [];
      const future = d.kernel.requestExecute({ code: d.cell.model.sharedModel.getSource(), store_history: false, stop_on_error: false, allow_stdin: false },
                                             true, { cellId: d.cell.model.id, ftlc_trial: true });
      future.onIOPub = ({ header, content }) => {
        if (["stream", "display_data", "execute_result"].includes(header.msg_type)) outputs.push({ ...content, output_type: header.msg_type });
        else if (header.msg_type === "clear_output") outputs.length = 0;
      };
      d.running = future.done.then(({ content }) => {
        if (d.over === "undo") return;
        d.runs += 1;
        const good = content.status === "ok";
        if (good) show(d.cell, outputs);
        const ms = content.ftlc?.timing_ms.total;
        label.textContent = (good ? `${content.ftlc.timing_ms.compile ? "compiled + " : ""}ran ${ms.toFixed(0)} ms` : content.ename ?? "stopped") + ` · ${d.runs} run${d.runs > 1 ? "s" : ""}`;
        place(d);
      }, () => {}).then(() => { d.running = null; if (!d.over) pump(d); });
    }

    function place(d) {
      if (d !== drag) return;
      highlight(d.view, d.from, d.from + d.now.length);
      const box = d.view.dom.getBoundingClientRect();
      Object.assign(label.style, { display: d.runs ? "block" : "none", top: box.top + 2 + "px", right: innerWidth - box.right + 4 + "px" });
    }

    async function finish(how) {
      const d = drag;
      if (!d) return;
      drag = null;
      d.over = how;
      highlight(null), mark.classList.remove("ftlc-drag"), label.style.display = "none";
      if (!d.moved) {                     // a click: put the cursor there
        const pos = d.view.posAtCoords({ x: d.x, y: d.y });
        if (pos !== null) d.view.dispatch({ selection: { anchor: pos } });
        d.view.focus();
        return;
      }
      if (how === "undo") write(d, d.text(0));
      await d.running;
      if (d.cell.isDisposed) return;
      if (d.now === d.text(0)) {
        d.cell.model.outputs.clear();
        d.outputs.forEach(o => d.cell.model.outputs.add(o));
      } else {
        const area = d.cell.outputArea.node.style;
        area.minHeight = d.cell.outputArea.node.offsetHeight + "px";                       // so that the page does not jump while the output is replaced
        await CodeCell.execute(d.cell, d.panel.sessionContext).catch(() => {});            // an error shows in the cell
        requestAnimationFrame(() => { area.minHeight = ""; });
      }
    }

    document.addEventListener("mousedown", e => {
      if (e.button !== 0 || e.detail > 1 || e.shiftKey || e.ctrlKey || e.metaKey || drag) return;
      const t = target(e);
      if (!t) return;
      e.preventDefault(), e.stopPropagation();
      t.panel.content.activeCellIndex = t.panel.content.widgets.indexOf(t.cell);
      drag = { ...t, x: e.clientX, y: e.clientY, last: e.clientX, steps: 0, from: t.number.from, text: t.number.text, now: t.number.text(0),
               outputs: t.cell.model.outputs.toJSON(), runs: 0, dirty: false, running: null, moved: false, over: null };
      mark.classList.add("ftlc-drag");
      place(drag);
    }, true);

    document.addEventListener("mousemove", e => {
      const d = drag;
      if (!d) {
        if (e.buttons) return;
        const t = target(e);
        return highlight(t?.view, t?.number.from, t?.number.to);
      }
      e.preventDefault(), e.stopPropagation();
      if (!e.buttons) return finish("keep");        // let go outside the window
      const steps = Math.trunc((e.clientX - d.last) / PIXELS);
      if (!steps) return;
      d.last += steps * PIXELS;
      d.steps += steps * (e.shiftKey ? 10 : 1);
      const text = d.text(d.steps);
      if (text === d.now) return;
      d.moved = true;
      if (!write(d, text)) return finish("keep");
      d.dirty = true;
      place(d);
      pump(d);
    }, true);

    document.addEventListener("mouseup", e => {
      if (drag) e.preventDefault(), e.stopPropagation(), finish("keep");
    }, true);
    document.addEventListener("keydown", e => {
      if (drag && e.key === "Escape") e.preventDefault(), e.stopPropagation(), finish("undo");
    }, true);
    document.addEventListener("scroll", () => (drag ? place(drag) : highlight(null)), true);
  }

  (window._JUPYTERLAB ??= {})["ftlc-kernel"] = {
    init: scope => { shared = scope; },
    get: async () => {
      const { INotebookTracker } = await load("@jupyterlab/notebook");
      const plugin = { id: "ftlc-kernel:drag-numbers", description: "Drag a number in a C++ cell and watch its output follow", autoStart: true, requires: [INotebookTracker], activate };
      return () => ({ __esModule: true, default: plugin });
    },
  };
})();
