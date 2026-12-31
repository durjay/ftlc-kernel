// surface and animate. Compiled only into programs that use them (see names.py). They send numbers; scene.py and lab.js draw.
#pragma once
#include <algorithm>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <stdexcept>
#include <string>
#include <string_view>
#include <vector>

namespace jup {
// A value for each x and y: z = f(x, y), or rows of numbers.
class Surface {
  std::vector<double> z;
  long nx = 0, ny = 0;
  double at[4];
  std::string options;
  mutable bool sent = false;
  void option(const char* key, std::string_view v) { __jup::quote(options, key), options += ':', __jup::quote(options, v), options += ','; }
 public:
  Surface(std::vector<double> v, long x, long y, double x0, double x1, double y0, double y1) : z(std::move(v)), nx(x), ny(y), at{x0, x1, y0, y1} {}
  Surface(Surface&& o) noexcept : z(std::move(o.z)), nx(o.nx), ny(o.ny), at{o.at[0], o.at[1], o.at[2], o.at[3]}, options(std::move(o.options)), sent(o.sent) { o.sent = true; }
  ~Surface() { if (!sent) _jup_show_(); }
  Surface title(std::string_view v) && { option("title", v); return std::move(*this); }
  Surface xlabel(std::string_view v) && { option("xlabel", v); return std::move(*this); }
  Surface ylabel(std::string_view v) && { option("ylabel", v); return std::move(*this); }
  Surface zlabel(std::string_view v) && { option("zlabel", v); return std::move(*this); }
  void _jup_show_() const {
    sent = true;
    std::string s = "{" + options.substr(0, options.empty() ? 0 : options.size() - 1) + "}";
    std::string head = "application/x-jup-surface;" + std::to_string(nx) + ";" + std::to_string(ny) + ";" + std::to_string(s.size());
    s.append(reinterpret_cast<const char*>(at), sizeof at), s.append(reinterpret_cast<const char*>(z.data()), z.size() * sizeof(double));
    display(head, s);
  }
};
template <class F> requires requires(F& f, double x) { double(f(x, x)); }
Surface surface(F&& f, double x0, double x1, double y0, double y1) {
  const long n = 121;
  std::vector<double> z;
  z.reserve(n * n);
  for (long j = 0; j < n; ++j) for (long i = 0; i < n; ++i) z.push_back(double(f(x0 + (x1 - x0) * double(i) / (n - 1), y0 + (y1 - y0) * double(j) / (n - 1))));
  return {std::move(z), n, n, x0, x1, y0, y1};
}
template <class F> requires requires(F& f, double x) { double(f(x, x)); }
Surface surface(F&& f, double from = -3, double to = 3) { return surface(f, from, to, from, to); }
template <class R> requires requires(R& r) { double(*std::begin(*std::begin(r))); }
Surface surface(R&& rows) {
  std::vector<double> z;
  long nx = -1, ny = 0;
  for (auto&& row : rows) {
    long n = 0;
    for (auto&& v : row) z.push_back(double(v)), ++n;
    if (nx >= 0 && n != nx) throw std::invalid_argument("surface: the rows have different lengths");
    nx = n, ++ny;
  }
  if (nx < 2 || ny < 2) throw std::invalid_argument("surface: there must be at least 2 rows of 2 numbers");
  if (nx * ny > 4'000'000) throw std::invalid_argument("surface: more than 4,000,000 numbers; take a part, or every n-th");
  return {std::move(z), nx, ny, 0, double(nx - 1), 0, double(ny - 1)};
}

// A color: one of the names below, which suit light and dark notebooks, or "#rrggbb". "blue 50%" and Color("blue") % 0.5 are half transparent.
struct Color {
  unsigned v;                                       // bit 31: v is a name; 7 bits of opacity; red, green and blue, or the number of the name
  Color(const char* s) : Color(std::string_view(s)) {}
  Color(const std::string& s) : Color(std::string_view(s)) {}
  Color(std::string_view s) {                       // also "blue 50%"
    if (s.size() > 1 && s.back() == '%') {
      double a = 0;
      for (char c : s.substr(std::min(s.find(' '), s.size()))) if (c >= '0' && c <= '9') a = a * 10 + (c - '0');
      *this = Color(s.substr(0, s.find(' '))) % (a / 100);
      return;
    }
    static const char* const names[] = {"ink", "muted", "paper", "blue", "orange", "aqua", "yellow", "magenta", "green", "violet", "red"};
    for (unsigned i = 0; i < 11; ++i) if (s == names[i]) { v = 0xff000000u | i; return; }
    static const char* const also[][2] = {{"gray", "muted"}, {"grey", "muted"}, {"purple", "violet"}, {"pink", "magenta"}, {"cyan", "aqua"}, {"teal", "aqua"}, {"gold", "yellow"}, {"white", "#ffffff"}, {"black", "#000000"}};
    for (auto& a : also) if (s == a[0]) { *this = Color(a[1]); return; }
    unsigned c = 0;
    bool good = s.size() == 7 && s[0] == '#';
    for (unsigned long i = 1; good && i < 7; ++i) {
      char h = s[i] | 32;
      int d = h >= '0' && h <= '9' ? h - '0' : h >= 'a' && h <= 'f' ? h - 'a' + 10 : -1;
      good = d >= 0, c = c * 16 + unsigned(d);
    }
    if (!good) throw std::invalid_argument("no color '" + std::string(s) + "'; there are ink, muted, paper, blue, orange, aqua, yellow, magenta, green, violet, red and #rrggbb");
    v = 0x7f000000u | c;
  }
  Color(double r, double g, double b) {             // from 0 to 1
    auto u = [](double x) { return unsigned(x <= 0 || x != x ? 0 : x >= 1 ? 255 : x * 255 + .5); };
    v = 0x7f000000u | u(r) << 16 | u(g) << 8 | u(b);
  }
  Color operator%(double opacity) const {
    Color c = *this;
    unsigned a = v >> 24 & 127;
    c.v = (v & 0x80ffffffu) | unsigned(double(a) * (opacity <= 0 ? 0 : opacity >= 1 ? 1 : opacity) + .5) << 24;
    return c;
  }
};
// All colors of the rainbow, from 0 to 1 and around again.
inline Color hue(double h, double light = 0.6) {
  auto f = [&](double k) { k = std::fmod(k + (h - std::floor(h)) * 12, 12.0); double a = 0.85 * (light < .5 ? light : 1 - light); return light - a * std::max(-1.0, std::min({k - 3, 9 - k, 1.0})); };
  return {f(0), f(8), f(4)};
}

// One picture of an animation. Positions are in units of the view, with y upwards; at first x goes from -8 to 8 and y from -4.5 to 4.5.
class Frame {
  struct Point { float x, y; };
  std::vector<unsigned> w;                          // the drawing: an operation, its number of words, the words
  std::vector<std::vector<Point>> trails;
  unsigned long trail_ = 0, op_ = 0;
  friend struct Movie;

  void begin(unsigned op) { op_ = w.size(), w.push_back(op), w.push_back(0); }
  void end() { w[op_ + 1] = unsigned(w.size() - op_ - 2); }
  void put(unsigned v) { w.push_back(v); }
  void put(Color c) { w.push_back(c.v); }
  void put(double v) { float f = float(v); unsigned u; std::memcpy(&u, &f, 4); w.push_back(u); }
  template <class P> static Point point(const P& p) {
    if constexpr (requires { double(p.x); double(p.y); }) return {float(p.x), float(p.y)};
    else if constexpr (requires { double(p.first); double(p.second); }) return {float(p.first), float(p.second)};
    else if constexpr (requires { double(p.real()); double(p.imag()); }) return {float(p.real()), float(p.imag())};
    else return {float(p[0]), float(p[1])};
  }
 public:
  double t = 0, dt = 0;                             // seconds since the start, and between two pictures
  long number = 0;
  double x0 = -8, x1 = 8, y0 = -4.5, y1 = 4.5;

  // What the picture shows. Set it first; its shape follows.
  void view(double a, double b, double c, double d) {
    if (!(b > a && d > c)) throw std::invalid_argument("view(x0, x1, y0, y1): x1 must be more than x0, and y1 more than y0");
    x0 = a, x1 = b, y0 = c, y1 = d;
  }
  void circle(double x, double y, double r, Color c = "blue") { begin(1), put(c), put(x), put(y), put(r), end(); }
  void ring(double x, double y, double r, Color c = "blue", double width = 2) { begin(2), put(c), put(x), put(y), put(r), put(width), end(); }
  void rect(double x, double y, double wide, double high, Color c = "blue") { begin(3), put(c), put(x), put(y), put(wide), put(high), end(); }
  void line(double xa, double ya, double xb, double yb, Color c = "ink", double width = 2) { begin(4), put(c), put(width), put(xa), put(ya), put(xb), put(yb), end(); }
  void arrow(double xa, double ya, double xb, double yb, Color c = "ink", double width = 2) { begin(5), put(c), put(width), put(xa), put(ya), put(xb), put(yb), end(); }
  template <class R> void path(const R& points, Color c = "blue", double width = 2) { begin(4), put(c), put(width); for (auto&& p : points) { auto q = point(p); put(q.x), put(q.y); } end(); }
  template <class R> void area(const R& points, Color c = "blue") { begin(6), put(c); for (auto&& p : points) { auto q = point(p); put(q.x), put(q.y); } end(); }
  // Many dots of one size, in pixels.
  template <class R> void dots(const R& points, Color c = "blue", double size = 2) {
    begin(7), put(c), put(size);
    double sx = 65535 / (x1 - x0), sy = 65535 / (y1 - y0);
    for (auto&& p : points) {
      auto q = point(p);
      double x = (q.x - x0) * sx, y = (q.y - y0) * sy;
      if (x >= 0 && x <= 65535 && y >= 0 && y <= 65535) put(unsigned(x) | unsigned(y) << 16);
    }
    end();
  }
  void text(double x, double y, std::string_view s, Color c = "ink", double size = 16) {
    begin(8), put(c), put(x), put(y), put(size), put(unsigned(s.size()));
    for (unsigned long i = 0; i < s.size(); i += 4) { unsigned u = 0; std::memcpy(&u, s.data() + i, std::min(4ul, (unsigned long)(s.size() - i))); put(u); }
    end();
  }
  // Where something was in the last seconds, fading out. Call it once in each picture for each thing.
  void trail(double x, double y, Color c = "blue", double seconds = 1, double width = 2) {
    if (trails.size() <= trail_) trails.resize(trail_ + 1);
    auto& past = trails[trail_++];
    past.push_back({float(x), float(y)});
    unsigned long most = (unsigned long)std::max(2.0, seconds / dt + 1);
    if (past.size() > most) past.erase(past.begin(), past.end() - long(most));
    begin(9), put(c), put(width);
    for (auto q : past) put(q.x), put(q.y);
    end();
  }
  // Values as colors, over the whole view: value(column, row) between lo and hi. Row 0 is at the bottom.
  template <class F> void field(long columns, long rows, F&& value, double lo = 0, double hi = 1) {
    if (columns < 1 || rows < 1 || columns * rows > 1'000'000) throw std::invalid_argument("field: from 1 to 1,000,000 values");
    begin(10), put(unsigned(columns)), put(unsigned(rows));
    unsigned u = 0;
    long n = 0;
    for (long j = 0; j < rows; ++j) for (long i = 0; i < columns; ++i) {
      double v = (double(value(i, j)) - lo) / (hi - lo);
      u |= unsigned(v > 0 ? v < 1 ? 1 + v * 254 : 255 : v == v ? 1 : 0) << (n % 4 * 8);
      if (++n % 4 == 0) put(u), u = 0;
    }
    if (n % 4) put(u);
    end();
  }
};
struct Movie {
  template <class F> static void run(double seconds, F& draw, int rate) {
    if (!(seconds > 0 && seconds <= 600) || rate < 1 || rate > 120) throw std::invalid_argument("animate: from 0 to 600 seconds, at 1 to 120 pictures a second");
    Frame f;
    f.dt = 1.0 / rate;
    std::string out;
    std::vector<unsigned> at;
    long all = std::max(1l, std::lround(seconds * rate));
    double view[4] = {f.x0, f.x1, f.y0, f.y1};
    auto send = [&] {
      std::string s(reinterpret_cast<const char*>(view), sizeof view);
      s.append(reinterpret_cast<const char*>(at.data()), at.size() * 4), s += out;
      display("application/x-jup-animation;" + std::to_string(at.size()) + ";" + std::to_string(all) + ";" + std::to_string(rate), s);
    };
    for (long k = 0; k < all && out.size() < (32u << 20); ++k) {
      f.number = k, f.t = double(k) / rate, f.w.clear(), f.trail_ = 0;
      try { draw(f); }
      catch (...) { if (!at.empty()) send(); throw; }                     // what there is so far shows where it went wrong
      if (!k) view[0] = f.x0, view[1] = f.x1, view[2] = f.y0, view[3] = f.y1;
      at.push_back(unsigned(out.size() / 4));
      out.append(reinterpret_cast<const char*>(f.w.data()), f.w.size() * 4);
    }
    send();
  }
};
// Draws a picture for each moment, in order, so variables outside of `draw` carry the state from one to the next.
template <class F> requires requires(F& f, Frame& c) { f(c); } void animate(double seconds, F&& draw, int rate = 30) { Movie::run(seconds, draw, rate); }
}
