// What the outputs of ftlc-kernel look like and how they answer to the mouse: plots, surfaces, animations, sliders and numbers.
// JupyterLab (lab.js) and VS Code (vscode/renderer.js) both draw with this. What only one of them can do comes in as `host`:
//   Widget     a class with node, addClass, removeClass and toggleClass, which calls onAfterAttach and onBeforeDetach
//   dark()     is the notebook dark?
//   cell(node) the element of the cell an output is in, or null
//   slide(slider, keep), pick(node, text), aim(stat, event), aiming(stat)    a slider moved; a value was chosen; the number of a stat is pulled (without aim it cannot be)
// Colors and fonts are the --jp- variables of JupyterLab.
export const SLIDER = "application/vnd.ftlc.slider+json", PLOT = "application/vnd.ftlc.plot+json",
      STAT = "application/vnd.ftlc.stat+json", FAMILY = "application/vnd.ftlc.family+json",
      SURFACE = "application/vnd.ftlc.surface+json", ANIMATION = "application/vnd.ftlc.animation+json";
export const el = (tag, props = {}, ...kids) => { const e = Object.assign(document.createElement(tag), props); e.append(...kids); return e; };
export const travelled = x => x.style.setProperty("--at", `${(x.value - x.min) / (x.max - x.min || 1) * 100}%`);

// ---- numbers in code that can be dragged
const NUMBER = /(?<![\w.'])(\d+\.?\d*|\.\d+)([eE][+-]?\d+)?([a-zA-Z]*)(?![\w.'])/g;
export const PIXELS = 4;                 // per step; a step is 1 in the last digit, or 10 with Shift

// Those of one line: where the digits start (at), where the number starts with its sign (from), where it ends, and its text after any number of steps.
export function numbersIn(line) {
  const out = [];
  for (const m of line.matchAll(NUMBER)) {
    const [all, digits, exponent = "", suffix] = m, at = m.index, to = at + all.length, before = line.slice(0, at);
    if (/^0\d/.test(digits) || !/^([fFlLzZ]|[uU]|[uU](l|L|ll|LL|z|Z)|(l|L|ll|LL|z|Z)[uU]|LL|ll)?$/.test(suffix)) continue;
    const minus = /(^|[(\[{,=*\/%+\-<>!&|?:;]|\breturn)\s*-$/.test(before), from = at - minus;
    const places = (digits.split(".")[1] ?? "").length, start = Number(digits.replace(".", "")) * (minus ? -1 : 1);
    if (!Number.isSafeInteger(start * 10)) continue;
    const glue = !minus && before.endsWith("-") ? " " : "";       // never turn x-1 into x--1
    const text = steps => {
      let v = start + steps;
      if (/u/i.test(suffix)) v = Math.max(0, v);
      if (v === start) return line.slice(from, to);
      let s = String(Math.abs(v)).padStart(places + 1, "0");
      if (digits.includes(".")) s = s.slice(0, s.length - places) + "." + s.slice(s.length - places);
      return (v < 0 ? glue + "-" : "") + s + exponent + suffix;
    };
    out.push({ at, from, to, text });
  }
  return out;
}

// Those of a whole cell worth a handle of their own: the ones that start a variable, or else the first few in a calculation, as in `x * 3.0`.
export function handles(code, most = 6) {
  if (/\bslider\s*\(/.test(code)) return [];                       // has something better to drag
  const blank = s => s.replace(/[^\n]/g, " ");
  const bare = code.replace(/\/\/[^\n]*|\/\*[\s\S]*?\*\/|R"\([\s\S]*?\)"|"(?:\\.|[^"\\\n])*"|^[ \t]*[#%].*$/gm, blank), named = [], others = [];
  let start = 0;
  for (const line of bare.split("\n")) {
    for (const n of numbersIn(line)) {
      const before = line.slice(0, n.from), name = /([A-Za-z_]\w*)\s*(?:=|\{)\s*$/.exec(before)?.[1], loop = /\bfor\s*\([^;]*$/.test(before);
      if (loop) continue;
      const label = name ?? /[A-Za-z_]\w*\s*[-+*\/(]\s*$/.exec(before)?.[0].trim();
      if (label) (name ? named : others).push({ ...n, from: start + n.from, to: start + n.to, label });
    }
    start += line.length + 1;
  }
  return (named.length ? named : others).slice(0, most);
}

export const STYLE = `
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
.ftlc-handles { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; margin: 2px 0 6px; font: var(--jp-ui-font-size1, 13px) var(--jp-ui-font-family, sans-serif); color: var(--jp-ui-font-color2); }
.ftlc-handle { display: inline-flex; gap: 7px; padding: 2px 11px; border-radius: 999px; cursor: ew-resize; user-select: none; touch-action: none; outline: none; white-space: pre;
               font: var(--jp-code-font-size, 13px) var(--jp-code-font-family, monospace); background: color-mix(in srgb, var(--jp-ui-font-color1) 8%, transparent); transition: background .12s, box-shadow .12s; }
.ftlc-handle b { color: var(--jp-ui-font-color1); font-variant-numeric: tabular-nums; font-weight: 600; }
button.ftlc-handle { border: 0; color: inherit; cursor: pointer; font-family: inherit; }
.ftlc-handle:hover, .ftlc-handle:focus-visible { background: color-mix(in srgb, #f57c00 22%, transparent); }
.ftlc-handle.ftlc-drag { background: color-mix(in srgb, #f57c00 38%, transparent); box-shadow: 0 0 0 2px #f57c0066; }
.ftlc-handles output { margin-left: 4px; font-variant-numeric: tabular-nums; }
.ftlc-stat .ftlc-number-text { font-size: 28px; font-weight: 600; line-height: 1.3; width: max-content; user-select: none; }
.ftlc-stat .ftlc-label { opacity: .7; }
.ftlc-stat[data-number] .ftlc-number-text { cursor: ew-resize; }
.ftlc-stat[data-number] .ftlc-number-text:hover, .ftlc-stat.ftlc-aim .ftlc-number-text { text-decoration: underline dotted 2px; text-underline-offset: 5px; }
.ftlc-bar { display: flex; align-items: center; gap: 4px; }
.ftlc-bar input[type=text] { width: 120px; font: inherit; color: inherit; background: var(--jp-input-background, transparent); border: 1px solid var(--jp-border-color1); border-radius: 3px; padding: 2px 5px; }
.ftlc-bar button { font: inherit; color: var(--jp-ui-font-color1); min-width: 26px; height: 24px; padding: 0 6px; border: 0; border-radius: 4px; background: none; cursor: pointer; }
.ftlc-bar button:hover { background: var(--jp-layout-color3); }
.ftlc-bar output { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; padding-left: 8px; color: var(--jp-ui-font-color2); }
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
:is(.ftlc-scene .ftlc-bar, .ftlc-vars, .ftlc-slider) input[type=range]:is(:hover, :focus-visible)::-webkit-slider-thumb { box-shadow: 0 0 0 2px var(--ftlc-hue), 0 0 0 7px color-mix(in srgb, var(--ftlc-hue) 25%, transparent); }`;

export function views(host) {
  const { Widget } = host;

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
    move(keep) { host.slide(this, keep); }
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
      this.node.onclick = () => { if (this.data.pick && this.near !== undefined) host.pick(this.node, this.data.pick[this.near]); };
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
      this.node.onclick = () => { if (this.near) host.pick(this.node, this.near.text); };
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
  const dark = () => host.dark();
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
    const cell = host.cell(widget.node);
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
      this.value.onmousedown = e => { if (e.button === 0 && !e.ctrlKey && this.number) e.preventDefault(), e.stopPropagation(), host.aim(this, e); };
    }
    async renderModel(model) {
      this.data = model.data[STAT];
      this.number = host.aim && SHOWN.exec(this.data.value);
      this.node.toggleAttribute("data-number", !!this.number);
      this.label.textContent = this.data.label;
      if (!host.aiming(this)) this.value.textContent = this.data.value;
    }
  }

  return [[SLIDER, Slider], [PLOT, Plot], [STAT, Stat], [FAMILY, Family], [SURFACE, Surface], [ANIMATION, Animation]];
}
