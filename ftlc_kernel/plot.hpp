// jup::plot. Compiled only into programs that say "plot" (see Session._program). It sends numbers; plot.py draws them.
#pragma once
#include <cmath>
#include <iterator>
#include <stdexcept>
#include <string>
#include <vector>

namespace __jup {
// p holds x, y, x, y, ... Of many points, the lowest and highest of each stretch are enough to draw the same picture.
inline void send_plot(const char* kind, std::vector<double>& p) {
  long n = long(p.size() / 2), parts = 1000, k = 0;
  if (n > 4 * parts) {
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
  jup::display(std::string("application/x-jup-plot;") + kind + ";" + std::to_string(n),
               std::string_view(reinterpret_cast<const char*>(p.data()), p.size() * sizeof(double)));
}
template <class R> concept Numbers = requires(R& r) { double(*std::begin(r)); std::end(r); };
template <class F> concept Curve = requires(F& f, double x) { double(f(x)); };
}

namespace jup {
// The curve of f between two values of x.
template <class F> requires __jup::Curve<F> void plot(F&& f, double from = 0, double to = 10) {
  std::vector<double> p;
  p.reserve(2002);
  for (int i = 0; i <= 1000; ++i) {
    double x = from + (to - from) * i / 1000;
    p.push_back(x), p.push_back(double(f(x)));
  }
  __jup::send_plot("curve", p);
}
// For functions by name: `sin` alone has several overloads.
inline void plot(double (*f)(double), double from = 0, double to = 10) {
  plot([f](double x) { return f(x); }, from, to);
}
// Values in order.
template <class R> requires __jup::Numbers<R> void plot(R&& ys) {
  std::vector<double> p;
  for (auto&& y : ys) p.push_back(double(p.size() / 2)), p.push_back(double(y));
  __jup::send_plot("list", p);
}
// A line through the points (x, y).
template <class X, class Y> requires (__jup::Numbers<X> && __jup::Numbers<Y>) void plot(X&& xs, Y&& ys) {
  std::vector<double> p;
  auto y = std::begin(ys);
  auto end = std::end(ys);
  for (auto&& x : xs) {
    if (y == end) throw std::invalid_argument("plot: there are more x values than y values");
    p.push_back(double(x)), p.push_back(double(*y));
    ++y;
  }
  if (y != end) throw std::invalid_argument("plot: there are more y values than x values");
  __jup::send_plot("data", p);
}
}
