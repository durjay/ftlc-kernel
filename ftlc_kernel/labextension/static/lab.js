// Drag a number in a C++ cell: every change is compiled and run, and the output follows.
// Right-click a number to try a range of values, and drag the number of a stat() to find the input that gives it.
// Move a slider(), and the same happens. Point at a plot, and it tells the values.
// With "Live" on in the toolbar of the notebook, cells also run while they are written, and so do the cells that use what they define.
//
// While dragging, the kernel runs the cell as a trial (metadata ftlc_trial) and rolls the session back, so nothing piles up.
// Letting go runs the cell for real. Escape puts everything back.
//
// "Replay" runs a cell once more as a trial with every change of a variable written down, and then goes through these steps.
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

  const SLIDER = "application/vnd.ftlc.slider+json", PLOT = "application/vnd.ftlc.plot+json",
        STAT = "application/vnd.ftlc.stat+json", FAMILY = "application/vnd.ftlc.family+json";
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
      .ftlc-plot svg { position: absolute; left: 0; top: 0; width: 100%; height: 100%; pointer-events: none; }
      .ftlc-pick, .ftlc-pick * { cursor: pointer; }
      .ftlc-stat .ftlc-number-text { font-size: 28px; font-weight: 600; line-height: 1.3; width: max-content; user-select: none; }
      .ftlc-stat .ftlc-label { opacity: .7; }
      .ftlc-stat[data-number] .ftlc-number-text { cursor: ew-resize; }
      .ftlc-stat[data-number] .ftlc-number-text:hover, .ftlc-stat.ftlc-aim .ftlc-number-text { text-decoration: underline dotted 2px; text-underline-offset: 5px; }
      .ftlc-range { position: fixed; z-index: 1001; display: flex; gap: 6px; align-items: center; padding: 6px 10px; border-radius: 6px; box-shadow: var(--jp-elevation-z6, 0 2px 8px #0006);
                    font: var(--jp-ui-font-size1, 13px) var(--jp-ui-font-family, sans-serif); font-variant-numeric: tabular-nums; color: var(--jp-ui-font-color1); background: var(--jp-layout-color1);
                    border: 1px solid var(--jp-border-color1); }
      .ftlc-range input { width: 72px; font: inherit; color: inherit; background: var(--jp-input-background, transparent); border: 1px solid var(--jp-border-color1); border-radius: 3px; padding: 2px 4px; }
      .ftlc-range span { color: var(--jp-ui-font-color2); }
      .ftlc-live { cursor: pointer; padding: 0 8px; border: 0; border-radius: 4px; background: none; color: var(--jp-ui-font-color2); font: var(--jp-ui-font-size1, 13px) var(--jp-ui-font-family, sans-serif); }
      .ftlc-live[aria-pressed=true] { color: #fff; background: #2e7d32; }
      .ftlc-replay { margin: 4px 0 6px var(--jp-cell-prompt-width, 64px); padding: 6px 10px 8px; border: 1px solid var(--jp-border-color2); border-radius: 6px; background: var(--jp-layout-color1);
                     font: var(--jp-ui-font-size1, 13px) var(--jp-ui-font-family, sans-serif); font-variant-numeric: tabular-nums; color: var(--jp-ui-font-color1); }
      .ftlc-replay.ftlc-old .ftlc-vars { opacity: .45; }
      .ftlc-bar { display: flex; align-items: center; gap: 4px; }
      .ftlc-vars input[type=range] { width: calc(100% + 14px); margin: 0 -7px; accent-color: var(--jp-warn-color1, #f57c00); }
      .ftlc-bar input[type=text] { width: 120px; font: inherit; color: inherit; background: var(--jp-input-background, transparent); border: 1px solid var(--jp-border-color1); border-radius: 3px; padding: 2px 5px; }
      .ftlc-bar button { font: inherit; color: var(--jp-ui-font-color1); min-width: 26px; height: 24px; padding: 0 6px; border: 0; border-radius: 4px; background: none; cursor: pointer; }
      .ftlc-bar button:hover { background: var(--jp-layout-color3); }
      .ftlc-bar output { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; padding-left: 8px; color: var(--jp-ui-font-color2); }
      .ftlc-vars { display: grid; grid-template-columns: fit-content(14em) minmax(9em, 16em) minmax(80px, 1fr); gap: 6px 12px; align-items: center; margin-top: 4px; padding-right: 8px; max-height: 260px; overflow: hidden auto; }
      .ftlc-vars button { font: var(--jp-code-font-size, 13px) var(--jp-code-font-family, monospace); color: inherit; background: none; border: 1px solid transparent; border-radius: 4px; padding: 1px 6px; text-align: left; cursor: pointer; overflow: hidden; text-overflow: ellipsis; }
      .ftlc-vars button:hover { background: var(--jp-layout-color3); }
      .ftlc-vars button[aria-pressed=true] { border-color: var(--jp-brand-color1); background: var(--jp-brand-color3, #bbdefb44); }
      .ftlc-vars .ftlc-now { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-family: var(--jp-code-font-family, monospace); font-size: var(--jp-code-font-size, 13px); }
      .ftlc-vars .ftlc-now.ftlc-new { font-weight: 700; }
      .ftlc-vars .ftlc-now s { font-weight: 400; opacity: .6; margin-right: 6px; }
      .ftlc-history { position: relative; height: 26px; cursor: pointer; }
      .ftlc-history svg { position: absolute; inset: 0; width: 100%; height: 100%; overflow: visible; }
      .ftlc-history path { fill: none; stroke: var(--jp-brand-color1); stroke-width: 1.5; vector-effect: non-scaling-stroke; }
      .ftlc-history div { position: absolute; top: -1px; bottom: -1px; right: 0; border-left: 2px solid var(--jp-warn-color1, #f57c00); background: color-mix(in srgb, var(--jp-layout-color1) 60%, transparent); }
      .ftlc-steps { position: absolute; inset: 0; pointer-events: none; z-index: 4; overflow: hidden; }
      .ftlc-steps .ftlc-here { position: absolute; left: 0; right: 0; border-left: 3px solid var(--jp-warn-color1, #f57c00); background: color-mix(in srgb, var(--jp-warn-color1, #f57c00) 13%, transparent); }
      .ftlc-steps button { position: absolute; pointer-events: auto; cursor: pointer; border: 0; border-radius: 4px; padding: 0 6px; max-width: 45%; overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
                           font: var(--jp-code-font-size, 13px) var(--jp-code-font-family, monospace); color: var(--jp-ui-font-color2); background: var(--jp-layout-color2); }
      .ftlc-steps button.ftlc-new { color: var(--jp-ui-font-color0); font-weight: 700; }
      .ftlc-over .cm-content, .ftlc-over .cm-content * { cursor: ew-resize !important; }`;
    document.head.append(style);
    document.body.append(mark, label);
    let drag = null, range = null, aim = null;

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
    function request(panel, cell, meta, code, onDraft) {
      const outputs = [];
      const future = panel.sessionContext.session.kernel.requestExecute(
        { code: code ?? cell.model.sharedModel.getSource(), store_history: false, stop_on_error: false, allow_stdin: false }, true, { cellId: cell.model.id, ...meta });
      future.onIOPub = ({ header, content }) => {
        if (["stream", "display_data", "execute_result", "error"].includes(header.msg_type)) {
          const { ftlc, ...rest } = content;
          outputs.push({ ...rest, output_type: header.msg_type });
        } else if (header.msg_type === "clear_output") {
          if (outputs.length) onDraft?.([...outputs]);
          outputs.length = 0;
        }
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
        while (s.todo.size && live(panel) && !panel.isDisposed && !drag && !range && !aim) {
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
      if (range && !range.cell.isDisposed && range.cell.model.sharedModel.getSource() !== range.source) closeRange(true);
      if (replay && replay.panel === panel) {
        const r = replay;
        if (r.cell.isDisposed) r.close();
        else if (r.source !== undefined && r.cell.model.sharedModel.getSource() !== r.source) clearTimeout(r.wait), r.node.classList.add("ftlc-old"), r.wait = setTimeout(() => replay === r && r.record().catch(() => {}), PAUSE);
      }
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
        if (direction === "send" && msg.header.msg_type === "execute_request" && !Object.keys(msg.metadata ?? {}).some(k => /^ftlc_(auto|trial|sweep|seek|replay)$/.test(k))) {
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
      const draw = () => { w.node.setAttribute("aria-pressed", String(!!panel.model?.getMetadata("ftlc_live"))); w.setHidden(!isOurs(panel.sessionContext.session?.kernel, draw)), r.setHidden(w.isHidden); };
      w.node.onclick = () => {
        panel.model.setMetadata("ftlc_live", !panel.model.getMetadata("ftlc_live"));
        if (!live(panel)) panel.content.widgets.forEach(c => note(c, "")), stateOf(panel).todo.clear();
        draw();
      };
      const r = new Widget({ node: document.createElement("button") });
      r.node.className = "ftlc-live", r.node.textContent = "Replay";
      r.node.title = "Go through the selected cell step by step: every change of a variable";
      r.node.onmousedown = e => e.preventDefault();                                                // the cell stays selected
      r.node.onclick = () => startReplay(panel);
      panel.toolbar.insertItem(10, "ftlc-live", w), panel.toolbar.insertItem(11, "ftlc-replay", r);
      panel.context.ready.then(draw), panel.sessionContext.kernelChanged.connect(draw), panel.sessionContext.statusChanged.connect(draw);
    }

    // ---- Replay: the steps of one cell. Each variable has one history, whichever lines change it.
    let replay = null;
    const shown = v => typeof v === "number" ? v.toLocaleString("en-US", { maximumSignificantDigits: Number.isInteger(v) ? 16 : 6 }) : v === null ? "" : String(v);
    const el = (tag, props = {}, ...kids) => { const e = Object.assign(document.createElement(tag), props); e.append(...kids); return e; };
    // The last entry of a sorted list that is not after k, or -1
    const upTo = (at, k) => { let a = 0, b = at.length; while (a < b) { const m = (a + b) >> 1; at[m] <= k ? a = m + 1 : b = m; } return a - 1; };

    class Replay {
      constructor(panel, cell) {
        Object.assign(this, { panel, cell, step: 0, pin: null, steps: 0, vars: new Map(), lines: new Map() });
        const button = (text, title, onclick) => el("button", { type: "button", textContent: text, title, onclick });
        this.scrub = el("input", { type: "range", min: 1, step: 1, title: "← and → go one step, Space plays" });
        this.where = el("output"), this.play = button("▶", "Play (Space)", () => this.toggle());
        this.find = el("input", { type: "text", placeholder: "find: n > 1000", title: "A variable, or a condition such as n > 1000. Enter goes to the next step where it holds, Shift+Enter to the one before" });
        this.bar = el("div", { className: "ftlc-bar" }, button("⇤", "First step", () => this.go(0)), button("‹", "One step back (←)", () => this.next(-1)), this.play, button("›", "One step on (→)", () => this.next(1)),
          button("⇥", "Last step", () => this.go(this.steps - 1)), this.where, this.find, button("×", "Close (Escape)", () => this.close()));
        this.table = el("div", { className: "ftlc-vars" });
        this.node = el("div", { className: "ftlc-replay" }, this.bar, this.table);
        this.layer = el("div", { className: "ftlc-steps" });
        this.scrub.oninput = () => { this.stop(), this.go(this.scrub.value - 1); };
        this.find.oninput = () => { this.find.setCustomValidity(""); };
        this.node.onkeydown = e => {
          if (e.key === "Escape") return e.preventDefault(), e.stopPropagation(), this.close();
          if (e.target === this.find) { if (e.key === "Enter") e.preventDefault(), this.search(e.shiftKey ? -1 : 1); return e.stopPropagation(); }
          const way = { ArrowLeft: -1, ArrowRight: 1 }[e.key];
          if (way) e.preventDefault(), this.stop(), this.next(way);
          else if (e.key === " " && e.target.tagName !== "BUTTON") e.preventDefault(), this.toggle();
          else return;
          e.stopPropagation();
        };
        cell.node.insertBefore(this.node, cell.node.querySelector(":scope > .jp-Cell-outputWrapper"));
        const editor = cell.node.querySelector(".jp-InputArea-editor");
        editor.style.position = "relative", editor.append(this.layer);
        this.sized = new ResizeObserver(() => this.lay());
        this.sized.observe(editor);
      }
      async record() {
        const source = this.source = this.cell.model.sharedModel.getSource(), old = this.steps;
        const { content, ok } = await request(this.panel, this.cell, { ftlc_replay: true, ftlc_limit: LIMIT }).done;
        if (replay !== this || this.cell.isDisposed) return;
        if (source !== this.cell.model.sharedModel.getSource()) return this.record();                // more was typed meanwhile
        this.node.classList.toggle("ftlc-old", !ok);
        if (!ok) { this.where.textContent = content.evalue ?? "", this.where.title = content.evalue ?? ""; if (!old) note(this.cell, content.evalue), this.close(); return; }
        const f = content.ftlc, last = this.step === old - 1, held = document.activeElement === this.scrub || !old;
        this.steps = f.steps, this.error = f.error || (f.full ? "stopped at the limit" : "");
        this.vars.clear(), this.lines.clear();
        const entries = new Map(), lineOf = new Int32Array(f.steps);
        for (const { line, names, at, values } of f.lines) {
          names.forEach((n, i) => { const e = entries.get(n) ?? entries.set(n, []).get(n); at.forEach((k, j) => e.push([k, values[i][j]])); });
          const l = this.lines.get(line) ?? this.lines.set(line, []).get(line);
          at.forEach((k, j) => { l.push([k, names.map((n, i) => [n, values[i][j]])]); lineOf[k] = line; });
        }
        for (const l of this.lines.values()) l.sort((a, b) => a[0] - b[0]);
        this.lineAt = lineOf;
        for (const [n, e] of entries) { e.sort((a, b) => a[0] - b[0]); this.vars.set(n, { at: e.map(x => x[0]), values: e.map(x => x[1]) }); }
        if (!this.vars.has(this.pin)) this.pin = null;
        this.build();
        if (held) this.scrub.focus({ preventScroll: true });
        this.go(old ? last ? this.steps - 1 : Math.min(this.step, this.steps - 1) : f.error ? this.steps - 1 : 0);       // after an error the last step is the one to look at
      }
      build() {
        this.scrub.max = Math.max(1, this.steps);
        this.table.replaceChildren(el("div"), el("div"), this.scrub), this.layer.replaceChildren();
        for (const [name, v] of this.vars) {
          v.pin = el("button", { type: "button", textContent: name, title: `Step only through the changes of ${name}`, onclick: () => { this.pin = this.pin === name ? null : name; this.draw(); } });
          v.now = el("div", { className: "ftlc-now" }), v.head = el("div");
          v.box = el("div", { className: "ftlc-history", title: "Click to go there" });
          v.box.innerHTML = `<svg viewBox="0 0 1000 100" preserveAspectRatio="none"><path d="${this.path(v)}"/></svg>`;
          v.box.append(v.head);
          const to = e => { const b = v.box.getBoundingClientRect(); this.stop(), this.go(Math.round((e.clientX - b.left) / b.width * (this.steps - 1))); };
          v.box.onpointerdown = e => { e.preventDefault(), v.box.setPointerCapture(e.pointerId), to(e); };
          v.box.onpointermove = e => { if (e.buttons) to(e); };
          this.table.append(v.pin, v.now, v.box);
        }
        this.here = el("div", { className: "ftlc-here" });
        this.layer.append(this.here);
        this.tags = new Map();
        for (const line of this.lines.keys()) {
          const tag = el("button", { type: "button", title: "Go to the next time this line changes something", onclick: () => { const l = this.lines.get(line), i = upTo(l.map(x => x[0]), this.step); this.stop(), this.go(l[(i + 1) % l.length][0]); } });
          this.tags.set(line, tag), this.layer.append(tag);
        }
        this.lay();
      }
      // Numbers as a line; anything else as a mark at each change.
      path(v) {
        const X = k => (this.steps > 1 ? k / (this.steps - 1) * 1000 : 0).toFixed(1), numbers = v.values.filter(x => typeof x === "number");
        if (!numbers.length) { const skip = Math.ceil(v.at.length / 1000); return v.at.filter((_, i) => i % skip === 0).map(k => `M${X(k)} 35V65`).join(""); }
        let lo = Infinity, hi = -Infinity;
        for (const x of numbers) lo = Math.min(lo, x), hi = Math.max(hi, x);
        const Y = x => (hi === lo ? 50 : 96 - (x - lo) / (hi - lo) * 92).toFixed(1), n = v.at.length, group = Math.ceil(n / 700);
        let d = "", open = false;
        for (let i = 0; i < n; i += group) {                                                       // of many, the lowest and highest of each stretch
          let a = Infinity, b = -Infinity;
          for (let j = i; j < Math.min(n, i + group); j++) if (typeof v.values[j] === "number") a = Math.min(a, v.values[j]), b = Math.max(b, v.values[j]);
          if (a > b) { open = false; continue; }
          d += open ? `H${X(v.at[i])}V${Y(a)}` : `M${X(v.at[i])} ${Y(a)}`, open = true;
          if (b > a) d += `V${Y(b)}V${Y(v.values[Math.min(n, i + group) - 1])}`;
        }
        return d + (open ? "H1000" : "");
      }
      // Where the lines are on the screen.
      lay() {
        if (!this.tags) return;
        const content = this.cell.node.querySelector(".cm-content"), view = content && EditorView.findFromDOM(content);
        if (!view) return;
        const box = this.layer.getBoundingClientRect();
        this.place = new Map();
        for (const [line, tag] of this.tags) {
          if (line > view.state.doc.lines) continue;
          const l = view.state.doc.line(line), a = view.coordsAtPos(l.from, 1), b = view.coordsAtPos(l.to, -1) ?? a;
          if (!a) continue;
          this.place.set(line, [a.top - box.top, b.bottom - box.top]);
          const left = b.right - box.left + 18;
          Object.assign(tag.style, { top: b.top - box.top + "px", height: b.bottom - b.top + "px", lineHeight: b.bottom - b.top + "px", ...(left < box.width * 0.7 ? { left: left + "px", right: "" } : { left: "", right: "4px" }) });
        }
        this.draw();
      }
      go(k) { this.step = Math.max(0, Math.min(this.steps - 1, k)), this.draw(); }
      next(way) {
        if (this.pin === null) return this.go(this.step + way);
        const { at } = this.vars.get(this.pin), i = upTo(at, this.step);
        const k = way > 0 ? at[i + 1] : at[i] === this.step ? at[i - 1] : at[i];
        if (k !== undefined) this.go(k);
        return k;
      }
      search(way) {
        const m = /^\s*(.+?)\s*(?:(==|!=|<=|>=|=|<|>)\s*(.+?)\s*)?$/.exec(this.find.value), bad = t => { this.find.setCustomValidity(t), this.find.reportValidity(); };
        const v = m && this.vars.get(m[1]);
        if (!v) return bad(m ? `there is no variable ${m[1]} here` : "a variable, or a condition such as n > 1000");
        const [, , op, right] = m, num = right !== undefined && right.trim() !== "" && isFinite(Number(right)) ? Number(right) : null, word = right?.replace(/^(["'])(.*)\1$/, "$2");
        const test = { undefined: () => true, "=": x => num !== null && typeof x === "number" ? x === num : String(x) === word, "!=": x => num !== null && typeof x === "number" ? x !== num : String(x) !== word,
                       "<": x => typeof x === "number" && x < num, "<=": x => typeof x === "number" && x <= num, ">": x => typeof x === "number" && x > num, ">=": x => typeof x === "number" && x >= num }[op === "==" ? "=" : op];
        if (op && /[<>]/.test(op) && num === null) return bad(`${right} is not a number`);
        const hits = v.at.filter((_, i) => test(v.values[i]));
        if (!hits.length) return bad("that never happens");
        this.stop();
        const i = upTo(hits, this.step), k = way > 0 ? (i + 1) % hits.length : (hits[i] === this.step ? i - 1 + hits.length : i + hits.length) % hits.length;
        this.go(hits[k]);
        this.where.textContent = `match ${k + 1} of ${hits.length} · ${this.where.textContent}`;
      }
      toggle() {
        if (this.timer) return this.stop();
        if (this.step >= this.steps - 1) this.go(0);
        const jump = Math.max(1, Math.round((this.pin === null ? this.steps : this.vars.get(this.pin).at.length) / 400));          // at most about 12 seconds in all
        this.play.textContent = "❚❚", this.play.title = "Pause (Space)";
        this.timer = setInterval(() => {
          const old = this.step;
          for (let k = 0; k < jump; k++) this.next(1);
          if (this.step === old) this.stop();
        }, Math.max(30, Math.min(400, 6000 / this.steps)));
      }
      stop() { clearInterval(this.timer), this.timer = 0, this.play.textContent = "▶", this.play.title = "Play (Space)"; }
      draw() {
        if (!this.steps || !this.place) return;
        const k = this.step, line = this.lineAt[k], share = this.steps > 1 ? k / (this.steps - 1) * 100 : 0;
        this.scrub.value = k + 1;
        this.where.textContent = `step ${(k + 1).toLocaleString("en-US")} of ${this.steps.toLocaleString("en-US")}${k === this.steps - 1 && this.error ? ` · ${this.error}` : ` · line ${line}`}`;
        this.where.title = this.error;
        for (const [name, v] of this.vars) {
          const i = upTo(v.at, k), fresh = v.at[i] === k;
          v.now.classList.toggle("ftlc-new", fresh);
          v.now.replaceChildren(...(fresh && i > 0 && v.values[i - 1] !== v.values[i] ? [el("s", { textContent: shown(v.values[i - 1]) })] : []), i < 0 ? "–" : shown(v.values[i]));
          v.now.title = i < 0 ? "not set yet" : String(v.values[i]);
          v.head.style.left = share + "%";
          v.pin.setAttribute("aria-pressed", String(this.pin === name));
        }
        for (const [l, tag] of this.tags) {
          const all = this.lines.get(l), at = all.at_ ??= all.map(x => x[0]), i = upTo(at, k);
          tag.style.visibility = i < 0 || !this.place.has(l) ? "hidden" : "visible";
          if (i >= 0) tag.textContent = all[i][1].map(([n, x]) => `${n} = ${shown(x)}`).join("  "), tag.classList.toggle("ftlc-new", at[i] === k);
        }
        const [top, bottom] = this.place.get(line) ?? [0, 0];
        Object.assign(this.here.style, { top: top + "px", height: bottom - top + "px" });
      }
      close() {
        if (replay === this) replay = null;
        this.stop(), clearTimeout(this.wait), this.sized.disconnect(), this.node.remove(), this.layer.remove();
      }
    }
    function startReplay(panel) {
      const cell = panel.content.activeCell, same = replay?.cell === cell;
      replay?.close();
      if (same || cell?.model.type !== "code" || !isOurs(panel.sessionContext.session?.kernel)) return;
      note(cell, "");
      replay = new Replay(panel, cell);
      replay.record().catch(e => console.warn("ftlc-kernel:", e));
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
        this.node.onclick = () => { if (this.data.pick && this.near !== undefined) pick(this.node, this.data.pick[this.near]); };
      }
      async renderModel(model) {
        this.data = model.data[PLOT];
        this.toggleClass("ftlc-pick", !!this.data.pick);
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
        this.near = i;
        const px = (left + (X(i) - x0) / (x1 - x0) * width) * scale, py = (top + (y1 - Number(y[i])) / (y1 - y0) * height) * scale;
        Object.assign(this.line.style, { left: px + "px", top: top * scale + "px", height: height * scale + "px" });
        Object.assign(this.dot.style, { left: px + "px", top: py + "px", display: isFinite(py) ? "block" : "none" });
        this.value.textContent = `${names ? names[i] : "x " + Number(X(i).toPrecision(6))}   ${names ? "" : "y "}${Number(y[i]).toLocaleString("en-US", { maximumSignificantDigits: 6 })}`;
        const right = px > b.width / 2;
        Object.assign(this.value.style, { left: right ? "" : px + 10 + "px", right: right ? this.node.clientWidth - px + 10 + "px" : "", top: (top + 4) * scale + "px" });
      }
    }
    // A plot for many values of a number. The curve under the mouse says which value it is; a click takes that value.
    class Family extends Widget {
      constructor() {
        super();
        this.addClass("ftlc-plot"), this.addClass("ftlc-pick");
        this.img = document.createElement("img"), this.over = document.createElementNS("http://www.w3.org/2000/svg", "svg");
        this.path = document.createElementNS("http://www.w3.org/2000/svg", "path");
        for (const [k, v] of Object.entries({ fill: "none", "stroke-width": 4, "stroke-linejoin": "round", "stroke-linecap": "round" })) this.path.setAttribute(k, v);
        this.over.append(this.path);
        this.over.setAttribute("preserveAspectRatio", "xMinYMin meet");                             // the box may be wider than the picture
        this.value = Object.assign(document.createElement("div"), { className: "ftlc-value" });
        this.node.append(this.img, this.over, this.value);
        this.node.onmousemove = e => this.point(e);
        this.node.onmouseleave = () => { this.near = null, this.path.setAttribute("d", ""), this.value.style.display = "none"; };
        this.node.onclick = () => { if (this.near) pick(this.node, this.near.text); };
      }
      async renderModel(model) {
        this.data = model.data[FAMILY], this.near = null;
        this.path.setAttribute("d", ""), this.value.style.display = "none";
        const svg = model.data["image/svg+xml"];
        this.img.src = "data:image/svg+xml," + encodeURIComponent(Array.isArray(svg) ? svg.join("") : svg);
        await this.img.decode().catch(() => {});
        this.over.setAttribute("viewBox", `0 0 ${this.img.naturalWidth} ${this.img.naturalHeight}`);
      }
      point(e) {
        const b = this.img.getBoundingClientRect(), scale = b.width / this.img.naturalWidth;
        if (!scale) return;
        const x = (e.clientX - b.left) / scale, y = (e.clientY - b.top) / scale;
        let best = Infinity;
        for (const c of this.data.curves) for (let k = 0; k < c.points.length; k++) {               // the distance to each piece of each curve
          const [ax, ay] = c.points[k], [bx, by] = c.points[k + 1] ?? c.points[k], dx = bx - ax, dy = by - ay;
          const t = Math.max(0, Math.min(1, ((x - ax) * dx + (y - ay) * dy) / (dx * dx + dy * dy || 1)));
          const d = (ax + t * dx - x) ** 2 + (ay + t * dy - y) ** 2;
          if (d < best) best = d, this.near = c;
        }
        if (!this.near) return;
        this.path.setAttribute("d", "M" + this.near.points.map(p => p.join(" ")).join("L")), this.path.setAttribute("stroke", this.near.color);
        this.value.textContent = `${this.data.name} = ${this.near.text}`;
        const right = x * scale > b.width / 2;
        Object.assign(this.value.style, { display: "block", left: right ? "" : x * scale + 14 + "px", right: right ? this.node.clientWidth - x * scale + 14 + "px" : "", top: Math.max(0, y * scale - 24) + "px" });
      }
    }

    // stat(): drag its number, and the kernel looks for the input that gives it.
    const SHOWN = /-?\d[\d,]*\.?\d*(?:[eE][+-]?\d+)?|-?\.\d+/;
    class Stat extends Widget {
      constructor() {
        super();
        this.addClass("ftlc-stat");
        [this.label, this.value] = ["ftlc-label", "ftlc-number-text"].map(className => Object.assign(document.createElement("div"), { className }));
        this.node.append(this.label, this.value);
        this.value.onmousedown = e => { if (e.button === 0 && !e.ctrlKey && this.number) e.preventDefault(), e.stopPropagation(), startAim(this, e); };
      }
      async renderModel(model) {
        this.data = model.data[STAT];
        this.number = SHOWN.exec(this.data.value);
        this.node.toggleAttribute("data-number", !!this.number);
        this.label.textContent = this.data.label;
        if (aim?.stat !== this) this.value.textContent = this.data.value;
      }
    }

    function startAim(stat, e) {
      const panel = tracker.find(p => p.node.contains(stat.node)), cell = panel?.content.widgets.find(c => c.node.contains(stat.node));
      if (!cell || aim || range || !isOurs(panel.sessionContext.session?.kernel)) return;
      const text = stat.number[0], start = Number(text.replaceAll(",", "")), digits = (text.split(".")[1] ?? "").length;
      aim = { stat, panel, cell, x: e.clientX, start, source: cell.model.sharedModel.getSource(), outputs: cell.model.outputs.toJSON(), target: start, dirty: false, found: null,
              which: [...cell.node.querySelectorAll(".ftlc-stat[data-number]")].indexOf(stat.node), scale: Math.abs(start) || 1, value: stat.data.value, text,
              say: v => v.toLocaleString("en-US", { useGrouping: text.includes(",") || !/\d{4}/.test(text), minimumFractionDigits: digits, maximumFractionDigits: digits }) };
      stat.addClass("ftlc-aim");
    }

    function moveAim(e) {
      const a = aim;
      a.target = a.start + (e.clientX - a.x) / 200 * a.scale;                                      // 200 pixels double it
      a.moved ||= Math.abs(e.clientX - a.x) > 2;
      if (!a.moved) return;
      a.stat.value.textContent = a.value.replace(a.text, a.say(a.target));
      a.dirty = true;
      pumpAim(a);
    }

    const chars = (text, at) => [...text.slice(0, at)].length;            // Python counts characters, JavaScript counts UTF-16 units
    const units = (text, at) => [...text].slice(0, at).join("").length;

    async function pumpAim(a) {
      if (a.running) return a.running;
      a.running = (async () => {
        while (a.dirty && a.over !== "undo") {
          a.dirty = false;
          const { content, ok } = await request(a.panel, a.cell, { ftlc_seek: { target: a.target, which: a.which } }, a.source).done;
          if (a.over === "undo" || a.cell.isDisposed) return;
          if (!ok) { note(a.cell, content.evalue); a.found = null; continue; }
          const f = content.ftlc;
          if (f.input === undefined) {
            const from = units(a.source, f.from), to = units(a.source, f.to);
            const glue = f.text[0] === "-" && /[-+]/.test(a.source[from - 1] ?? "") ? " " : "";
            f.source = a.source.slice(0, from) + glue + f.text + a.source.slice(to);
          }
          a.found = f;
          const run = await request(a.panel, a.cell, { ftlc_trial: true, ...(f.input === undefined ? {} : { ftlc_inputs: { [f.input]: Number(f.text) } }) }, f.source ?? a.source).done;
          if (a.over === "undo" || a.cell.isDisposed) return;
          if (run.ok) show(a.cell, run.outputs);
          note(a.cell, `${f.input ?? f.name} = ${f.text}${f.reached ? "" : ", the closest found"} · ${f.runs + 1} runs`);
        }
      })().catch(e => console.warn("ftlc-kernel:", e)).finally(() => { a.running = null; });
      return a.running;
    }

    async function endAim(how) {
      const a = aim;
      if (!a || a.over) return;
      a.over = how;
      if (how !== "undo" && a.moved) await pumpAim(a);
      aim = null;
      a.stat.removeClass("ftlc-aim");
      if (a.cell.isDisposed) return;
      if (how === "undo" || !a.moved || !a.found || a.cell.model.sharedModel.getSource() !== a.source) {
        if (a.moved) show(a.cell, a.outputs), a.stat.value.textContent = a.stat.data.value;
        if (how === "undo") note(a.cell, "");
      } else if (a.found.source !== undefined) await setAndRun(a.panel, a.cell, a.found.source);
      else {
        const { content, outputs, ok } = await request(a.panel, a.cell, { ftlc_inputs: { [a.found.input]: Number(a.found.text) } }).done;
        if (a.cell.isDisposed) return;
        show(a.cell, outputs, true);
        if (ok) count(a.cell, content);
      }
      drain(a.panel);
    }

    async function setAndRun(panel, cell, source) {
      stateOf(panel).seen.set(cell.model.id, source);                                              // it runs here, not as typing
      const old = cell.model.sharedModel.getSource();
      let from = 0, end = 0;                                                                       // only the part that differs, so that the cursor and undo stay right
      while (from < Math.min(old.length, source.length) && old[from] === source[from]) from++;
      while (end < Math.min(old.length, source.length) - from && old[old.length - 1 - end] === source[source.length - 1 - end]) end++;
      cell.model.sharedModel.updateSource(from, old.length - end, source.slice(from, source.length - end));
      const area = cell.outputArea.node.style;
      area.minHeight = cell.outputArea.node.offsetHeight + "px";
      await CodeCell.execute(cell, panel.sessionContext).catch(() => {});
      requestAnimationFrame(() => { area.minHeight = ""; });
    }

    // Right-click a number: the cell runs for a whole range of values.
    function openRange(t, e) {
      const { from, to } = t.number, source = t.cell.model.sharedModel.getSource();
      const box = document.createElement("form");
      box.className = "ftlc-range";
      box.innerHTML = `<b></b><input name="lo" aria-label="from"> to <input name="hi" aria-label="to"><button class="jp-mod-styled jp-mod-accept">Try</button><span></span>`;
      const at = t.view.coordsAtPos(to, -1);
      document.body.append(box);
      Object.assign(box.style, { left: Math.min(at.right + 12, innerWidth - 420) + "px", top: Math.max(4, at.top - 44) + "px" });
      range = { ...t, source, from, to, box, outputs: t.cell.model.outputs.toJSON() };
      highlight(null);
      box.onsubmit = e => { e.preventDefault(); tryRange(range, box.lo.value, box.hi.value); };
      tryRange(range);
    }

    async function tryRange(r, lo, hi) {
      const say = r.box.querySelector("span"), mine = r.turn = (r.turn ?? 0) + 1;
      const ends = {};
      for (const [k, v] of [["lo", lo], ["hi", hi]]) if (v !== undefined) {
        if (v.trim() === "" || !isFinite(Number(v))) return void (say.textContent = "the ends have to be numbers");
        ends[k] = Number(v);
      }
      say.textContent = "running";
      const good = () => range === r && r.turn === mine && !r.cell.isDisposed;
      const want = { from: chars(r.source, r.from), to: chars(r.source, r.to), ...ends };
      const { content, outputs, ok } = await request(r.panel, r.cell, { ftlc_sweep: want }, r.source, draft => { if (good()) show(r.cell, draft); }).done;
      if (!good()) return;
      if (!ok) return void (say.textContent = content.evalue?.split("\n")[0] ?? "stopped");
      const f = content.ftlc;
      r.box.querySelector("b").textContent = f.name;
      if (lo === undefined) r.box.lo.value = f.lo, r.box.hi.value = f.hi;
      say.textContent = `${f.runs} runs, ${f.ms} ms${f.failed ? `, ${f.failed} failed` : ""}${f.runs < f.planned ? `, stopped before the last ${f.planned - f.runs}` : ""}`;
      show(r.cell, outputs);
    }

    function closeRange(restore) {
      const r = range;
      if (!r) return;
      range = null;
      r.box.remove();
      if (restore && !r.cell.isDisposed) show(r.cell, r.outputs);
      drain(r.panel);
    }

    function pick(node, text) {
      const r = range;
      if (!r || !r.cell.node.contains(node)) return;
      closeRange(false);
      const glue = text[0] === "-" && /[-+]/.test(r.source[r.from - 1] ?? "") ? " " : "";
      setAndRun(r.panel, r.cell, r.source.slice(0, r.from) + glue + text + r.source.slice(r.to));
    }

    const factories = [[SLIDER, Slider], [PLOT, Plot], [STAT, Stat], [FAMILY, Family]].map(([mime, Kind]) => ({ safe: true, mimeTypes: [mime], createRenderer: () => new Kind() }));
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

    document.addEventListener("contextmenu", e => {
      if (e.shiftKey || drag || aim) return;
      const t = target(e);
      if (!t) return;
      e.preventDefault(), e.stopPropagation();
      closeRange(true), openRange(t, e);
    }, true);

    document.addEventListener("mousedown", e => {
      if (range && !range.box.contains(e.target) && !range.cell.outputArea.node.contains(e.target)) closeRange(true);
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
      if (aim && !aim.over) return e.preventDefault(), e.stopPropagation(), e.buttons ? moveAim(e) : endAim("keep");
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
      if (aim) e.preventDefault(), e.stopPropagation(), endAim("keep");
      if (drag) e.preventDefault(), e.stopPropagation(), finish("keep");
    }, true);
    document.addEventListener("keydown", e => {
      if (e.key === "Escape" && (range || aim)) e.preventDefault(), e.stopPropagation(), aim ? endAim("undo") : closeRange(true);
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
