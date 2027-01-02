# Guide

How to use ftlc-kernel. How it works inside is in [design.md](design.md).

- [Cells](#cells)
- [Libraries and your own files](#libraries-and-your-own-files)
- [Showing results](#showing-results)
- [Dragging, ranges and sliders](#dragging-ranges-and-sliders)
- [Live](#live)
- [Replay](#replay)
- [Other languages](#other-languages)
- [VS Code](#vs-code)
- [A page to share](#a-page-to-share)
- [Commands](#commands)
- [Agents](#agents)
- [Problems](#problems)

## Cells

Variables, functions and classes stay from cell to cell. Define one again and the new one counts, also for older functions that call it.

- End a cell with an expression without `;` to see its value.
- Names of the standard library work without `std::` and without an include: `vector<int> v; sort(v.begin(), v.end());`
- If a cell does not compile, nothing changes. After an exception, what ran before it stays. After a crash or an interrupt, the session is as it was before the cell.
- A cell with a `main` runs as a program.
- `std::cin`, and C's `scanf`, `getchar`, `fgets`, `getline`, `fread` and `read` ask for a line below the cell, also in `%%c` cells.
- Tab after `.` or `->` lists members, also of local variables in the cell you are typing.

## Libraries and your own files

`#include "mine.h"` finds headers beside the notebook. For more, start a cell with `%use`. It counts for all later cells too.

| Line | Brings in |
|---|---|
| `%use ./mylib` | The headers and sources of a folder. Files with a `main` are left out |
| `%use util.cpp` | One file |
| `%use json` | A library that is known to work: `cli11`, `doctest`, `eigen`, `fmt`, `glm`, `json`, `magic_enum`, `pugixml`, `range-v3`, `spdlog`, `stb`, `tinyxml2`, `toml++`, `yaml-cpp`, `zlib` |
| `%use fmt@11.2.0` | Another version of it |
| `%use owner/repository@v1.2 src/*.cpp` | Any library on GitHub, with the sources it needs. `-DNAME` and `-Ifolder` may follow |
| `%use` | Lists what is in use |

```cpp
%use json
#include <nlohmann/json.hpp>
auto j = nlohmann::json::parse(R"({"city": "Oslo", "km": [3, 4.5]})");
j["km"]
```

- A library is downloaded once, and then works offline. Name a version, and the notebook keeps giving the same results.
- It is compiled with each cell, which takes 10 to 40 ms more for those measured (Apple M5 Pro). Changes to your files count at once.
- Libraries must come as source: FTLC cannot link installed ones (`-lz`). One that FTLC cannot compile is refused, with the reason.
- Variables inside a library start over in each cell, such as the level set by `spdlog::set_level`.

**Unit tests** work with doctest. A failed check names its cell and line:

```cpp
%use doctest
#include <doctest/doctest.h>
int fac(int n) { return n < 2 ? 1 : n * fac(n - 1); }
TEST_CASE("fac") { CHECK(fac(3) == 6); }
doctest::Context().run()
```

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

These work in JupyterLab. VS Code has them [in its own way](#vs-code).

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

## VS Code

1. Install [C++ notebooks (FTLC)](https://marketplace.visualstudio.com/items?itemName=durjay.ftlc-kernel) in VS Code. It brings Microsoft's Jupyter extension along.
2. Run `ftlc-kernel install` once in a terminal, so that VS Code finds the kernel.
3. Open a notebook (`.ipynb`), and choose **C++23 (FTLC)** with the kernel button at the top right.

What runs in a cell works: plots, tables, `std::cin` (a box at the top), `%use`, SQL, and going on after a crash or an interrupt.

The extension needs ftlc-kernel 0.4.0 or later, and 0.5.0 for Live and ranges (`pip install -U ftlc-kernel`). With it, you can also turn surfaces, play animations, move sliders, drag numbers and results, and replay a cell.
Editors without the Marketplace can [install the file](https://github.com/durjay/ftlc-kernel/releases/latest/download/ftlc-kernel.vsix) with **Extensions > ... > Install from VSIX**.

![Replay in VS Code: at step 155 of 224, n is 9,232, the peak of the curve above](media/vscode.png)

- The numbers of a cell stand below its first plot. Drag one sideways, or use the arrow keys, and the code and the plot follow. Escape puts it back.
- **The fan beside a number** runs the cell for a whole range of its values. Click a curve to take its value. Escape puts everything back.
- **Drag a `stat`** to the value you want, and the number in the code that gives it changes.
- **Live**, in the toolbar of the notebook, works [as in JupyterLab](#live). It begins after the first run of a cell, which starts the kernel. What it did, or why a cell does not compile yet, stands below the cell.
- **Replay**, at the bottom right of a cell, goes through its steps in the bottom panel, with the values beside the code. It works [as in JupyterLab](#replay).
- After `.` and `->`, members are suggested.
- A new notebook begins with a Python cell, which a C++ kernel never runs. Choosing **C++23 (FTLC)** makes it C++.
- At the first use, VS Code asks whether the extension may run code in the kernel. Without that, pictures still work.

## A page to share

```sh
ftlc-kernel html notebook.ipynb          # writes notebook.html; --dark for a dark page
```

One file that needs no kernel and no Jupyter: surfaces turn, animations play, and plots show their values under the mouse. Sliders and dragged numbers
stay still, as they would need the compiler. Save the notebook after its last run, as the page shows the saved outputs. It needs `nbconvert`, which comes with
JupyterLab. Only formulas and diagrams in text cells are loaded from the internet.

## Commands

| | |
|---|---|
| `%use` | [Libraries and your own files](#libraries-and-your-own-files) |
| `%vars` | Lists live variables |
| `%flags -O3` | Sets compiler options |
| `%reset` | Starts over |
| `ftlc-kernel install` | Adds the kernel and the JupyterLab extension for your user. Only needed if Jupyter is in another environment, or with `--ftlc <path>` to choose a compiler. `--prefix <dir>` chooses a place |
| `ftlc-kernel mcp` | The MCP server, with a session of its own |
| `ftlc-kernel mcp --notebook` | The MCP server for the notebook you have open. A part of its name can follow |
| `ftlc-kernel html a.ipynb` | [A page to share](#a-page-to-share) |
| `ftlc-kernel agent` | JSON lines for programs: `{"code": "...", "input": "..."}`, `{"op": "vars"}` or `{"op": "reset"}` |

## Agents

| Tool | Does |
|---|---|
| `run` | Runs a cell: output, value, diagnostics and a suggested fix. `input` is what `std::cin` reads |
| `try_values` | Runs a cell for many values of a number |
| `find_value` | Finds the value that gives a wanted result |
| `replay` | Lists every change of every variable, up to a crash. Or only some: those of `total`, those where `total > 1000`, steps 120 to 150, and the state then |
| `variables` | Shows the live variables |
| `reset` | Starts over |

### In your open notebook

```sh
claude mcp add ftlc-notebook -- "$(which ftlc-kernel)" mcp --notebook
```

Now the agent sees the variables of the notebook you work in, in JupyterLab or VS Code. Ask it why a loop goes wrong, or which value gives the result you want.

- **It tries, and nothing stays.** Each of its runs is undone, so your variables are as before. Files and the network are not undone.
- **It suggests cells.** `add_cell` puts one below your current cell. It does not run until you run it.
- Your cells and its tries take turns. A try is stopped after 15 seconds at most.
- With more than one notebook open, it asks which one, or you name it: `--notebook ball`.
- In VS Code, suggested cells need our extension, and your permission for it to use the kernel.

Besides `add_cell`, it has the tools above without `reset`, `cells` for the code of the notebook, and `notebooks` for the open ones.

[Limits, statuses and the sandbox](design.md#agents)

## Problems

- **Jupyter does not list C++23 (FTLC).** It runs in another environment than ftlc-kernel. Run `ftlc-kernel install` in the one with ftlc-kernel, and reload the page.
- **The first cell says that FTLC or `cc` is missing.** Install it and run the cell again; the notebook can stay open.
- **pip cannot build `quickjs` on Linux.** There is no ready-made package of it for Arm, so pip compiles it. Install Python's headers first, with
  `sudo apt install python3-dev` on Ubuntu and Debian. Without `[languages]`, everything but the JavaScript and Lua cells works.
- **`ftlc-kernel: command not found`.** Activate the environment you installed it in.
- **Numbers cannot be dragged.** In JupyterLab, the extension is new to a page that was already open: reload it. VS Code needs [our extension](#vs-code).
- **A variable "lived only in that cell".** Its type holds code, such as a `std::function`. [Why](design.md#values-that-hold-code)
- **A library does not compile.** Its newest release may be too new for FTLC: try an older one, as in `%use fmt@11.2.0`.
- **A cell runs into something FTLC does not support.** Try it in `%%clang++`, and please [report it](https://github.com/durjay/ftlc-kernel/issues).
