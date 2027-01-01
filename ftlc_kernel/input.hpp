// std::cin in a cell: its standard input is a file that grows when the front end has asked for a line (see Session._feed).
#pragma once
#include <cstdio>
#include <iostream>
#include <streambuf>
namespace __jup {
struct Keyboard : std::streambuf {
  char text[4096];
  std::size_t more() { std::clearerr(stdin); return std::fread(text, 1, sizeof text, stdin); }
  int_type underflow() override {
    std::size_t n = more();
    if (!n) jup::display("application/x-jup-input", ""), n = more();      // comes back when there is a line, or none will come
    if (!n) return traits_type::eof();
    setg(text, text, text + n);
    return traits_type::to_int_type(text[0]);
  }
};
inline Keyboard keyboard;
inline const bool listening = (std::cin.rdbuf(&keyboard), true);
}
