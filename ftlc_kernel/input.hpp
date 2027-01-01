// std::cin, scanf and the like in a cell. Standard input is a file that grows when the front end has asked for a line (see Session._feed).
// All of them read through stdin, so they can take turns, also within a line.
#pragma once
#include <cstdarg>
#include <cstdio>
#include <cstring>
#include <iostream>
#include <streambuf>
namespace __jup {
// At the end of the file: asks for a line. Comes back when there is one, or none will come.
inline bool more() {
  jup::display("application/x-jup-input", "");
  std::clearerr(stdin);
  int c = std::getc(stdin);
  return c != EOF && std::ungetc(c, stdin) != EOF;
}
inline int key() {
  std::clearerr(stdin);
  int c = std::getc(stdin);
  return c == EOF && more() ? std::getc(stdin) : c;
}
struct Keyboard : std::streambuf {
  int last = EOF;
  int_type underflow() override { int c = key(); return c == EOF ? traits_type::eof() : std::ungetc(c, stdin); }
  int_type uflow() override { last = key(); return last == EOF ? traits_type::eof() : last; }
  int_type pbackfail(int_type c) override {
    if (traits_type::eq_int_type(c, traits_type::eof())) c = last;
    last = EOF;
    return c == EOF ? traits_type::eof() : std::ungetc(c, stdin);
  }
};
inline Keyboard keyboard;
inline const bool listening = (std::cin.rdbuf(&keyboard), true);

inline int values(const char* f) {                                          // how many a format stores
  int n = 0;
  for (; *f; ++f) if (*f == '%') {
    if (*++f == '%') continue;
    bool kept = *f != '*';
    while (*f && std::strchr("*0123456789hlLjzt'$m", *f)) ++f;
    if (!*f) break;
    n += kept && *f != 'n';
    if (*f == '[') { if (*++f == '^') ++f; if (*f == ']') ++f; while (*f && *f != ']') ++f; if (!*f) break; }
  }
  return n;
}
}
// The line may end before scanf has all its values. Then it starts over at the same place, with one line more.
inline int jup_vfscanf(FILE* f, const char* format, va_list all) {
  long at = f == stdin ? std::ftell(f) : -1;
  for (int want = __jup::values(format);;) {
    va_list now;
    va_copy(now, all);
    int got = std::vfscanf(f, format, now);
    va_end(now);
    if (at < 0 || (got < 0 ? 0 : got) >= want || !std::feof(f)) return got;
    bool more = __jup::more();
    if (!more) return got;
    std::clearerr(f), std::fseek(f, at, SEEK_SET);
  }
}
__attribute__((format(scanf, 2, 3))) inline int jup_fscanf(FILE* f, const char* format, ...) { va_list a; va_start(a, format); int n = jup_vfscanf(f, format, a); va_end(a); return n; }
__attribute__((format(scanf, 1, 2))) inline int jup_scanf(const char* format, ...) { va_list a; va_start(a, format); int n = jup_vfscanf(stdin, format, a); va_end(a); return n; }
inline int jup_getchar() { return __jup::key(); }
inline int jup_fgetc(FILE* f) { return f == stdin ? __jup::key() : std::fgetc(f); }
inline int jup_getc(FILE* f) { return jup_fgetc(f); }
inline char* jup_fgets(char* to, int n, FILE* f) {
  if (f == stdin && n > 1) { int c = __jup::key(); if (c == EOF) return nullptr; std::ungetc(c, f); }
  return std::fgets(to, n, f);
}
namespace std { using ::jup_scanf; using ::jup_fscanf; using ::jup_getchar; using ::jup_fgetc; using ::jup_getc; using ::jup_fgets; }
#undef scanf
#undef fscanf
#undef getchar
#undef fgetc
#undef getc
#undef fgets
#define scanf jup_scanf
#define fscanf jup_fscanf
#define getchar jup_getchar
#define fgetc jup_fgetc
#define getc jup_getc
#define fgets jup_fgets
