// Replay: a cell runs once more as a trial with every change of a variable written down. The player in the bottom panel (player.js) goes
// through these steps, and the values stand beside the lines of the code.
const vscode = require("vscode");

const LIMIT = 5;                          // seconds after which the run is stopped
const PAUSE = 400;                        // ms without a key before a changed cell is replayed again

exports.replay = (context, request, ours) => {
  let now = null;                         // { cell, line, tags, timer }
  let view = null, ready, loud;
  const wait = () => { ready = new Promise(f => { loud = f; }); };                                // until the player listens
  wait();
  const orange = new vscode.ThemeColor("charts.orange"), dim = new vscode.ThemeColor("descriptionForeground");
  const here = vscode.window.createTextEditorDecorationType({ isWholeLine: true, backgroundColor: "#f57c0022", borderColor: "#f57c00", borderStyle: "solid", borderWidth: "0 0 0 3px", overviewRulerColor: orange });
  const values = vscode.window.createTextEditorDecorationType({ rangeBehavior: vscode.DecorationRangeBehavior.ClosedClosed });

  function paint() {
    for (const e of vscode.window.visibleTextEditors) {
      if (e.document.uri.scheme !== "vscode-notebook-cell") continue;
      const mine = now && e.document === now.cell.document, d = e.document;
      e.setDecorations(here, mine && now.line && now.line <= d.lineCount ? [d.lineAt(now.line - 1).range] : []);
      e.setDecorations(values, mine ? (now.tags ?? []).filter(t => t.line <= d.lineCount).map(({ line, text, fresh }) => {
        const end = d.lineAt(line - 1).range.end, short = text.length > 90 ? text.slice(0, 89) + "…" : text;
        return { range: new vscode.Range(end, end), renderOptions: { after: { contentText: short.replace(/ /g, "\u00a0"), margin: "0 0 0 2.5em", color: fresh ? new vscode.ThemeColor("foreground") : dim, fontWeight: fresh ? "700" : "400" } } };
      }) : []);
    }
  }

  function end() {
    clearTimeout(now?.timer), now = null, paint();
    view?.webview.postMessage({ type: "empty" });
  }

  async function record(fresh) {
    const mine = now, { cell } = mine, code = cell.document.getText();
    let r = null;
    for (let k = 0; !r && k < 40; k++) {                                                          // the kernel may be busy for a moment
      r = await request(cell.notebook, { ftlc_replay: true, ftlc_limit: LIMIT, cell_id: cell.document.uri.toString() }, code);
      if (!r) await new Promise(f => setTimeout(f, 100));
    }
    if (now !== mine) return;
    if (!r) return fresh ? (end(), vscode.window.showInformationMessage("Replay needs a running kernel that is not busy. Run a cell first.")) : undefined;
    if (r.reply.status !== "ok") {
      if (fresh) end(), vscode.window.showInformationMessage(`Replay: ${r.reply.evalue}`);
      else view?.webview.postMessage({ type: "trouble", text: r.reply.evalue });
      return;
    }
    if (fresh) await vscode.commands.executeCommand("ftlc.player.focus");                         // later the hands are on the code
    await ready;
    if (now === mine) view?.webview.postMessage({ type: "load", run: r.reply.ftlc, fresh });
  }

  async function start(cell) {
    cell ??= vscode.window.activeNotebookEditor?.notebook.cellAt(vscode.window.activeNotebookEditor.selection.start);
    if (!cell || !ours(cell.notebook)) return;
    clearTimeout(now?.timer), now = { cell }, paint();
    await record(true);
  }

  context.subscriptions.push(here, values, vscode.commands.registerCommand("ftlc.replay", start),
    vscode.window.registerWebviewViewProvider("ftlc.player", {
      resolveWebviewView(v) {
        view = v;
        const { webview } = v, file = name => webview.asWebviewUri(vscode.Uri.joinPath(context.extensionUri, name));
        webview.options = { enableScripts: true, localResourceRoots: [context.extensionUri] };
        webview.onDidReceiveMessage(m => {
          if (m.type === "ready") loud();
          else if (m.type === "mark" && now) now.line = m.line, now.tags = m.tags, paint();
          else if (m.type === "close") end(), vscode.commands.executeCommand("workbench.action.closePanel");
        });
        v.onDidDispose(() => { view = null, wait(), end(); });
        webview.html = `<!DOCTYPE html><html><head><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src ${webview.cspSource}; style-src 'unsafe-inline'; font-src ${webview.cspSource}"></head>
          <body><script type="module" src="${file("player.js")}"></script></body></html>`;
      },
    }, { webviewOptions: { retainContextWhenHidden: true } }),
    vscode.window.onDidChangeVisibleTextEditors(paint),
    vscode.workspace.onDidChangeTextDocument(({ document, contentChanges }) => {
      if (!now || document !== now.cell.document || !contentChanges.length) return;
      clearTimeout(now.timer), now.timer = setTimeout(() => record(false).catch(e => console.warn("ftlc-kernel:", e)), PAUSE);
    }),
    vscode.workspace.onDidCloseNotebookDocument(n => { if (now?.cell.notebook === n) end(); }),
    vscode.workspace.onDidChangeNotebookDocument(e => { if (now && e.contentChanges.some(c => c.removedCells.includes(now.cell))) end(); }));
};
