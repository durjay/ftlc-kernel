// What a cell that is replayed calls after each statement that changes something (replay.py writes the calls).
// The record is a file in shared memory, so it is there up to the last step also when the cell crashes or is stopped.
#pragma once
#include <cmath>
#include <cstdint>
#include <cstring>
#include <string>
#include <fcntl.h>
#include <sys/mman.h>
#include <unistd.h>

namespace __jrec {
inline char* base = nullptr;
inline unsigned long size = 0, most = 0;
struct Head { unsigned long used, steps, full; };

inline void open(const char* path, unsigned long bytes, unsigned long steps) {
  int fd = ::open(path, O_RDWR);
  void* p = fd < 0 ? MAP_FAILED : mmap(nullptr, bytes, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
  if (fd >= 0) ::close(fd);
  if (p != MAP_FAILED) base = (char*)p, size = bytes, most = steps;
}
inline void put(int site, int part, char kind, const void* data, unsigned long n) {
  if (!base) return;
  auto* head = (Head*)base;
  if (!part && __atomic_fetch_add(&head->steps, 1, __ATOMIC_RELAXED) >= most) head->full = 1, _exit(0);
  unsigned long need = 8 + (n + 7) / 8 * 8, at = __atomic_fetch_add(&head->used, need, __ATOMIC_RELAXED);
  if (sizeof(Head) + at + need > size) head->full = 1, _exit(0);
  char* to = base + sizeof(Head) + at;
  unsigned short s = (unsigned short)site, l = (unsigned short)n;
  std::memcpy(to + 8, data, n), std::memcpy(to + 2, &s, 2), std::memcpy(to + 4, &l, 2), to[6] = (char)part;
  __atomic_store_n(to, kind, __ATOMIC_RELEASE);
}
inline void text(int site, int part, std::string_view s) {
  unsigned long n = s.size();
  if (n > 160) { n = 157; while (n && (s[n] & 0xc0) == 0x80) --n; put(site, part, 's', (std::string(s.substr(0, n)) + "...").data(), n + 3); }
  else put(site, part, 's', s.data(), n);
}
template <class T> std::string show(const T& v) {
  if constexpr (requires { v.size(); v.begin() != v.end(); requires !std::is_convertible_v<const T&, std::string_view>; }) {     // a long one costs no more than a short one
    if (v.size() > 12) {
      constexpr bool map = requires { typename T::mapped_type; }, set = requires { typename T::key_type; };      // the brackets of ftl::debug, which shows the short ones
      std::string s = set ? "{" : "[";
      int k = 0;
      for (const auto& x : v) {
        if (k++ == 8) break;
        if constexpr (map) s += ftl::debug_string(x.first) + ": " + ftl::debug_string(x.second) + ", ";
        else s += ftl::debug_string(x) + ", ";
      }
      return s + "... " + std::to_string(v.size()) + " values" + (set ? "}" : "]");
    }
  }
  if constexpr (requires { ftl::debug_string(v); }) return ftl::debug_string(v);
  else return "?";
}
}
template <class T> void jup_rec(int site, int part, const T& v) {
  using U = std::remove_cv_t<T>;
  if constexpr (std::is_same_v<U, bool>) __jrec::text(site, part, v ? "true" : "false");
  else if constexpr (std::is_same_v<U, char>) __jrec::text(site, part, ftl::debug_string(v));
  else if constexpr (std::is_floating_point_v<U>) { double d = double(v); __jrec::put(site, part, 'd', &d, 8); }
  else if constexpr (std::is_integral_v<U> && sizeof(U) <= 8) {
    long long i = (long long)v;
    if (std::is_unsigned_v<U> && i < 0) __jrec::text(site, part, std::to_string((unsigned long long)v));
    else __jrec::put(site, part, 'i', &i, 8);
  }
  else if constexpr (std::is_convertible_v<const U&, std::string_view> && !std::is_pointer_v<U>) __jrec::text(site, part, v);
  else __jrec::text(site, part, __jrec::show(v));
}
