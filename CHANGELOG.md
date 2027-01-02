# Changelog

Changes that users notice, newest first. The format follows [Keep a Changelog](https://keepachangelog.com), the versions [Semantic Versioning](https://semver.org).

## 0.6.1 (2027-01-01)

- C's `getline`, `getdelim`, `fread` and `read` ask for input below the cell, and so does everything in `%%c` cells
- Fixed in JupyterLab: a plot dragged onto a cell put its SVG into the code
- Fixed: with a file of your own named `plot.hpp`, `input.hpp`, `scene.hpp`, `share.hpp` or `prelude.hpp` beside the notebook, `plot` or even every cell failed to compile
- Fixed: a cell with a `getchar` of its own did not compile if it also used `scanf`, in 0.6.0

## 0.6.0 (2027-01-01)

- **Fixed in Replay, wrong in 0.1.0 to 0.5.0:** after `v[0] = 9` or `p.x = 5`, the value shown for all of `v` or `p` was the old one. Changes after a comma, as in `v.push_back(1), m.emplace(2, 3);`, and of parts, as in `p.list.push_back(1);`, were left out
- **An agent can work in your open notebook**, in JupyterLab and VS Code: `ftlc-kernel mcp --notebook`. It sees your variables and tries code without changing them, and suggests cells that you run. [How to use it](docs/guide.md#in-your-open-notebook)
- **A page to share:** `ftlc-kernel html notebook.ipynb` makes one HTML file in which surfaces turn and animations play without a kernel. [More](docs/guide.md#a-page-to-share)
- `scanf`, `getchar` and `fgets(..., stdin)` ask for input below the cell, as `std::cin` does
- Replay shows long vectors in `[ ]` like short ones, and long maps as `key: value`

## 0.5.0 (2027-01-01)

- In VS Code: **Live**, whole **ranges of values** for a number, and **dragging a `stat`** to the value you want. [How to use them](docs/guide.md#vs-code)
- Fixed in VS Code: after a quick second run, the numbers below a plot could be those of the run before, and dragging them did nothing

## 0.4.1 (2027-01-01)

- Fixed in VS Code: the first cell of a new notebook stayed a Python cell, and running it did nothing. It becomes C++ when the kernel is chosen
- In VS Code, Replay has a button with its name in each cell
- The VS Code extension has an icon
- A shorter README, and a new opening of the demo

## 0.4.0 (2026-12-31)

- **An extension for VS Code:** surfaces to turn, animations that play, sliders, numbers to drag, Replay, and members after `.`. [How to use it](docs/guide.md#vs-code)
- Without it, too, plots no longer sit in white boxes in a dark theme of VS Code

## 0.3.0 (2026-12-31)

- **Your own code and libraries:** `#include "mine.h"` finds headers beside the notebook, `%use ./folder` compiles a folder of sources along, and `%use json` downloads a library. 15 popular ones are known to work, and `%use owner/repository@version` tries any other on GitHub
- **`std::cin` asks for input** below the cell. Agents pass it along with the code. Before, it silently read nothing
- **Unit tests:** `TEST_CASE("...") { ... }` of doctest works in cells, with the cell and line of a failed check
- JSON values of nlohmann/json are shown as JSON
- Fixed: after stopping a cell at the moment it showed something, the next cell could fail with "cannot open the cell image"

## 0.2.0 (2026-12-31)

- **Fixed: `abs` without `std::` cut decimals off.** `abs(-1.5)` was 1, and large whole numbers came out wrong. It was so in 0.1.0 and 0.1.1; `std::abs` and `fabs` were right
- **Fixed: a part of what a function returned was shown empty or wrong**, as in `make().name`. It was so in 0.1.0 and 0.1.1; `auto p = make();` and then `p.name` was right
- Agents can look into a replay: the changes of one variable, those where a condition such as `total > 1000` holds, any range of steps, and the state at a step
- The search in Replay finds a `char` with or without quotes
- A new look: surfaces with smooth light and one scale of colors for light and dark notebooks, animations with glow and fading trails, curves with a veil down to zero, values above bars, and clearer sliders
- A surface is drawn roughly while something changes and in full detail once it rests, so that dragging a number stays quick
- `bars({"Oslo", "Rome"}, {12, 19})` and `plot({3, 1, 2})` take values in braces
- Animations know more names of colors, such as `"purple"`, `"grey"` and `"cyan"`
- The heading of a table column stands above its values

## 0.1.1 (2026-12-31)

- Linux on Arm (arm64)
- On Linux, a crash no longer waits for the system's crash reporter: 11 ms instead of a second, measured on Ubuntu for Arm

## 0.1.0 (2026-12-31)

The first public version.

- C++23 cells on FTLC in a live session, with rollback after crashes and interrupts, for Apple silicon macOS and x86-64 Linux
- `plot`, `bars`, `stat`, `slider`, `surface` and `animate`
- In JupyterLab: drag numbers and results, see ranges of values, Live and Replay
- Cells in SQL, Python, JavaScript and Lua that share data with C++, and cells for Rust, Swift, Objective-C, Objective-C++, C, assembly, Go, Fortran, D and COBOL
- An MCP server and a JSON interface for agents
