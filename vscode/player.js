// Replay in the bottom panel: the player of JupyterLab. The values beside the code are drawn by extension.js.
import { STYLE, Steps, el } from "./views.js";
import { COLORS } from "./colors.js";

const vscode = acquireVsCodeApi();
document.head.append(el("style", { textContent: COLORS + STYLE + `
  body { padding: 6px 12px 10px; } .ftlc-replay { border: 0; padding: 0; background: none; } .ftlc-replay .ftlc-vars { max-height: none; }
  .ftlc-empty { color: var(--vscode-descriptionForeground); font: var(--vscode-font-size) var(--vscode-font-family); }` }));
const empty = el("p", { className: "ftlc-empty", textContent: "Choose Replay above a C++ or Python cell. It runs once more, without changing anything, and then you can go through its steps, forwards and backwards." });
document.body.append(empty);

let steps = null;
class Player extends Steps {
  mark(line, tags) { vscode.postMessage({ type: "mark", line, tags }); }
  close() { super.close(), vscode.postMessage({ type: "close" }); }
}
addEventListener("message", ({ data: m }) => {
  if (m.type === "load") {
    if (m.fresh || !steps) steps?.stop(), steps = new Player(), document.body.replaceChildren(steps.node);
    steps.node.classList.remove("ftlc-old"), steps.load(m.run);
    if (m.fresh) steps.scrub.focus({ preventScroll: true });
  } else if (m.type === "trouble" && steps) steps.stop(), steps.node.classList.add("ftlc-old"), steps.where.textContent = steps.where.title = m.text;
  else if (m.type === "again") steps?.again(m.line);
  else if (m.type === "empty") steps?.stop(), steps = null, document.body.replaceChildren(empty);
});
vscode.postMessage({ type: "ready" });
