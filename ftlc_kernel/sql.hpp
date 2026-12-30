// Scans of C++ containers for %%sql cells, written by fastsql.py: filter, group and add up in place, so that SQLite gets a small table.
// Everything here gives what SQLite would. What has no overload here does not compile, and what would differ throws Differs: in both
// cases the engine copies the whole table into SQLite instead.
#pragma once
#include "share.hpp"
#include <algorithm>
#include <climits>
#include <cstdint>
#include <unordered_set>

namespace __jup::sql {
struct Differs : std::runtime_error { using std::runtime_error::runtime_error; };
struct Null { static constexpr bool null = true; };
struct Int { long long v = 0; bool null = false; };
struct Real { double v = 0; bool null = false; };
struct Text { std::string_view v; bool null = false; };
struct Num { double d = 0; long long i = 0; bool real = false, null = false; };          // some rows an integer, others not
template <class T> concept Number = std::is_same_v<T, Int> || std::is_same_v<T, Real>;
template <class T> concept Value = Number<T> || std::is_same_v<T, Text>;

// ---- C++ values as SQLite has them after a copy
template <class T> auto val(const T& x) {
  using U = std::remove_cv_t<T>;
  if constexpr (Value<U> || std::is_same_v<U, Num>) return x;
  else if constexpr (std::is_same_v<U, char>) return Text{{&x, 1}};
  else if constexpr (std::is_same_v<U, unsigned long> || std::is_same_v<U, unsigned long long>) {
    if (x > (unsigned long long)LLONG_MAX) throw Differs("a number above the range of SQL");
    return Int{(long long)x};
  }
  else if constexpr (std::is_integral_v<U> || std::is_enum_v<U>) return Int{(long long)x};
  else if constexpr (std::is_same_v<U, float>) {              // 0.1f goes over as 0.1
    if (x != x || std::isinf(x)) return Real{double(x), x != x};
    char t[64];
    double d = 0;
    std::from_chars(t, std::to_chars(t, t + 64, x).ptr, d);
    return Real{d};
  }
  else if constexpr (std::is_same_v<U, double>) return Real{x, x != x};
  else if constexpr (std::is_same_v<U, std::string> || std::is_same_v<U, std::string_view>) return Text{x};
  else if constexpr (std::is_same_v<U, const char*>) return x ? Text{x} : Text{{}, true};
  else {
    static_assert(share::optional<U>, "a column that only SQLite can use");
    using V = decltype(val(*x));
    if (x) return val(*x);
    V none;
    none.null = true;
    return none;
  }
}

template <bool Key, bool Whole, class R, class F> decltype(auto) field(const R& r, F&& f) {
  if constexpr (share::tuple<R>) {                              // an entry of a map
    if constexpr (Key) return (r.first);
    else return field<false, Whole>(r.second, f);
  }
  else if constexpr (share::Struct<R>) return f(r);
  else { static_assert(Whole, "no such column"); return (r); }
}
#define JUP_RAW(key, whole, n) __jup::sql::field<key, whole>(__r, [](const auto& x) -> decltype(auto) { return (x.n); })
#define JUP_COL(key, whole, n) __jup::sql::val(JUP_RAW(key, whole, n))

// ---- expressions
inline double real(long long v) {
  if (v > (1LL << 53) || v < -(1LL << 53)) throw Differs("an integer that is no exact double");
  return double(v);
}
inline double real(double v) { return v; }
inline Real number(double v, bool null) { return {v, null || v != v}; }          // SQLite has no nan
#define JUP_ARITHMETIC(name, op, checked)                                                                              \
  inline Int name(Int a, Int b) {                                                                                     \
    long long r = 0;                                                                                                  \
    if (a.null || b.null) return {0, true};                                                                           \
    if (checked(a.v, b.v, &r)) throw Differs("an integer overflow");                                                  \
    return {r};                                                                                                       \
  }                                                                                                                   \
  template <Number A, Number B> Real name(A a, B b) { return a.null || b.null ? Real{0, true} : number(double(a.v) op double(b.v), false); }
JUP_ARITHMETIC(add, +, __builtin_add_overflow)
JUP_ARITHMETIC(sub, -, __builtin_sub_overflow)
JUP_ARITHMETIC(mul, *, __builtin_mul_overflow)
#undef JUP_ARITHMETIC
inline Int div(Int a, Int b) {
  if (a.null || b.null || !b.v) return {0, true};
  if (a.v == LLONG_MIN && b.v == -1) throw Differs("an integer overflow");
  return {a.v / b.v};
}
template <Number A, Number B> Real div(A a, B b) { return a.null || b.null || !b.v ? Real{0, true} : number(double(a.v) / double(b.v), false); }
inline Int mod(Int a, Int b) { return a.null || b.null || !b.v ? Int{0, true} : Int{b.v == -1 ? 0 : a.v % b.v}; }
inline Int neg(Int a) { if (a.v == LLONG_MIN) throw Differs("an integer overflow"); return {-a.v, a.null}; }
inline Real neg(Real a) { return {0.0 - a.v, a.null}; }           // never -0.0, as in SQLite
template <class T> T same(T a) { return a; }
inline Int abs(Int a) { return a.v < 0 ? neg(a) : a; }
inline Real abs(Real a) { return {a.v < 0 ? -a.v : a.v, a.null}; }
inline Int to_int(Int a) { return a; }
inline Int to_int(Real a) { return {a.null ? 0 : a.v >= 9223372036854775807.0 ? LLONG_MAX : a.v <= -9223372036854775808.0 ? LLONG_MIN : (long long)a.v, a.null}; }
inline Real to_real(Int a) { return {double(a.v), a.null}; }
inline Real to_real(Real a) { return a; }
inline Int length(Text a) {
  long n = 0;
  for (char c : a.v) { if (!c) break; n += (c & 0xc0) != 0x80; }
  return {n, a.null};
}

inline int order(long long a, long long b) { return (a > b) - (a < b); }
inline int order(double a, double b) { return (a > b) - (a < b); }
inline int order(std::string_view a, std::string_view b) { return a.compare(b); }
template <class A, class B> requires (Number<A> && Number<B> && !std::is_same_v<A, B>) int compare(A a, B b) { return order(real(a.v), real(b.v)); }
template <Value A> int compare(A a, A b) { return order(a.v, b.v); }
#define JUP_COMPARISON(name, op) template <Value A, Value B> Int name(A a, B b) { return a.null || b.null ? Int{0, true} : Int{compare(a, b) op 0}; }
JUP_COMPARISON(eq, ==)
JUP_COMPARISON(ne, !=)
JUP_COMPARISON(lt, <)
JUP_COMPARISON(le, <=)
JUP_COMPARISON(gt, >)
JUP_COMPARISON(ge, >=)
#undef JUP_COMPARISON

// What a null in the text of a query makes of the rest.
template <class T> concept Nothing = std::is_same_v<T, Null>;
#define JUP_NULLS(name, type) template <class A, class B> requires (Nothing<A> || Nothing<B>) type name(A, B) { return {0, true}; }
JUP_NULLS(eq, Int) JUP_NULLS(ne, Int) JUP_NULLS(lt, Int) JUP_NULLS(le, Int) JUP_NULLS(gt, Int) JUP_NULLS(ge, Int) JUP_NULLS(like, Int)
JUP_NULLS(add, Int) JUP_NULLS(sub, Int) JUP_NULLS(mul, Int) JUP_NULLS(div, Int) JUP_NULLS(mod, Int)
#undef JUP_NULLS
inline Int neg(Null) { return {0, true}; }
inline Int abs(Null) { return {0, true}; }
inline Int truth(Null) { return {0, true}; }
inline Int truth(Int a) { return {a.v != 0, a.null}; }
inline Int truth(Real a) { return {a.v != 0, a.null}; }
template <class T> bool yes(T a) { auto t = truth(a); return !t.null && t.v; }
template <class T> Int not_(T a) { auto t = truth(a); return {!t.v, t.null}; }
template <class A, class F> Int and_(A x, F&& f) {
  Int a = truth(x);
  if (!a.null && !a.v) return {0};
  Int b = truth(f());
  return !b.null && !b.v ? Int{0} : Int{1, a.null || b.null};
}
template <class A, class F> Int or_(A x, F&& f) {
  Int a = truth(x);
  if (!a.null && a.v) return {1};
  Int b = truth(f());
  return !b.null && b.v ? Int{1} : Int{0, a.null || b.null};
}
template <class T> Int is_null(T a) { return {a.null}; }

inline Num num(Int a) { return {0, a.v, false, a.null}; }
inline Num num(Real a) { return {a.v, 0, true, a.null}; }
inline Num num(Num a) { return a; }
inline Num num(Null) { return {0, 0, false, true}; }
template <class A, class B> struct both { using type = Num; };
template <class A> struct both<A, A> { using type = A; };
template <Value A> struct both<A, Null> { using type = A; };
template <Value A> struct both<Null, A> { using type = A; };
template <> struct both<Null, Null> { using type = Int; };
template <class T, class A> T as(A a) {
  if constexpr (std::is_same_v<T, A>) return a;
  else if constexpr (std::is_same_v<T, Num>) return num(a);
  else { T none; none.null = true; return none; }
}
template <class C, class A, class B> auto choose(C c, A&& a, B&& b) {
  using T = typename both<decltype(a()), decltype(b())>::type;
  return yes(c) ? as<T>(a()) : as<T>(b());
}

inline char lower(char c) { return c >= 'A' && c <= 'Z' ? char(c + 32) : c; }
inline bool matches(std::string_view p, std::string_view s) {                      // like
  auto next = [](std::string_view& t) { do t.remove_prefix(1); while (!t.empty() && (t[0] & 0xc0) == 0x80); };
  while (!p.empty()) {
    if (p[0] == '%') {
      while (!p.empty() && (p[0] == '%' || p[0] == '_')) {
        if (p[0] == '_') { if (s.empty()) return false; next(s); }
        p.remove_prefix(1);
      }
      if (p.empty()) return true;
      for (; !s.empty(); s.remove_prefix(1)) if (matches(p, s)) return true;
      return false;
    }
    if (s.empty()) return false;
    if (p[0] == '_') next(s), p.remove_prefix(1);
    else if (lower(p[0]) != lower(s[0])) return false;
    else p.remove_prefix(1), s.remove_prefix(1);
  }
  return s.empty();
}
inline Int like(Text a, Text p) {
  if (a.null || p.null) return {0, true};
  if (a.v.find('\0') != a.v.npos) throw Differs("a text with a zero byte");
  return {matches(p.v, a.v)};
}

// ---- aggregates, step by step like func.c of SQLite 3.43 and later
struct Total {
  double sum = 0, err = 0;
  long long whole = 0, n = 0;
  bool approx = false;
  void step(double r) {
    double s = sum, t = s + r;
    err += std::fabs(s) > std::fabs(r) ? (s - t) + r : (r - t) + s;
    sum = t;
  }
  void step(long long v) {
    if (v <= -4503599627370496LL || v >= 4503599627370496LL) { long long small = v % 16384; step(double(v - small)), step(double(small)); }
    else step(double(v));
  }
  void add(Int a) {
    if (a.null) return;
    ++n;
    if (approx) step(a.v);
    else if (__builtin_add_overflow(whole, a.v, &whole)) throw Differs("an integer overflow");
  }
  void add(Real a) {
    if (a.null) return;
    ++n;
    if (!approx) approx = true, begin();
    step(a.v);
  }
  void add(Num a) { a.real ? add(Real{a.d, a.null}) : add(Int{a.i, a.null}); }
  void begin() {
    long long small = whole <= -4503599627370496LL || whole >= 4503599627370496LL ? whole % 16384 : 0;
    sum = double(whole - small), err = double(small);
  }
  double value() const { return approx ? std::isfinite(err) ? sum + err : sum : double(whole); }
};
inline void put(std::string& out, Int a) { if (a.null) out += "null"; else share::json(out, a.v); }
inline void put(std::string& out, Real a) { if (a.null || a.v != a.v) out += "null"; else share::json(out, a.v); }
inline void put(std::string& out, Text a) { if (a.null) out += "null"; else quote(out, a.v); }
struct Sum : Total { void write(std::string& out) const { approx ? put(out, Real{value(), !n}) : put(out, Int{whole, !n}); } };
struct Avg : Total { void write(std::string& out) const { put(out, Real{n ? value() / double(n) : 0, !n}); } };
struct TotalOf : Total { void write(std::string& out) const { put(out, Real{value()}); } };
struct Count {
  long long n = 0;
  template <class T> void add(const T& a) { n += !a.null; }
  void write(std::string& out) const { put(out, Int{n}); }
};
template <Value T, int Sign> struct Best {
  T best{{}, true};
  void add(T a) { if (!a.null && (best.null || compare(a, best) * Sign > 0)) best = a; }
  void write(std::string& out) const { put(out, best); }
};
template <Value T> struct Different {
  std::unordered_set<decltype(T::v)> seen;
  void add(T a) { if (!a.null) seen.insert(a.v); }
  void write(std::string& out) const { put(out, Int{(long long)seen.size()}); }
};
template <class T> Sum sum(T) { return {}; }
template <class T> Avg avg(T) { return {}; }
template <class T> TotalOf total(T) { return {}; }
template <class T> Count count(T) { return {}; }
template <Value T> Best<T, 1> max(T) { return {}; }
template <Value T> Best<T, -1> min(T) { return {}; }
template <Value T> Different<T> distinct(T) { return {}; }

// ---- scans
template <class T> std::string columns() {
  std::string out;
  using E = typename share::element<const T>::type;
  if constexpr (share::Map<T>) out += "\"key\",", share::names<typename T::mapped_type>(out);
  else share::names<E>(out);
  return out;
}
// SQL ignores case, and a derived class may have a field of its base again: then the names mean something else here.
inline void check(std::string all, const char* absent) {        // both are like `"a","b",`
  for (char& c : all) c = lower(c);
  auto each = [](std::string_view list, auto f) { while (!list.empty()) { auto n = list.find(',') + 1; f(list.substr(0, n)), list.remove_prefix(n); } };
  each(all, [&](std::string_view name) {
    auto at = all.find(name);
    if (all.find(name, at + 1) != all.npos) throw Differs("two columns of one name");
  });
  each(absent, [&](std::string_view name) { if (all.find(name) != all.npos) throw Differs("a column has the name of a result"); });
}
template <class T> concept Table = share::Range<const T> && !std::is_same_v<T, std::vector<bool>>;

struct Out {
  std::string text = "{\"columns\":[";
  void begin(std::string_view names) { text += names, text.back() == ',' ? text.pop_back() : void(), text += "],\"rows\":["; }
  void end(const char* name) {
    if (text.back() == ',') text.pop_back();
    text += "]}";
    jup::display(std::string("application/x-jup-share;table;") + name, text);
  }
};

template <class T> unsigned long hash(const T& a) {
  if (a.null) return 0x5bd1e995UL;                     // whatever its value says
  unsigned long h;
  if constexpr (std::is_same_v<T, Int>) h = (unsigned long)a.v;
  else if constexpr (std::is_same_v<T, Real>) { double d = a.v == 0 ? 0.0 : a.v; std::memcpy(&h, &d, 8); }
  else h = std::hash<std::string_view>{}(a.v);
  h *= 0x9e3779b97f4a7c15UL;
  return h ^ (h >> 32);
}
template <class T> bool equal(const T& a, const T& b) { return a.null || b.null ? a.null == b.null : a.v == b.v; }
template <class T> int ranked(const T& a, const T& b) { return a.null || b.null ? int(b.null) - int(a.null) : compare(a, b); }      // null comes first

// One row for each combination of keys, in their order, or in that of their first rows.
template <Table T, class W, class K, class A, class... G>
void group(const char* name, const T& v, std::string_view names, bool sorted, W&& where, K&& keys, A&& args, G... fresh) {
  using Keys = decltype(keys(*std::begin(v)));
  struct Group { Keys keys; std::tuple<G...> sums; };
  constexpr auto each = std::make_index_sequence<std::tuple_size_v<Keys>>();
  constexpr auto all = std::index_sequence_for<G...>();
  std::vector<Group> groups;
  std::vector<unsigned> slots(1024);
  auto hashed = [&]<unsigned long... I>(const Keys& k, std::index_sequence<I...>) { unsigned long h = 0; ((h = (h ^ hash(std::get<I>(k))) * 0x100000001b3UL), ...); return h ^ (h >> 29); };
  auto match = [&]<unsigned long... I>(const Keys& a, const Keys& b, std::index_sequence<I...>) { return (equal(std::get<I>(a), std::get<I>(b)) && ...); };
  if constexpr (!std::tuple_size_v<Keys>) groups.push_back({{}, {fresh...}});       // without keys there is always one row
  for (const auto& r : v) {
    if (!yes(where(r))) continue;
    unsigned long g = 0;
    if constexpr (std::tuple_size_v<Keys> > 0) {
      Keys k = keys(r);
      unsigned long at = hashed(k, each) & (slots.size() - 1);
      while (slots[at] && !match(groups[slots[at] - 1].keys, k, each)) at = (at + 1) & (slots.size() - 1);
      if (!slots[at]) {
        groups.push_back({k, {fresh...}});
        slots[at] = unsigned(groups.size());
        if (groups.size() * 2 > slots.size()) {
          slots.assign(slots.size() * 4, 0);
          for (unsigned long i = 0; i < groups.size(); ++i) {
            unsigned long s = hashed(groups[i].keys, each) & (slots.size() - 1);
            while (slots[s]) s = (s + 1) & (slots.size() - 1);
            slots[s] = unsigned(i + 1);
          }
        }
        g = groups.size() - 1;
      }
      else g = slots[at] - 1;
    }
    [&]<unsigned long... I>(std::index_sequence<I...>) {
      [[maybe_unused]] auto a = args(r);
      [[maybe_unused]] auto& sums = groups[g].sums;
      (std::get<I>(sums).add(std::get<I>(a)), ...);
    }(all);
  }
  std::vector<const Group*> in_order;
  for (auto& g : groups) in_order.push_back(&g);
  if (sorted) std::sort(in_order.begin(), in_order.end(), [&](const Group* a, const Group* b) {
    int c = 0;
    [&]<unsigned long... I>(std::index_sequence<I...>) { (void)((c = ranked(std::get<I>(a->keys), std::get<I>(b->keys))) || ...); }(each);
    return c < 0;
  });
  Out out;
  out.begin(names);
  for (auto* g : in_order) {
    out.text += '[';
    [&]<unsigned long... I>(std::index_sequence<I...>) { ((put(out.text, std::get<I>(g->keys)), out.text += ','), ...); }(each);
    [&]<unsigned long... I>(std::index_sequence<I...>) { ((std::get<I>(g->sums).write(out.text), out.text += ','), ...); }(all);
    out.text.back() = ']', out.text += ',';
  }
  out.end(name);
}

// The rows that pass, with some of their columns: all, the first `most`, or the `most` that come first by `keys`.
template <Table T, class W, class C, class K>
void rows(const char* name, const T& v, std::string_view names, long most, W&& where, C&& write, K&& keys, std::initializer_list<int> signs) {
  using Keys = decltype(keys(*std::begin(v)));
  Out out;
  out.begin(names.empty() ? std::string_view(columns<T>()) : names);
  auto line = [&](const auto& r) { out.text += '[', write(out.text, r), out.text.back() = ']', out.text += ','; };
  if constexpr (!std::tuple_size_v<Keys>) {
    for (const auto& r : v) {
      if (!most) break;
      if (yes(where(r))) line(r), --most;
    }
  }
  else {
    struct Row { Keys keys; unsigned long at; decltype(&*std::begin(v)) row; };
    std::vector<Row> best;
    auto before = [&](const Row& a, const Row& b) {
      int c = 0;
      auto sign = signs.begin();
      [&]<unsigned long... I>(std::index_sequence<I...>) { (void)((c = ranked(std::get<I>(a.keys), std::get<I>(b.keys)) * *sign++) || ...); }(std::make_index_sequence<std::tuple_size_v<Keys>>());
      return c ? c < 0 : a.at < b.at;
    };
    unsigned long at = 0, keep = (unsigned long)most;
    bool full = false;
    Row last{};
    auto cut = [&] {
      std::nth_element(best.begin(), best.begin() + long(keep) - 1, best.end(), before);
      best.resize(keep), last = best[keep - 1], full = true;
    };
    if (keep) for (const auto& r : v) {
      if (!yes(where(r))) continue;
      Row x{keys(r), at++, &r};
      if (full && !before(x, last)) continue;
      best.push_back(x);
      if (best.size() >= keep * 2 + 64) cut();
    }
    if (best.size() > keep) cut();
    std::sort(best.begin(), best.end(), [](const Row& a, const Row& b) { return a.at < b.at; });          // SQLite sorts them again
    for (auto& b : best) line(*b.row);
  }
  out.end(name);
}
template <class R> void whole(std::string& out, const R& r) {
  if constexpr (share::tuple<R>) share::cells(out, r.first), share::cells(out, r.second);
  else share::cells(out, r);
}
template <class T> void cell(std::string& out, const T& x) { share::json(out, x), out += ','; }
}
