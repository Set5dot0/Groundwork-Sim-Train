#include <stddef.h>
#include <stdint.h>

#define WIN __attribute__((ms_abi, visibility("hidden")))
#define HIDDEN __attribute__((visibility("hidden")))

typedef struct {
    float x, y, z;
} Point;

typedef struct {
    uint32_t kind;
    uint32_t reserved[3];
    Point center;
    float rotation[4];
    Point half_size;
    uint32_t tail;
} NativeBox;

typedef struct {
    size_t capacity;
    NativeBox *parts;
    size_t length;
} NativeParts;

typedef struct {
    Point center;
    float rotation[4];
    Point half_size;
    float reach_x, reach_z;
} TrackBox;

typedef struct {
    const TrackBox *boxes;
    size_t count;
    float max_x;
} TrackGeometry;

/* The native collector takes the authored-map object within the simulation. */
typedef struct {
    uint8_t prefix[0x270];
    uintptr_t id_capacity;
    const char *id;
    size_t id_length;
} AuthoredMap;

_Static_assert(sizeof(NativeBox) == 0x3c, "native collision entry size");
_Static_assert(offsetof(NativeBox, center) == 0x10, "native collision center");
_Static_assert(offsetof(NativeBox, rotation) == 0x1c, "native collision rotation");
_Static_assert(offsetof(NativeBox, half_size) == 0x2c, "native collision extent");
_Static_assert(offsetof(AuthoredMap, id) == 0x278, "authored map identifier");

#include "train_track_geometry.h"

extern WIN uintptr_t train_native_collect_track_parts(NativeParts *, const AuthoredMap *,
                                                     uint64_t, float, const void *, uint8_t);
extern WIN void train_native_reserve_track_parts(NativeParts *, size_t length,
                                                size_t extra, size_t alignment,
                                                size_t element_size);

static TrackGeometry geometry_for(const AuthoredMap *map)
{
    if (map->id_capacity == (UINT64_C(1) << 63) || map->id_length != 40 || !map->id)
        return (TrackGeometry){0};
    for (size_t index = 0; index < sizeof(track_maps) / sizeof(track_maps[0]); ++index) {
        for (size_t offset = 0; offset < 40; ++offset) {
            if (map->id[offset] != track_maps[index].id[offset])
                break;
            if (offset == 39)
                return track_geometry(track_maps[index].route);
        }
    }
    return (TrackGeometry){0};
}

static size_t first_near_x(const TrackGeometry *track, float minimum)
{
    size_t first = 0, end = track->count;
    while (first < end) {
        size_t middle = first + (end - first) / 2;
        if (track->boxes[middle].center.x < minimum)
            first = middle + 1;
        else
            end = middle;
    }
    return first;
}

static int within_query(const TrackBox *box, float x, float z, float radius)
{
    return __builtin_fabsf(box->center.x - x) <= radius + box->reach_x &&
           __builtin_fabsf(box->center.z - z) <= radius + box->reach_z;
}

void HIDDEN train_append_track_parts(NativeParts *parts, const AuthoredMap *map,
                                     uint64_t xz_bits, float radius)
{
    const TrackGeometry geometry = geometry_for(map);
    const TrackGeometry *track = &geometry;
    if (!track->count)
        return;

    union { uint64_t bits; float coordinates[2]; } at = {.bits = xz_bits};
    float x = at.coordinates[0], z = at.coordinates[1];
    if (!__builtin_isfinite(x) || !__builtin_isfinite(z))
        return;
    if (!__builtin_isfinite(radius))
        radius = 10000.0f;
    if (radius < 0)
        radius = 0;

    /* Include boxes whose corners can reach the query, including joints. */
    const float margin = radius + track->max_x;
    size_t first = first_near_x(track, x - margin);
    size_t end = first_near_x(track, x + margin);
    size_t count = 0;
    for (size_t index = first; index < end; ++index)
        count += within_query(&track->boxes[index], x, z, radius);
    if (!count)
        return;
    if (count > parts->capacity - parts->length)
        train_native_reserve_track_parts(parts, parts->length, count, 4, sizeof(NativeBox));

    for (size_t index = first; index < end; ++index) {
        const TrackBox *box = &track->boxes[index];
        if (!within_query(box, x, z, radius))
            continue;
        parts->parts[parts->length++] = (NativeBox){
            .kind = 1,
            .center = box->center,
            .rotation = {box->rotation[0], box->rotation[1], box->rotation[2], box->rotation[3]},
            .half_size = box->half_size,
        };
    }
}

WIN uintptr_t train_collect_track_parts(NativeParts *parts, const AuthoredMap *map,
                                        uint64_t xz_bits, float radius,
                                        const void *moving, uint8_t include_filtered)
{
    uintptr_t result = train_native_collect_track_parts(parts, map, xz_bits, radius,
                                                       moving, include_filtered);
    train_append_track_parts(parts, map, xz_bits, radius);
    return result;
}
