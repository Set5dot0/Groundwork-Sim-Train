#include <stdint.h>
#include <stdlib.h>
#include <string.h>

__attribute__((ms_abi)) void *mock_reader_alloc(void *ignored, unsigned flags, size_t size) {
    (void)ignored; (void)flags; return malloc(size);
}
__attribute__((ms_abi)) void *mock_reader_memcpy(void *dst, const void *src, size_t size) {
    return memcpy(dst,src,size);
}
