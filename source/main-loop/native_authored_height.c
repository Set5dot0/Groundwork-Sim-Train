#include <assert.h>
#include <fcntl.h>
#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <unistd.h>

static uint16_t uint16_at(const void *p) {
    uint16_t result;
    memcpy(&result, p, sizeof(result));
    return result;
}

static uint32_t uint32_at(const void *p) {
    uint32_t result;
    memcpy(&result, p, sizeof(result));
    return result;
}

static uint64_t uint64_at(const void *p) {
    uint64_t result;
    memcpy(&result, p, sizeof(result));
    return result;
}

static void map_pe(const char *path) {
    int fd = open(path, O_RDONLY);
    struct stat properties;
    assert(fd >= 0 && fstat(fd, &properties) == 0);
    const unsigned char *raw = mmap(NULL, properties.st_size, PROT_READ, MAP_PRIVATE, fd, 0);
    assert(raw != MAP_FAILED);
    const unsigned char *header = raw + uint32_at(raw + 60);
    const unsigned char *optional = header + 24;
    const unsigned char *section_table = optional + uint16_at(header + 20);
    uintptr_t base = uint64_at(optional + 24);
    uint32_t size = uint32_at(optional + 56);
    unsigned char *mapped = mmap((void *)base, size, PROT_READ | PROT_WRITE | PROT_EXEC,
        MAP_ANONYMOUS | MAP_PRIVATE | MAP_FIXED_NOREPLACE, -1, 0);
    assert(mapped == (void *)base);
    for (int section = 0; section < uint16_at(header + 6); section++) {
        const unsigned char *entry = section_table + 40 * section;
        uint32_t virtual_address = uint32_at(entry + 12);
        uint32_t raw_size = uint32_at(entry + 16);
        uint32_t offset = uint32_at(entry + 20);
        assert((uint64_t)virtual_address + raw_size <= size);
        assert((uint64_t)offset + raw_size <= (uint64_t)properties.st_size);
        memcpy(mapped + virtual_address, raw + offset, raw_size);
    }
    munmap((void *)raw, properties.st_size);
    close(fd);
}

static void put32(void *p, uint32_t v) { memcpy(p, &v, sizeof(v)); }
static void putptr(void *p, uintptr_t v) { memcpy(p, &v, sizeof(v)); }
static void putfloat(void *p, float v) { memcpy(p, &v, sizeof(v)); }
static float __attribute__((ms_abi)) floor_bridge(float x) { return floorf(x); }

/* Execute the stock parser's active placement slice, ending just after its Y addition. */
extern float authored_native_y(void *parser_frame, float x, float y, float z);
extern void authored_y_return(void);
__asm__(
    ".globl authored_native_y\n"
    "authored_native_y:\n"
    "pushq %rbp\n"
    "subq $32,%rsp\n"
    "movq %rdi,%rbp\n"
    "movaps %xmm0,%xmm6\n"
    "movaps %xmm1,%xmm11\n"
    "movaps %xmm2,%xmm7\n"
    "movabs $0x14761fc7b,%rax\n"
    "jmp *%rax\n"
    ".globl authored_y_return\n"
    "authored_y_return:\n"
    "movaps %xmm8,%xmm0\n"
    "addq $32,%rsp\n"
    "popq %rbp\n"
    "retq\n"
);

static float __attribute__((ms_abi)) ceil_bridge(float x) { return ceilf(x); }
static void *__attribute__((ms_abi)) alloc_bridge(size_t align, unsigned flags, size_t size) {
    (void)align;
    (void)flags;
    return malloc(size);
}
static void *__attribute__((ms_abi)) copy_bridge(void *to, const void *from, size_t size) {
    return memcpy(to, from, size);
}
static void replace_native_function(uintptr_t address, uintptr_t substitute) {
    unsigned char stub[] = {0x48, 0xb8, 0, 0, 0, 0, 0, 0, 0, 0, 0xff, 0xe0};
    putptr(stub + 2, substitute);
    memcpy((void *)address, stub, sizeof(stub));
}
static void rectangular_case(const char *height_path, unsigned water_padding) {
    const unsigned width = 785, depth = 753;
    size_t count = (size_t)width * depth;
    float *values = calloc(count, sizeof(*values));
    float *zero = calloc(count, sizeof(*zero));
    assert(values && zero);
    FILE *binary = fopen(height_path, "rb");
    assert(binary && fread(values, sizeof(*values), count, binary) == count);
    fclose(binary);
    unsigned char incoming[0x198] = {0}, result[0x1c0] = {0};
    size_t vectors[] = { 0x20, 0x68, 0x80, 0x98, 0xb0, 0xc8, 0xe0, 0xf8, 0x110, 0x128, 0x140, 0x158 };
    for (unsigned i = 0; i < sizeof(vectors) / sizeof(*vectors); i++) {
        putptr(incoming + vectors[i], (uintptr_t)zero);
        putptr(incoming + vectors[i] + 8, count);
    }
    putptr(incoming + 0x68, (uintptr_t)values);
    putfloat(incoming + 0x170, width - 1);
    putfloat(incoming + 0x174, depth - 1);
    putfloat(incoming + 0x178, 1);
    put32(incoming + 0x17c, width - 1);
    put32(incoming + 0x180, depth - 1);
    put32(incoming + 0x184, width);
    put32(incoming + 0x188, depth);
    putfloat(incoming + 0x18c, -392);
    putfloat(incoming + 0x190, -376);
    putptr((void *)0x1497e2570, (uintptr_t)ceil_bridge);
    putptr((void *)0x1497e2300, (uintptr_t)copy_bridge);
    replace_native_function(0x148ec6d90, (uintptr_t)alloc_bridge);
    typedef void (__attribute__((ms_abi)) *pad_fn)(void *, void *, unsigned, float);
    pad_fn pad = (pad_fn)(uintptr_t)0x147641520;
    pad(result, incoming, water_padding, 0);
    unsigned side = uint32_at(result + 0x1b0);
    const float *grid = (float *)(uintptr_t)uint64_at(result + 8);
    unsigned x_pad = (side - width) / 2, z_pad = (side - depth) / 2;
    assert(side == width + (water_padding ? 50 : 0));
    for (unsigned z = 0; z < depth; z++) {
        const float *original_row = values + z * width;
        const float *padded_row = grid + (z + z_pad) * side + x_pad;
        assert(memcmp(original_row, padded_row, width * sizeof(*original_row)) == 0);
    }
    printf("Native map padding (%u) uses %ux%u internal grid, starts stock raster at [%u,%u], and preserves all %zu original heights exactly\n",
        water_padding, side, side, z_pad, x_pad, count);
    free(values);
    free(zero);
}

int main(int argc, char **argv) {
    assert(argc == 2 || argc == 3);
    map_pe(argv[1]);
    typedef unsigned char (__attribute__((ms_abi)) *classifier)(const char *, size_t);
    classifier no_project_offset = (classifier)(uintptr_t)0x1476412f0;
    classifier render_lowering = (classifier)(uintptr_t)0x14451b420;
    const char *asset_ids[] = {
        "megacity-vehicles-train-01", "forest-bridge", "tree-1", "stylized-tree-1"
    };
    for (size_t i = 0; i < sizeof(asset_ids) / sizeof(*asset_ids); i++) {
        const char *id = asset_ids[i];
        printf("%s ignores project Y=%u, renderer reduces Y by .2=%u\n",
            id, no_project_offset(id, strlen(id)), render_lowering(id, strlen(id)));
    }
    const char *id = asset_ids[0];
    assert(!no_project_offset(id, strlen(id)) && !render_lowering(id, strlen(id)));

    /* Z-major depth in the internal square. h(x,z) = 10*x + z with origin (-2,-2). */
    float values[25];
    for (int row = 0; row < 5; row++) {
        for (int col = 0; col < 5; col++) values[row * 5 + col] = 10 * col + row - 22;
    }
    unsigned char terrain[0x500] = {0};
    putptr(terrain + 8, (uintptr_t)values);
    putptr(terrain + 0x10, sizeof(values) / sizeof(*values));
    putfloat(terrain + 0x450, 4);
    putfloat(terrain + 0x454, 1);
    put32(terrain + 0x458, 5);

    putptr((void *)0x1497e2560, (uintptr_t)floor_bridge);
    unsigned char stop[] = {0x48, 0xb8, 0, 0, 0, 0, 0, 0, 0, 0, 0xff, 0xe0};
    putptr(stop + 2, (uintptr_t)authored_y_return);
    memcpy((void *)0x14761fcb6, stop, sizeof(stop));

    unsigned char frame[0x1a8] = {0};
    putptr(frame + 0x100, (uintptr_t)terrain);
    putptr(frame + 0x188, (uintptr_t)id);
    putptr(frame + 0x198, strlen(id));
    float x = 1.25f, y_offset = 2.5f, z = -0.75f;
    float expected_world_y = 10 * x + z + y_offset;
    float actual_world_y = authored_native_y(frame, x, y_offset, z);
    printf("Train authored position (%g,%g,%g) rendered world position (%g,%g,%g), expected world Y=%g\n",
        x, y_offset, z, x, actual_world_y, z, expected_world_y);
    assert(fabsf(actual_world_y - expected_world_y) < 0.0001f);
    if (argc == 3) {
        rectangular_case(argv[2], 0);
        rectangular_case(argv[2], 1);
    }
    return 0;
}
