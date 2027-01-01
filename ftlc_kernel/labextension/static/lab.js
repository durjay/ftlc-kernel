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
    if (/^\s*%/.test(line.text)) return null;             // the version in `%use fmt@12.2.1`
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
        STAT = "application/vnd.ftlc.stat+json", FAMILY = "application/vnd.ftlc.family+json",
        SURFACE = "application/vnd.ftlc.surface+json", ANIMATION = "application/vnd.ftlc.animation+json";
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
      .ftlc-slider input { width: 320px; }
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
      .ftlc-history path { fill: none; stroke: #338ced; stroke-width: 1.5; vector-effect: non-scaling-stroke; }
      .ftlc-history div { position: absolute; top: -1px; bottom: -1px; right: 0; border-left: 2px solid var(--jp-warn-color1, #f57c00); background: color-mix(in srgb, var(--jp-layout-color1) 60%, transparent); }
      .ftlc-scene { font: var(--jp-ui-font-size1, 13px) var(--jp-ui-font-family, sans-serif); font-variant-numeric: tabular-nums; color: var(--jp-ui-font-color1); width: max-content; max-width: 100%; }
      .ftlc-scene canvas { display: block; max-width: 100%; outline: none; }
      .ftlc-scene canvas:focus-visible { box-shadow: 0 0 0 2px var(--jp-brand-color1); }
      .ftlc-pair { width: 802px; max-width: 100%; display: flex; flex-wrap: wrap; align-items: center; gap: 4px 12px; }
      .ftlc-pair canvas:first-child { flex: 370 1 255px; max-width: 370px; }
      .ftlc-pair canvas:last-child { flex: 420 1 290px; max-width: 420px; }
      .ftlc-stage { border-radius: 10px; box-shadow: 0 0 0 1px color-mix(in srgb, var(--jp-ui-font-color1) 10%, transparent); }
      .ftlc-pair canvas:last-child { cursor: grab; touch-action: none; }
      .ftlc-pair canvas:last-child:active { cursor: grabbing; }
      .ftlc-pair canvas:first-child { cursor: crosshair; }
      .ftlc-scene .ftlc-title { font-weight: 600; }
      .ftlc-scene .ftlc-read { min-height: 1.5em; white-space: pre-wrap; color: var(--jp-ui-font-color2); }
      .ftlc-scene .ftlc-bar { max-width: 640px; }
      .ftlc-scene .ftlc-bar input[type=range] { flex: 1; min-width: 80px; accent-color: var(--jp-brand-color1); }
      .ftlc-scene .ftlc-bar output { flex: none; min-width: 9em; text-align: right; }
      :is(.ftlc-scene .ftlc-bar, .ftlc-vars, .ftlc-slider) input[type=range] { appearance: none; height: 16px; background: linear-gradient(var(--ftlc-hue), var(--ftlc-hue)) 0 50% / var(--at, 0%) 4px no-repeat,
          linear-gradient(color-mix(in srgb, var(--jp-ui-font-color1) 16%, transparent) 0 0) 50% 50% / 100% 4px no-repeat; border-radius: 2px; cursor: pointer; outline: none; }
      .ftlc-scene, .ftlc-slider { --ftlc-hue: #338ced; } .ftlc-vars { --ftlc-hue: var(--jp-warn-color1, #f57c00); }
      :is(.ftlc-scene .ftlc-bar, .ftlc-vars, .ftlc-slider) input[type=range]::-webkit-slider-thumb { appearance: none; width: 14px; height: 14px; border-radius: 50%; background: #fff; border: 0; box-shadow: 0 0 0 2px var(--ftlc-hue), 0 1px 4px #0006; transition: box-shadow .12s; }
      :is(.ftlc-scene .ftlc-bar, .ftlc-vars, .ftlc-slider) input[type=range]::-moz-range-thumb { width: 14px; height: 14px; border-radius: 50%; background: #fff; border: 0; box-shadow: 0 0 0 2px var(--ftlc-hue), 0 1px 4px #0006; }
      :is(.ftlc-scene .ftlc-bar, .ftlc-vars, .ftlc-slider) input[type=range]:is(:hover, :focus-visible)::-webkit-slider-thumb { box-shadow: 0 0 0 2px var(--ftlc-hue), 0 0 0 7px color-mix(in srgb, var(--ftlc-hue) 25%, transparent); }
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
    const CPP = "text/x-c++src", MIME = { sql: "text/x-sql", js: "text/javascript", javascript: "text/javascript", lua: "text/x-lua", c: "text/x-csrc", py: "text/x-python", python: "text/x-python", clang: "text/x-csrc", gcc: "text/x-csrc", objc: "text/x-objectivec", "objc++": "text/x-objectivec++",
          swift: "text/x-swift", rust: "text/x-rustsrc", go: "text/x-go", asm: "text/x-gas", fortran: "text/x-fortran", d: "text/x-d", cobol: "text/x-cobol", modula2: "text/plain", ada: "text/plain" };
    const color = panel => {
      if (!isOurs(panel.sessionContext.session?.kernel, () => color(panel)) || panel.isDisposed) return;
      for (const { model } of panel.content.widgets) {
        if (model.type !== "code") continue;
        const mime = MIME[/^\s*%%([\w+-]+)/.exec(model.sharedModel.getSource().slice(0, 100))?.[1]] ?? CPP;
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
        const [, , op, right] = m, num = right !== undefined && right.trim() !== "" && isFinite(Number(right)) ? Number(right) : null, bare = x => String(x).replace(/^(["'])(.*)\1$/, "$2"), word = bare(right);
        const test = { undefined: () => true, "=": x => num !== null && typeof x === "number" ? x === num : bare(x) === word, "!=": x => num !== null && typeof x === "number" ? x !== num : bare(x) !== word,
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
        this.scrub.value = k + 1, travelled(this.scrub);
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

    // The part of a slider before its handle has a color.
    const travelled = x => x.style.setProperty("--at", `${(x.value - x.min) / (x.max - x.min || 1) * 100}%`);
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
      say() { travelled(this.input), this.value.textContent = this.data.whole ? Number(this.input.value).toLocaleString("en-US") : String(Number(Number(this.input.value).toPrecision(4))); }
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

    // ---- surface() and animate(), see scene.hpp
    const css = name => getComputedStyle(document.body).getPropertyValue(name).trim();
    const dark = () => document.body.dataset.jpThemeLight === "false";
    // The colors by name of scene.hpp, for a light and a dark notebook
    const NAMED = [["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"], ["#338ced", "#e76624", "#00a888", "#d28e05", "#e24d8b", "#0aac23", "#9887ef", "#eb6263"]];
    // Low to high: from deep water to light. Its lightness rises evenly, so it also reads without color, and it is the same in a light and a
    // dark notebook. Keep in step with scene.py.
    const RAMP = ["#1d1752", "#2b3390", "#2563bd", "#1f93c4", "#3dbdb0", "#93dba0", "#f1f3b0"].map(c => [1, 3, 5].map(i => parseInt(c.slice(i, i + 2), 16)));
    const TABLE = Array.from({ length: 256 }, (_, i) => { const x = i / 255 * (RAMP.length - 1), k = Math.min(Math.floor(x), RAMP.length - 2); return RAMP[k].map((a, j) => a + (RAMP[k + 1][j] - a) * (x - k)); });
    const blend = (color, to, t) => "#" + [1, 3, 5].map(i => Math.round(parseInt(color.slice(i, i + 2), 16) * (1 - t) + to * t).toString(16).padStart(2, "0")).join("");
    const bytes = text => Uint8Array.from(atob(text), c => c.charCodeAt(0));
    const say = v => Number.isFinite(v) ? Number(v.toPrecision(4)).toLocaleString("en-US", { maximumSignificantDigits: 4 }) : "no value";
    function sizeCanvas(canvas, wide, high) {
      const k = devicePixelRatio || 1, g = canvas.getContext("2d");
      if (canvas.width !== Math.round(wide * k) || canvas.height !== Math.round(high * k)) canvas.width = Math.round(wide * k), canvas.height = Math.round(high * k), canvas.style.width = wide + "px";
      g.setTransform(k, 0, 0, k, 0, 0), g.clearRect(0, 0, wide, high);
      return g;
    }
    const round = (lo, hi, most) => { const raw = (hi - lo) / most, p = 10 ** Math.floor(Math.log10(raw)), step = p * [1, 2, 5, 10].find(m => m * p >= raw * 0.999999), out = []; for (let k = Math.ceil(lo / step - 1e-9); k * step <= hi + step * 1e-9; k++) out.push(k * step); return out; };

    // A run replaces the output of its cell by a new widget. How the old one was turned or where it stood is kept with the cell.
    const kept = new WeakMap();
    function keep(widget, names) {
      const cell = widget.node.closest(".jp-Cell");
      if (!cell) return;
      if (!kept.has(cell)) kept.set(cell, {});
      const place = widget.constructor.name + [...cell.querySelectorAll(".ftlc-scene")].indexOf(widget.node), all = kept.get(cell);
      if (all[place]) Object.assign(widget, all[place]);
      widget.keep = () => { all[place] = Object.fromEntries(names.map(n => [n, widget[n]])); };
    }

    // The same numbers twice: a map, which is easy to read, and the shape in 3D, which is easy to grasp. Pointing at one shows the place in both.
    class Surface extends Widget {
      constructor() {
        super();
        this.addClass("ftlc-scene");
        this.turn = -0.6, this.tilt = 0.55, this.spot = null;
        this.head = el("div", { className: "ftlc-title" }), this.map = el("canvas"), this.solid = el("canvas", { tabIndex: 0, title: "Drag to turn, double-click to turn back" });
        this.read = el("div", { className: "ftlc-read" });
        this.node.append(this.head, el("div", { className: "ftlc-pair" }, this.map, this.solid), this.read);
        this.map.onpointermove = e => {
          const { left, top, size } = this.box, b = this.map.getBoundingClientRect(), k = this.map.offsetWidth / 370, x = ((e.clientX - b.left) / k - left) / size, y = 1 - ((e.clientY - b.top) / k - top) / size;
          this.point(x < 0 || x > 1 || y < 0 || y > 1 ? null : [Math.round(x * (this.d.nx - 1)), Math.round(y * (this.d.ny - 1))]);
        };
        this.map.onpointerleave = this.solid.onpointerleave = () => { if (!this.from) this.point(null); };
        this.solid.onpointerdown = e => { if (e.button) return; this.solid.setPointerCapture(e.pointerId), this.from = [e.clientX, e.clientY, this.turn, this.tilt], this.spot = null; };
        this.solid.onpointerup = this.solid.onpointercancel = () => { this.from = null; };
        this.solid.onpointermove = e => {
          if (this.from) return this.look(this.from[2] - (e.clientX - this.from[0]) / 120, this.from[3] + (e.clientY - this.from[1]) / 160);
          const b = this.solid.getBoundingClientRect(), k = this.solid.offsetWidth / 420, x = (e.clientX - b.left) / k, y = (e.clientY - b.top) / k;
          let best = 100, near = null;
          for (const [px, py, i, j] of this.seen ?? []) { const d = (px - x) ** 2 + (py - y) ** 2; if (d <= best) best = d, near = [i, j]; }      // the front ones come last
          this.point(near);
        };
        this.solid.ondblclick = () => this.look(-0.6, 0.55);
        this.solid.onkeydown = e => {
          const way = { ArrowLeft: [0.15, 0], ArrowRight: [-0.15, 0], ArrowUp: [0, 0.1], ArrowDown: [0, -0.1] }[e.key];
          if (way) e.preventDefault(), e.stopPropagation(), this.look(this.turn + way[0], this.tilt + way[1]);
        };
      }
      async renderModel(model) {
        const d = this.d = { ...model.data[SURFACE] };
        d.z = new Float32Array(bytes(d.z).buffer);
        d.lo = Infinity, d.hi = -Infinity;
        for (const v of d.z) if (isFinite(v)) d.lo = Math.min(d.lo, v), d.hi = Math.max(d.hi, v);
        this.head.textContent = d.title ?? "";
        if (d.lo > d.hi) return void (this.read.textContent = "no finite value to draw");
        this.rough(), this.under = null, this.spot = this.spot && this.spot[0] < d.nx && this.spot[1] < d.ny ? this.spot : null;
        this.point(this.spot), this.draw3();
      }
      onAfterAttach() { keep(this, ["turn", "tilt"]); if (this.d) this.draw3(); this.watch = new MutationObserver(() => { if (this.d) this.under = this.over = null, this.draw(), this.draw3(); }), this.watch.observe(document.body, { attributeFilter: ["data-jp-theme-name"] }); }
      onBeforeDetach() { this.watch?.disconnect(), clearTimeout(this.later); }
      look(turn, tilt) { this.turn = turn, this.tilt = Math.max(0.05, Math.min(1.5, tilt)), this.rough(), this.keep?.(); if (!this.waiting) this.waiting = requestAnimationFrame(() => { this.waiting = 0, this.draw3(); }); }
      // Full detail takes 0.1 s. So whatever changes is drawn roughly first, and finely when nothing has changed for a moment.
      rough() {
        this.over = null, this.fine = false, clearTimeout(this.later);
        this.later = setTimeout(() => { this.fine = true, this.over = null, this.draw3(); }, 150);
      }
      X(i) { return this.d.at[0] + (this.d.at[1] - this.d.at[0]) * i / (this.d.nx - 1); }
      Y(j) { return this.d.at[2] + (this.d.at[3] - this.d.at[2]) * j / (this.d.ny - 1); }
      point(spot) {
        this.spot = spot;
        const { d } = this;
        if (!d || d.lo > d.hi) return;
        this.read.textContent = spot ? `${d.xlabel ?? "x"} ${say(this.X(spot[0]))}   ${d.ylabel ?? "y"} ${say(this.Y(spot[1]))}   ${d.zlabel ?? "z"} ${say(d.z[spot[1] * d.nx + spot[0]])}` : `${d.zlabel ?? "z"} from ${say(d.lo)} to ${say(d.hi)}`;
        this.draw();
        if (!this.waiting) this.waiting = requestAnimationFrame(() => { this.waiting = 0, this.draw3(); });
      }
      color(v, light = 1, shine = 0) { const c = TABLE[Math.round((v - this.d.lo) / (this.d.hi - this.d.lo || 1) * 255)]; return `rgb(${c.map(x => Math.min(255, x * light + shine) | 0)})`; }
      // The map does not change while the mouse moves, so it is drawn once and kept.
      draw() {
        const { d } = this, left = 46, top = 8, size = 270, W = 370, H = 316;
        this.box = { left, top, size };
        if (!this.under) {
          const g = sizeCanvas(this.under = document.createElement("canvas"), W, H), small = document.createElement("canvas"), pixels = new ImageData(d.nx, d.ny);
          small.width = d.nx, small.height = d.ny;
          for (let j = 0; j < d.ny; j++) for (let i = 0; i < d.nx; i++) {
            const v = d.z[(d.ny - 1 - j) * d.nx + i];
            if (isFinite(v)) pixels.data.set([...TABLE[Math.round((v - d.lo) / (d.hi - d.lo || 1) * 255)], 255], 4 * (j * d.nx + i));
          }
          small.getContext("2d").putImageData(pixels, 0, 0);
          g.save(), g.beginPath(), g.roundRect(left, top, size, size, 6), g.clip(), g.imageSmoothingEnabled = d.nx > 30, g.imageSmoothingQuality = "high", g.drawImage(small, left, top, size, size), g.restore();
          g.font = `11px ${css("--jp-ui-font-family") || "sans-serif"}`, g.fillStyle = css("--jp-ui-font-color2"), g.textBaseline = "middle";
          const [x0, x1, y0, y1] = d.at, levels = d.hi > d.lo ? round(d.lo, d.hi, 7) : [];
          g.textAlign = "center"; for (const v of round(x0, x1, 5)) g.fillText(say(v), left + (v - x0) / (x1 - x0) * size, top + size + 12);
          g.textAlign = "right"; for (const v of round(y0, y1, 5)) g.fillText(say(v), left - 6, top + size - (v - y0) / (y1 - y0) * size);
          if (d.xlabel) g.textAlign = "center", g.fillText(d.xlabel, left + size / 2, top + size + 28);
          if (d.ylabel) g.save(), g.translate(9, top + size / 2), g.rotate(-Math.PI / 2), g.textAlign = "center", g.fillText(d.ylabel, 0, 0), g.restore();
          this.contours(g, levels, (i, j) => [left + i / (d.nx - 1) * size, top + size - j / (d.ny - 1) * size]);
          const bar = left + size + 12;                                                            // which color is which value, with the levels of the lines
          g.save(), g.beginPath(), g.roundRect(bar, top, 7, size, 3.5), g.clip();
          for (let k = 0; k < size; k++) g.fillStyle = this.color(d.lo + (d.hi - d.lo) * (1 - k / size)), g.fillRect(bar, top + k, 7, 1.5);
          g.restore();
          g.fillStyle = css("--jp-ui-font-color2"), g.textAlign = "left"; for (const v of levels) g.fillText(say(v), bar + 12, top + size - (v - d.lo) / (d.hi - d.lo) * size);
        }
        const g = sizeCanvas(this.map, W, H);
        g.drawImage(this.under, 0, 0, W, H);
        if (this.spot) {
          const x = left + this.spot[0] / (d.nx - 1) * size, y = top + size - this.spot[1] / (d.ny - 1) * size;
          g.strokeStyle = css("--jp-warn-color1") || "#f57c00", g.lineWidth = 1.5, g.beginPath(), g.moveTo(left, y), g.lineTo(left + size, y), g.moveTo(x, top), g.lineTo(x, top + size), g.stroke();
        }
      }
      // Lines of one height. style: the color for a height from 0 to 1.
      contours(g, levels, at, style = t => t < .62 ? "#ffffff58" : "#1d175260") {
        const { nx, ny, z, lo: least, hi: most } = this.d, step = Math.max(1, Math.floor(Math.max(nx, ny) / 120)), paths = levels.map(() => new Path2D());
        for (let j = 0; j + step < ny; j += step) for (let i = 0; i + step < nx; i += step) {
          const c = [[i, j], [i + step, j], [i + step, j + step], [i, j + step]], v = c.map(([a, b]) => z[b * nx + a]);
          if (!v.every(isFinite)) continue;
          const lo = Math.min(...v), hi = Math.max(...v);
          levels.forEach((l, which) => {
            if (l <= lo || l > hi) return;
            const cut = [];
            for (let k = 0; k < 4; k++) { const a = v[k], b = v[(k + 1) % 4]; if ((a < l) !== (b < l)) { const t = (l - a) / (b - a), p = c[k], q = c[(k + 1) % 4]; cut.push(at(p[0] + (q[0] - p[0]) * t, p[1] + (q[1] - p[1]) * t)); } }
            for (let k = 0; k + 1 < cut.length; k += 2) paths[which].moveTo(...cut[k]), paths[which].lineTo(...cut[k + 1]);
          });
        }
        g.lineWidth = 0.8;
        levels.forEach((l, k) => { g.strokeStyle = style((l - least) / (most - least)), g.stroke(paths[k]); });
      }
      // The landscape is drawn once for each way of looking at it. Pointing at it only puts the cuts on top.
      draw3() {
        const { d } = this, W = 420, H = 316, FLOOR = -.64, top = sizeCanvas(this.solid, W, H), s = Math.sin(this.turn), c = Math.cos(this.turn), a = Math.sin(this.tilt), b = Math.cos(this.tilt);
        if (!d || d.lo > d.hi) return;
        const span = d.hi - d.lo || 1, S = 238, see = (x, y, z) => { const u = x * c - y * s, w = x * s + y * c, h = z * 0.55; return [W / 2 + u * S, H / 2 - 8 + (-w * a - h * b) * S, w * b - h * a]; };        // x, y and z from -.5 to .5
        const most = this.fine ? 130 : 60, sx = Math.max(1, Math.ceil((d.nx - 1) / most)), sy = Math.max(1, Math.ceil((d.ny - 1) / most));
        const is = [], js = [];
        for (let i = 0; i < d.nx - 1; i += sx) is.push(i); is.push(d.nx - 1);
        for (let j = 0; j < d.ny - 1; j += sy) js.push(j); js.push(d.ny - 1);
        const U = i => i / (d.nx - 1) - 0.5, V = j => j / (d.ny - 1) - 0.5, Z = v => (v - d.lo) / span - 0.5;
        if (!this.over) this.land(this.over = document.createElement("canvas"), { W, H, FLOOR, S, see, s, c, is, js, U, V, Z, span });
        const g = top;
        g.drawImage(this.over, 0, 0, W, H);
        g.font = `11px ${css("--jp-ui-font-family") || "sans-serif"}`;
        g.fillStyle = css("--jp-ui-font-color2"), g.textAlign = "center", g.textBaseline = "middle";
        const [x0, x1, y0, y1] = d.at, ex = c > 0 ? -.5 : .5, ey = s > 0 ? -.5 : .5;                  // the edges in front
        const write = (text, x, y, ox, oy) => { const p = see(x, y, FLOOR), m = see(0, 0, FLOOR), l = Math.hypot(p[0] - m[0], p[1] - m[1]) || 1; g.fillText(text, Math.max(14, Math.min(W - 14, p[0] + (p[0] - m[0]) / l * 14 + ox)), Math.min(H - 6, p[1] + (p[1] - m[1]) / l * 12 + oy)); };
        write(d.xlabel ?? "x", 0, ex, 0, 4), write(say(x0), -.36, ex, 0, 4), write(say(x1), .36, ex, 0, 4);
        write(d.ylabel ?? "y", ey, 0, 0, 4), write(say(y0), ey, -.36, 0, 4), write(say(y1), ey, .36, 0, 4);
        if (this.spot) {                                                                             // the cuts through the place, over everything
          const [i, j] = this.spot, v = d.z[j * d.nx + i];
          g.strokeStyle = css("--jp-warn-color1") || "#f57c00", g.lineWidth = 2;
          for (const line of [is.map(k => [k, j]), js.map(k => [i, k])]) {
            g.beginPath();
            let open = false;
            for (const [a, b] of line) { const w = d.z[b * d.nx + a]; if (!isFinite(w)) { open = false; continue; } const p = see(U(a), V(b), Z(w)); open ? g.lineTo(p[0], p[1]) : g.moveTo(p[0], p[1]), open = true; }
            g.stroke();
          }
          if (isFinite(v)) { const p = see(U(i), V(j), Z(v)); g.fillStyle = g.strokeStyle, g.beginPath(), g.arc(p[0], p[1], 5, 0, 7), g.fill(), g.strokeStyle = css("--jp-layout-color0") || "#fff", g.stroke(); }
        }
      }
      land(canvas, { W, H, FLOOR, S, see, s, c, is, js, U, V, Z, span }) {
        const { d } = this, { nx, ny, z } = d, g = sizeCanvas(canvas, W, H), night = dark();
        // The floor: a faint plate with the lines of the map on it
        const plate = new Path2D();
        [[-.5, -.5], [.5, -.5], [.5, .5], [-.5, .5]].forEach(([x, y], k) => { const p = see(x, y, FLOOR); k ? plate.lineTo(p[0], p[1]) : plate.moveTo(p[0], p[1]); }), plate.closePath();
        g.fillStyle = night ? "#ffffff09" : "#1d175208", g.fill(plate), g.strokeStyle = night ? "#ffffff30" : "#1d175230", g.lineWidth = 1, g.stroke(plate);
        if (d.hi > d.lo) g.globalAlpha = night ? .55 : .7, this.contours(g, round(d.lo, d.hi, 7), (i, j) => see(U(i), V(j), FLOOR), t => this.color(d.lo + t * span * (night ? 1 : .75))), g.globalAlpha = 1;
        let P = js.map(j => is.map(i => { const v = z[j * nx + i]; return isFinite(v) ? [...see(U(i), V(j), Z(v)), v, i, j, 0] : null; }));
        this.seen = P.flat().filter(Boolean).sort((p, q) => q[2] - p[2]).map(p => [p[0], p[1], p[4], p[5]]);
        // Which way the ground leans at each point, from its neighbors on both sides, so that light changes smoothly over it
        const value = (i, j, own) => { const v = z[Math.max(0, Math.min(ny - 1, j)) * nx + Math.max(0, Math.min(nx - 1, i))]; return isFinite(v) ? v : own; };
        const lx = s * .5 - c * .5, ly = -c * .5 - s * .5, lz = .86, ll = Math.hypot(lx, ly, lz);      // light from the upper left of whoever looks
        for (const p of P.flat()) {
          if (!p) continue;
          const [, , , v, i, j] = p, dx = (value(i + 1, j, v) - value(i - 1, j, v)) / span * (nx - 1) / 2 * .55, dy = (value(i, j + 1, v) - value(i, j - 1, v)) / span * (ny - 1) / 2 * .55, n = Math.hypot(dx, dy, 1);
          p[6] = Math.max(0, (-dx * lx - dy * ly + lz) / n / ll);
        }
        // Few points: color and light change within a patch. The shape stays that of the points, as a patch between four of them is flat along its edges.
        const parts = !this.fine ? 1 : Math.min(6, Math.ceil(200 / (Math.max(is.length, js.length) - 1)));
        if (parts > 1) {
          const between = (p, q, t) => !p || !q ? t === 0 ? p : null : p.map((x, k) => x + (q[k] - x) * t);
          const along = row => row.flatMap((p, k) => k + 1 < row.length ? Array.from({ length: parts }, (_, m) => between(p, row[k + 1], m / parts)) : [p]);
          const rows = P.map(along);
          P = rows.flatMap((row, k) => k + 1 < rows.length ? Array.from({ length: parts }, (_, m) => m ? row.map((p, x) => between(p, rows[k + 1][x], m / parts)) : row) : [row]);
        }
        const outer = Array.from({ length: P.length - 1 }, (_, k) => k), inner = Array.from({ length: P[0].length - 1 }, (_, k) => k);
        if (c > 0) outer.reverse();                                                                  // from the back to the front
        if (s > 0) inner.reverse();
        const every = [Math.max(1, Math.round(inner.length / 11)), Math.max(1, Math.round(outer.length / 11))];
        const small = P.length > 110;                                                                // a few lines of the grid show the shape; where patches are as thin as a line, a lighter patch does
        g.lineJoin = "round";
        const cell = (jj, ii) => {
          const q = [P[jj][ii], P[jj][ii + 1], P[jj + 1][ii + 1], P[jj + 1][ii]];
          if (!(q[0] && q[1] && q[2] && q[3])) return;
          const l = (q[0][6] + q[1][6] + q[2][6] + q[3][6]) / 4;
          g.fillStyle = g.strokeStyle = this.color((q[0][3] + q[1][3] + q[2][3] + q[3][3]) / 4, (.64 + .5 * l) * (small && (jj % every[1] === 0 || ii % every[0] === 0) ? 1.13 : 1), 60 * l ** 16);
          g.lineWidth = 0.7, g.beginPath(), g.moveTo(q[0][0], q[0][1]), g.lineTo(q[1][0], q[1][1]), g.lineTo(q[2][0], q[2][1]), g.lineTo(q[3][0], q[3][1]), g.closePath(), g.fill(), g.stroke();
          if (small) return;
          g.strokeStyle = "#ffffff30", g.lineWidth = 0.7;
          if (jj % every[1] === 0) g.beginPath(), g.moveTo(q[0][0], q[0][1]), g.lineTo(q[1][0], q[1][1]), g.stroke();
          if (ii % every[0] === 0) g.beginPath(), g.moveTo(q[0][0], q[0][1]), g.lineTo(q[3][0], q[3][1]), g.stroke();
        };
        if (Math.abs(c) > Math.abs(s)) for (const jj of outer) for (const ii of inner) cell(jj, ii);
        else for (const ii of inner) for (const jj of outer) cell(jj, ii);
      }
    }

    // A recorded animation: every moment can be looked at, so it can be stopped, moved and slowed down. It also plays without a kernel.
    class Animation extends Widget {
      constructor() {
        super();
        this.addClass("ftlc-scene");
        Object.assign(this, { k: 0, speed: 1, playing: !matchMedia("(prefers-reduced-motion: reduce)").matches });
        this.canvas = el("canvas", { className: "ftlc-stage", tabIndex: 0, title: "Click or Space: pause. ← and →: one picture" });
        this.play = el("button", { type: "button", onclick: () => this.toggle() }), this.scrub = el("input", { type: "range", min: 0, step: 1 });
        this.time = el("output"), this.pace = el("button", { type: "button", title: "Speed", onclick: () => { const all = [1, 2, 0.1, 0.25, 0.5]; this.speed = all[(all.indexOf(this.speed) + 1) % all.length], this.pace.textContent = this.speed + "×", this.keep?.(); } }, "1×");
        this.said = el("div", { className: "ftlc-read" });
        this.node.append(this.canvas, el("div", { className: "ftlc-bar" }, this.play, this.scrub, this.time, this.pace), this.said);
        this.canvas.onclick = () => this.toggle();
        this.scrub.oninput = () => { this.set(false), this.draw(Number(this.scrub.value)); };
        this.node.onkeydown = e => {
          const way = { ArrowLeft: -1, ArrowRight: 1 }[e.key];
          if (way) this.set(false), this.draw(this.k + way);
          else if (e.key === " " && e.target.tagName !== "BUTTON") this.toggle();
          else return;
          e.preventDefault(), e.stopPropagation();
        };
        this.sight = new IntersectionObserver(([x]) => { this.visible = x.isIntersecting, this.run(); });
      }
      async renderModel(model) {
        const d = { ...model.data[ANIMATION] }, mine = this.turn = {};
        d.starts = new Uint32Array(bytes(d.starts).buffer);
        d.words = new Uint32Array(await new Response(new Blob([bytes(d.data)]).stream().pipeThrough(new DecompressionStream("deflate"))).arrayBuffer());
        if (this.turn !== mine) return;                                                              // a newer one came meanwhile
        d.floats = new Float32Array(d.words.buffer), d.data = null;
        this.d = d;
        this.scrub.max = d.count - 1;
        this.said.textContent = d.count < d.planned ? `stopped after ${say(d.count / d.rate)} of ${say(d.planned / d.rate)} s` : d.left_out > 1 ? `one picture in ${d.left_out} is kept, because all of them are too large for a notebook` : "";
        this.set(this.playing), this.draw(Math.min(this.k, d.count - 1));                            // goes on at the same moment
      }
      onAfterAttach() { keep(this, ["k", "speed", "playing"]), this.pace.textContent = this.speed + "×", this.set(this.playing), this.draw(this.k), this.sight.observe(this.node); }
      onBeforeDetach() { this.visible = false, this.sight.disconnect(), cancelAnimationFrame(this.next), this.next = 0; }
      set(on) { this.playing = on, this.play.textContent = on ? "❚❚" : "▶", this.play.title = on ? "Pause (Space)" : "Play (Space)", this.keep?.(), this.run(); }
      toggle() { this.set(!this.playing); }
      run() {
        cancelAnimationFrame(this.next), this.next = 0;
        if (!this.playing || !this.visible || !this.d) return;
        let last = performance.now(), part = this.k;
        const tick = now => {
          part += (now - last) / 1000 * this.d.rate * this.speed, last = now;
          if (part >= this.d.count) part = 0;
          if (Math.floor(part) !== this.k) this.draw(Math.floor(part));
          this.next = requestAnimationFrame(tick);
        };
        this.next = requestAnimationFrame(tick);
      }
      draw(k) {
        const { d } = this;
        if (!d || !d.count) return;
        this.k = k = Math.max(0, Math.min(d.count - 1, k));
        this.scrub.value = k, travelled(this.scrub), this.keep?.();
        this.time.textContent = `${(k / d.rate).toFixed(2)} of ${((d.count - 1) / d.rate).toFixed(2)} s`;
        const W = 640, H = d.high, g = sizeCanvas(this.canvas, W, H), [x0, x1, y0, y1] = d.view, sx = W / (x1 - x0), sy = H / (y1 - y0), X = x => (x - x0) * sx, Y = y => (y1 - y) * sy;
        const night = dark(), paper = night ? "#0d1017" : "#fbfcfe", names = [css("--jp-ui-font-color1") || "#222", css("--jp-ui-font-color3") || "#888", paper, ...NAMED[+night]];
        g.fillStyle = paper, g.fillRect(0, 0, W, H), g.lineCap = g.lineJoin = "round";
        const f = d.floats, u = d.words, end = k + 1 < d.count ? d.starts[k + 1] : u.length;
        let discs = 0;
        for (let at = d.starts[k]; at < end; at += 2 + u[at + 1]) discs += u[at] === 1;
        for (let at = d.starts[k]; at < end;) {
          const op = u[at], n = u[at + 1], p = at + 2, stop = p + n;
          at = stop;
          if (op === 10) { this.field(g, new Uint8Array(u.buffer, (p + 2) * 4, u[p] * u[p + 1]), u[p], u[p + 1], W, H); continue; }
          const c = u[p], color = c >>> 31 ? names[c & 0xffffff] : "#" + (c & 0xffffff).toString(16).padStart(6, "0"), see = (c >>> 24 & 127) / 127;
          g.globalAlpha = see, g.fillStyle = g.strokeStyle = color;
          const line = from => { g.beginPath(); for (let q = from; q + 1 < stop; q += 2) q === from ? g.moveTo(X(f[q]), Y(f[q + 1])) : g.lineTo(X(f[q]), Y(f[q + 1])); };
          if (op === 1) {
            const x = X(f[p + 1]), y = Y(f[p + 2]), r = Math.abs(f[p + 3]) * sx;
            if (discs <= 150 && r > 2 && r < 90 && color.length === 7 && color !== paper) {          // a body with light on it and around it; its size stays exact
              const halo = g.createRadialGradient(x, y, r * .9, x, y, r * 2.4 + 6), body = g.createRadialGradient(x - r * .35, y - r * .4, r * .05, x, y, r);
              halo.addColorStop(0, color + (night ? "59" : "38")), halo.addColorStop(.35, color + (night ? "21" : "14")), halo.addColorStop(1, color + "00");
              g.fillStyle = halo, g.beginPath(), g.arc(x, y, r * 2.4 + 6, 0, 7), g.fill();
              body.addColorStop(0, blend(color, 255, .42)), body.addColorStop(.55, color), body.addColorStop(1, blend(color, 0, .14));
              g.fillStyle = body;
            }
            g.beginPath(), g.arc(x, y, r, 0, 7), g.fill();
          }
          else if (op === 2) g.lineWidth = f[p + 4], g.beginPath(), g.arc(X(f[p + 1]), Y(f[p + 2]), Math.abs(f[p + 3]) * sx, 0, 7), g.stroke();
          else if (op === 3) g.fillRect(X(f[p + 1]), Y(f[p + 2] + f[p + 4]), f[p + 3] * sx, f[p + 4] * sy);
          else if (op === 4) g.lineWidth = f[p + 1], line(p + 2), g.stroke();
          else if (op === 5) {
            const w = f[p + 1], ax = X(f[p + 2]), ay = Y(f[p + 3]), bx = X(f[p + 4]), by = Y(f[p + 5]), l = Math.hypot(bx - ax, by - ay);
            if (l < 0.5) continue;
            const ux = (bx - ax) / l, uy = (by - ay) / l, h = Math.min(l, 5 + 2.5 * w), mx = bx - ux * h, my = by - uy * h;
            g.lineWidth = w, g.beginPath(), g.moveTo(ax, ay), g.lineTo(mx, my), g.stroke();
            g.beginPath(), g.moveTo(bx, by), g.lineTo(mx - uy * h / 2, my + ux * h / 2), g.lineTo(mx + uy * h / 2, my - ux * h / 2), g.fill();
          }
          else if (op === 6) line(p + 1), g.closePath(), g.fill();
          else if (op === 7) { const s = f[p + 1], kx = W / 65535, ky = H / 65535; for (let q = p + 2; q < stop; q++) g.fillRect((u[q] & 0xffff) * kx - s / 2, H - (u[q] >>> 16) * ky - s / 2, s, s); }
          else if (op === 8) g.font = `${f[p + 3]}px ${css("--jp-ui-font-family") || "sans-serif"}`, g.textBaseline = "alphabetic", g.fillText(new TextDecoder().decode(new Uint8Array(u.buffer, (p + 5) * 4, u[p + 4])), X(f[p + 1]), Y(f[p + 2]));
          else if (op === 9) {                                                                       // like the tail of a comet: thin and clear at its end
            const w = f[p + 1], m = (stop - p - 2) / 2, parts = Math.min(48, m - 1);
            g.lineCap = "butt";
            for (const [wide, strong] of [[4, night ? .16 : .1], [1, 1]]) for (let part = 0; part < parts; part++) {
              const a = Math.floor(part * (m - 1) / parts), b = Math.floor((part + 1) * (m - 1) / parts), t = (part + 1) / parts;
              g.globalAlpha = see * strong * t ** 1.6, g.lineWidth = w * wide * (.3 + .7 * t), g.beginPath();
              for (let q = a; q <= b; q++) q === a ? g.moveTo(X(f[p + 2 + 2 * q]), Y(f[p + 3 + 2 * q])) : g.lineTo(X(f[p + 2 + 2 * q]), Y(f[p + 3 + 2 * q]));
              g.stroke();
            }
            g.lineCap = "round";
          }
        }
        g.globalAlpha = 1;
      }
      field(g, values, nx, ny, W, H) {
        const table = TABLE, small = this.small ??= document.createElement("canvas"), pixels = new ImageData(nx, ny);
        small.width = nx, small.height = ny;
        for (let j = 0, q = 0; j < ny; j++) for (let i = 0; i < nx; i++, q += 4) { const v = values[(ny - 1 - j) * nx + i], c = table[v]; if (v) pixels.data[q] = c[0], pixels.data[q + 1] = c[1], pixels.data[q + 2] = c[2], pixels.data[q + 3] = 255; }
        small.getContext("2d").putImageData(pixels, 0, 0);
        g.globalAlpha = 1, g.imageSmoothingEnabled = nx > 30, g.drawImage(small, 0, 0, W, H);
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

    const factories = [[SLIDER, Slider], [PLOT, Plot], [STAT, Stat], [FAMILY, Family], [SURFACE, Surface], [ANIMATION, Animation]].map(([mime, Kind]) => ({ safe: true, mimeTypes: [mime], createRenderer: () => new Kind() }));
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
