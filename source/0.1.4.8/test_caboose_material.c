#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <unistd.h>

extern void probe_caboose_material(void *, const char *, size_t, uint64_t *);

static void check(const char *name, size_t length, int matches, uint32_t mode) {
    unsigned char material[0x160], expected[0x160];
    uint64_t registers[5];
    memset(material, 0xa5, sizeof(material));
    memcpy(material + 0xc0, &mode, sizeof(mode));
    memcpy(expected, material, sizeof(expected));
    if (!matches) memset(expected + 0xc0, 0, 4);
    probe_caboose_material(material, name, length, registers);
    if (memcmp(material, expected, sizeof(material)) ||
        registers[0] != registers[1] ||
        registers[2] != UINT64_C(0x123456789abcdef0) ||
        registers[3] != length || registers[4] != (uintptr_t)name) abort();
}

int main(void) {
    const char marker[] = "quarry_caboose_clear_glass";
    const char *other[] = {"C-22 window glass", "glass", "window", "",
                           "quarry_caboose_clear_glassy"};
    unsigned count = 0;
    for (uint32_t mode = 0; mode < 7; ++mode) {
        check(marker, 26, 1, mode); ++count;
        for (size_t i = 0; i < sizeof(other)/sizeof(*other); ++i) {
            check(other[i], strlen(other[i]), 0, mode); ++count;
        }
        for (size_t position = 0; position < 26; ++position) {
            char different[27];
            memcpy(different, marker, sizeof(marker));
            different[position] ^= 1;
            check(different, 26, 0, mode); ++count;
        }
    }
    /* A nonmatching length must never dereference even an unreadable name. */
    size_t page = (size_t)sysconf(_SC_PAGESIZE);
    char *guard = mmap(0, page * 2, PROT_READ | PROT_WRITE,
                       MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    if (guard == MAP_FAILED || mprotect(guard + page, page, PROT_NONE)) abort();
    check(guard + page, 0, 0, 2); ++count;
    check(guard + page, 25, 0, 2); ++count;
    check(guard + page, 27, 0, 2); ++count;
    /* Exact-length loads must remain within the declared 26-byte slice. */
    memcpy(guard + page - 26, marker, 26);
    check(guard + page - 26, 26, 1, 2); ++count;
    if (munmap(guard, page * 2)) abort();
    printf("PASS: %u cases; exact name, modes0-6, one-byte mismatches, "
           "register/flag preservation, adjacent guard page.\n", count);
    return 0;
}
