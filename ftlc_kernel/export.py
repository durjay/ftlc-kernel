"""`ftlc-kernel html notebook.ipynb`: one page with the notebook in it. Without a kernel, surfaces still turn, animations play and plots say their values,
as the page carries what JupyterLab draws them with (views.js). The rest is nbconvert's."""
from __future__ import annotations
import json, sys
from pathlib import Path

STATIC = Path(__file__).parent / "labextension/static"
OURS = "application/vnd.ftlc."
START = """
class Widget {
  constructor({ node } = {}) { this.node = node ?? document.createElement("div"); }
  addClass(name) { this.node.classList.add(name); }
  removeClass(name) { this.node.classList.remove(name); }
  toggleClass(name, on) { this.node.classList.toggle(name, on); }
  onAfterAttach() {}
  onBeforeDetach() {}
}
document.head.append(el("style", { textContent: STYLE }));
const kinds = new Map(views({ Widget, dark: () => DARK, cell: node => node.closest(".jp-Cell"), slide() {}, pick() {}, aiming: () => false }));
for (const place of document.querySelectorAll(".ftlc-saved")) {
  const data = JSON.parse(place.querySelector("script").textContent), Kind = kinds.get(Object.keys(data).find(k => kinds.has(k)));
  if (!Kind) continue;
  const w = new Kind();
  w.renderModel({ data }).then(() => { place.replaceChildren(w.node), w.onAfterAttach(); for (const i of place.querySelectorAll(".ftlc-slider input")) i.disabled = true; }).catch(e => console.warn("ftlc-kernel:", e));
}
"""


def page(source: str, dark: bool = False, title: str = "Notebook") -> str:
    import nbformat
    from nbconvert import HTMLExporter
    nb = nbformat.reads(source, 4)
    used = False
    for cell in nb.cells:
        for o in cell.get("outputs", []):
            data = o.get("data", {})
            if not any(k.startswith(OURS) for k in data): continue
            used = True
            kept = {k: "".join(v) if isinstance(v, list) else v for k, v in data.items() if k.startswith(OURS) or k == "image/svg+xml"}
            # Shown until the script has run, and where there is none. As an image, nothing in the picture can run.
            still = f'<img src="data:image/svg+xml,{quoted(kept["image/svg+xml"])}">' if "image/svg+xml" in kept else f"<pre>{escaped(text(data.get('text/plain', '')))}</pre>"
            inside = json.dumps(kept).replace("<", "\\u003c")                     # no text in it can end the script
            o["data"] = nbformat.from_dict({"text/html": f'<div class="ftlc-saved">{still}<script type="application/json">{inside}</script></div>'})
    out, _ = HTMLExporter(theme="dark" if dark else "light").from_notebook_node(nb, resources=dict(metadata=dict(name=title)))
    if not used: return out
    code = (STATIC / "views.js").read_text().replace("\nexport ", "\n") + START.replace("DARK", str(dark).lower())
    head, end, tail = out.rpartition("</body>")
    return f'{head}<script type="module">\n{code.replace("</script", "<\\/script")}</script>\n{end}{tail}'


def text(x) -> str: return "".join(x) if isinstance(x, list) else str(x)


def escaped(s: str) -> str:
    from html import escape
    return escape(s)


def quoted(s: str) -> str:
    from urllib.parse import quote
    return quote(s)


def main(args: list[str]):
    dark = "--dark" in args
    files = [a for a in args if a != "--dark"]
    if not 1 <= len(files) <= 2 or any(f.startswith("-") for f in files): sys.exit("ftlc-kernel html <notebook.ipynb> [<page.html>] [--dark]")
    source = Path(files[0])
    to = Path(files[1]) if files[1:] else source.with_suffix(".html")
    try: made = page(source.read_text(encoding="utf-8"), dark, source.stem)
    except ModuleNotFoundError as e: sys.exit(f"{e}. This needs one more package: pip install nbconvert")
    except (OSError, ValueError) as e: sys.exit(f"cannot read {source}: {e}")
    to.write_text(made, encoding="utf-8")
    print(f"{to} ({to.stat().st_size / 1e6:.1f} MB)")
