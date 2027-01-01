// The part of the VS Code extension that talks to the kernel, through Microsoft's Jupyter extension.
const vscode = require("vscode");
const { replay } = require("./replay.js");

const REPLY = "application/vnd.ftlc.reply+json";
const text = new TextDecoder();
let jupyter;

const ours = notebook => {
  const m = notebook?.metadata, spec = m?.metadata?.kernelspec ?? m?.kernelspec ?? m?.custom?.metadata?.kernelspec;
  return notebook?.notebookType === "jupyter-notebook" && /^ftlc/.test(spec?.name ?? "");
};
const notebookOf = document => vscode.workspace.notebookDocuments.find(n => n.getCells().some(c => c.document === document));

// Sends code with a wish to the open kernel: {complete: 7}, {ftlc_trial: true}, ... Returns its reply and the outputs, or null if it cannot be asked now.
async function request(notebook, want, code, token) {
  jupyter ??= await vscode.extensions.getExtension("ms-toolsai.jupyter")?.activate();
  const kernel = await jupyter?.kernels?.getKernel(notebook.uri);
  if (!kernel || kernel.status !== "idle") return null;
  const outputs = [], source = token ? null : new vscode.CancellationTokenSource();
  let reply = null;
  for await (const { items, metadata } of kernel.executeCode(`%ftlc ${JSON.stringify(want)}\n${code}`, token ?? source.token)) {
    const r = items.find(i => i.mime === REPLY);
    if (r) reply = JSON.parse(text.decode(r.data)); else outputs.push({ metadata, items: Object.fromEntries(items.map(i => [i.mime, text.decode(i.data)])) });
  }
  if (reply && !state.get("allowed")) state.update("allowed", true);
  return reply && { reply, outputs };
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
const cellOf = output => { for (const n of vscode.workspace.notebookDocuments) if (ours(n)) for (const c of n.getCells()) if (c.outputs.some(o => o.id === output)) return c; };
const spent = f => `${f.timing_ms.compile ? "compiled + " : ""}ran ${f.timing_ms.total.toFixed(0)} ms`;

function work(cell) {
  const key = cell.document.uri.toString();
  if (!busy.has(key)) busy.set(key, { cell, key, outputs: drawn(cell).map(o => o.id), runs: 0, edits: Promise.resolve() });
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

async function settle(w) {                // for real now
  w.over = true;
  await w.edits, await w.running;
  const d = w.cell.document, editor = w.wrote && vscode.window.visibleTextEditors.find(e => e.document === d);
  if (editor) {                           // what is typed next is another step of undo
    const start = new vscode.Range(d.positionAt(0), d.positionAt(1));
    await editor.edit(b => b.replace(start, d.getText(start)), { undoStopBefore: false, undoStopAfter: true });
  }
  busy.delete(w.key);
  await vscode.commands.executeCommand("notebook.cell.execute", { ranges: [{ start: w.cell.index, end: w.cell.index + 1 }], document: w.cell.notebook.uri });
}

let messages, state;
const first = cell => drawn(cell).find(o => !o.items.some(i => /slider/.test(i.mime)));
// Tells the first picture of a cell the code, so that it can offer its numbers.
const invite = (cell, editor) => first(cell) && messages.postMessage({ type: "code", output: first(cell).id, code: cell.document.getText(), allowed: !!state.get("allowed") }, editor);

async function hear({ editor, message: m }) {
  const cell = cellOf(m.output);
  if (!cell) return;
  if (m.type === "shown") {
    if (first(cell)?.id === m.output) await invite(cell, editor);
    return;
  }
  if (m.type === "allow") {
    await request(cell.notebook, { inputs: {}, cell_id: cell.document.uri.toString() }, "").catch(() => state.update("allowed", false));
    for (const c of cell.notebook.getCells()) await invite(c, editor);
    return;
  }
  const w = work(cell);
  if (m.type === "drag") {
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
// A word that is always there: the icons above a cell have none, and show up only under the mouse.
const button = { onDidChangeCellStatusBarItems: changed.event, provideCellStatusBarItems(cell) {
  if (!ours(cell.notebook) || cell.kind !== vscode.NotebookCellKind.Code || cell.document.languageId === "python" || !cell.document.getText().trim()) return [];
  const item = new vscode.NotebookCellStatusBarItem("$(history) Replay", vscode.NotebookCellStatusBarAlignment.Right);
  return Object.assign(item, { tooltip: "Go through the steps of this cell, with the values beside the code", command: { title: "Replay", command: "ftlc.replay", arguments: [cell] } });
} };

exports.activate = context => {
  state = context.globalState;
  const cells = [{ notebookType: "jupyter-notebook", language: "cpp" }, { notebookType: "jupyter-notebook", language: "c++" }];
  messages = vscode.notebooks.createRendererMessaging("ftlc-kernel");
  const mark = () => vscode.commands.executeCommand("setContext", "ftlc.ours", ours(vscode.window.activeNotebookEditor?.notebook));
  mark(), replay(context, request, ours), vscode.workspace.notebookDocuments.forEach(greet);
  context.subscriptions.push(vscode.languages.registerCompletionItemProvider(cells, { provideCompletionItems: complete }, ".", ">"),
    vscode.window.onDidChangeActiveNotebookEditor(mark), vscode.workspace.onDidChangeNotebookDocument(e => { mark(), greet(e.notebook); }),
    vscode.workspace.onDidOpenNotebookDocument(greet), vscode.notebooks.registerNotebookCellStatusBarItemProvider("jupyter-notebook", button), changed,
    messages.onDidReceiveMessage(e => hear(e).catch(x => console.warn("ftlc-kernel:", x))));
};
