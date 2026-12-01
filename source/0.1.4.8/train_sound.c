#include <stddef.h>
#include <stdint.h>

#include "train_geometry.h"
#include "train_sound.h"
#include "train_loop.h"
#include "train_freight.h"

#define HIDDEN __attribute__((visibility("hidden")))

typedef struct {
    uint32_t sequence, magic, version, flags;
    uint64_t clock;
    uint32_t phase;
    float speed;
    float engine[3], listener[3], right[2];
    uint32_t chuff_serial, reserved;
} SoundTelemetry;

/* Stable layout for the optional read-only Windows mixer. */
_Static_assert(sizeof(SoundTelemetry) == 72, "sound packet changed");
_Static_assert(offsetof(SoundTelemetry, clock) == 16, "sound clock offset");
_Static_assert(offsetof(SoundTelemetry, phase) == 24, "sound phase offset");
_Static_assert(offsetof(SoundTelemetry, engine) == 32, "sound source offset");
_Static_assert(offsetof(SoundTelemetry, listener) == 44, "sound listener offset");
_Static_assert(offsetof(SoundTelemetry, right) == 56, "sound pan offset");
_Static_assert(offsetof(SoundTelemetry, chuff_serial) == 64, "sound chuff offset");

HIDDEN volatile SoundTelemetry train_sound_telemetry = {
    .magic = 0x31534e54,
    .version = 2
};

static uint64_t motion_snapshot = 100000000;
static uint32_t motion_sequence;
static uint32_t loop_distance;
static uint32_t previous_route_phase;
extern uint64_t train_last_active HIDDEN;
extern uint64_t train_clock(void) HIDDEN;

/* One drive producer publishes the rail phase and cumulative wheel travel.
   The latter follows either direction and rolls over only at UINT32_MAX. */
void train_sound_drive(uint32_t phase, float speed, int focused, int braking)
{
    union { float value; uint32_t bits; } velocity = {.value = speed};
    uint32_t speed_and_flags = (velocity.bits & ~3u) | (focused ? 1 : 0) | (braking ? 2 : 0);
    uint32_t travelled = __atomic_load_n(&loop_distance, __ATOMIC_RELAXED);
    uint32_t tag = phase & TRAIN_ROUTE_MASK;
    int32_t signed_um = 0;
    if (tag && tag == (previous_route_phase & TRAIN_ROUTE_MASK)) {
        unsigned route = train_phase_route(phase);
        int32_t step = (int64_t)phase - previous_route_phase;
        int32_t length = train_route_length(route);
        if (step > length / 2) step -= length;
        if (step < -length / 2) step += length;
        uint32_t micrometres = TRAIN_LOOP_METRE / train_route_units(route);
        int32_t limit = 3500000u / micrometres;
        if (step >= -limit && step <= limit) {
            signed_um = step * (int32_t)micrometres;
            travelled += signed_um < 0 ? -signed_um : signed_um;
        }
    }
    previous_route_phase = phase;
    __atomic_add_fetch(&motion_sequence, 1, __ATOMIC_ACQ_REL);
    train_freight_step(phase, signed_um, speed);
    __atomic_store_n(&motion_snapshot, phase | ((uint64_t)speed_and_flags << 32), __ATOMIC_RELAXED);
    __atomic_store_n(&loop_distance, travelled, __ATOMIC_RELAXED);
    __atomic_add_fetch(&motion_sequence, 1, __ATOMIC_RELEASE);
}

void train_sound_camera(const float world[16], float target_height, int mounted)
{
    uint64_t now = train_clock();
    uint64_t seen = __atomic_load_n(&train_last_active, __ATOMIC_ACQUIRE);
    uint32_t sequence = __atomic_load_n(&motion_sequence, __ATOMIC_ACQUIRE);
    if (sequence & 1) return;
    uint64_t sample = __atomic_load_n(&motion_snapshot, __ATOMIC_RELAXED);
    uint32_t travelled = __atomic_load_n(&loop_distance, __ATOMIC_RELAXED);
    uint32_t phase = (uint32_t)sample;
    uint32_t serial = 0;
    int mechanical_chuffs = train_freight_chuffs(phase, &serial);
    if (sequence != __atomic_load_n(&motion_sequence, __ATOMIC_ACQUIRE)) return;
    uint32_t speed_and_flags = sample >> 32;
    int loop = (phase & TRAIN_ROUTE_MASK) != 0;
    unsigned flags = 0;
    if ((mounted || (seen && now >= seen && now - seen <= 3000000)) && __builtin_isfinite(target_height) &&
        __builtin_isfinite(world[12]) && __builtin_isfinite(world[13]) && __builtin_isfinite(world[14])) {
        flags = TRAIN_SOUND_ACTIVE;
        if (mounted) flags |= TRAIN_SOUND_RIDER;
        if (speed_and_flags & 1) flags |= TRAIN_SOUND_FOCUS;
        if (speed_and_flags & 2) flags |= TRAIN_SOUND_BRAKE;
    }

    /* Older flat maps may use either world elevation or terrain datum. */
    RailPose pose;
    train_get_pose(phase, &pose);
    const float scale = loop ? train_loop_model_scale(phase) : TRAIN_MODEL_SCALE;
    const float chimney_along = 2.31f * scale;
    const float chimney_top = 4.04f * scale;
    if (loop) flags |= TRAIN_SOUND_LOOP;
    if (mechanical_chuffs) flags |= TRAIN_SOUND_CHUFFS;
    float engine[3] = {
        pose.x + pose.forward_x * chimney_along,
        pose.y + chimney_top + (!loop && target_height >= 32.0f ? 64.0f : 0.0f),
        pose.z + pose.forward_z * chimney_along,
    };
    if (mechanical_chuffs) train_freight_stack(phase, engine);
    float lens_x = world[0], lens_z = world[2];
    float lens_length_squared = lens_x * lens_x + lens_z * lens_z;
    if (lens_length_squared > 0.0001f && lens_length_squared < 2.0f) {
        float length = __builtin_sqrtf(lens_length_squared);
        lens_x /= length;
        lens_z /= length;
    } else {
        lens_x = 0;
        lens_z = 0;
    }
    union { uint32_t bits; float value; } speed = {.bits = speed_and_flags & ~3u};
    uint32_t before = __atomic_load_n(&train_sound_telemetry.sequence, __ATOMIC_RELAXED);
    if ((before & 1) || !__atomic_compare_exchange_n(&train_sound_telemetry.sequence, &before,
                                                     before + 1, 0, __ATOMIC_SEQ_CST,
                                                     __ATOMIC_RELAXED))
        return;

    train_sound_telemetry.flags = flags;
    train_sound_telemetry.clock = now;
    train_sound_telemetry.phase = loop ? travelled : phase;
    train_sound_telemetry.speed = speed.value;
    for (unsigned axis = 0; axis < 3; ++axis) train_sound_telemetry.engine[axis] = engine[axis];
    train_sound_telemetry.listener[0] = world[12];
    train_sound_telemetry.listener[1] = world[13];
    train_sound_telemetry.listener[2] = world[14];
    train_sound_telemetry.right[0] = lens_x;
    train_sound_telemetry.right[1] = lens_z;
    train_sound_telemetry.chuff_serial = serial;
    __atomic_store_n(&train_sound_telemetry.sequence, before + 2, __ATOMIC_RELEASE);
}
