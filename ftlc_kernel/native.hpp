// Functions of a library that another compiler built, see native.py.
#pragma once
#include <stdexcept>
#include <string>
extern "C" void* dlopen(const char*, int);
extern "C" void* dlsym(void*, const char*);
extern "C" char* dlerror();
namespace __jup {
inline void* native(const char* path, const char* name) {
  void* lib = dlopen(path, 2);                 // RTLD_NOW; the same path gives the same library again, with its variables
  void* f = lib ? dlsym(lib, name) : nullptr;
  if (!f) { const char* why = dlerror(); throw std::runtime_error(why ? why : name); }
  return f;
}
}
#define jup_native __jup::native
