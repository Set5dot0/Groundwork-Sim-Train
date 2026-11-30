#ifndef TRAIN_LOOP_H
#define TRAIN_LOOP_H
#include <stdint.h>
#include "train_marker.h"

#define TRAIN_LOOP_METRE 1000000
#define TRAIN_MOUNTAIN_METRE 100000
#define TRAIN_PERIMETER_METRE 100000

typedef struct {
    float x, y, z;
    float rotation[4];
    float heading;
} LoopPose;

extern const uint32_t train_loop_length __attribute__((visibility("hidden")));
extern const uint32_t train_loop_start __attribute__((visibility("hidden")));
extern const uint32_t train_loop_sample_count __attribute__((visibility("hidden")));
extern const uint32_t train_mountain_length __attribute__((visibility("hidden")));
extern const uint32_t train_mountain_start __attribute__((visibility("hidden")));
extern const uint32_t train_mountain_sample_count __attribute__((visibility("hidden")));
extern const uint32_t train_perimeter_length __attribute__((visibility("hidden")));
extern const uint32_t train_perimeter_start __attribute__((visibility("hidden")));
extern const uint32_t train_perimeter_sample_count __attribute__((visibility("hidden")));
extern uint32_t train_route_requested __attribute__((visibility("hidden")));

static inline uint32_t train_route_tag(unsigned route)
{
    switch (route) {
    case TRAIN_ROUTE_PERIMETER: return TRAIN_PERIMETER_BITS;
    case TRAIN_ROUTE_MOUNTAIN: return TRAIN_MOUNTAIN_BITS;
    case TRAIN_ROUTE_CIRCLE: return TRAIN_LOOP_BIT;
    default: return 0;
    }
}

static inline unsigned train_phase_route(uint32_t phase)
{
    switch (phase & TRAIN_ROUTE_MASK) {
    case TRAIN_PERIMETER_BITS: return TRAIN_ROUTE_PERIMETER;
    case TRAIN_MOUNTAIN_BITS: return TRAIN_ROUTE_MOUNTAIN;
    case TRAIN_LOOP_BIT: return TRAIN_ROUTE_CIRCLE;
    default: return 0;
    }
}

static inline uint32_t train_route_length(unsigned route)
{
    if (route == TRAIN_ROUTE_PERIMETER) return train_perimeter_length;
    return route == TRAIN_ROUTE_MOUNTAIN ? train_mountain_length : train_loop_length;
}

static inline uint32_t train_route_start(unsigned route)
{
    if (route == TRAIN_ROUTE_PERIMETER) return train_perimeter_start;
    return route == TRAIN_ROUTE_MOUNTAIN ? train_mountain_start : train_loop_start;
}

static inline uint32_t train_route_units(unsigned route)
{
    if (route == TRAIN_ROUTE_PERIMETER) return TRAIN_PERIMETER_METRE;
    return route == TRAIN_ROUTE_MOUNTAIN ? TRAIN_MOUNTAIN_METRE : TRAIN_LOOP_METRE;
}

static inline float train_loop_model_scale(uint32_t phase)
{
    unsigned route = train_phase_route(phase);
    uint32_t marker = LOOP_SCALE_FIRST;
    if (route == TRAIN_ROUTE_PERIMETER) marker = PERIMETER_SCALE_FIRST;
    if (route == TRAIN_ROUTE_MOUNTAIN) marker = MOUNTAIN_SCALE_FIRST;
    union { uint32_t bits; float value; } scale = {.bits = marker};
    return scale.value;
}

void train_loop_pose(uint32_t phase, unsigned car, LoopPose *out);
float train_loop_heading(uint32_t phase);

#endif
