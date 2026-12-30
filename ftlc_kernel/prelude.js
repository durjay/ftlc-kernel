// Runs once in each JavaScript session (see worker.py). __out, __plot and __display come from Python.
(() => {
  const quote = s => JSON.stringify(s);
  const name = f => f.name || "anonymous";
  // For people: like the console of a browser.
  const show = (v, depth = 0, seen = []) => {
    if (typeof v === "string") return quote(v);
    if (typeof v === "bigint") return v + "n";
    if (typeof v === "function") return /^class\b/.test(Function.prototype.toString.call(v)) ? `[class ${name(v)}]` : `[Function: ${name(v)}]`;
    if (typeof v === "symbol") return v.toString();
    if (v === null || typeof v !== "object") return Object.is(v, -0) ? "-0" : String(v);
    if (seen.includes(v)) return "[Circular]";
    if (v instanceof Error) return String(v);
    if (v instanceof Date) return isNaN(v) ? "Invalid Date" : v.toISOString();
    if (v instanceof RegExp) return String(v);
    if (depth > 5) return Array.isArray(v) ? "[Array]" : "[Object]";
    const next = x => show(x, depth + 1, [...seen, v]);
    const list = (all, f) => { const a = Array.from(all.length > 100 ? all.slice(0, 100) : all, f); if (all.length > 100) a.push(`... ${all.length - 100} more`); return a.join(", "); };
    if (Array.isArray(v)) return `[${list(v, next)}]`;
    const kind = v.constructor?.name;
    if (ArrayBuffer.isView(v) && v.length !== undefined) return `${kind} [${list(v, next)}]`;
    if (v instanceof Map) return `Map {${list([...v], ([k, x]) => `${next(k)} => ${next(x)}`)}}`;
    if (v instanceof Set) return `Set {${list([...v], next)}}`;
    const key = k => (/^[A-Za-z_$][\w$]*$/.test(k) ? k : quote(k));
    return (kind && kind !== "Object" ? kind + " " : "") + `{${list(Object.keys(v), k => `${key(k)}: ${next(v[k])}`)}}`;
  };
  // For C++: JSON, except that numbers may be NaN and Infinity.
  const data = (v, depth = 0) => {
    if (depth > 100) throw new TypeError("the value contains itself or is nested too deeply");
    if (typeof v === "string") return quote(v);
    if (typeof v === "number") return Object.is(v, -0) ? "-0.0" : String(v).replace("e+", "e");
    if (typeof v === "bigint" || typeof v === "boolean") return String(v);
    if (v === null || typeof v !== "object") return "null";
    if (v instanceof Date) return quote(v.toISOString());
    if (v instanceof Map) v = Object.fromEntries(v);
    if (v instanceof Set || ArrayBuffer.isView(v)) v = Array.from(v);
    if (Array.isArray(v)) return `[${v.map(x => data(x, depth + 1)).join(",")}]`;
    return `{${Object.keys(v).filter(k => typeof v[k] !== "function").map(k => `${quote(k)}:${data(v[k], depth + 1)}`).join(",")}}`;
  };
  const freeze = v => {
    if (v !== null && typeof v === "object") Object.values(v).forEach(freeze), Object.freeze(v);
    return v;
  };
  const text = a => a.map(x => (typeof x === "string" ? x : show(x))).join(" ") + "\n";
  const { __out, __plot, __bars, __display } = globalThis;
  const hidden = (o, k, value) => Object.defineProperty(o, k, { value, writable: true, configurable: true, enumerable: false });
  hidden(globalThis, "console", {});
  for (const k of ["log", "info", "debug"]) console[k] = (...a) => __out("stdout", text(a));
  for (const k of ["warn", "error"]) console[k] = (...a) => __out("stderr", text(a));
  hidden(globalThis, "print", console.log);
  hidden(globalThis, "display", (mime, s) => __display(String(mime), String(s)));
  hidden(globalThis, "plot", (a, b, c) => {
    if (typeof a === "function") {
      const [from, to] = [b ?? 0, c ?? 10], x = Array.from({ length: 1001 }, (_, i) => from + ((to - from) * i) / 1000);
      __plot("curve", data(x), data(x.map(v => Number(a(v)))));
    } else if (b === undefined) __plot("list", "null", data(Array.from(a, Number)));
    else __plot("data", data(Array.from(a, Number)), data(Array.from(b, Number)));
  });
  hidden(globalThis, "bars", (a, b) => (b === undefined ? __bars("null", data(Array.from(a, Number))) : __bars(data(Array.from(a)), data(Array.from(b, Number)))));
  const shared = new Set(), state = {};
  const api = {
    show, data,
    share(k, json) {
      if (Object.hasOwn ? Object.hasOwn(globalThis, k) : Object.prototype.hasOwnProperty.call(globalThis, k)) return;      // JavaScript's own
      let v;
      try { v = JSON.parse(json); } catch { v = (0, eval)(`(${json})`); }       // NaN, Infinity
      freeze(v);
      Object.defineProperty(globalThis, k, { configurable: true, enumerable: false, get: () => v,
        set() { throw new TypeError(`${k} is a C++ variable or SQL table, which JavaScript can only read; '%%js ${k}' stores the value of the cell in a C++ variable`); } });
      shared.add(k);
    },
    forget() { for (const k of shared) delete globalThis[k]; shared.clear(); },
    settle(v) {
      state.how = "value", state.v = v;
      if (v instanceof Promise) { state.how = "waiting"; v.then(x => { state.how = "value", state.v = x; }, e => { state.how = "error", state.v = e; }); }
    },
    big(s) { state.how = "value", state.v = BigInt(s); },
    how: () => state.how,
    shown: () => (state.v === undefined ? "" : show(state.v)),
    failed: () => (state.v instanceof Error ? String(state.v) : "Error: " + show(state.v)),
    value: () => data(state.v),
  };
  for (const k of ["__out", "__plot", "__bars", "__display"]) delete globalThis[k];
  return api;
})()
