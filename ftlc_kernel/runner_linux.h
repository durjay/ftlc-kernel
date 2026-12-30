// Linux x86-64: an FTLC program built with -pie is a static ELF file that relocates itself and sets up its own thread
// register (%fs), so loading is mapping it and entering it like the kernel would: with argc, argv, the environment and
// the auxiliary vector on the stack.
//
// Its system calls are inlined, so nothing can be bound. A seccomp filter turns two of them into SIGSYS, only when they
// come from the address range that holds cell images (programs that a cell starts are not affected):
//   exit_group        ends the cell and returns to the runner
//   ioctl(1|2, TCGETS) says "a terminal", which makes output line-buffered, so it streams
//
// While a cell runs, %fs is the cell's. glibc finds errno, its malloc caches and more through %fs, so callbacks and the
// signal handler must not call into it. That is also why the session heap below is not glibc's.
#include <dirent.h>
#include <elf.h>
#include <linux/audit.h>
#include <linux/filter.h>
#include <linux/seccomp.h>
#include <signal.h>
#include <stddef.h>
#include <sys/prctl.h>
#include <sys/resource.h>
#include <sys/syscall.h>
#include <ucontext.h>
#ifndef __x86_64__
#error "the Linux loader is for x86-64 only"
#endif

#define CALLBACK static __attribute__((force_align_arg_pointer))
#define IMAGES 0x210000000000ul        // cell images live in [IMAGES, IMAGES_END)
#define IMAGES_END 0x220000000000ul

static inline long raw(long n, long a, long b, long c, long d, long e, long f) {
    register long r10 __asm__("r10") = d, r8 __asm__("r8") = e, r9 __asm__("r9") = f;
    __asm__ volatile("syscall" : "+a"(n) : "D"(a), "S"(b), "d"(c), "r"(r10), "r"(r8), "r"(r9) : "rcx", "r11", "memory");
    return n;
}
static long raw_io(long nr, int fd, const void* p, size_t n) {
    long r;
    do r = raw(nr, fd, (long)p, (long)n, 0, 0, 0); while (r == -4);  // EINTR
    return r;
}
static long raw_write(int fd, const void* p, size_t n) { return raw_io(SYS_write, fd, p, n); }
static long raw_read(int fd, void* p, size_t n) { return raw_io(SYS_read, fd, p, n); }
static _Noreturn void raw_exit(int code) { for (;;) raw(SYS_exit_group, code, 0, 0, 0, 0, 0); }
static void relax(void) { raw(SYS_sched_yield, 0, 0, 0, 0, 0, 0); }

// ---- the session heap: size classes in 4 MB segments, one lock per class, no thread-local state.
#define SEG (4ul << 20)
#define HEAD 4096ul
#define CLASSES 64
#define OURS 0x6a75702d68656170ul
struct seg { size_t magic, size, mapped, first; int cls; };   // blocks of `size` from offset `first`; cls -1: one large block
struct cls { atomic_flag lock; void* free; char *next, *end; } __attribute__((aligned(64)));
static struct cls heap[CLASSES];

static void* map_aligned(size_t n) {
    long p = raw(SYS_mmap, 0, (long)(n + SEG), PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS | MAP_NORESERVE, -1, 0);
    if (p < 0 && p > -4096) return 0;
    size_t at = ((size_t)p + SEG - 1) & ~(SEG - 1), before = at - (size_t)p, after = SEG - before;
    if (before) raw(SYS_munmap, p, (long)before, 0, 0, 0, 0);
    if (after) raw(SYS_munmap, (long)(at + n), (long)after, 0, 0, 0, 0);
    return (void*)at;
}
// Classes: 16, 32, 48, 64, then four per doubling up to 512 KB.
static int class_of(size_t n) {
    if (n <= 64) return n ? (int)((n - 1) / 16) : 0;
    int top = 63 - __builtin_clzl(n - 1);                     // 2^top < n <= 2^(top+1)
    return 4 + (top - 6) * 4 + (int)((n - 1) >> (top - 2) & 3);
}
static size_t class_size(int c) {
    if (c < 4) return (size_t)(c + 1) * 16;
    c -= 4;
    return (size_t)(5 + (c & 3)) << (c / 4 + 4);
}
static struct seg* seg_of(void* p) {
    struct seg* s = (struct seg*)((size_t)p & ~(SEG - 1));
    // Not the start of a block of this heap: crash the cell, keep the session.
    if (s->magic != OURS || ((size_t)p - (size_t)s - s->first) % s->size) {
        static const char m[] = "ftlc-kernel: free or realloc of a pointer that malloc did not return\n";
        raw_write(2, m, sizeof m - 1);
        __builtin_trap();
    }
    return s;
}
static void* large(size_t n, size_t align) {
    size_t off = align > HEAD ? align : HEAD;
    if (off >= SEG || n > (1ul << 46)) return 0;
    size_t total = (off + n + 4095) & ~4095ul;
    struct seg* s = map_aligned(total);
    if (!s) return 0;
    s->magic = OURS, s->size = total - off, s->mapped = total, s->first = off, s->cls = -1;
    return (char*)s + off;
}
CALLBACK void* heap_malloc(size_t n) {
    if (n > (512ul << 10)) return large(n, 16);
    int c = class_of(n);
    struct cls* h = &heap[c];
    size_t size = class_size(c);
    while (atomic_flag_test_and_set_explicit(&h->lock, memory_order_acquire)) relax();
    void* p = h->free;
    if (p) h->free = *(void**)p;
    else {
        if ((size_t)(h->end - h->next) < size) {
            struct seg* s = map_aligned(SEG);
            if (!s) {
                atomic_flag_clear_explicit(&h->lock, memory_order_release);
                return 0;
            }
            s->magic = OURS, s->size = size, s->mapped = SEG, s->cls = c;
            // Blocks start at a multiple of their size's power of two, so power-of-two classes are aligned to their size.
            size_t first = size & (~size + 1);
            s->first = first > HEAD ? first : HEAD;
            h->next = (char*)s + s->first, h->end = (char*)s + SEG;
        }
        p = h->next, h->next += size;
    }
    atomic_flag_clear_explicit(&h->lock, memory_order_release);
    return p;
}
CALLBACK void heap_free(void* p) {
    if (!p) return;
    struct seg* s = seg_of(p);
    if (s->cls < 0) {
        raw(SYS_munmap, (long)s, (long)s->mapped, 0, 0, 0, 0);
        return;
    }
    struct cls* h = &heap[s->cls];
    while (atomic_flag_test_and_set_explicit(&h->lock, memory_order_acquire)) relax();
    *(void**)p = h->free, h->free = p;
    atomic_flag_clear_explicit(&h->lock, memory_order_release);
}
CALLBACK size_t heap_size(void* p) { return p ? seg_of(p)->size : 0; }
CALLBACK void* heap_calloc(size_t a, size_t b) {
    size_t n;
    if (__builtin_mul_overflow(a, b, &n)) return 0;
    void* p = heap_malloc(n);
    if (p && seg_of(p)->cls >= 0) memset(p, 0, n);            // a large block is fresh from the kernel
    return p;
}
CALLBACK void* heap_realloc(void* p, size_t n) {
    if (!p) return heap_malloc(n);
    size_t have = heap_size(p);
    if (n <= have && (n >= have / 2 || have <= 64)) return p;
    void* q = heap_malloc(n);
    if (!q) return 0;
    memcpy(q, p, n < have ? n : have);
    heap_free(p);
    return q;
}
CALLBACK void* heap_aligned(size_t align, size_t n) {
    if (align & (align - 1)) return 0;
    if (align <= 16) return heap_malloc(n);
    size_t want = n > align ? n : align;
    if (want > (512ul << 10)) return large(n, align);
    return heap_malloc(want & (want - 1) ? 1ul << (64 - __builtin_clzl(want)) : want);
}
static void heap_table(void** fn) {
    void* f[] = {(void*)heap_malloc, (void*)heap_free, (void*)heap_calloc, (void*)heap_realloc, (void*)heap_aligned, (void*)heap_size};
    memcpy(fn, f, sizeof f);
}

// ---- leaving a cell
static sigjmp_buf cell_exit;
static long cell_tid, host_fs;
#define ARCH_SET_FS_ 0x1002
#define ARCH_GET_FS_ 0x1003
static void on_sigsys(int sig, siginfo_t* si, void* uc) {
    greg_t* r = ((ucontext_t*)uc)->uc_mcontext.gregs;
    (void)sig;
    if (si->si_syscall == SYS_ioctl) {
        memset((void*)r[REG_RDX], 0, 36);                     // the kernel's struct termios
        r[REG_RAX] = 0;
        return;
    }
    // A thread, or a process the cell forked: it really exits.
    if (raw(SYS_gettid, 0, 0, 0, 0, 0, 0) != cell_tid) raw_exit((int)r[REG_RDI]);
    raw(SYS_arch_prctl, ARCH_SET_FS_, host_fs, 0, 0, 0, 0);   // from here on glibc works again
    cell_code = (int)r[REG_RDI];
    siglongjmp(cell_exit, 1);
}

// ---- loading
typedef uint64_t entry_fn;
static uint64_t next_image = IMAGES;
static Elf64_auxv_t aux[64];
static int n_aux;
static uint64_t image_phdr, image_phnum;

static entry_fn load(const char* path, const char** err) {
    int fd = open(path, O_RDONLY | O_CLOEXEC);
    struct stat st;
    if (fd < 0 || fstat(fd, &st)) return *err = "cannot open the cell image", 0;
    uint8_t* f = mmap(0, (size_t)st.st_size, PROT_READ, MAP_PRIVATE, fd, 0);
    close(fd);
    if (f == MAP_FAILED) return *err = "cannot map the cell image", 0;
    Elf64_Ehdr* h = (void*)f;
    if (memcmp(h->e_ident, ELFMAG, SELFMAG) || h->e_type != ET_DYN || h->e_machine != EM_X86_64)
        return *err = "not a position-independent x86-64 ELF file (is -pie missing?)", 0;
    Elf64_Phdr* ph = (void*)(f + h->e_phoff);
    uint64_t end = 0;
    for (int i = 0; i < h->e_phnum; ++i) {
        if (ph[i].p_type == PT_INTERP) return *err = "unexpected ELF layout (FTLC version?)", 0;
        if (ph[i].p_type == PT_LOAD && ph[i].p_vaddr + ph[i].p_memsz > end) end = ph[i].p_vaddr + ph[i].p_memsz;
    }
    end = (end + 4095) & ~4095ul;
    if (!end || next_image + end + 65536 > IMAGES_END) return *err = "out of address space for cell images", 0;
    uint8_t* m = mmap((void*)next_image, end, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS | MAP_FIXED_NOREPLACE, -1, 0);
    if (m != (void*)next_image) return *err = "the address range for cell images is taken", 0;
    // Copied, not file-mapped: the next cell overwrites the file.
    for (int i = 0; i < h->e_phnum; ++i)
        if (ph[i].p_type == PT_LOAD) memcpy(m + ph[i].p_vaddr, f + ph[i].p_offset, ph[i].p_filesz);
    for (int i = 0; i < h->e_phnum; ++i)
        if (ph[i].p_type == PT_LOAD && !(ph[i].p_flags & PF_W)) {
            uint64_t a = ph[i].p_vaddr & ~4095ul, b = (ph[i].p_vaddr + ph[i].p_memsz + 4095) & ~4095ul;
            if (mprotect(m + a, b - a, PROT_READ | (ph[i].p_flags & PF_X ? PROT_EXEC : 0)))
                return *err = "mprotect refused executable memory", 0;
        }
    image_phdr = (uint64_t)m + h->e_phoff, image_phnum = h->e_phnum;
    uint64_t entry = (uint64_t)m + h->e_entry;
    next_image += (end + 65535) & ~65535ul;                   // at least the page rounding apart
    munmap(f, (size_t)st.st_size);
    return entry;
}
static __attribute__((noinline)) void enter(entry_fn go, const char* path) {
    extern char** environ;
    int env = 0;
    while (environ[env]) ++env;
    cell_tid = raw(SYS_gettid, 0, 0, 0, 0, 0, 0);
    if (sigsetjmp(cell_exit, 1)) return;
    // What the kernel puts on a new program's stack: argc, argv, 0, environment, 0, auxiliary vector.
    size_t words = (size_t)(3 + env + 1 + 2 * n_aux + 2);
    uint64_t* sp = (uint64_t*)(((uint64_t)__builtin_alloca(words * 8 + 16) + 15) & ~15ul);
    size_t k = 0;
    sp[k++] = 1, sp[k++] = (uint64_t)path, sp[k++] = 0;
    for (int i = 0; i < env; ++i) sp[k++] = (uint64_t)environ[i];
    sp[k++] = 0;
    for (int i = 0; i < n_aux; ++i) {
        uint64_t t = aux[i].a_type, v = aux[i].a_un.a_val;
        if (t == AT_PHDR) v = image_phdr;
        if (t == AT_PHNUM) v = image_phnum;
        if (t == AT_ENTRY) v = go;
        if (t == AT_BASE) v = 0;
        sp[k++] = t, sp[k++] = v;
    }
    sp[k++] = AT_NULL, sp[k++] = 0;
    __asm__ volatile("mov %0, %%rsp\n\txor %%edx, %%edx\n\txor %%ebp, %%ebp\n\tjmp *%1" : : "r"(sp), "a"(go) : "memory", "rdx");
    __builtin_unreachable();
}
static int threads(void) {
    int n = 0;
    DIR* d = opendir("/proc/self/task");
    if (!d) return 1;
    for (struct dirent* e; (e = readdir(d));) n += e->d_name[0] != '.';
    closedir(d);
    return n;
}
static void platform_init(void) {
    int fd = open("/proc/self/auxv", O_RDONLY | O_CLOEXEC);
    Elf64_auxv_t a;
    while (n_aux < 64 && read(fd, &a, sizeof a) == sizeof a && a.a_type != AT_NULL) aux[n_aux++] = a;
    close(fd);
    raw(SYS_arch_prctl, ARCH_GET_FS_, (long)&host_fs, 0, 0, 0, 0);
    struct rlimit none = {0, 0};
    setrlimit(RLIMIT_CORE, &none);                            // a crash is a normal event here
    struct sigaction sa = {0};
    sa.sa_sigaction = on_sigsys, sa.sa_flags = SA_SIGINFO | SA_NODEFER;
    sigaction(SIGSYS, &sa, 0);
#define FIELD(x) (unsigned)offsetof(struct seccomp_data, x)
#define LOAD(at) BPF_STMT(BPF_LD | BPF_W | BPF_ABS, at)
#define SAME(v, yes, no) BPF_JUMP(BPF_JMP | BPF_JEQ | BPF_K, v, yes, no)
#define ATLEAST(v, yes, no) BPF_JUMP(BPF_JMP | BPF_JGE | BPF_K, v, yes, no)
    struct sock_filter code[] = {
        LOAD(FIELD(arch)), SAME(AUDIT_ARCH_X86_64, 0, 12),
        LOAD(FIELD(instruction_pointer) + 4),
        ATLEAST((unsigned)(IMAGES >> 32), 0, 10), ATLEAST((unsigned)(IMAGES_END >> 32), 9, 0),
        LOAD(FIELD(nr)), SAME(SYS_exit_group, 6, 0), SAME(SYS_ioctl, 0, 6),
        LOAD(FIELD(args[1])), SAME(0x5401, 0, 4),             // TCGETS
        LOAD(FIELD(args[0])), SAME(1, 1, 0), SAME(2, 0, 1),
        BPF_STMT(BPF_RET | BPF_K, SECCOMP_RET_TRAP), BPF_STMT(BPF_RET | BPF_K, SECCOMP_RET_ALLOW),
    };
    struct sock_fprog prog = {sizeof code / sizeof *code, code};
    if (prctl(PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0) || prctl(PR_SET_SECCOMP, SECCOMP_MODE_FILTER, &prog)) {
        perror("ftlc-kernel: seccomp is not available");
        _exit(4);
    }
}
