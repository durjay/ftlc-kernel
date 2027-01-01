// Values of the session as JSON for cells in other languages, and their results back as C++ values (see languages.py).
// Compiled only into the programs that carry them.
#pragma once
#include <atomic>
#include <charconv>
#include <cmath>
#include <iterator>
#include <optional>
#include <string>
#include <tuple>
#include <utility>
#include <variant>
#include <vector>

namespace __jup::share {
template <class T> concept Text = std::is_convertible_v<const T&, std::string_view>;
template <class T> concept Range = !Text<T> && requires(T& r) { *std::begin(r); std::end(r); } && !std::is_same_v<std::remove_cvref_t<decltype(*std::begin(std::declval<T&>()))>, T>;
template <class T> concept Map = Range<T> && requires { typename T::mapped_type; };
template <class T> concept Maybe = !Text<T> && !Range<T> && std::is_class_v<T> && requires(T& v) { bool(v); *v; };      // optional, unique_ptr, shared_ptr
template <class T> inline constexpr bool tuple = false;
template <class... A> inline constexpr bool tuple<std::tuple<A...>> = true;
template <class A, class B> inline constexpr bool tuple<std::pair<A, B>> = true;
template <class T> inline constexpr bool variant = false;
template <class... A> inline constexpr bool variant<std::variant<A...>> = true;
template <class T> constexpr long parts() {
  if constexpr (std::is_class_v<T>) {
    constexpr const T* p = nullptr;
    constexpr long a = __builtin_ftl_fields(*p), b = __builtin_ftl_bases(*p);
    return (a > 0 ? a : 0) + (b > 0 ? b : 0);
  }
  else return 0;
}
template <class T> inline constexpr bool atomic = false;
template <class T> inline constexpr bool atomic<std::atomic<T>> = true;
// A library class around one value: path, duration. Their fields have reserved names.
template <class T> constexpr bool wrapper() {
  if constexpr (parts<T>() == 1) {
    constexpr const T* p = nullptr;
    if constexpr (__builtin_ftl_fields(*p) == 1) return __builtin_ftl_field_name<0>(*p)[0] == '_' && __builtin_ftl_field_name<0>(*p)[1] == '_';
  }
  return false;
}
template <class T> concept Wrapper = !Text<T> && !Range<T> && !Maybe<T> && !tuple<T> && !variant<T> && wrapper<T>();
template <class T> concept Struct = !Wrapper<T> && !atomic<T> && !Text<T> && !Range<T> && !Maybe<T> && !tuple<T> && !variant<T> && (parts<T>() > 0) && !__jup::Dumps<T>;
template <class T> struct element { using type = std::remove_cvref_t<decltype(*std::begin(std::declval<T&>()))>; };
template <class T> requires requires { typename T::value_type; } struct element<T> { using type = typename T::value_type; };      // vector<bool>

// f(name, field) for each field, those of base classes first.
template <class T, class F> void fields(T& v, F&& f) {
  constexpr const std::remove_const_t<T>* p = nullptr;
  if constexpr (constexpr long n = __builtin_ftl_bases(*p); n > 0)
    [&]<unsigned long... I>(std::index_sequence<I...>) { (fields(__builtin_ftl_base<I>(v), f), ...); }(std::make_index_sequence<n>());
  if constexpr (constexpr long n = __builtin_ftl_fields(*p); n > 0)
    [&]<unsigned long... I>(std::index_sequence<I...>) { (f(__builtin_ftl_field_name<I>(v), __builtin_ftl_field<I>(v)), ...); }(std::make_index_sequence<n>());
}

template <class T> void json(std::string& out, T& v, int depth = 0) {
  using U = std::remove_cv_t<T>;
  if (depth > 100) throw std::runtime_error("a value is nested too deeply to share");
  auto number = [&](auto x) { char t[64]; out.append(t, std::to_chars(t, t + 64, x).ptr); };
  if constexpr (__jup::Dumps<U>) out += v.dump();
  else if constexpr (std::is_same_v<U, bool>) out += v ? "true" : "false";
  else if constexpr (std::is_same_v<U, char>) quote(out, std::string_view(&v, 1));
  else if constexpr (std::is_enum_v<U>) number((long long)v);
  else if constexpr (std::is_integral_v<U>) number(+v);
  else if constexpr (std::is_floating_point_v<U>) {
    double d = double(v);
    if (d != d) out += "NaN";
    else if (std::isinf(d)) out += d < 0 ? "-Infinity" : "Infinity";
    else {
      unsigned long at = out.size();
      if constexpr (std::is_same_v<U, float>) number(v); else number(d);
      if (out.find_first_of(".e", at) == std::string::npos) out += ".0";
    }
  }
  else if constexpr (std::is_pointer_v<U> && Text<U>) { if (v) quote(out, v); else out += "null"; }
  else if constexpr (Text<U>) quote(out, std::string_view(v));
  else if constexpr (std::is_pointer_v<U> || std::is_null_pointer_v<U>) out += "null";
  else if constexpr (Map<U>) {
    constexpr bool text = Text<typename U::key_type>;
    out += text ? "{" : "{\"\\u0001map\":[";                 // JSON has only text for keys
    bool first = true;
    for (auto& [k, x] : v) {
      if (!first) out += ',';
      first = false;
      if (!text) out += '[';
      json(out, k, depth + 1), out += text ? ':' : ',', json(out, x, depth + 1);
      if (!text) out += ']';
    }
    out += text ? "}" : "]}";
  }
  else if constexpr (Range<U>) {
    out += '[';
    bool first = true;
    for (auto&& x : v) {
      if (!first) out += ',';
      first = false;
      if constexpr (std::is_same_v<typename element<U>::type, bool>) out += bool(x) ? "true" : "false";
      else json(out, x, depth + 1);
    }
    out += ']';
  }
  else if constexpr (Maybe<U>) { if (v) json(out, *v, depth + 1); else out += "null"; }
  else if constexpr (variant<U>) std::visit([&](auto& x) { json(out, x, depth + 1); }, v);
  else if constexpr (tuple<U>) {
    out += '[';
    std::apply([&](auto&... x) { bool first = true; ((first ? void() : void(out += ','), first = false, json(out, x, depth + 1)), ...); }, v);
    out += ']';
  }
  else if constexpr (atomic<U>) { auto x = v.load(); json(out, x, depth + 1); }
  else if constexpr (Wrapper<U>) json(out, __builtin_ftl_field<0>(v), depth + 1);
  else if constexpr (Struct<U>) {
    out += '{';
    bool first = true;
    fields(v, [&](const char* name, auto& x) { if (!first) out += ','; first = false; quote(out, name), out += ':', json(out, x, depth + 1); });
    out += '}';
  }
  else quote(out, ftl::debug_string(v));
}

// A table for SQL: the names of the columns, then the rows.
template <class T> void names(std::string& out) {
  if constexpr (Struct<T>) {
    // Only names are read, so an object without a life is enough.
    alignas(T) static char room[sizeof(T)];
    fields(*reinterpret_cast<const T*>(room), [&](const char* name, auto&) { quote(out, name), out += ','; });
  }
  else out += "\"value\",";
}
template <class T> void cells(std::string& out, T& v) {
  if constexpr (Struct<std::remove_cv_t<T>>) fields(v, [&](const char*, auto& x) { json(out, x), out += ','; });
  else json(out, v), out += ',';
}
template <class T> void table(std::string& out, T& v, long most = -1) {
  using U = std::remove_cv_t<T>;
  out += "{\"columns\":[";
  if constexpr (Map<U>) out += "\"key\",", names<typename U::mapped_type>(out);
  else if constexpr (Range<U>) names<typename element<U>::type>(out);
  else names<U>(out);
  out.back() = ']', out += ",\"rows\":[";
  auto row = [&](auto&& f) { out += '[', f(), out.back() = ']', out += ','; };
  // most: how many rows, or -1 for all
  if constexpr (Map<U>) for (auto& [k, x] : v) { if (most-- == 0) break; row([&] { cells(out, k), cells(out, x); }); }
  else if constexpr (std::is_same_v<U, std::vector<bool>>) for (bool x : v) row([&] { cells(out, x); });
  else if constexpr (Range<U>) for (auto&& x : v) { if (most-- == 0) break; row([&] { cells(out, x); }); }
  else row([&] { cells(out, v); });
  if (out.back() == ',') out.pop_back();
  out += "]}";
}

// The first rows, to look at.
template <class T> void rows(T& v) {
  long all = 0;
  std::string out;
  table(out, v, 100);
  if constexpr (requires { std::size(v); }) all = long(std::size(v));
  else for (auto&& x : v) (void)x, ++all;
  jup::display("application/x-jup-rows;" + std::to_string(all), out);
}

// `Shown{}, (x)` shows x, rows of structs as a table. It happens within the expression, so that in make().name what make()
// returned is still alive. If x is void, this is the comma of the language and x just runs.
struct Shown {};
template <class X> void operator,(Shown, X&& v) {
  using T = std::remove_cvref_t<X>;
  if constexpr (std::is_same_v<T, std::ostream>) return;                         // std::cout << x
  else if constexpr (Range<const T> && !Map<T> && !__jup::Dumps<T>) {
    if constexpr (Struct<typename element<T>::type>) rows(v);
    else if constexpr (__jup::Dumps<typename element<T>::type>) { std::string out; json(out, v), jup::display("text/plain;result", out); }
    else __jup::show(v);
  }
  else __jup::show(v);
}

struct File {
  std::FILE* f;
  explicit File(const char* path) : f(std::fopen(path, "rb")) { if (!f) throw std::runtime_error("the result of the cell is gone"); }
  ~File() { std::fclose(f); }
  void read(void* to, unsigned long n) { if (n && std::fread(to, 1, n, f) != n) throw std::runtime_error("the result of the cell is not complete"); }
};
template <class T> inline constexpr bool vector = false;
template <class T> inline constexpr bool vector<std::vector<T>> = true;
template <class T> inline constexpr bool optional = false;
template <class T> inline constexpr bool optional<std::optional<T>> = true;
// The other end is languages.pack().
template <class T> void read(File& f, T& v) {
  if constexpr (std::is_arithmetic_v<T>) f.read(&v, sizeof v);
  else if constexpr (optional<T>) { char some; f.read(&some, 1); if (some) read(f, v.emplace()); }
  else if constexpr (std::is_same_v<T, std::string> || vector<T>) {
    unsigned long n;
    f.read(&n, 8), v.resize(n);
    if constexpr (vector<T>) {
      if constexpr (std::is_same_v<T, std::vector<bool>>) for (unsigned long i = 0; i < n; ++i) { bool b; f.read(&b, 1); v[i] = b; }
      else for (auto& x : v) read(f, x);
    }
    else f.read(v.data(), n);
  }
  else fields(v, [&](const char*, auto& x) { read(f, x); });
}
}

template <class T> void jup_share(const char* kind, const char* name, T& v) {
  std::string out;
  if (*kind == 't') __jup::share::table(out, v);
  else __jup::share::json(out, v);
  jup::display(std::string("application/x-jup-share;") + kind + ";" + name, out);
}
template <class T> void jup_load(T& v, const char* path) {
  __jup::share::File f(path);
  __jup::share::read(f, v);
}
