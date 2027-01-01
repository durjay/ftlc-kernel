# C++ notebooks (FTLC)

C++ notebooks that answer in milliseconds. This extension adds to [ftlc-kernel](https://github.com/durjay/ftlc-kernel), a Jupyter kernel for C++23:

![Replay in VS Code: at step 155 of 224, n is 9,232, the peak of the curve. The values stand beside the code, and the history of each variable below](https://raw.githubusercontent.com/durjay/ftlc-kernel/main/docs/media/vscode.png)

- **Drag a number**, and the code and the plot follow. Each step is a freshly compiled C++ program.
- **Try a whole range** of values for a number, and click the curve you like
- **Drag a result**, such as `stat("Distance", d)`, and the number that gives it is found
- **Live**: cells run while you type, and then the cells that use them
- **Replay** a cell: go through its steps forwards and backwards, with the values beside the code, or jump to where `n > 9000`
- **Surfaces** to turn and **animations** that play
- **Sliders** from `slider("Each month", 0, 2000)`
- **Members** after `.` and `->`, of the values that are live in the notebook

## Start

You need an Apple silicon Mac or Linux, Python 3.12 or later, and a C compiler (`cc`).

```sh
curl -fsSL https://ftlc.sh | bash            # the FTLC compiler
pip install "ftlc-kernel[languages]"
ftlc-kernel install
```

Open a notebook, choose the kernel **C++23 (FTLC)**, and run:

```cpp
double omega = 3.0;
plot([&](double x) { return sin(omega * x) * exp(-x / 4); }, 0, 10)
```

Click **Drag its numbers** below the plot. VS Code asks once whether this extension may run code in the kernel, which is how the plot follows.

[Guide](https://github.com/durjay/ftlc-kernel/blob/main/docs/guide.md) · [Problems and ideas](https://github.com/durjay/ftlc-kernel/issues)
