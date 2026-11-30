#include <stdint.h>
#include "train_geometry.h"
#include "train_marker.h"
#include "train_loop.h"

#define HIDDEN __attribute__((visibility("hidden")))
#define MSABI __attribute__((ms_abi))

extern const LoopPose train_loop_samples[] HIDDEN;
extern const LoopPose train_mountain_samples[] HIDDEN;
extern const LoopPose train_perimeter_samples[] HIDDEN;

void train_loop_pose(uint32_t phase, unsigned car, LoopPose *out)
{
    /* The data contains one final repeated pose for the last interval.
       The generator aligns each sample to equal arc length. */
    unsigned route = train_phase_route(phase);
    uint32_t length = train_route_length(route);
    uint32_t count;
    const LoopPose *samples;
    switch (route) {
    case TRAIN_ROUTE_PERIMETER:
        samples = train_perimeter_samples;
        count = train_perimeter_sample_count;
        break;
    case TRAIN_ROUTE_MOUNTAIN:
        samples = train_mountain_samples;
        count = train_mountain_sample_count;
        break;
    default:
        samples = train_loop_samples;
        count = train_loop_sample_count;
        break;
    }
    uint32_t position = (phase & ~TRAIN_ROUTE_MASK) % length;
    uint64_t coordinate = (uint64_t)position * count;
    uint32_t sample = (uint32_t)(coordinate / length);
    float fraction = (float)(coordinate % length) / length;
    unsigned slot = car < TRAIN_VARIANT_COUNT ? car : 0;
    const LoopPose *lo = &samples[slot * (count + 1) + sample];
    const LoopPose *hi = lo + 1;
    *out = (LoopPose){
        .x = lo->x + fraction * (hi->x - lo->x),
        .y = lo->y + fraction * (hi->y - lo->y),
        .z = lo->z + fraction * (hi->z - lo->z),
        .heading = lo->heading + fraction * (hi->heading - lo->heading)
    };

    /* Antipodal quaternions encode the same rotation. Unwrap the
       interpolation at the lap seam and at the atan2 branch cut. */
    float dot = 0.0f;
    for (unsigned i = 0; i < 4; ++i) dot += lo->rotation[i] * hi->rotation[i];
    float length_squared = 0.0f;
    for (unsigned i = 0; i < 4; ++i) {
        float end = dot < 0 ? -hi->rotation[i] : hi->rotation[i];
        float value = lo->rotation[i] + fraction * (end - lo->rotation[i]);
        out->rotation[i] = value;
        length_squared += value * value;
    }
    /* The authored samples are unit quaternions. Retain a safe fallback
       for a corrupt table without linking to a host math library. */
    if (!(length_squared > 0.5f)) {
        out->rotation[0] = out->rotation[1] = out->rotation[2] = 0.0f;
        out->rotation[3] = 1.0f;
        return;
    }
    float normalization = __builtin_sqrtf(length_squared);
    for (unsigned i = 0; i < 4; ++i) out->rotation[i] /= normalization;
}

float train_loop_heading(uint32_t phase)
{
    LoopPose pose;
    train_loop_pose(phase, 0, &pose);
    return pose.heading;
}

/* Preserve the Rust component's scale and untouched translation padding. */
MSABI void train_apply_loop_pose(float *transform, uint32_t phase, unsigned car)
{
    if (!(phase & TRAIN_ROUTE_MASK)) return;
    LoopPose pose;
    train_loop_pose(phase, car, &pose);
    for (unsigned i = 0; i < 4; ++i) transform[i] = pose.rotation[i];
    transform[4] = pose.x;
    transform[5] = pose.y;
    transform[6] = pose.z;
}
