#include "loader.h"

static uint16_t be16(const unsigned char *p)
{
    return (uint16_t)(((uint16_t)p[0] << 8) | p[1]);
}
static uint32_t be32(const unsigned char *p)
{
    return ((uint32_t)p[0] << 24) | ((uint32_t)p[1] << 16) |
           ((uint32_t)p[2] << 8) | p[3];
}
static void put32(unsigned char *p, uint32_t v)
{
    p[0] = (unsigned char)(v >> 24);
    p[1] = (unsigned char)(v >> 16);
    p[2] = (unsigned char)(v >> 8);
    p[3] = (unsigned char)v;
}
static int fits(uint32_t start, uint32_t count, unsigned size)
{
    return start <= size && count <= size - start;
}
static int same(const char *a, const char *b)
{
    while (*a && *a == *b) { ++a; ++b; }
    return *a == *b;
}
/* An address must belong to a loaded segment, not merely the reserved slot. */
static int mapped(const unsigned char *file, unsigned phoff, unsigned phnum,
                  uint32_t addr, uint32_t count, unsigned flags)
{
    for (unsigned i = 0; i < phnum; ++i) {
        const unsigned char *p = file + phoff + 32U * i;
        uint32_t start = be32(p + 8), size = be32(p + 20);
        if (be32(p) == 1 && (be32(p + 24) & flags) == flags &&
            addr >= start && addr - start <= size &&
            count <= size - (addr - start))
            return 1;
    }
    return 0;
}

int load_shared_module(const unsigned char *file, unsigned size,
                       unsigned char *memory, unsigned capacity,
                       uint32_t base, module_resolver resolve,
                       uint32_t *entry)
{
    uint32_t dyn = 0, dynsize = 0, rela = 0, relasz = 0;
    uint32_t symtab = 0, strtab = 0, strsz = 0, hash = 0;
    uint32_t syment = 0, relaent = 0;
    unsigned loads = 0, dynamics = 0, ended = 0;
    if (size < 52 || file[0] != 0x7f || file[1] != 'E' ||
        file[2] != 'L' || file[3] != 'F' || file[4] != 1 ||
        file[5] != 2 || file[6] != 1 || be16(file + 16) != 3 ||
        be16(file + 18) != 20 || be32(file + 20) != 1 ||
        be16(file + 40) != 52 || be16(file + 42) != 32 ||
        !capacity || base > UINT32_MAX - (capacity - 1U))
        return -1;
    unsigned phoff = be32(file + 28), phnum = be16(file + 44);
    if (!phnum || !fits(phoff, phnum * 32U, size))
        return -2;
    /* Validate every segment before copying any bytes. */
    for (unsigned i = 0; i < phnum; ++i) {
        const unsigned char *p = file + phoff + 32U * i;
        uint32_t type = be32(p), off = be32(p + 4), va = be32(p + 8);
        uint32_t filesz = be32(p + 16), memsz = be32(p + 20);
        if (type == 3 || type == 7) /* PT_INTERP / PT_TLS */
            return -3;
        if (type != 1 && type != 2)
            continue;
        if (filesz > memsz || !fits(off, filesz, size) ||
            !fits(va, memsz, capacity))
            return -4;
        if (type == 2) {
            dyn = va;
            dynsize = filesz;
            ++dynamics;
        } else {
            uint32_t alignment = be32(p + 28);
            if (alignment > 1 && ((alignment & (alignment - 1U)) ||
                ((base + va - off) & (alignment - 1U))))
                return -5;
            ++loads;
        }
    }
    if (!loads || dynamics != 1 || dynsize % 8 ||
        !mapped(file, phoff, phnum, dyn, dynsize, 4))
        return -6;
    for (unsigned i = 0; i < capacity; ++i)
        memory[i] = 0;
    for (unsigned i = 0; i < phnum; ++i) {
        const unsigned char *p = file + phoff + 32U * i;
        if (be32(p) != 1)
            continue;
        uint32_t off = be32(p + 4), va = be32(p + 8), filesz = be32(p + 16);
        for (uint32_t j = 0; j < filesz; ++j)
            memory[va + j] = file[off + j];
    }
    for (uint32_t i = 0; i < dynsize; i += 8) {
        uint32_t tag = be32(memory + dyn + i), value = be32(memory + dyn + i + 4);
        if (!tag) { ended = 1; break; }
        switch (tag) {
        case 4: hash = value; break;
        case 5: strtab = value; break;
        case 6: symtab = value; break;
        case 7: rela = value; break;
        case 8: relasz = value; break;
        case 9: relaent = value; break;
        case 10: strsz = value; break;
        case 11: syment = value; break;
        case 1: case 17: case 18: case 19: case 22: case 23:
        case 12: case 13: case 25: case 26: /* No dependencies, REL, PLT or ctors. */
            return -7;
        default: break;
        }
    }
    if (!ended || syment != 16 || !strsz ||
        !mapped(file, phoff, phnum, hash, 8, 4) ||
        !mapped(file, phoff, phnum, strtab, strsz, 4) ||
        (relasz && (relaent != 12 || relasz % 12 ||
                    !mapped(file, phoff, phnum, rela, relasz, 4))))
        return -8;
    uint32_t count = be32(memory + hash + 4);
    if (!count || count > capacity / 16 ||
        !mapped(file, phoff, phnum, symtab, count * 16, 4))
        return -9;
    /* Validate all names once so subsequent lookup is bounded. */
    for (uint32_t i = 0; i < count; ++i) {
        uint32_t n = be32(memory + symtab + i * 16);
        if (n >= strsz)
            return -10;
        while (n < strsz && memory[strtab + n]) ++n;
        if (n == strsz)
            return -10;
    }
    for (uint32_t i = 0; i < relasz; i += 12) {
        const unsigned char *r = memory + rela + i;
        uint32_t where = be32(r), info = be32(r + 4), addend = be32(r + 8);
        uint32_t type = info & 255U, index = info >> 8, value = 0;
        if (!type) continue;
        if ((where & 3U) || !mapped(file, phoff, phnum, where, 4, 2))
            return -11;
        if (type == 22) { /* R_PPC_RELATIVE */
            if (index) return -12;
            value = base;
        } else if (type == 1 || type == 20) { /* ADDR32 / GLOB_DAT */
            if (!index || index >= count) return -13;
            const unsigned char *s = memory + symtab + index * 16;
            uint32_t name = be32(s), symbol = be32(s + 4);
            uint16_t section = be16(s + 14);
            if (!section) {
                if (!resolve((const char *)memory + strtab + name, &value) &&
                    (s[12] >> 4) != 2) /* unresolved strong symbol */
                    return -14;
            } else if (section == 0xfff1) {
                value = symbol; /* SHN_ABS */
            } else {
                if (section >= 0xff00 || !mapped(file, phoff, phnum, symbol, 1, 0))
                    return -15;
                value = base + symbol;
            }
        } else {
            return -16;
        }
        put32(memory + where, value + addend);
    }
    for (uint32_t i = 1; i < count; ++i) {
        const unsigned char *s = memory + symtab + i * 16;
        if (same((const char *)memory + strtab + be32(s), "module_entry")) {
            uint32_t value = be32(s + 4);
            if (!be16(s + 14) || (s[12] & 15U) != 2 || (value & 3U) ||
                !mapped(file, phoff, phnum, value, 4, 1))
                return -17;
            *entry = base + value;
            return 0;
        }
    }
    return -18;
}
