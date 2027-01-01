// Live: a cell runs while it is written, and then the cells that use what it defines. The notebook remembers that it is on (ftlc_live, as in JupyterLab).
// An extension cannot put outputs into a cell. So the kernel runs the cell once and keeps its outputs, and then VS Code's own run of the
// cell shows them, without running it again. What a half-written cell has to say stands below it, and its last good output stays.
const vscode = require("vscode");

const PAUSE = 150;                        // ms without a key before the cell runs
const LIMIT = 5;                          // seconds after which a run nobody asked for is stopped

exports.live = (context, { request, ask, ours, note, spent, held }) => {
  const key = cell => cell.document.uri.toString(), rest = ms => new Promise(f => setTimeout(f, ms));
  const on = notebook => ours(notebook) && !!notebook.metadata?.metadata?.ftlc_live;
  const all = new WeakMap();              // notebook -> { todo, done, typed, timer, busy, seen }
  const of = notebook => all.get(notebook) ?? (all.set(notebook, { todo: new Set(), done: new Set(), typed: null, timer: 0, busy: false, seen: new Map() }), all.get(notebook));
  const showing = new Map();              // uri of a cell that VS Code runs only to show its outputs -> called at the end

  async function show(cell) {
    const { notebook } = cell, id = key(cell);
    if (!await ask(notebook, { show: true }, "", () => !notebook.isClosed)) return;
    const over = new Promise(f => showing.set(id, f));
    try {
      await vscode.commands.executeCommand("notebook.cell.execute", { ranges: [{ start: cell.index, end: cell.index + 1 }], document: notebook.uri });
      await Promise.race([over, rest(3000)]);
    } finally { showing.delete(id); }
  }

  // A kernel before 0.5.0 cannot keep outputs. It would run each change twice.
  const fit = new WeakSet();
  function able(notebook, r) {
    if (r.reply.behind) return fit.add(notebook);
    vscode.window.showInformationMessage("Live needs ftlc-kernel 0.5.0 or later. Run `pip install -U ftlc-kernel` and restart the kernel.");
    of(notebook).todo.clear();
    return turn(false, notebook), false;
  }

  // One run at a time, in the order of the notebook. A cell runs once for each change, so circles end.
  async function drain(notebook) {
    const s = of(notebook);
    if (s.busy) return;
    s.busy = true;
    try {
      while (s.todo.size && on(notebook) && !notebook.isClosed) {
        if (held(notebook)) { await rest(50); continue; }
        const cell = notebook.getCells().find(c => s.todo.has(key(c)));
        if (!cell) { s.todo.clear(); break; }
        const id = key(cell), source = cell.document.getText();
        if (cell.kind !== vscode.NotebookCellKind.Code || cell.document.languageId === "python" || /^\s*%(?!%)/.test(source)) { s.todo.delete(id); continue; }      // %reset and the like only when asked for
        if (!fit.has(notebook)) {
          const r = await request(notebook, { behind: true }, "");
          if (r === null) { await rest(20); continue; }
          if (r && !able(notebook, r)) break;
        }
        const r = await request(notebook, { ftlc_auto: true, ftlc_limit: LIMIT, cell_id: id }, source);
        if (r === null) { await rest(20); continue; }
        s.todo.delete(id), s.done.add(id);
        if (!r) { s.todo.clear(), note(cell, "Live begins after the first run of a cell, which starts the kernel"); break; }
        const f = r.reply.ftlc, stale = () => { for (const other of f?.stale ?? []) if (!s.done.has(other)) s.todo.add(other); };
        if (cell.index < 0 || cell.document.getText() !== source) { stale(); continue; }           // more was typed; that runs next
        if (r.reply.status === "ok") {
          await show(cell);
          note(cell, !f ? "" : f.held ? `not kept: ${f.held}. Shift+Enter keeps it` : spent(f));
          stale();
        } else {
          const half = s.typed === id && ["compile_error", "incomplete"].includes(f?.status);
          if (!half) await show(cell);
          note(cell, r.reply.ename === "IncompleteCode" ? "" : r.reply.ename === "Interrupted" ? `stopped after ${LIMIT} s` : r.reply.evalue?.split("\n")[0] ?? "");
        }
      }
    } catch (e) { console.warn("ftlc-kernel:", e); }                                               // the kernel went away
    finally { s.busy = false; }
  }

  // After a run the user asked for, the cells that use what it defined follow.
  async function follow(cell) {
    const { notebook } = cell, r = await ask(notebook, { behind: true }, "", () => on(notebook) && !notebook.isClosed).catch(() => null);
    if (!r?.reply.behind?.length) return;
    const s = of(notebook);
    s.done = new Set([key(cell)]), r.reply.behind.forEach(id => s.todo.add(id));
    drain(notebook);
  }

  function typed(cell) {
    const { notebook } = cell, s = of(notebook), id = key(cell);
    clearTimeout(s.timer);
    s.timer = setTimeout(() => {
      if (!on(notebook) || s.seen.get(id) === cell.document.getText()) return;
      s.seen.set(id, cell.document.getText());
      s.typed = id, s.done.clear(), s.todo.add(id);
      drain(notebook);
    }, PAUSE);
  }

  async function turn(want, notebook = vscode.window.activeNotebookEditor?.notebook) {
    if (!ours(notebook)) return;
    const edit = new vscode.WorkspaceEdit(), { metadata } = notebook;
    edit.set(notebook.uri, [vscode.NotebookEdit.updateNotebookMetadata({ ...metadata, metadata: { ...metadata.metadata, ftlc_live: want } })]);
    await vscode.workspace.applyEdit(edit);
    tell();
    // VS Code asks now whether we may use the kernel, and not while somebody types. What was defined before is not news.
    if (want) await request(notebook, { behind: true }, "").then(r => r && able(notebook, r), () => turn(false));
    else of(notebook).todo.clear(), notebook.getCells().forEach(c => note(c, ""));
  }
  const tell = () => vscode.commands.executeCommand("setContext", "ftlc.live", on(vscode.window.activeNotebookEditor?.notebook));
  tell();

  context.subscriptions.push(vscode.commands.registerCommand("ftlc.live.on", () => turn(true)), vscode.commands.registerCommand("ftlc.live.off", () => turn(false)),
    vscode.window.onDidChangeActiveNotebookEditor(tell),
    vscode.workspace.onDidChangeTextDocument(({ document, contentChanges }) => {
      if (!contentChanges.length || document.uri.scheme !== "vscode-notebook-cell" || vscode.window.activeTextEditor?.document !== document) return;       // a file that changed on the disk runs nothing
      const cell = vscode.workspace.notebookDocuments.filter(on).flatMap(n => n.getCells()).find(c => c.document === document);
      if (cell && !held(cell.notebook)) typed(cell);
    }),
    vscode.workspace.onDidChangeNotebookDocument(({ notebook, metadata, cellChanges }) => {
      if (metadata) tell();
      for (const { cell, executionSummary: e } of cellChanges) {
        if (!e) continue;
        const end = showing.get(key(cell));
        if (end) { if (e.success !== undefined) end(); continue; }
        if (!on(notebook)) continue;
        const s = of(notebook);
        clearTimeout(s.timer), s.typed = null, s.todo.delete(key(cell)), s.seen.set(key(cell), cell.document.getText()), note(cell, "");
        if (e.success !== undefined) follow(cell);
      }
    }));
  return { settled: document => { const n = vscode.workspace.notebookDocuments.find(n => n.getCells().some(c => c.document === document)); if (n) of(n).seen.set(document.uri.toString(), document.getText()); } };
};
