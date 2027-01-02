// std::cin in a cell. It reads through stdin as C's functions do, so they can take turns, also within a line.
#pragma once
#include <iostream>
#include <streambuf>
#include "input.h"
namespace __jup {
struct Keyboard : std::streambuf {
  int last = EOF;
  int_type underflow() override { int c = jup_key(); return c == EOF ? traits_type::eof() : std::ungetc(c, stdin); }
  int_type uflow() override { last = jup_key(); return last == EOF ? traits_type::eof() : last; }
  int_type pbackfail(int_type c) override {
    if (traits_type::eq_int_type(c, traits_type::eof())) c = last;
    last = EOF;
    return c == EOF ? traits_type::eof() : std::ungetc(c, stdin);
  }
};
inline Keyboard keyboard;
inline const bool listening = (std::cin.rdbuf(&keyboard), true);
}
