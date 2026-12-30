// Drag a number in a C++ cell: every change is compiled and run, and the output follows.
// Move a slider(), and the same happens. Point at a plot, and it tells the values.
// With "Live" on in the toolbar of the notebook, cells also run while they are written, and so do the cells that use what they define.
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

  const SLIDER = "application/vnd.ftlc.slider+json", PLOT = "application/vnd.ftlc.plot+json";
  const PAUSE = 150;                     // ms without a key before a live cell runs
  const LIMIT = 5;                       // seconds after which a run nobody asked for is stopped

  async function activate(app, tracker, rendermime) {
    const [{ CodeCell }, { EditorView }, { syntaxTree }, { Widget }] = await Promise.all(["@jupyterlab/cells", "@codemirror/view", "@codemirror/language", "@lumino/widgets"].map(load));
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
      .ftlc-note { position: absolute; right: 4px; bottom: 2px; padding: 0 6px; pointer-events: none; z-index: 5; max-width: 70%; overflow: hidden; text-overflow: ellipsis;
                   white-space: nowrap; font: var(--jp-ui-font-size0, 11px) var(--jp-ui-font-family, sans-serif); font-variant-numeric: tabular-nums;
                   color: var(--jp-ui-font-color2); background: var(--jp-layout-color1); border-radius: 4px; }
      .ftlc-slider { display: flex; align-items: center; gap: 10px; padding: 4px 0; font: var(--jp-ui-font-size1, 13px) var(--jp-ui-font-family, sans-serif); }
      .ftlc-slider input { width: 320px; accent-color: #328cf0; }
      .ftlc-slider output { font-variant-numeric: tabular-nums; min-width: 5em; }
      .ftlc-plot { position: relative; width: max-content; max-width: 100%; }
      .ftlc-plot img { display: block; max-width: 100%; height: auto; }
      .ftlc-plot .ftlc-line { position: absolute; width: 1px; background: var(--jp-ui-font-color3, #888); pointer-events: none; display: none; }
      .ftlc-plot .ftlc-dot { position: absolute; width: 8px; height: 8px; margin: -5px 0 0 -5px; border-radius: 50%; background: #328cf0; border: 1px solid var(--jp-layout-color0, #fff); pointer-events: none; display: none; }
      .ftlc-plot .ftlc-value { position: absolute; padding: 1px 6px; white-space: pre; pointer-events: none; display: none; border-radius: 4px; font: 12px var(--jp-ui-font-family, sans-serif);
                               font-variant-numeric: tabular-nums; color: var(--jp-ui-font-color1); background: var(--jp-layout-color2); }
      .ftlc-live { cursor: pointer; padding: 0 8px; border: 0; border-radius: 4px; background: none; color: var(--jp-ui-font-color2); font: var(--jp-ui-font-size1, 13px) var(--jp-ui-font-family, sans-serif); }
      .ftlc-live[aria-pressed=true] { color: #fff; background: #2e7d32; }
      .ftlc-over .cm-content, .ftlc-over .cm-content * { cursor: ew-resize !important; }`;
    document.head.append(style);
    document.body.append(mark, label);
    let drag = null;

    // Cells in another language get its colors.
    const CPP = "text/x-c++src", MIME = { sql: "text/x-sql", js: "text/javascript", javascript: "text/javascript", lua: "text/x-lua", c: "text/x-csrc", py: "text/x-python", python: "text/x-python" };
    const color = panel => {
      if (!isOurs(panel.sessionContext.session?.kernel, () => color(panel)) || panel.isDisposed) return;
      for (const { model } of panel.content.widgets) {
        if (model.type !== "code") continue;
        const mime = MIME[/^\s*%%(\w+)/.exec(model.sharedModel.getSource().slice(0, 100))?.[1]] ?? CPP;
        if (model.mimeType !== mime && (mime !== CPP || Object.values(MIME).includes(model.mimeType))) model.mimeType = mime;
      }
    };
    // Runs the text of a cell and collects its outputs instead of showing them.
    function request(panel, cell, meta) {
      const outputs = [];
      const future = panel.sessionContext.session.kernel.requestExecute(
        { code: cell.model.sharedModel.getSource(), store_history: false, stop_on_error: false, allow_stdin: false }, true, { cellId: cell.model.id, ...meta });
      future.onIOPub = ({ header, content }) => {
        if (["stream", "display_data", "execute_result", "error"].includes(header.msg_type)) {
          const { ftlc, ...rest } = content;
          outputs.push({ ...rest, output_type: header.msg_type });
        } else if (header.msg_type === "clear_output") outputs.length = 0;
      };
      return { id: future.msg.header.msg_id, done: future.done.then(({ content }) => ({ content, outputs, ok: content.status === "ok" })) };
    }

    function note(cell, text) {
      const at = cell.node.querySelector(".jp-InputArea-editor");
      let n = cell.node.querySelector(".ftlc-note");
      if (!text) return n?.remove();
      if (!n && at) n = document.createElement("div"), n.className = "ftlc-note", at.style.position = "relative", at.append(n);
      if (n) n.textContent = n.title = text;
    }
    const count = ({ model }, content) => {
      model.executionState = "running";  // what takes the mark of an edited cell away
      model.executionCount = content.ftlc ? content.execution_count : null;
      model.executionState = "idle";
    };
    const spent = f => `${f.timing_ms.compile ? "compiled + " : ""}ran ${f.timing_ms.total.toFixed(0)} ms`;

    // Live notebooks. One run at a time, in the order of the notebook. A cell runs once for each change, so circles end.
    const lives = new WeakMap();         // panel -> { todo, done, typed, seen, timer, busy, mine }
    const live = panel => !!panel.model?.getMetadata("ftlc_live") && isOurs(panel.sessionContext.session?.kernel);
    const stateOf = panel => lives.get(panel) ?? (lives.set(panel, { todo: new Set(), done: new Set(), typed: null, seen: new Map(), timer: 0, busy: false, mine: new Set() }), lives.get(panel));

    async function drain(panel) {
      const s = stateOf(panel);
      if (s.busy) return;
      s.busy = true;
      try {
        while (s.todo.size && live(panel) && !panel.isDisposed && !drag) {
          if (panel.sessionContext.session.kernel.status !== "idle") { await new Promise(r => setTimeout(r, 50)); continue; }
          const cell = panel.content.widgets.find(c => s.todo.has(c.model.id));
          if (!cell) { s.todo.clear(); break; }
          const id = cell.model.id, source = cell.model.sharedModel.getSource();
          s.todo.delete(id), s.done.add(id);
          if (cell.model.type !== "code" || /^\s*%(?!%)/.test(source)) continue;                  // %reset and the like only when asked for
          const run = request(panel, cell, { ftlc_auto: true, ftlc_limit: LIMIT });
          s.mine.add(run.id);
          const { content, outputs, ok } = await run.done;
          s.mine.delete(run.id);
          if (cell.isDisposed || cell.model.sharedModel.getSource() !== source) continue;        // more was typed; that runs next
          const f = content.ftlc;
          if (ok) {
            show(cell, outputs, true);
            count(cell, content);
            note(cell, !f ? "" : f.held ? `not kept: ${f.held}. Shift+Enter keeps it` : spent(f));
            for (const other of f?.stale ?? []) if (!s.done.has(other)) s.todo.add(other);
          } else {                       // while it is being written the last good output stays
            const half = s.typed === id && ["compile_error", "incomplete"].includes(f?.status);
            if (!half) show(cell, outputs);
            note(cell, content.ename === "IncompleteCode" ? "" : content.ename === "Interrupted" ? `stopped after ${LIMIT} s` : content.evalue);
          }
        }
      } catch (e) { console.warn("ftlc-kernel:", e); }                                           // the kernel went away
      finally { s.busy = false; }
    }

    function typed(panel) {
      const cell = panel.content.activeCell, s = stateOf(panel);
      if (!cell || cell.model.type !== "code" || drag) return;
      const id = cell.model.id, source = cell.model.sharedModel.getSource();
      if (!s.seen.has(id)) s.seen.set(id, source);
      if (s.seen.get(id) === source) return;
      s.seen.set(id, source);
      if (!live(panel)) return;
      clearTimeout(s.timer);
      s.timer = setTimeout(() => {
        if (s.seen.get(id) !== cell.model.sharedModel.getSource()) return;
        s.typed = id, s.done.clear(), s.todo.add(id);
        drain(panel);
      }, PAUSE);
    }

    // Runs the user asked for, seen on the wire: the cells that use what they defined follow.
    const wired = new WeakSet();
    function wire(panel) {
      const kernel = panel.sessionContext.session?.kernel;
      if (!kernel || wired.has(kernel)) return;
      wired.add(kernel);
      kernel.anyMessage.connect((_, { msg, direction }) => {
        const s = stateOf(panel);
        if (direction === "send" && msg.header.msg_type === "execute_request" && !msg.metadata?.ftlc_auto && !msg.metadata?.ftlc_trial) {
          clearTimeout(s.timer), s.typed = null, s.todo.delete(msg.metadata?.cellId);
          const cell = panel.content.widgets.find(c => c.model.id === msg.metadata?.cellId);
          if (cell) note(cell, "");
        }
        if (direction !== "recv" || msg.header.msg_type !== "execute_reply" || msg.parent_header.msg_id === undefined || s.mine.has(msg.parent_header.msg_id) || !live(panel)) return;
        const f = msg.content.ftlc;
        if (!f?.stale?.length) return;
        s.done = new Set([f.cell_id]);
        f.stale.forEach(id => s.todo.add(id));
        setTimeout(() => drain(panel));
      });
    }

    function button(panel) {
      const w = new Widget({ node: document.createElement("button") });
      w.node.className = "ftlc-live", w.node.textContent = "Live";
      w.node.title = "Run cells while they are written, and the cells that use what they define";
      const draw = () => { w.node.setAttribute("aria-pressed", String(!!panel.model?.getMetadata("ftlc_live"))); w.setHidden(!isOurs(panel.sessionContext.session?.kernel, draw)); };
      w.node.onclick = () => {
        panel.model.setMetadata("ftlc_live", !panel.model.getMetadata("ftlc_live"));
        if (!live(panel)) panel.content.widgets.forEach(c => note(c, "")), stateOf(panel).todo.clear();
        draw();
      };
      panel.toolbar.insertItem(10, "ftlc-live", w);
      panel.context.ready.then(draw), panel.sessionContext.kernelChanged.connect(draw), panel.sessionContext.statusChanged.connect(draw);
    }

    // A slider belongs to the cell whose output it is in. While it moves the cell runs as a trial, like while dragging.
    class Slider extends Widget {
      constructor() {
        super({ node: document.createElement("label") });
        this.addClass("ftlc-slider");
        this.text = document.createElement("span"), this.input = document.createElement("input"), this.value = document.createElement("output");
        this.input.type = "range";
        this.node.append(this.text, this.input, this.value);
        this.input.oninput = () => { this.say(), this.move(false); };
        this.input.onchange = () => this.move(true);
      }
      say() { this.value.textContent = this.data.whole ? Number(this.input.value).toLocaleString("en-US") : String(Number(Number(this.input.value).toPrecision(4))); }
      async renderModel(model) {
        const d = model.data[SLIDER];
        if (this.held && this.data?.label === d.label) return;                                   // the hand on it knows better
        this.data = d;
        this.text.textContent = d.label;
        Object.assign(this.input, { min: d.lo, max: d.hi, step: d.whole ? 1 : (d.hi - d.lo) / 1000 || "any" });
        this.input.value = d.value;
        this.say();
      }
      async move(keep) {
        this.held = true, this.want = keep ? "keep" : this.want ?? "try";
        if (this.running) return;
        this.running = true;
        try {
          while (this.want) {
            const keeping = this.want === "keep", panel = tracker.find(p => p.node.contains(this.node)), cell = panel?.content.widgets.find(c => c.node.contains(this.node));
            this.want = null;
            if (!cell || !isOurs(panel.sessionContext.session?.kernel)) break;
            const { content, outputs, ok } = await request(panel, cell, { ftlc_inputs: { [this.data.label]: Number(this.input.value) }, ...(keeping ? {} : { ftlc_trial: true }) }).done;
            if (cell.isDisposed) break;
            if (keeping && !this.want) this.held = false;
            show(cell, outputs, keeping);
            if (keeping && ok) count(cell, content);
            note(cell, ok ? spent(content.ftlc) : content.evalue);
          }
        } catch (e) { console.warn("ftlc-kernel:", e); }
        finally { this.running = false; }
      }
    }

    // The picture, and the values under the mouse. The picture stays an image, so nothing in it can run.
    class Plot extends Widget {
      constructor() {
        super();
        this.addClass("ftlc-plot");
        this.img = document.createElement("img");
        [this.line, this.dot, this.value] = ["line", "dot", "value"].map(n => Object.assign(document.createElement("div"), { className: "ftlc-" + n }));
        this.node.append(this.img, this.line, this.dot, this.value);
        this.node.onmousemove = e => { this.at = e.clientX; this.point(); };
        this.node.onmouseleave = () => { this.at = null; this.point(); };
      }
      async renderModel(model) {
        this.data = model.data[PLOT];
        const svg = model.data["image/svg+xml"];
        this.img.src = "data:image/svg+xml," + encodeURIComponent(Array.isArray(svg) ? svg.join("") : svg);
        await this.img.decode().catch(() => {});
        this.point();
      }
      point() {
        const { box, y, x, names, from, to } = this.data, b = this.img.getBoundingClientRect(), n = y?.length;
        const on = this.at != null && n && b.width;
        for (const e of [this.line, this.dot, this.value]) e.style.display = on ? "block" : "none";
        if (!on) return;
        const scale = b.width / this.img.naturalWidth, [left, top, width, height, x0, x1, y0, y1] = box;
        const X = i => x ? Number(x[i]) : from !== undefined ? from + (to - from) * i / (n - 1) : i;
        const want = x0 + ((this.at - b.left) / scale - left) / width * (x1 - x0);
        let i = 0;
        for (let k = 1; k < n; k++) if (Math.abs(X(k) - want) < Math.abs(X(i) - want)) i = k;
        const px = (left + (X(i) - x0) / (x1 - x0) * width) * scale, py = (top + (y1 - Number(y[i])) / (y1 - y0) * height) * scale;
        Object.assign(this.line.style, { left: px + "px", top: top * scale + "px", height: height * scale + "px" });
        Object.assign(this.dot.style, { left: px + "px", top: py + "px", display: isFinite(py) ? "block" : "none" });
        this.value.textContent = `${names ? names[i] : "x " + Number(X(i).toPrecision(6))}   ${names ? "" : "y "}${Number(y[i]).toLocaleString("en-US", { maximumSignificantDigits: 6 })}`;
        const right = px > b.width / 2;
        Object.assign(this.value.style, { left: right ? "" : px + 10 + "px", right: right ? this.node.clientWidth - px + 10 + "px" : "", top: (top + 4) * scale + "px" });
      }
    }
    const factories = [[SLIDER, Slider], [PLOT, Plot]].map(([mime, Kind]) => ({ safe: true, mimeTypes: [mime], createRenderer: () => new Kind() }));
    const draws = registry => factories.forEach(f => registry.addFactory(f, -1));
    draws(rendermime);

    const watch = panel => {
      draws(panel.content.rendermime);
      button(panel), wire(panel);
      panel.sessionContext.kernelChanged.connect(() => wire(panel));
      panel.content.activeCellChanged.connect((_, cell) => { if (cell?.model.type === "code") { const { seen } = stateOf(panel); if (!seen.has(cell.model.id)) seen.set(cell.model.id, cell.model.sharedModel.getSource()); } });
      panel.content.modelContentChanged.connect(() => typed(panel));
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

    function show(cell, outputs, numbered) {
      const now = cell.model.outputs;
      const same = now.length === outputs.length && outputs.every((o, k) => o.output_type === now.get(k).type && o.output_type !== "stream" && !(numbered && o.execution_count));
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
      d.running = request(d.panel, d.cell, { ftlc_trial: true }).done.then(({ content, outputs, ok: good }) => {
        if (d.over === "undo") return;
        d.runs += 1;
        if (good) show(d.cell, outputs);
        label.textContent = (good ? spent(content.ftlc) : content.ename ?? "stopped") + ` · ${d.runs} run${d.runs > 1 ? "s" : ""}`;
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
      stateOf(d.panel).seen.set(d.cell.model.id, how === "undo" ? d.source : d.cell.model.sharedModel.getSource());   // it runs below, not as typing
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
      drag = { ...t, x: e.clientX, y: e.clientY, last: e.clientX, steps: 0, source: t.cell.model.sharedModel.getSource(), from: t.number.from, text: t.number.text, now: t.number.text(0),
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
      const [{ INotebookTracker }, { IRenderMimeRegistry }] = await Promise.all(["@jupyterlab/notebook", "@jupyterlab/rendermime"].map(load));
      const plugin = { id: "ftlc-kernel:drag-numbers", description: "Drag a number in a C++ cell and watch its output follow; sliders, plots and live notebooks", autoStart: true, requires: [INotebookTracker, IRenderMimeRegistry], activate };
      return () => ({ __esModule: true, default: plugin });
    },
  };
})();
