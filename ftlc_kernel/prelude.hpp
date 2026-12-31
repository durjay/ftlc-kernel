// Compiled in front of every cell. Connects the cell's image to the live session (see runner.c).
#include <exception>
#include <functional>
#include <memory>
#include <any>
#include <new>
#include <string>
#include <string_view>
#include <type_traits>
#include <typeinfo>
#include <cxxabi.h>
#include <utility>
#include <iostream>
#include <cmath>       // always: FTLC names a lambda after what the names in it mean, and sin(x) means another function without it
#include <cstdio>
#include <cstring>
#include <ftl/debug.h>

namespace __jup {
struct Slot { void* p; unsigned long type, live, pad; };
#if defined __linux__ && defined __aarch64__
constexpr unsigned long table = 0x2000000000ul;
#else
constexpr unsigned long table = 0x200000000000ul;
#endif
inline void** host() { return reinterpret_cast<void**>(table); }
inline Slot& slot(int i) { return reinterpret_cast<Slot*>(table + 4096)[i]; }
}

// One heap for the whole session: memory from one cell's image is freed by another's.
extern "C" {
void* malloc(unsigned long n) { return ((void* (*)(unsigned long))__jup::host()[0])(n); }
void free(void* p) { ((void (*)(void*))__jup::host()[1])(p); }
void* calloc(unsigned long a, unsigned long b) { return ((void* (*)(unsigned long, unsigned long))__jup::host()[2])(a, b); }
void* realloc(void* p, unsigned long n) { return ((void* (*)(void*, unsigned long))__jup::host()[3])(p, n); }
void* aligned_alloc(unsigned long a, unsigned long n) {
  if (a < 16) a = 16;
  return ((void* (*)(unsigned long, unsigned long))__jup::host()[4])(a, (n + a - 1) / a * a);  // macOS wants a multiple
}
// FTLC's own versions of these two do not go through a replaced malloc.
void* memalign(unsigned long a, unsigned long n) { return aligned_alloc(a, n); }
int posix_memalign(void** out, unsigned long a, unsigned long n) {
  if (a < sizeof(void*) || a & (a - 1)) return 22;  // EINVAL
  void* p = aligned_alloc(a, n ? n : 1);
  if (!p) return 12;                                // ENOMEM
  *out = p;
  return 0;
}
unsigned long malloc_usable_size(void* p) { return p ? ((unsigned long (*)(void*))__jup::host()[5])(p) : 0; }
}

namespace jup {
inline void flush() { std::cout.flush(); std::fflush(stdout); std::cerr.flush(); std::fflush(stderr); }
// Show data of any MIME type in the notebook.
inline void display(std::string_view mime, std::string_view data) {
  flush();
  ((void (*)(const char*, long, const char*, long))__jup::host()[6])(mime.data(), long(mime.size()), data.data(), long(data.size()));
}
inline void html(std::string_view s) { display("text/html", s); }
inline void svg(std::string_view s) { display("image/svg+xml", s); }
inline void markdown(std::string_view s) { display("text/markdown", s); }
inline void json(std::string_view s) { display("application/json", s); }
}

namespace __jup {
inline void fail(std::string_view name, std::string_view what) {
  jup::flush();
  ((void (*)(const char*, long, const char*, long))host()[7])(name.data(), long(name.size()), what.data(), long(what.size()));
}

// FTLC represents vptrs and function pointers as small numbers that are assigned per build. A value that holds
// one would call the wrong function from a later cell, so walk<T> finds such types; it also fingerprints the
// layout, to catch a variable whose class was redefined since. With an ftlc that has -fnumber-file the kernel
// defines JUP_STABLE_NUMBERS: the numbers then stay the same for the whole session, and every type is kept.
struct Walk {
  unsigned long hash = 14695981039346656037ul;
  bool portable = true;
  const void* seen[256];
  int n = 0;
  void mix(const char* s) { for (; *s; ++s) hash = (hash ^ (unsigned char)*s) * 1099511628211ul; }
  void mix(unsigned long v) { hash = (hash ^ v) * 1099511628211ul; }
};
template <class T> inline char tag;
template <class T> void walk(Walk& w);
template <class T> struct Args { static void walk(Walk&) {} };
template <template <class...> class C, class... A> struct Args<C<A...>> { static void walk(Walk& w) { (__jup::walk<A>(w), ...); } };
template <class T> inline constexpr bool erased = false;
template <class S> inline constexpr bool erased<std::function<S>> = true;
template <class S> inline constexpr bool erased<std::move_only_function<S>> = true;
template <class T> inline constexpr bool erased<std::shared_ptr<T>> = true;
template <class T> inline constexpr bool erased<std::weak_ptr<T>> = true;
template <> inline constexpr bool erased<std::any> = true;
template <> inline constexpr bool erased<std::exception_ptr> = true;
template <class T, unsigned long... I> void walk_fields(Walk& w, const T* p, std::index_sequence<I...>) {
  ((w.mix(__builtin_ftl_field_name<I>(*p)), walk<std::remove_cvref_t<decltype(__builtin_ftl_field<I>(*p))>>(w)), ...);
}
template <class T, unsigned long... I> void walk_bases(Walk& w, const T* p, std::index_sequence<I...>) {
  (walk<std::remove_cvref_t<decltype(__builtin_ftl_base<I>(*p))>>(w), ...);
}
template <class T> void walk(Walk& w) {
  using U = std::remove_cv_t<T>;
  if constexpr (std::is_reference_v<U>) walk<std::remove_reference_t<U>>(w);
  else if constexpr (std::is_array_v<U>) w.mix(std::extent_v<U>), walk<std::remove_extent_t<U>>(w);
  else if constexpr (std::is_function_v<U> || std::is_member_function_pointer_v<U>) w.portable = false;
  else if constexpr (std::is_pointer_v<U>) w.mix("*"), walk<std::remove_pointer_t<U>>(w);
  else if constexpr (std::is_void_v<U>) w.mix("void");
  else if constexpr (!requires { sizeof(U); }) w.mix("incomplete");
  else {
    w.mix(sizeof(U));
    if constexpr (std::is_arithmetic_v<U>) w.mix(std::is_floating_point_v<U> ? "f" : std::is_signed_v<U> ? "i" : "u");
    else if constexpr (std::is_enum_v<U>) w.mix("enum");
    else if constexpr (erased<U>) w.portable = false;
    else if constexpr (std::is_class_v<U>) {
      for (int i = 0; i < w.n; ++i) if (w.seen[i] == &tag<U>) return;
      if (w.n == 256) { w.portable = false; return; }
      w.seen[w.n++] = &tag<U>;
      if constexpr (std::is_polymorphic_v<U>) w.portable = false;
      Args<U>::walk(w);
      constexpr const U* p = nullptr;
      if constexpr (constexpr long n = __builtin_ftl_fields(*p); n > 0) walk_fields(w, p, std::make_index_sequence<n>());
      if constexpr (constexpr long n = __builtin_ftl_bases(*p); n > 0) walk_bases(w, p, std::make_index_sequence<n>());
    }
  }
}

// Text as JSON.
inline void quote(std::string& out, std::string_view s) {
  out += '"';
  for (char c : s) {
    if (c == '"' || c == '\\') out += '\\', out += c;
    else if ((unsigned char)c < 32) { const char* hex = "0123456789abcdef"; out += "\\u00", out += hex[c >> 4 & 15], out += hex[c & 15]; }
    else out += c;
  }
  out += '"';
}

struct Stale { const char* name; };
// Storage of variable `id`. A reference variable is stored as a pointer.
template <class T> using Stored = std::conditional_t<std::is_reference_v<T>, std::remove_reference_t<T>*, std::remove_const_t<T>>;
template <class T> std::remove_reference_t<T>& get(int id) {
  Slot& s = slot(id);
  if (!s.p) s.p = aligned_alloc(alignof(Stored<T>), sizeof(Stored<T>) ? sizeof(Stored<T>) : 1);
  if constexpr (std::is_reference_v<T>) return **static_cast<Stored<T>*>(s.p);
  else return *static_cast<std::remove_reference_t<T>*>(s.p);
}
template <class T> Walk print_of() {
  Walk w;
  walk<T>(w);
#ifdef __OPTIMIZE__
  // Behind a base pointer or in a std::any there may be a map, whose layout depends on this (see Session._execute).
  if (!w.portable) w.mix("optimized");
#endif
  return w;
}
template <class T> void born(int id) {
  Walk w = print_of<T>();
  slot(id).type = w.hash, slot(id).live = w.portable ? 1 : 2;
#ifdef JUP_STABLE_NUMBERS
  slot(id).live = 1;
#endif
}
template <class T> void check(int id, const char* name) {
  Walk w = print_of<T>();
  if (slot(id).type != w.hash) throw Stale{name};
}

template <class T> void show(const T& v) {
  if constexpr (requires { v._jup_show_(); }) v._jup_show_();                    // a Figure of plot.hpp
  else if constexpr (requires { std::string_view(v._repr_html_()); }) jup::html(v._repr_html_());
  else if constexpr (requires { std::string_view(v._repr_svg_()); }) jup::svg(v._repr_svg_());
  else jup::display("text/plain;result", ftl::debug_string(v));
}
template <class F> void show_result(F&& f) {
  if constexpr (std::is_void_v<decltype(f())>) f();
  else if constexpr (std::is_same_v<std::remove_cvref_t<decltype(f())>, std::ostream>) f();  // std::cout << x
  else show(f());
}
template <class F> int guard(F&& f) {
  try { f(); return 0; }
  catch (const Stale& e) {
    fail("StaleVariable", std::string("'") + e.name + "' was created with an older definition of its type, or with another -O flag; run the cell that defines it again");
  }
  catch (const std::exception& e) { 
    int bad = 0;
    char* name = abi::__cxa_demangle(typeid(e).name(), nullptr, nullptr, &bad);
    fail(name ? name : typeid(e).name(), e.what());
    free(name);
  }
  catch (const char* e) { fail("const char*", e); }
  catch (const std::string& e) { fail("std::string", e); }
  catch (int e) { fail("int", std::to_string(e)); }
  catch (...) { fail("unknown exception", ""); }
  return 1;
}
}
namespace __jup {
// Statements run as namespace-scope initializers, which C++ runs in source order; after a failure the rest are skipped.
inline int failed = 0;
// Set in front of code from earlier cells that is compiled again but must not run (see Session._program).
inline int idle = 0;
template <class F> int step(F&& f) {
  if (!failed && !idle) failed = guard(f);
  return 0;
}
template <class T> void* room(int id) {
  Slot& s = slot(id);
  if (!s.p) s.p = aligned_alloc(alignof(Stored<T>), sizeof(Stored<T>));
  return s.p;
}
template <class T, class F> void make(int id, F&& f) {
  if constexpr (std::is_reference_v<T>) *static_cast<Stored<T>*>(room<T>(id)) = std::addressof(f());
  else ::new (room<T>(id)) Stored<T>(f());
  born<T>(id);
}
template <class T> void move_in(T& to, T& from) {
  if constexpr (std::is_array_v<T>) for (unsigned long i = 0; i < std::extent_v<T>; ++i) move_in(to[i], from[i]);
  else ::new (static_cast<void*>(std::addressof(to))) T(std::move(from));
}
}
