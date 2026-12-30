// macOS arm64: an FTLC program is a small Mach-O executable. dyld's part is done by hand here: copy segments,
// rebase, bind. `_exit` and `isatty` are imports, so the runner binds its own.
#include <libkern/OSCacheControl.h>
#include <mach-o/loader.h>
#include <mach/mach.h>
#include <malloc/malloc.h>
#include <dlfcn.h>

#define raw_write write
#define raw_read read
#define raw_exit _exit
#define CALLBACK static
static void relax(void) { sched_yield(); }

static jmp_buf cell_exit;
static pthread_t cell_thread;
static pid_t cell_pid;
static void hook_exit(int code) {
    // Another thread, or a process the cell forked: it really exits.
    if (getpid() != cell_pid || !pthread_equal(pthread_self(), cell_thread)) _exit(code);
    cell_code = code;
    longjmp(cell_exit, 1);
}
// Programs that use functions of the system beyond FTLC's own end with exit(). What is registered with atexit belongs to this process and has to wait.
static void hook_flush_exit(int code) { fflush(NULL), hook_exit(code); }
static int hook_isatty(int fd) { return fd == 1 || fd == 2 || isatty(fd); }  // line-buffered: output streams

static uint64_t uleb(const uint8_t** p) {
    uint64_t r = 0;
    for (int s = 0;; s += 7) {
        uint8_t b = *(*p)++;
        r |= (uint64_t)(b & 127) << s;
        if (!(b & 128)) return r;
    }
}
typedef int (*entry_fn)(int, char**, char**, char**);
static entry_fn load(const char* path, const char** err) {
    int fd = open(path, O_RDONLY);
    struct stat st;
    if (fd < 0 || fstat(fd, &st)) return *err = "cannot open the cell image", NULL;
    uint8_t* f = mmap(0, (size_t)st.st_size, PROT_READ, MAP_PRIVATE, fd, 0);
    close(fd);
    if (f == MAP_FAILED) return *err = "cannot map the cell image", NULL;
    struct mach_header_64* h = (void*)f;
    if (h->magic != MH_MAGIC_64) return *err = "not a 64-bit Mach-O image", NULL;
    struct segment_command_64* seg[16];
    int n = 0;
    uint64_t base = UINT64_MAX, end = 0, entry = 0;
    struct dyld_info_command* di = 0;
    uint8_t* c = (uint8_t*)(h + 1);
    for (uint32_t i = 0; i < h->ncmds; ++i) {
        struct load_command* l = (void*)c;
        if (l->cmd == LC_SEGMENT_64) {
            if (n == 16) return *err = "too many segments", NULL;
            struct segment_command_64* s = seg[n++] = (void*)c;
            if (s->vmaddr + s->vmsize > end) end = s->vmaddr + s->vmsize;
            if (!strcmp(s->segname, "__TEXT")) base = s->vmaddr;
        } else if (l->cmd == LC_DYLD_INFO_ONLY) di = (void*)c;
        else if (l->cmd == LC_MAIN) entry = ((struct entry_point_command*)c)->entryoff;
        else if (l->cmd == LC_LOAD_DYLIB) dlopen((char*)c + ((struct dylib_command*)c)->dylib.name.offset, RTLD_LAZY | RTLD_GLOBAL);
        c += l->cmdsize;
    }
    if (!di || !entry || base == UINT64_MAX) return *err = "unexpected Mach-O layout (FTLC version?)", NULL;
    uint8_t* m = mmap(0, end - base, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANON, -1, 0);
    if (m == MAP_FAILED) return *err = "out of address space", NULL;
    for (int i = 0; i < n; ++i)
        if (seg[i]->filesize) memcpy(m + (seg[i]->vmaddr - base), f + seg[i]->fileoff, seg[i]->filesize);
    uint64_t slide = (uint64_t)m - base, a = 0;
#define FIX (*(uint64_t*)a += slide, a += 8)
    for (const uint8_t *p = f + di->rebase_off, *e = p + di->rebase_size; p < e;) {
        uint8_t b = *p++, im = b & REBASE_IMMEDIATE_MASK;
        uint64_t k, skip;
        switch (b & REBASE_OPCODE_MASK) {
            case REBASE_OPCODE_DONE: p = e; break;
            case REBASE_OPCODE_SET_TYPE_IMM: break;
            case REBASE_OPCODE_SET_SEGMENT_AND_OFFSET_ULEB: a = seg[im]->vmaddr + slide + uleb(&p); break;
            case REBASE_OPCODE_ADD_ADDR_ULEB: a += uleb(&p); break;
            case REBASE_OPCODE_ADD_ADDR_IMM_SCALED: a += im * 8u; break;
            case REBASE_OPCODE_DO_REBASE_IMM_TIMES: for (k = im; k--;) FIX; break;
            case REBASE_OPCODE_DO_REBASE_ULEB_TIMES: for (k = uleb(&p); k--;) FIX; break;
            case REBASE_OPCODE_DO_REBASE_ADD_ADDR_ULEB: FIX; a += uleb(&p); break;
            case REBASE_OPCODE_DO_REBASE_ULEB_TIMES_SKIPPING_ULEB:
                for (k = uleb(&p), skip = uleb(&p); k--; a += skip) FIX;
                break;
            default: return *err = "unknown rebase opcode", NULL;
        }
    }
    const char* sym = "";
    for (const uint8_t *p = f + di->bind_off, *e = p + di->bind_size; p < e;) {
        uint8_t b = *p++, im = b & BIND_IMMEDIATE_MASK;
        switch (b & BIND_OPCODE_MASK) {
            case BIND_OPCODE_DONE: p = e; break;
            case BIND_OPCODE_SET_DYLIB_ORDINAL_IMM: case BIND_OPCODE_SET_TYPE_IMM: break;
            case BIND_OPCODE_SET_DYLIB_ORDINAL_ULEB: uleb(&p); break;
            case BIND_OPCODE_SET_SYMBOL_TRAILING_FLAGS_IMM: sym = (const char*)p, p += strlen(sym) + 1; break;
            case BIND_OPCODE_SET_SEGMENT_AND_OFFSET_ULEB: a = seg[im]->vmaddr + slide + uleb(&p); break;
            case BIND_OPCODE_DO_BIND: {
                void* v = !strcmp(sym, "__exit") ? (void*)hook_exit
                        : !strcmp(sym, "_exit") ? (void*)hook_flush_exit
                        : !strcmp(sym, "_isatty") ? (void*)hook_isatty : dlsym(RTLD_DEFAULT, sym + 1);
                if (!v) return *err = "unresolved import", NULL;
                *(void**)a = v, a += 8;
                break;
            }
            default: return *err = "unknown bind opcode", NULL;
        }
    }
    for (int i = 0; i < n; ++i)
        if (seg[i]->initprot & PROT_EXEC) {
            uint8_t* at = m + (seg[i]->vmaddr - base);
            if (mprotect(at, seg[i]->vmsize, PROT_READ | PROT_EXEC)) return *err = "mprotect refused executable memory", NULL;
            sys_icache_invalidate(at, seg[i]->vmsize);
        }
    munmap(f, (size_t)st.st_size);
    return (entry_fn)(m + entry);
}
static int threads(void) {
    thread_act_array_t l;
    mach_msg_type_number_t n = 1;
    if (task_threads(mach_task_self(), &l, &n)) return 1;
    for (unsigned i = 0; i < n; ++i) mach_port_deallocate(mach_task_self(), l[i]);
    vm_deallocate(mach_task_self(), (vm_address_t)l, n * sizeof *l);
    return (int)n;
}
static void enter(entry_fn go, const char* path) {
    extern char** environ;
    char* av[] = {(char*)path, 0};
    cell_thread = pthread_self(), cell_pid = getpid();
    if (!setjmp(cell_exit)) hook_exit(go(1, av, environ, environ));
}
static void platform_init(void) {}
static void heap_table(void** fn) {
    void* f[] = {malloc, free, calloc, realloc, aligned_alloc, (void*)malloc_size};
    memcpy(fn, f, sizeof f);
}
