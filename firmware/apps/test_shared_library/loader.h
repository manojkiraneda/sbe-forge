#ifndef SHARED_MODULE_LOADER_H
#define SHARED_MODULE_LOADER_H
#include <stdint.h>
/* Test-only ELF32 big-endian loader. No allocation, lazy binding or TLS. */
typedef int (*module_resolver)(const char *, uint32_t *);
int load_shared_module(const unsigned char *file, unsigned size,
                       unsigned char *memory, unsigned capacity,
                       uint32_t base, module_resolver resolve,
                       uint32_t *entry);
#endif
