<div align="center">

# ftlc-kernel

**C++ notebooks that answer in milliseconds**

[Guide](docs/guide.md) · [Tour](examples/tour.ipynb) · [VS Code](docs/guide.md#vs-code) · [For agents](#agents) · [How it works](docs/design.md)

[![PyPI](https://img.shields.io/pypi/v/ftlc-kernel)](https://pypi.org/project/ftlc-kernel/)
[![VS Code](https://img.shields.io/badge/VS_Code-extension-0078d4)](https://marketplace.visualstudio.com/items?itemName=durjay.ftlc-kernel)
[![Tests](https://github.com/durjay/ftlc-kernel/actions/workflows/tests.yml/badge.svg)](https://github.com/durjay/ftlc-kernel/actions/workflows/tests.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

[![A number in a C++ cell is dragged and the plot follows; then a library in one line, surfaces, an animation, SQL, a crash and a replay](docs/media/demo.gif)](docs/media/demo.mp4?raw=true)

<sub>Recorded in real time. <a href="docs/media/demo.mp4?raw=true">Video with sound</a></sub>

</div>

ftlc-kernel runs C++23 in Jupyter and VS Code. Each cell is compiled to native code by [FTLC](https://rysana.com/ftlc), in about 25 ms.

- **Drag a number** in your code, and the plot follows
- **Replay a cell** step by step, forwards and backwards
- **Crash safely:** your variables are still there
- **Use a library** in one line: `%use json`
- **Mix in 14 more languages:** SQL, Python, JavaScript, Lua, Rust, Swift, Go, C, Objective-C, Objective-C++, Fortran, D, COBOL and assembly. [How they work together](docs/guide.md#other-languages)

**[Try it in your browser](https://mybinder.org/v2/gh/durjay/ftlc-kernel/try-online?urlpath=lab/tree/examples/tour.ipynb)**, with nothing to install. It starts on a free server of [Binder](https://mybinder.org), which can take a minute or two.

## Install

On an Apple silicon Mac or Linux, with Python 3.12 or later and a C compiler:

```sh
curl -fsSL https://ftlc.sh | bash                      # the FTLC compiler
python3 -m venv ftlc && source ftlc/bin/activate       # or an environment you have
pip install jupyterlab "ftlc-kernel[languages]"
jupyter lab
```

Choose **C++23 (FTLC)**, and run your first cell:

```cpp
double omega = 3.0;
plot([&](double x) { return sin(omega * x) * exp(-x / 4); }, 0, 10)
```

Now drag the `3.0` sideways.

Something missing? See [Problems](docs/guide.md#problems). For VS Code, [install the extension](https://marketplace.visualstudio.com/items?itemName=durjay.ftlc-kernel).

## Agents

Give an agent a C++ session that lasts, with time limits and a rollback after a crash:

```sh
pip install "ftlc-kernel[mcp]"
claude mcp add ftlc -- "$(which ftlc-kernel)" mcp
```

Or let it into [the notebook you have open](docs/guide.md#in-your-open-notebook): it sees your variables, tries things without changing them, and suggests cells.

It works with [any MCP client](docs/guide.md#agents). Cells run with your full rights, so use a [sandbox](docs/design.md#sandbox) for an agent you do not watch.

## More

- [Guide](docs/guide.md): every feature, with examples
- [Limits](docs/design.md#limits): what does not work yet
- [Changelog](CHANGELOG.md) · [Contributing](CONTRIBUTING.md) · [Security](SECURITY.md)

[MIT](LICENSE) © 2026 Durjay Mishra
