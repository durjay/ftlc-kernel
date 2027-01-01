// Session runner: holds the live state of a notebook and loads each compiled cell into itself.
//
// FTLC has no shared libraries, so a cell is an ordinary executable that the runner maps by hand and enters.
// A cell "exits" back into the runner while its image, heap and threads stay alive. The platform files say how:
// runner_macos.h (Mach-O, arm64) and runner_linux.h (ELF, x86-64 and arm64).
//
// Every cell runs in a fork of the session. The parent keeps the state from before the cell; if the cell
// crashes or is killed (interrupt), the parent carries on and the session is unchanged. On success the child
// becomes the session and the parent leaves. After a trial ("?" in front of the request) the child always leaves.
#define _GNU_SOURCE
#include <fcntl.h>
#include <poll.h>
#include <pthread.h>
#include <sched.h>
#include <setjmp.h>
#include <signal.h>
#include <stdatomic.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

// Keep in step with prelude.hpp. Some arm64 Linux kernels have only 39 bits of addresses.
#if defined __linux__ && defined __aarch64__
#define TABLE ((void*)0x2000000000)
#else
#define TABLE ((void*)0x200000000000)
#endif
#define SLOTS 65536
struct slot { void* p; uint64_t type; uint64_t live; uint64_t pad; };
struct table { void* fn[512]; struct slot slot[SLOTS]; };
static struct table* T;
static int ctl;
static int cell_code;

// Each platform file defines raw_write, raw_read, raw_exit, CALLBACK, entry_fn, load, enter, threads, heap_table and
// platform_init. Code marked CALLBACK runs on the cell's side: on Linux the C library's thread-local state is out of
// reach there, so callbacks use only raw_* calls, memcpy and atomics.
#ifdef __APPLE__
#include "runner_macos.h"
#else
#include "runner_linux.h"
#endif

static double now(void) {
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return t.tv_sec * 1e3 + t.tv_nsec / 1e6;
}
static void lock(atomic_flag* f) {
    while (atomic_flag_test_and_set_explicit(f, memory_order_acquire)) relax();
}
static void unlock(atomic_flag* f) { atomic_flag_clear_explicit(f, memory_order_release); }
static void put(const void* p, size_t n) {
    for (const char* c = p; n;) {
        long w = raw_write(ctl, c, n);
        if (w <= 0) raw_exit(0);
        c += w, n -= (size_t)w;
    }
}
static char* decimal(char* at, size_t v) {
    char d[24];
    int n = 0;
    do d[n++] = (char)('0' + v % 10); while (v /= 10);
    while (n) *at++ = d[--n];
    return at;
}
// A frame: one text line "<event> <a> <b>\n", then a + b raw bytes.
static atomic_flag frame_lock = ATOMIC_FLAG_INIT, display_lock = ATOMIC_FLAG_INIT;
static void frame(const char* ev, const void* a, size_t na, const void* b, size_t nb) {
    char h[96], *e = h;
    while (*ev) *e++ = *ev++;
    *e++ = ' ', e = decimal(e, na), *e++ = ' ', e = decimal(e, nb), *e++ = '\n';
    lock(&frame_lock);
    put(h, (size_t)(e - h)), put(a, na), put(b, nb);
    unlock(&frame_lock);
}
// Waits for the kernel to take the frame, so that output printed later cannot overtake it.
CALLBACK void api_display(const char* mime, long nm, const char* data, long nd) {
    char ack;
    lock(&display_lock);
    frame("display", mime, (size_t)nm, data, (size_t)nd);
    if (raw_read(ctl, &ack, 1) != 1) raw_exit(0);
    unlock(&display_lock);
}
CALLBACK void api_error(const char* name, long nn, const char* what, long nw) { frame("error", name, (size_t)nn, what, (size_t)nw); }

static void run(const char* path, int slots, const char* err) {
    char msg[96];
    cell_code = 0;
    double t0 = now();
    entry_fn go = err ? 0 : load(path, &err);
    double t1 = now();
    if (go) enter(go, path);
    else {
        api_error("LoadError", 9, err, (long)strlen(err));
        cell_code = 1;
    }
    int n = snprintf(msg, sizeof msg, "%d %.3f %.3f %d", cell_code, t1 - t0, now() - t1, threads());
    // One digit per slot: 0 empty, 1 kept, 2 holds a value that only this image can use
    static char live[SLOTS];
    size_t at = 0;
    for (int i = 0; i < slots; ++i) live[at++] = (char)('0' + (T->slot[i].live & 3));
    frame("done", msg, (size_t)n, live, at);
}
int main(int argc, char** argv) {
    ctl = atoi(argv[1]);
    (void)argc;
    T = mmap(TABLE, sizeof *T, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANON, -1, 0);
    if (T != TABLE) return 3;
    heap_table(T->fn);
    T->fn[6] = (void*)api_display, T->fn[7] = (void*)api_error;
    platform_init();
    char line[4096];
    for (;;) {
        size_t n = 0;
        for (char c; n < sizeof line - 1;) {
            if (read(ctl, &c, 1) != 1) _exit(0);
            if (c == '\n') break;
            if (c == 'k' && !n) continue;                // the answer to a cell that was stopped while it waited in api_display
            line[n++] = c;
        }
        line[n] = 0;
        int ok[2];
        char pid[32], b = 0;
        // fork copies only the calling thread, so a session with live threads runs without a snapshot.
        int snapshot = threads() == 1 && !pipe(ok);
        pid_t child = snapshot ? fork() : 0;
        if (child > 0) {
            close(ok[1]);
            // If the engine dies, nobody can stop an endless cell any more. So look once a second, and end it here.
            struct pollfd end = {ok[0], POLLIN, 0};
            while (poll(&end, 1, 1000) <= 0)
                if (recv(ctl, &b, 1, MSG_PEEK | MSG_DONTWAIT) == 0) kill(child, SIGKILL), _exit(0);
            b = 0;
            while (read(ok[0], &b, 1) < 0) {}
            if (b) _exit(0);
            close(ok[0]);
            int st = 0;
            waitpid(child, &st, 0);
            int k = snprintf(pid, sizeof pid, "%d", WIFSIGNALED(st) ? WTERMSIG(st) : -WEXITSTATUS(st));
            frame("crash", pid, (size_t)k, "", 0);
            continue;
        }
        int k = snprintf(pid, sizeof pid, "%d %d", getpid(), snapshot && child == 0);
        frame("start", pid, (size_t)k, "", 0);
        int trial = line[0] == '?';
        char* path = line;
        long slots = strtol(line + trial, &path, 10);  // "<slots> <path>"
        run(path + 1, slots < SLOTS ? (int)slots : SLOTS, trial && !snapshot ? "a trial cannot be undone while the session has running threads" : 0);
        if (trial && snapshot) raw_exit(0);
        if (snapshot) close(ok[0]), b = 1, raw_write(ok[1], &b, 1), close(ok[1]);
    }
}
