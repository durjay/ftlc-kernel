// The part of the VS Code extension that talks to the kernel, through Microsoft's Jupyter extension.
const vscode = require("vscode");
const { replay } = require("./replay.js");
const { live } = require("./live.js");

const REPLY = "application/vnd.ftlc.reply+json", DRAFT = "application/vnd.ftlc.draft+json";
const text = new TextDecoder();
let jupyter, asking = 0, asked = 0;        // requests of ours on their way; when the last one ended

const ours = notebook => {
  const m = notebook?.metadata, spec = m?.metadata?.kernelspec ?? m?.kernelspec ?? m?.custom?.metadata?.kernelspec;
  return notebook?.notebookType === "jupyter-notebook" && /^ftlc/.test(spec?.name ?? "");
};
const notebookOf = document => vscode.workspace.notebookDocuments.find(n => n.getCells().some(c => c.document === document));

// Sends code with a wish to the open kernel: {complete: 7}, {ftlc_trial: true}, ... Returns its reply and the outputs; null if it is busy, undefined if there is none.
async function request(notebook, want, code, token, onDraft) {
  jupyter ??= await vscode.extensions.getExtension("ms-toolsai.jupyter")?.activate();
  const kernel = await jupyter?.kernels?.getKernel(notebook.uri);
  if (!kernel) return;
  if (kernel.status !== "idle") return null;
  const outputs = [], source = token ? null : new vscode.CancellationTokenSource();
  let reply = null;
  asking++;
  try { for await (const { items, metadata } of kernel.executeCode(`%ftlc ${JSON.stringify(want)}\n${code}`, token ?? source.token)) {
    const r = items.find(i => i.mime === REPLY), draft = items.find(i => i.mime === DRAFT);
    if (draft) onDraft?.(JSON.parse(text.decode(draft.data)).pictures);
    else if (r) reply = JSON.parse(text.decode(r.data)); else outputs.push({ metadata, items: Object.fromEntries(items.map(i => [i.mime, text.decode(i.data)])) });
  } } finally { asking--, asked = Date.now(); }
  if (reply && !state.get("allowed")) state.update("allowed", true), vscode.workspace.notebookDocuments.filter(ours).flatMap(n => n.getCells()).forEach(c => invite(c));
  if (reply) listen(notebook, kernel);
  return reply && { reply, outputs };
}

// The same, but waits while the kernel is busy, as long as the answer is still wanted.
async function ask(notebook, want, code, wanted, onDraft) {
  while (wanted()) {
    const r = await request(notebook, want, code, undefined, onDraft);
    if (r !== null) return r;
    await new Promise(f => setTimeout(f, 20));
  }
}

const chars = (s, at) => [...s.slice(0, at)].length, units = (s, at) => [...s].slice(0, at).join("").length;       // Python counts characters, JavaScript UTF-16 units

async function complete(document, position, token, context) {
  const notebook = notebookOf(document);
  // The first request makes VS Code ask whether this extension may use the kernel. That must not pop up while somebody types a word.
  if (!ours(notebook) || !state.get("allowed") && context.triggerKind !== vscode.CompletionTriggerKind.TriggerCharacter) return;
  const code = document.getText(), at = document.offsetAt(position);
  if (code[at - 1] === ">" && code[at - 2] !== "-") return;
  const r = await request(notebook, { complete: chars(code, at) }, code, token).catch(() => null);
  if (!r || token.isCancellationRequested) return;
  const range = new vscode.Range(document.positionAt(units(code, r.reply.cursor_start)), document.positionAt(units(code, r.reply.cursor_end)));
  return r.reply.matches.map((m, k) => Object.assign(new vscode.CompletionItem(m, vscode.CompletionItemKind.Field), { range, sortText: String(k).padStart(4, "0") }));
}

// ---- dragging numbers and moving sliders
const OURS = /^application\/vnd\.ftlc\./;
const busy = new Map();                   // uri of a cell -> what is going on with it: { dirty, running, runs, inputs, text, over }
const drawn = cell => cell.outputs.filter(o => o.items.some(i => OURS.test(i.mime)));
const nameOf = output => output.metadata?.transient?.ftlc ?? output.id;                          // see renderer.js
const cellOf = output => { for (const n of vscode.workspace.notebookDocuments) if (ours(n)) for (const c of n.getCells()) if (c.outputs.some(o => nameOf(o) === output)) return c; };
const spent = f => `${f.timing_ms.compile ? "compiled + " : ""}ran ${f.timing_ms.total.toFixed(0)} ms`;

function work(cell) {
  const key = cell.document.uri.toString();
  if (!busy.has(key)) busy.set(key, { cell, key, outputs: drawn(cell).map(nameOf), runs: 0, edits: Promise.resolve() });
  return busy.get(key);
}

// One trial at a time, always of the newest state. A trial changes nothing in the session.
async function pump(w, editor, from) {
  if (w.running) return w.running;
  return w.running = (async () => {
    while (w.dirty) {
      w.dirty = false;
      const r = await request(w.cell.notebook, { ftlc_trial: true, cell_id: w.key, ...(w.inputs && { ftlc_inputs: w.inputs }) }, w.cell.document.getText());
      if (!r) { if (!w.over) w.dirty = true; await new Promise(f => setTimeout(f, 30)); continue; }      // the kernel is busy
      w.runs++;
      const good = r.reply.status === "ok", pictures = r.outputs.filter(o => Object.keys(o.items).some(k => OURS.test(k)));
      const values = r.outputs.filter(o => !pictures.includes(o)).map(o => o.items["text/plain"] ?? o.items["application/vnd.code.notebook.stdout"] ?? "").join(" ").trim().slice(0, 80);
      const note = good ? `${values && w.inputs ? `→ ${values}   ` : ""}${spent(r.reply.ftlc)} · ${w.runs} run${w.runs > 1 ? "s" : ""}` : r.reply.evalue?.split("\n")[0] ?? "stopped";
      if (!w.back) messages.postMessage({ type: "draft", from, note, outputs: good ? pictures.slice(0, w.outputs.length).map((o, k) => ({ output: w.outputs[k], data: o.items })) : [] }, editor);
    }
  })().catch(e => console.warn("ftlc-kernel:", e)).finally(() => { w.running = null; });
}

// The dragged text goes into the code at once. All of one drag is one step of undo.
async function write(w, { from, old, text }) {
  const d = w.cell.document, range = new vscode.Range(d.positionAt(from), d.positionAt(from + old.length));
  if (d.getText(range) !== old) return false;                                                     // somebody else changed it
  const editor = vscode.window.visibleTextEditors.find(e => e.document === d), first = !w.wrote;
  w.wrote = true;
  if (editor) return editor.edit(b => b.replace(range, text), { undoStopBefore: first, undoStopAfter: false });
  const edit = new vscode.WorkspaceEdit();
  edit.replace(d.uri, range, text);
  return vscode.workspace.applyEdit(edit);
}

const draft = (w, editor, from, note, outputs) => messages.postMessage({ type: "draft", from, note, outputs: outputs.slice(0, w.outputs.length).map((o, k) => ({ output: w.outputs[k], data: o.items })) }, editor);
const ourOwn = r => r.outputs.filter(o => Object.keys(o.items).some(k => OURS.test(k)));
const put = (code, { from, old, text }) => code.slice(0, from) + text + code.slice(from + old.length);
const glued = (code, from, text) => (text[0] === "-" && /[-+]/.test(code[from - 1] ?? "") ? " " : "") + text;      // never turn x-1 into x--1

// The number of a stat() is pulled: the kernel looks for the input that gives it, and then the cell is shown with that.
async function aim(w, editor, from) {
  if (w.running) return w.running;
  return w.running = (async () => {
    while (w.target !== undefined && !w.back) {
      const target = w.target, { notebook } = w.cell, wanted = () => !w.back;
      w.target = undefined;
      const r = await ask(notebook, { ftlc_seek: { target, which: w.which }, cell_id: w.key }, w.source, wanted);
      if (!r || w.back) return;
      const f = r.reply.ftlc;
      if (r.reply.status !== "ok") { w.found = null, draft(w, editor, from, r.reply.evalue?.split("\n")[0] ?? "stopped", []); continue; }
      const at = f.input === undefined && units(w.source, f.from);
      w.found = f.input === undefined ? { from: at, old: w.source.slice(at, units(w.source, f.to)), text: glued(w.source, at, f.text) } : { inputs: { [f.input]: Number(f.text) } };
      const t = await ask(notebook, { ftlc_trial: true, cell_id: w.key, ...(w.found.inputs && { ftlc_inputs: w.found.inputs }) }, w.found.inputs ? w.source : put(w.source, w.found), wanted);
      if (!t || w.back) return;
      draft(w, editor, from, `${f.input ?? f.name} = ${f.text}${f.reached ? "" : ", the closest found"} · ${f.runs + 1} runs`, t.reply.status === "ok" ? ourOwn(t) : []);
    }
  })().catch(e => console.warn("ftlc-kernel:", e)).finally(() => { w.running = null; });
}

async function aimed(w, editor, from) {
  await w.running;
  const { found, cell } = w, code = cell.document.getText();
  if (w.back || !found || code !== w.source) {                                                    // as it was
    draft(w, editor, from, "", drawn(cell).map(o => ({ items: Object.fromEntries(o.items.map(i => [i.mime, text.decode(i.data)])) })));
    return void busy.delete(w.key);
  }
  if (found.inputs) await ask(cell.notebook, { inputs: found.inputs, cell_id: w.key }, "", () => true);
  else await write(w, found);
  await settle(w);
}

// A cell runs for a whole range of values of one of its numbers.
const ranges = new Map();                 // uri of a cell -> { output, editor, turn }
async function tryRange(cell, editor, { output, turn, from, to, lo, hi }) {
  const key = cell.document.uri.toString(), code = cell.document.getText(), mine = { output, editor, turn };
  let drawn = false;
  ranges.set(key, mine);
  const good = () => ranges.get(key) === mine, tell = m => { if (good()) messages.postMessage({ type: "range", output, turn, ...m }, editor); };
  const r = await ask(cell.notebook, { ftlc_sweep: { from: chars(code, from), to: chars(code, to), ...(lo !== undefined && { lo, hi }) }, cell_id: key }, code, good, pictures => { drawn = true, tell({ pictures }); });
  if (good()) tell(!r ? { trouble: "Run the cell first: that starts the kernel" } : r.reply.status === "ok" ? drawn ? { done: r.reply.ftlc } : { trouble: "This needs ftlc-kernel 0.5.0 or later: pip install -U ftlc-kernel" } : { trouble: r.reply.evalue?.split("\n")[0] ?? "stopped" });
}
function closeRange(document) {           // its places are wrong once the code has changed
  const key = document.uri.toString(), r = ranges.get(key);
  if (r) ranges.delete(key), messages.postMessage({ type: "range-over", output: r.output }, r.editor);
}

async function settle(w) {                // for real now
  w.over = true;
  await w.edits, await w.running;
  const d = w.cell.document, editor = w.wrote && vscode.window.visibleTextEditors.find(e => e.document === d);
  if (editor) {                           // what is typed next is another step of undo
    const start = new vscode.Range(d.positionAt(0), d.positionAt(1));
    await editor.edit(b => b.replace(start, d.getText(start)), { undoStopBefore: false, undoStopAfter: true });
  }
  busy.delete(w.key), alive.settled(d);
  await vscode.commands.executeCommand("notebook.cell.execute", { ranges: [{ start: w.cell.index, end: w.cell.index + 1 }], document: w.cell.notebook.uri });
}

let messages, state, alive;
const first = cell => drawn(cell).find(o => !o.items.some(i => /slider/.test(i.mime)));
// The handles below a cell follow its code, and come again with new outputs.
const later = new Map();
function refresh(cell) {
  const key = cell.document.uri.toString();
  clearTimeout(later.get(key));
  later.set(key, setTimeout(() => { later.delete(key); if (cell.index >= 0 && !busy.has(key)) invite(cell); }, 100));
}
// Tells the first picture of a cell the code, so that it can offer its numbers.
const invite = (cell, editor) => first(cell) && messages.postMessage({ type: "code", output: nameOf(first(cell)), code: cell.document.getText(), allowed: !!state.get("allowed") }, editor);

async function hear({ editor, message: m }) {
  const cell = cellOf(m.output);
  if (!cell) return;
  if (m.type === "shown") {
    if (first(cell) && nameOf(first(cell)) === m.output) await invite(cell, editor);
    return;
  }
  if (m.type === "allow") {
    await request(cell.notebook, { inputs: {}, cell_id: cell.document.uri.toString() }, "").catch(() => state.update("allowed", false));
    for (const c of cell.notebook.getCells()) await invite(c, editor);
    return;
  }
  if (m.type === "range") return tryRange(cell, editor, m);
  if (m.type === "range-over") return void ranges.delete(cell.document.uri.toString());
  const w = work(cell);
  if (m.type === "aim") {
    w.source ??= cell.document.getText(), w.target = m.target, w.which = m.which, aim(w, editor, m.output);
  } else if (m.type === "aimed") {
    w.back = m.back;
    await aimed(w, editor, m.output);
  } else if (m.type === "pick") {
    ranges.delete(w.key);
    await write(w, { from: m.from, old: m.old, text: glued(cell.document.getText(), m.from, m.text) });
    await settle(w);
  } else if (m.type === "drag") {
    w.edits = w.edits.then(() => write(w, m)).then(good => { if (good) w.dirty = true, pump(w, editor, m.output); });
  } else if (m.type === "drop") {
    if (m.back) w.back = true;
    if (m.moved || w.wrote) await settle(w); else busy.delete(w.key);
  } else if (m.type === "slide") {
    w.inputs = { ...w.inputs, ...m.inputs };
    if (!m.keep) return void (w.dirty = true, pump(w, editor, m.output));
    await w.running;
    await request(cell.notebook, { inputs: w.inputs, cell_id: w.key }, "");
    await settle(w);
  }
}

// ---- an agent in the notebook (ftlc_kernel/attach.py)
// No extension hears what others get from the kernel. But if it was busy and neither a cell nor we have asked it, an agent did, and may have
// suggested a cell. It comes below the current one and waits for its reader.
const heard = new WeakSet(), ranAt = new WeakMap();
function listen(notebook, kernel) {
  if (heard.has(kernel)) return;
  heard.add(kernel);
  kernel.onDidChangeStatus(status => {
    if (status === "idle" && !asking && Date.now() - asked > 250 && Date.now() - (ranAt.get(notebook) ?? 0) > 250 && !notebook.isClosed) take(notebook).catch(e => console.warn("ftlc-kernel:", e));
  });
}
async function take(notebook) {
  const r = await ask(notebook, { take: true }, "", () => !notebook.isClosed), codes = r?.reply.cells ?? [];
  if (!codes.length) return;
  const editor = vscode.window.visibleNotebookEditors.find(e => e.notebook === notebook), at = Math.min(editor ? editor.selection.end : notebook.cellCount, notebook.cellCount);
  const edit = new vscode.WorkspaceEdit();
  edit.set(notebook.uri, [vscode.NotebookEdit.insertCells(at, codes.map(code => new vscode.NotebookCellData(vscode.NotebookCellKind.Code, code, "c++")))]);
  await vscode.workspace.applyEdit(edit);
  editor?.revealRange(new vscode.NotebookRange(at, at + codes.length), vscode.NotebookEditorRevealType.InCenterIfOutsideViewport);
}

// ---- a new notebook
// VS Code gives it a Python cell before anyone can choose a kernel, and a Python cell never runs in ours: nothing happens, without a word.
// So cells that have not run become C++ when our kernel is chosen, and Python again if another one is chosen instead.
const seen = new WeakMap();               // notebook -> the cells made C++, while our kernel is chosen
async function speak(cell, language) {
  try { return void await vscode.languages.setTextDocumentLanguage(cell.document, language); } catch { /* an id that no extension has registered */ }
  const data = new vscode.NotebookCellData(cell.kind, cell.document.getText(), language), edit = new vscode.WorkspaceEdit();
  data.metadata = cell.metadata;
  edit.set(cell.notebook.uri, [vscode.NotebookEdit.replaceCells(new vscode.NotebookRange(cell.index, cell.index + 1), [data])]);
  await vscode.workspace.applyEdit(edit);
}
async function greet(notebook) {
  const mine = ours(notebook), before = seen.get(notebook);
  if (mine === !!before) return;
  if (mine) seen.set(notebook, []); else seen.delete(notebook);
  const fresh = c => c.kind === vscode.NotebookCellKind.Code && !c.outputs.length && !c.executionSummary?.executionOrder;
  const wrong = notebook.getCells().filter(c => fresh(c) && (mine ? c.document.languageId === "python" : before.includes(c.index) && c.document.languageId === "c++"));
  const places = wrong.map(c => c.index);                                                           // a replaced cell has none
  if (mine) seen.set(notebook, places);
  for (const k of places) await speak(notebook.cellAt(k), mine ? "c++" : "python");
  changed.fire();
  // A replaced cell would not take the first click. The cursor goes into it, ready to write.
  const editor = vscode.window.activeNotebookEditor;
  if (mine && editor?.notebook === notebook && places.includes(editor.selection.start)) await vscode.commands.executeCommand("notebook.cell.edit");
}

const changed = new vscode.EventEmitter();
const notes = new Map();                  // uri of a cell -> what Live says about it
const note = (cell, text) => { const key = cell.document.uri.toString(); if (text === (notes.get(key) ?? "")) return; text ? notes.set(key, text) : notes.delete(key), changed.fire(); };
// A word that is always there: the icons above a cell have none, and show up only under the mouse.
const button = { onDidChangeCellStatusBarItems: changed.event, provideCellStatusBarItems(cell) {
  if (!ours(cell.notebook) || cell.kind !== vscode.NotebookCellKind.Code || cell.document.languageId === "python" || !cell.document.getText().trim()) return [];
  const item = new vscode.NotebookCellStatusBarItem("$(history) Replay", vscode.NotebookCellStatusBarAlignment.Right);
  const said = notes.get(cell.document.uri.toString()), left = said && new vscode.NotebookCellStatusBarItem(said.length > 90 ? said.slice(0, 89) + "…" : said, vscode.NotebookCellStatusBarAlignment.Left);
  if (left) left.tooltip = said;
  return [left, Object.assign(item, { tooltip: "Go through the steps of this cell, with the values beside the code", command: { title: "Replay", command: "ftlc.replay", arguments: [cell] } })].filter(Boolean);
} };

exports.activate = context => {
  state = context.globalState;
  const cells = [{ notebookType: "jupyter-notebook", language: "cpp" }, { notebookType: "jupyter-notebook", language: "c++" }];
  messages = vscode.notebooks.createRendererMessaging("ftlc-kernel");
  const mark = () => vscode.commands.executeCommand("setContext", "ftlc.ours", ours(vscode.window.activeNotebookEditor?.notebook));
  mark(), replay(context, request, ours), alive = live(context, { request, ask, ours, note, spent, held: notebook => [...busy.values()].some(w => w.cell.notebook === notebook) }), vscode.workspace.notebookDocuments.forEach(greet);
  context.subscriptions.push(vscode.languages.registerCompletionItemProvider(cells, { provideCompletionItems: complete }, ".", ">"),
    vscode.window.onDidChangeActiveNotebookEditor(mark), vscode.workspace.onDidChangeNotebookDocument(e => { mark(), greet(e.notebook); }),
    vscode.workspace.onDidOpenNotebookDocument(greet), vscode.notebooks.registerNotebookCellStatusBarItemProvider("jupyter-notebook", button), changed,
    vscode.workspace.onDidChangeTextDocument(({ document, contentChanges }) => { 
      if (!contentChanges.length || document.uri.scheme !== "vscode-notebook-cell") return;
      closeRange(document);
      const cell = vscode.workspace.notebookDocuments.filter(ours).flatMap(n => n.getCells()).find(c => c.document === document);
      if (cell && drawn(cell).length) refresh(cell);
    }),
    vscode.workspace.onDidChangeNotebookDocument(({ notebook, cellChanges }) => {
      if (!ours(notebook) || !cellChanges.some(c => c.executionSummary)) return;
      const first = !ranAt.has(notebook);
      ranAt.set(notebook, Date.now());
      if (first && state.get("allowed")) take(notebook).catch(() => {});      // and from now on it is heard
    }),
    vscode.workspace.onDidChangeNotebookDocument(({ notebook, cellChanges }) => { if (ours(notebook)) for (const c of cellChanges) if (c.outputs && drawn(c.cell).length) refresh(c.cell); }),
    messages.onDidReceiveMessage(e => hear(e).catch(x => console.warn("ftlc-kernel:", x))));
};
