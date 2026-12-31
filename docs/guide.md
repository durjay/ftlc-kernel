# Guide

How to use ftlc-kernel. How it works inside is in [design.md](design.md).

- [Cells](#cells)
- [Showing results](#showing-results)
- [Dragging, ranges and sliders](#dragging-ranges-and-sliders)
- [Live](#live)
- [Replay](#replay)
- [Other languages](#other-languages)
- [Commands](#commands)
- [Agents](#agents)
- [Problems](#problems)

## Cells

Variables, functions and classes stay from cell to cell. Define one again and the new one counts, also for older functions that call it.

- End a cell with an expression without `;` to see its value.
- Names of the standard library work without `std::` and without an include: `vector<int> v; sort(v.begin(), v.end());`
- If a cell does not compile, nothing changes. After an exception, what ran before it stays. After a crash or an interrupt, the session is as it was before the cell.
- A cell with a `main` runs as a program.
- Tab after `.` or `->` lists members, also of local variables in the cell you are typing.

## Showing results

| Call | Shows |
|---|---|
| `plot(f, from, to)` | A function |
| `plot(ys)`, `plot(xs, ys)` | Data as a line |
| `bars(ys)`, `bars(names, ys)` | Bars |
| `surface(f)`, `surface(rows)` | `z = f(x, y)` as a map and as a shape to turn. Pointing at one marks the place in both |
| `animate(seconds, [&](Frame& f) { ... })` | A picture for each moment `f.t`: [everything a frame can draw](design.md#surfaces-and-animations) |
| `stat("Total", x)` | A number in large type |
| `jup::html`, `jup::svg`, `jup::markdown`, `jup::json`, `jup::display(mime, data)` | Anything Jupyter can show |

`.title("...")`, `.xlabel("...")`, `.ylabel("...")` and `.height(300)` may follow a plot. After a change, the curve from before stays in grey.

## Dragging, ranges and sliders

These work in JupyterLab.

- **Drag a number** in a cell that shows a plot, and the plot follows. With Alt, this works in every cell. Escape undoes it.
- **Right-click a number** in a cell that shows something to run the cell for a whole range of values. Click a curve to take its value.
- **Drag a `stat`** to the value you want. The slider of the cell moves to the input that gives it, or else a number like `double angle = 45;`.
- **`auto n = slider("Each month", 0, 2000);`** gives a slider. A fourth argument is where it starts.

While you drag, the cell runs as a trial: changes to variables are dropped, and only the last run counts. Files and the network are not undone.

## Live

**Live**, in the toolbar of the notebook, runs cells while you type, and then the cells that use what they define. There is no run button to press, so
leave it off for cells that delete files or send something. [What it does about cells that change other cells](design.md#live-notebooks)

## Replay

**Replay**, next to Live, goes through the selected cell step by step: values beside each line, and the history of each variable below. It works for C++ and Python.

- The arrow keys step, and a click on a history goes there.
- `n > 1000` in the search field finds the step where that happens.
- If the cell crashed, it starts at the last step before.

## Other languages

### SQL, Python, JavaScript and Lua

These read the C++ variables they name. A name after the language stores the result in a C++ variable with a matching type:

```cpp
struct Point { std::string label; double x; };
std::vector<Point> points{{"a", 1.5}, {"b", 2.5}, {"a", 3.5}};
double low = 1;
```
```
%%sql means
select label, avg(x) as mean from points where x > :low group by label
```
```cpp
means[0].mean      // means is a std::vector<means_row>
```

| Cell | Is | Needs |
|---|---|---|
| `%%sql` | SQLite. Containers are tables, `:name` is the value of a variable | nothing |
| `%%py` | The Python the kernel runs on, with its packages. Data frames and matplotlib figures show as usual | nothing |
| `%%js` | QuickJS, without browser or Node functions | the `languages` extra |
| `%%lua` | Lua 5.4 | the `languages` extra |

Each keeps its own variables and tables between cells. Python, JavaScript and Lua also have `plot`, `bars`, `surface` and `animate`, and see SQL tables by name.

### Compiled languages

These use the compiler on your machine, with options after the name, as in `%%rust -O`. Statements are enough; no `main` is needed.

| Cell | Compiler | On macOS, C++ can call it |
|---|---|---|
| `%%rust` | rustc | yes |
| `%%swift` | swiftc | yes |
| `%%objc`, `%%objc++` | clang or gcc | yes |
| `%%clang`, `%%clang++`, `%%gcc`, `%%g++` | the one named | yes |
| `%%asm` | clang or gcc | yes |
| `%%c` | FTLC | no |
| `%%go` | go | no |
| `%%fortran` | gfortran or flang | no |
| `%%d` | gdc, ldc2 or dmd | no |
| `%%cobol` | GnuCOBOL | no |
| `%%ada`, `%%modula2` | gnat, gm2 | no. Not tested yet |

A cell that exports C functions gives them to C++:

```
%%rust -O
#[no_mangle] pub extern "C" fn total(p: *const f64, n: usize) -> f64 {
    unsafe { std::slice::from_raw_parts(p, n) }.iter().sum()
}
```
```cpp
std::vector<double> v{1, 2, 3.5};
total(v.data(), v.size())      // 6.5, the vector is not copied
```

This is also the way to libraries that FTLC cannot link: `%%clang++ -framework Accelerate`. [Details](design.md#other-compilers)

## Commands

| | |
|---|---|
| `%vars` | Lists live variables |
| `%flags -O3` | Sets compiler options |
| `%reset` | Starts over |
| `ftlc-kernel install` | Adds the kernel and the JupyterLab extension for your user. Only needed if Jupyter is in another environment, or with `--ftlc <path>` to choose a compiler. `--prefix <dir>` chooses a place |
| `ftlc-kernel mcp` | The MCP server |
| `ftlc-kernel agent` | JSON lines for programs: `{"code": "..."}`, `{"op": "vars"}` or `{"op": "reset"}` |

## Agents

| Tool | Does |
|---|---|
| `run` | Runs a cell: output, value, diagnostics and a suggested fix |
| `try_values` | Runs a cell for many values of a number |
| `find_value` | Finds the value that gives a wanted result |
| `replay` | Lists every change of every variable, up to a crash. Or only some: those of `total`, those where `total > 1000`, steps 120 to 150, and the state then |
| `variables` | Shows the live variables |
| `reset` | Starts over |

[Limits, statuses and the sandbox](design.md#agents)

## Problems

- **Jupyter does not list C++23 (FTLC).** It runs in another environment than ftlc-kernel. Run `ftlc-kernel install` in the one with ftlc-kernel, and reload the page.
- **The first cell says that FTLC or `cc` is missing.** Install it and run the cell again; the notebook can stay open.
- **pip cannot build `quickjs` on Linux.** There is no ready-made package of it for Arm, so pip compiles it. Install Python's headers first, with
  `sudo apt install python3-dev` on Ubuntu and Debian. Without `[languages]`, everything but the JavaScript and Lua cells works.
- **`ftlc-kernel: command not found`.** Activate the environment you installed it in.
- **Numbers cannot be dragged.** The extension is new to a JupyterLab that was already open: reload the page.
- **A variable "lived only in that cell".** Its type holds code, such as a `std::function`. [Why](design.md#values-that-hold-code)
- **A cell runs into something FTLC does not support.** Try it in `%%clang++`, and please [report it](https://github.com/durjay/ftlc-kernel/issues).
