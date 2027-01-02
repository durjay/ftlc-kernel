// scanf, getchar, getline, fread, read and the like in a C or C++ cell. Standard input is a file that grows when the front end has asked for a line
// (see Session._feed). FTLC has a C library of its own without funopen or fopencookie, so each function is replaced.
// JUP_OWN_x: the cell has an x of its own.
#pragma once
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/uio.h>
#include <unistd.h>
#ifdef __cplusplus
extern "C" {
#define JUP_FN inline
#define JUP_LIBC inline
inline void jup_ask() { jup::display("application/x-jup-input", ""); }
#else
#define JUP_FN static inline
#define JUP_LIBC
#if defined __linux__ && defined __aarch64__
#define JUP_TABLE 0x2000000000ul
#else
#define JUP_TABLE 0x200000000000ul
#endif
static inline void jup_ask(void) {                                        // as in prelude.hpp
  fflush(stdout), fflush(stderr);
  ((void (*)(const char*, long, const char*, long))((void**)JUP_TABLE)[6])("application/x-jup-input", 23, "", 0);
}
#endif

// At the end of the file: asks for a line. Comes back when there is one, or none will come.
JUP_FN int jup_more(void) {
  jup_ask();
  clearerr(stdin);
  int c = getc(stdin);
  return c != EOF && ungetc(c, stdin) != EOF;
}
JUP_FN int jup_key(void) {
  clearerr(stdin);
  int c = getc(stdin);
  return c == EOF && jup_more() ? getc(stdin) : c;
}
JUP_FN int jup_values(const char* f) {                                    // how many a format stores
  int n = 0;
  for (; *f; ++f) if (*f == '%') {
    if (*++f == '%') continue;
    int kept = *f != '*';
    while (*f && strchr("*0123456789hlLjzt'$m", *f)) ++f;
    if (!*f) break;
    n += kept && *f != 'n';
    if (*f == '[') { if (*++f == '^') ++f; if (*f == ']') ++f; while (*f && *f != ']') ++f; if (!*f) break; }
  }
  return n;
}
// The line may end before scanf has all its values. Then it starts over at the same place, with one line more.
JUP_FN int jup_vfscanf(FILE* f, const char* format, va_list all) {
  long at = f == stdin ? ftell(f) : -1;
  for (int want = jup_values(format);;) {
    va_list now;
    va_copy(now, all);
    int got = vfscanf(f, format, now);
    va_end(now);
    if (at < 0 || (got < 0 ? 0 : got) >= want || !feof(f) || !jup_more()) return got;
    clearerr(f), fseek(f, at, SEEK_SET);
  }
}
JUP_FN int jup_vscanf(const char* format, va_list a) { return jup_vfscanf(stdin, format, a); }
__attribute__((format(scanf, 2, 3))) JUP_FN int jup_fscanf(FILE* f, const char* format, ...) { va_list a; va_start(a, format); int n = jup_vfscanf(f, format, a); va_end(a); return n; }
__attribute__((format(scanf, 1, 2))) JUP_FN int jup_scanf(const char* format, ...) { va_list a; va_start(a, format); int n = jup_vfscanf(stdin, format, a); va_end(a); return n; }
JUP_FN int jup_getchar(void) { return jup_key(); }
JUP_FN int jup_fgetc(FILE* f) { return f == stdin ? jup_key() : fgetc(f); }
JUP_FN int jup_getc(FILE* f) { return jup_fgetc(f); }
JUP_FN char* jup_fgets(char* to, int n, FILE* f) {
  if (f == stdin && n > 1) { int c = jup_key(); if (c == EOF) return 0; ungetc(c, f); }
  return fgets(to, n, f);
}
JUP_FN size_t jup_fread(void* to, size_t size, size_t n, FILE* f) {
  if (f != stdin || !size) return fread(to, size, n, f);
  size_t at = 0;
  for (int c; at < size * n && (c = jup_key()) != EOF;) ((char*)to)[at++] = (char)c;
  return at / size;
}
JUP_FN ssize_t jup_getdelim(char** to, size_t* room, int end, FILE* f) {
  size_t n = 0;
  if (!to || !room) return -1;
  for (int c; (c = jup_fgetc(f)) != EOF;) {
    if (!*to || n + 2 > *room) {
      size_t more = n < 60 ? 120 : 2 * n + 2;
      char* p = (char*)realloc(*to, more);
      if (!p) return -1;
      *to = p, *room = more;
    }
    (*to)[n++] = (char)c, (*to)[n] = 0;
    if (c == end) break;
  }
  return n ? (ssize_t)n : -1;
}
// No macros for these two: cin.getline and file.read are others. What a program defines comes before the library's.
#ifndef JUP_OWN_getline
JUP_LIBC ssize_t getline(char** to, size_t* room, FILE* f) { return jup_getdelim(to, room, '\n', f); }
#endif
#ifndef JUP_OWN_read
JUP_LIBC ssize_t read(int fd, void* to, size_t n) {
  struct iovec v = {to, n};
  ssize_t got = readv(fd, &v, 1);
  return fd || got || !n ? got : (jup_ask(), readv(fd, &v, 1));
}
#endif
#ifdef __cplusplus
}
namespace std { using ::jup_scanf; using ::jup_fscanf; using ::jup_vscanf; using ::jup_vfscanf; using ::jup_getchar; using ::jup_fgetc; using ::jup_getc; using ::jup_fgets; using ::jup_fread; }
#endif
#ifndef JUP_OWN_scanf
#undef scanf
#define scanf jup_scanf
#endif
#ifndef JUP_OWN_fscanf
#undef fscanf
#define fscanf jup_fscanf
#endif
#ifndef JUP_OWN_vscanf
#undef vscanf
#define vscanf jup_vscanf
#endif
#ifndef JUP_OWN_vfscanf
#undef vfscanf
#define vfscanf jup_vfscanf
#endif
#ifndef JUP_OWN_getchar
#undef getchar
#define getchar jup_getchar
#endif
#ifndef JUP_OWN_fgetc
#undef fgetc
#define fgetc jup_fgetc
#endif
#ifndef JUP_OWN_getc
#undef getc
#define getc jup_getc
#endif
#ifndef JUP_OWN_fgets
#undef fgets
#define fgets jup_fgets
#endif
#ifndef JUP_OWN_fread
#undef fread
#define fread jup_fread
#endif
#ifndef JUP_OWN_getdelim
#undef getdelim
#define getdelim jup_getdelim
#endif
#undef getchar_unlocked
#define getchar_unlocked jup_getchar
#undef getc_unlocked
#define getc_unlocked jup_getc
#undef fread_unlocked
#define fread_unlocked jup_fread
