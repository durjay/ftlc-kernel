// plot, bars, stat, slider and group. Compiled only into programs that use them (see Session._program).
// They send numbers and text; plot.py draws.
#pragma once
#include <cmath>
#include <iterator>
#include <optional>
#include <stdexcept>
#include <string>
#include <vector>

namespace __jup {
template <class T> concept Word = std::is_convertible_v<const T&, std::string_view>;
template <class R> concept Numbers = !Word<R> && requires(R& r) { double(*std::begin(r)); std::end(r); };
template <class R> concept Words = requires(R& r) { std::string_view(*std::begin(r)); std::end(r); };
template <class F> concept Curve = requires(F& f, double x) { double(f(x)); };
struct Input { const char* name; double value; };
extern const Input inputs[];                                  // where the sliders of this cell stand; written by the engine
}

namespace jup {
// What plot and bars give back. It is drawn at the end of the statement; until then it takes labels.
class Figure {
  std::string kind, options;
  std::vector<double> p;                                      // x, y, x, y, ...
  mutable bool sent = false;
  bool ready = false;                                         // false while it is made: an error then draws nothing

  void option(const char* key, std::string_view value) { __jup::quote(options, key), options += ':', __jup::quote(options, value), options += ','; }
  // Of many points, the lowest and highest of each stretch are enough to draw the same picture.
  void thin() {
    long n = long(p.size() / 2), parts = 1000, k = 0;
    if (n <= 4 * parts) return;
    for (long b = 0; b < parts; ++b) {
      long lo = -1, hi = -1;
      for (long i = b * n / parts; i < (b + 1) * n / parts; ++i) {
        double y = p[2 * i + 1];
        if (!std::isfinite(y)) continue;
        if (lo < 0 || y < p[2 * lo + 1]) lo = i;
        if (hi < 0 || y > p[2 * hi + 1]) hi = i;
      }
      if (lo < 0) lo = hi = b * n / parts;
      long a = lo < hi ? lo : hi, z = lo < hi ? hi : lo;
      double ax = p[2 * a], ay = p[2 * a + 1], zx = p[2 * z], zy = p[2 * z + 1];
      p[k++] = ax, p[k++] = ay, p[k++] = zx, p[k++] = zy;
    }
    p.resize(k);
  }
 public:
  explicit Figure(const char* k) : kind(k) {}
  Figure(Figure&& o) noexcept : kind(std::move(o.kind)), options(std::move(o.options)), p(std::move(o.p)), sent(o.sent), ready(o.ready) { o.sent = true; }
  Figure(const Figure&) = default;
  ~Figure() { if (!sent && ready) _jup_show_(); }
  Figure&& _jup_done_() { ready = true; return std::move(*this); }
  void _jup_add_(double x, double y) { p.push_back(x), p.push_back(y); }
  void _jup_names_(std::string&& json) { options += "\"names\":[" + json + "],"; }
  void _jup_show_() const {
    sent = true;
    long n = long(p.size() / 2);
    Figure f(*this);
    if (kind != "bars") f.thin();
    if (!f.options.empty()) f.options.pop_back();
    f.options = "{" + f.options + "}";
    f.options.append(reinterpret_cast<const char*>(f.p.data()), f.p.size() * sizeof(double));
    display("application/x-jup-plot;" + kind + ";" + std::to_string(n) + ";" + std::to_string(f.options.size() - f.p.size() * sizeof(double)), f.options);
  }
#define JUP_OPTION(name, type, text)                                                   \
  Figure& name(type v) & { sent = false; option(#name, text); return *this; }          \
  Figure name(type v) && { option(#name, text); return std::move(*this); }
  JUP_OPTION(name, std::string_view, v)
  JUP_OPTION(title, std::string_view, v)
  JUP_OPTION(xlabel, std::string_view, v)
  JUP_OPTION(ylabel, std::string_view, v)
  JUP_OPTION(height, int, std::to_string(v))
#undef JUP_OPTION
};

// The curve of f between two values of x.
template <class F> requires __jup::Curve<F> Figure plot(F&& f, double from = 0, double to = 10) {
  Figure g("curve");
  for (int i = 0; i <= 1000; ++i) {
    double x = from + (to - from) * i / 1000;
    g._jup_add_(x, double(f(x)));
  }
  return g._jup_done_();
}
// For functions by name: `sin` alone has several overloads.
inline Figure plot(double (*f)(double), double from = 0, double to = 10) {
  return plot([f](double x) { return f(x); }, from, to);
}
}

namespace __jup {
template <class Y> jup::Figure in_order(const char* kind, Y& ys) {
  jup::Figure g(kind);
  double i = 0;
  for (auto&& y : ys) g._jup_add_(i++, double(y));
  return g._jup_done_();
}
template <class X, class Y> jup::Figure pairs(const char* kind, X& xs, Y& ys) {
  jup::Figure g(kind);
  auto y = std::begin(ys);
  auto end = std::end(ys);
  std::string names;
  double i = 0;
  for (auto&& x : xs) {
    if (y == end) throw std::invalid_argument("there are more x values than y values");
    if constexpr (Words<X>) quote(names, x), names += ',', g._jup_add_(i++, double(*y));
    else g._jup_add_(double(x), double(*y));
    ++y;
  }
  if (y != end) throw std::invalid_argument("there are more y values than x values");
  if (!names.empty()) names.pop_back(), g._jup_names_(std::move(names));
  return g._jup_done_();
}
}

namespace jup {
// Values in order.
template <class Y> requires __jup::Numbers<Y> Figure plot(Y&& ys, std::string_view name = "") {
  auto g = __jup::in_order("list", ys);
  if (!name.empty()) g.name(name);
  return g._jup_done_();
}
// A line through the points (x, y).
template <class X, class Y> requires (__jup::Numbers<X> && __jup::Numbers<Y>) Figure plot(X&& xs, Y&& ys, std::string_view name = "") {
  auto g = __jup::pairs("data", xs, ys);
  if (!name.empty()) g.name(name);
  return g._jup_done_();
}
template <class Y> requires __jup::Numbers<Y> Figure bars(Y&& ys) { return __jup::in_order("bars", ys); }
template <class X, class Y> requires ((__jup::Numbers<X> || __jup::Words<X>) && __jup::Numbers<Y>) Figure bars(X&& xs, Y&& ys) { return __jup::pairs("bars", xs, ys); }
// The same with values in braces, as in bars({"Oslo", "Rome"}, {12, 19.5}).
inline Figure plot(std::initializer_list<double> ys, std::string_view name = "") { return plot<const std::initializer_list<double>&>(ys, name); }
inline Figure plot(std::initializer_list<double> xs, std::initializer_list<double> ys, std::string_view name = "") { return plot<const std::initializer_list<double>&, const std::initializer_list<double>&>(xs, ys, name); }
inline Figure bars(std::initializer_list<double> ys) { return __jup::in_order("bars", ys); }
inline Figure bars(std::initializer_list<double> xs, std::initializer_list<double> ys) { return __jup::pairs("bars", xs, ys); }
inline Figure bars(std::initializer_list<std::string_view> xs, std::initializer_list<double> ys) { return __jup::pairs("bars", xs, ys); }
template <class Y> requires __jup::Numbers<Y> Figure bars(std::initializer_list<std::string_view> xs, Y&& ys) { return __jup::pairs("bars", xs, ys); }

// 1234567.8 -> "1,234,568"
inline std::string group(double v) {
  if (!std::isfinite(v)) return v != v ? "nan" : v < 0 ? "-inf" : "inf";
  char t[400];
  std::snprintf(t, sizeof t, "%.0f", v);
  std::string s = t;
  for (long i = long(s.size()) - 3; i > (s[0] == '-' ? 1 : 0); i -= 3) s.insert(i, ",");
  return s == "-0" ? "0" : s;
}
// A number to look at, in large type.
template <class T> void stat(std::string_view label, const T& value) {
  std::string s = "{\"label\":";
  __jup::quote(s, label), s += ",\"value\":";
  if constexpr (__jup::Word<T>) __jup::quote(s, value);
  else __jup::quote(s, ftl::debug_string(value));
  display("application/x-jup-stat", s + "}");
}
// A value that is set with the mouse. With whole numbers for both ends it is an int.
template <class A, class B> auto slider(std::string_view label, A lo, B hi, std::optional<double> start = {}) {
  using T = std::conditional_t<std::is_integral_v<A> && std::is_integral_v<B>, int, double>;
  double v = start.value_or(double(lo));
  for (const __jup::Input* i = __jup::inputs; i->name; ++i) if (label == i->name) v = i->value;
  v = v < double(lo) ? double(lo) : v > double(hi) ? double(hi) : v;
  T value = std::is_same_v<T, int> ? T(std::lround(v)) : T(v);
  std::string s = "{\"label\":";
  char t[200];
  std::snprintf(t, sizeof t, ",\"lo\":%.17g,\"hi\":%.17g,\"value\":%.17g,\"whole\":%s}", double(lo), double(hi), double(value), std::is_same_v<T, int> ? "true" : "false");
  __jup::quote(s, label);
  display("application/x-jup-slider", s + t);
  return value;
}
}
