#include "loader.h"
#include "sbe/printf.h"

/* Upload the ELF and its byte length before starting the firmware. */
#define MODULE_SIZE (*(volatile const unsigned *)0xfffc0000U)
#define MODULE_IMAGE ((const unsigned char *)0xfffc0008U)
#define MODULE_CAPACITY 0xfff8U
int host_counter = 11;
volatile unsigned shared_library_test_status;

static int host_callback(int value) { return value * 3 + 1; }
static int same(const char *a, const char *b)
{
    while (*a && *a == *b) { ++a; ++b; }
    return *a == *b;
}
static int resolve(const char *name, uint32_t *value)
{
    if (same(name, "host_counter"))
        *value = (uint32_t)(uintptr_t)&host_counter;
    else if (same(name, "host_callback"))
        *value = (uint32_t)(uintptr_t)&host_callback;
    else
        return 0;
    return 1;
}
int main(void)
{
    uint32_t entry_a = 0, entry_b = 0;
    unsigned size = MODULE_SIZE;
    if (!size || size > MODULE_CAPACITY) {
        shared_library_test_status = 0xdeadfffeU;
        printf("Upload shared module and byte length before starting firmware\n");
        for (;;) { __asm__ volatile ("" ::: "memory"); }
    }
    int rc = load_shared_module(MODULE_IMAGE, size,
                               (unsigned char *)0xfffa0000U, 0x10000U,
                               0xfffa0000U, resolve, &entry_a);
    if (!rc)
        rc = load_shared_module(MODULE_IMAGE, size,
                                (unsigned char *)0xfffb0000U, 0x10000U,
                                0xfffb0000U, resolve, &entry_b);
    if (rc) {
        shared_library_test_status = 0xdead0000U | (unsigned)(-rc);
        printf("shared library load failed: %d\n", rc);
    } else {
        int (*a)(int) = (int (*)(int))(uintptr_t)entry_a;
        int (*b)(int) = (int (*)(int))(uintptr_t)entry_b;
        int first = a(5), second = a(1), independent = b(5);
        if (first == 73 && second == 79 && independent == 73) {
            shared_library_test_status = 0x600d600dU;
            printf("shared library PASS: %d %d %d\n", first, second, independent);
        } else {
            shared_library_test_status = 0xdeadffffU;
            printf("shared library FAIL: %d %d %d\n", first, second, independent);
        }
    }
    for (;;) { __asm__ volatile ("" ::: "memory"); }
}
