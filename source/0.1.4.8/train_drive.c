#include <stdint.h>
#include "train_marker.h"
#include "train_geometry.h"
#include "train_sound.h"
#include "train_loop.h"

#define MSABI __attribute__((ms_abi))
#define HIDDEN __attribute__((visibility("hidden")))

typedef struct {
    double phase;
    float speed;
    uint64_t last_update;
    uint8_t automatic;
    uint8_t toggle_held;
    uint8_t focused;
    uint8_t initialized;
    uint8_t parking_brake;
    uint8_t route;
    uint8_t freight;
} TrainDrive;

_Static_assert(sizeof(TrainDrive) == 32, "Must fit the runtime state in train_live_hook.S");

typedef struct {
    float throttle, reverse, brake;
    unsigned park_pressed;
} RailPedals;

extern int train_read_vehicle_controls(uint64_t, float *, float *, float *) HIDDEN;
extern unsigned train_parking_press_count(void) HIDDEN;
extern unsigned train_read_interact(uint64_t) HIDDEN;
extern uint64_t train_clock(void) HIDDEN;
static unsigned last_park_press;
static uint8_t train_auto_blocked;
static uint8_t train_ride_blocked;

enum TrainKeys {
    TRAIN_FORWARD = 1,
    TRAIN_REVERSE = 2,
    TRAIN_BRAKE = 4,
    TRAIN_AUTO_TOGGLE = 8
};

enum {
    SAMPLE_TIME = 2500000,
    END_PHASE = 320000000,
    UPDATE_INTERVAL = 10000,  /* 1 ms, just to deduplicate repeated transform queries */
    RESET_INTERVAL = 40000000
};

/* Distances use the original 3 m/s, 100 ns clock as their coordinate. */
static const float phase_units_per_metre = 10000000.0f / 3.0f;

/*
 * These declarations are addresses of the executable's existing IAT slots.
 * They hold resolved pointers after the Windows loader maps the image.
 */
extern MSABI uint16_t (*rail_async_key)(int32_t) HIDDEN;
extern MSABI void *(*rail_foreground)(void) HIDDEN;
extern MSABI uint32_t (*rail_window_pid)(void *, uint32_t *) HIDDEN;
extern MSABI uint32_t (*rail_own_pid)(void) HIDDEN;
extern MSABI int (*rail_counter)(int64_t *) HIDDEN;
extern MSABI int (*rail_frequency)(int64_t *) HIDDEN;

extern const float train_samples[][4] HIDDEN;
extern uint64_t train_last_active HIDDEN;
extern int32_t train_drive_lock HIDDEN;
extern uint32_t train_published_phase HIDDEN;
extern uint32_t train_has_rider HIDDEN;
HIDDEN uint64_t train_rider_last_active;
HIDDEN uint32_t train_route_requested;
HIDDEN uint32_t train_freight_requested;
HIDDEN uint32_t train_caboose_parked = 1;
extern TrainDrive train_drive_state HIDDEN;

static float move_toward(float value, float target, float step)
{
    if (value < target - step) return value + step;
    if (value > target + step) return value - step;
    return target;
}

/* 3.125 m is the authored starting point, forty samples from the first end. */
static void reset_drive(TrainDrive *drive, uint64_t now, unsigned route, unsigned freight)
{
    *drive = (TrainDrive){ .phase = route ? (double)train_route_start(route) : 100000000.0,
                           .last_update = now, .initialized = 1,
                           .route = route, .freight = freight };
}

static uint32_t route_phase(const TrainDrive *drive)
{
    uint32_t phase = (uint32_t)drive->phase;
    if (drive->route)
        return train_route_tag(drive->route) | (phase >= train_route_length(drive->route) ? 0 : phase);
    return phase;
}

static float pedal(float value)
{
    if (!(value > 0.0f)) return 0.0f;
    return value > 1.0f ? 1.0f : value;
}

static uint32_t rail_step(TrainDrive *drive, uint64_t now, unsigned keys, int focused,
                          const RailPedals *pedals)
{
    unsigned route = __atomic_load_n(&train_route_requested, __ATOMIC_ACQUIRE);
    unsigned freight = __atomic_load_n(&train_freight_requested, __ATOMIC_ACQUIRE);
    if (!drive->initialized || drive->route != route || drive->freight != freight) {
        reset_drive(drive, now, route, freight);
    } else if (now < drive->last_update || now - drive->last_update > RESET_INTERVAL) {
        // Resume a stalled callback clock without moving or releasing a parked train.
        drive->last_update = now;
        drive->speed = 0;
        drive->automatic = 0;
        drive->focused = 0;
    }

    float dt = (float)(now - drive->last_update) / 10000000.0f;
    if (dt > 0.100f) dt = 0.100f;
    drive->last_update = now;
    drive->parking_brake ^= pedals->park_pressed & 1;

    if (!focused) {
        drive->speed = 0;
        drive->automatic = 0;
        drive->focused = 0;
        drive->toggle_held = 1;
        return route_phase(drive);
    }

    unsigned toggle_down = (keys & TRAIN_AUTO_TOGGLE) != 0;
    if (drive->focused && toggle_down && !drive->toggle_held)
        drive->automatic ^= 1;
    drive->toggle_held = toggle_down;
    drive->focused = 1;

    float throttle = keys & TRAIN_FORWARD ? 1.0f : pedal(pedals->throttle);
    float reverse = keys & TRAIN_REVERSE ? 1.0f : pedal(pedals->reverse);
    float brake = keys & TRAIN_BRAKE || drive->parking_brake ? 1.0f : pedal(pedals->brake);
    float direction = throttle - reverse;
    float target_speed;
    if (brake > 0.0f) {
        drive->automatic = 0;
        target_speed = 0;
    } else if (direction != 0) {
        drive->automatic = 0;
        target_speed = direction * (direction > 0.0f ? 6.0f : 4.0f);
    } else if (drive->automatic) {
        target_speed = drive->speed < 0 ? -3.0f : 3.0f;
    } else {
        target_speed = 0;
    }

    float acceleration = target_speed == 0.0f ? 4.0f + 6.0f * brake : 2.5f;
    drive->speed = move_toward(drive->speed, target_speed, acceleration * dt);
    double units_per_metre = route ? (double)train_route_units(route) : phase_units_per_metre;
    drive->phase += (double)drive->speed * dt * units_per_metre;

    if (route) {
        uint32_t length = train_route_length(route);
        if (drive->phase < 0.0f)
            drive->phase += length;
        else if (drive->phase >= length)
            drive->phase -= length;
    } else if (drive->phase <= 0) {
        drive->phase = 0;
        drive->speed = drive->automatic ? 3.0f : 0;
    } else if (drive->phase >= END_PHASE) {
        drive->phase = END_PHASE;
        drive->speed = drive->automatic ? -3.0f : 0;
    }
    return route_phase(drive);
}

static int game_focused(void)
{
    uint32_t fore_pid = 0;
    void *window = rail_foreground();
    return window && rail_window_pid(window, &fore_pid) && fore_pid == rail_own_pid();
}

static unsigned key_down(int key)
{
    return (rail_async_key(key) & 0x8000) != 0;
}

/* Paydirt uses Shift+F6 and Shift+F7. Once a chord is seen, keep
 * suppressing the train shortcut until its function key is released. */
static unsigned unshifted_key_down(int key, uint8_t *blocked)
{
    if (!key_down(key)) {
        __atomic_store_n(blocked, 0, __ATOMIC_RELAXED);
        return 0;
    }
    if (key_down(0x10)) {
        __atomic_store_n(blocked, 1, __ATOMIC_RELAXED);
        return 0;
    }
    return !__atomic_load_n(blocked, __ATOMIC_RELAXED);
}

unsigned train_ride_button(void)
{
    if (!game_focused()) return 2;
    unsigned shortcut = unshifted_key_down(0x76, &train_ride_blocked);
    return train_read_interact(train_clock()) || shortcut;
}

/* Read only under the drive lock. Input freshness uses the simulation's
   normal clock. Frame motion uses the higher resolution performance counter. */
static uint64_t motion_time(uint64_t fallback)
{
    static double counter_scale;
    int64_t ticks;
    if (counter_scale == 0.0) {
        int64_t frequency;
        if (!rail_frequency(&frequency) || frequency <= 0) return fallback;
        counter_scale = 10000000.0 / (double)frequency;
    }
    if (!rail_counter(&ticks) || ticks < 0) return fallback;
    return (uint64_t)((double)ticks * counter_scale);
}

MSABI uint32_t train_drive_tick(uint64_t now)
{
    uint32_t phase = __atomic_load_n(&train_published_phase, __ATOMIC_ACQUIRE);
    if (__atomic_exchange_n(&train_drive_lock, 1, __ATOMIC_ACQUIRE))
        return phase;

    uint64_t frame_time = motion_time(now);
    unsigned route = __atomic_load_n(&train_route_requested, __ATOMIC_ACQUIRE);
    unsigned freight = __atomic_load_n(&train_freight_requested, __ATOMIC_ACQUIRE);
    if (train_drive_state.route != route || train_drive_state.freight != freight ||
        frame_time < train_drive_state.last_update ||
        frame_time - train_drive_state.last_update >= UPDATE_INTERVAL) {
        int focused = game_focused();
        unsigned keys = 0;
        RailPedals pedals = {0};
        // The input hook records B only for a seated driver, but E may already
        // have dismounted them by the time a motion callback samples the edge.
        unsigned presses = train_parking_press_count();
        if (train_drive_state.initialized && train_drive_state.route == route &&
            train_drive_state.freight == freight)
            pedals.park_pressed = (presses - last_park_press) & 1;
        last_park_press = presses;
        if (focused) {
            keys = key_down(0x68) * TRAIN_FORWARD
                 | key_down(0x62) * TRAIN_REVERSE
                 | key_down(0x65) * TRAIN_BRAKE
                 | unshifted_key_down(0x75, &train_auto_blocked) * TRAIN_AUTO_TOGGLE;
            uint64_t rider_tick = __atomic_load_n(&train_rider_last_active, __ATOMIC_ACQUIRE);
            if (rider_tick && now >= rider_tick && now-rider_tick <= 2500000 &&
                __atomic_load_n(&train_has_rider, __ATOMIC_ACQUIRE)) {
                train_read_vehicle_controls(now, &pedals.throttle, &pedals.reverse, &pedals.brake);
            }
        }
        phase = rail_step(&train_drive_state, frame_time, keys, focused, &pedals);
        __atomic_store_n(&train_caboose_parked,
                         train_drive_state.speed > -.12f && train_drive_state.speed < .12f,
                         __ATOMIC_RELEASE);
        __atomic_store_n(&train_published_phase, phase, __ATOMIC_RELEASE);
        train_sound_drive(phase, train_drive_state.speed, focused,
                          focused && (keys & TRAIN_BRAKE || pedal(pedals.brake) > 0.0f ||
                                      train_drive_state.parking_brake));
    }

    __atomic_store_n(&train_drive_lock, 0, __ATOMIC_RELEASE);
    return phase;
}

HIDDEN void train_get_car_pose(uint32_t phase, unsigned car, RailPose *out)
{
    if (phase & TRAIN_ROUTE_MASK) {
        LoopPose pose;
        train_loop_pose(phase, car, &pose);
        float x = pose.rotation[0], y = pose.rotation[1];
        float z = pose.rotation[2], w = pose.rotation[3];
        float fx = 2 * (x*z + y*w);
        float fz = 1 - 2 * (x*x + y*y);
        float length = __builtin_sqrtf(fx*fx + fz*fz);
        *out = (RailPose){.x = pose.x, .y = pose.y, .z = pose.z,
                          .forward_x = fx / length, .forward_z = fz / length};
        return;
    }
    unsigned sample = phase / SAMPLE_TIME;
    float fraction = (float)(phase % SAMPLE_TIME) / SAMPLE_TIME;
    if (sample >= TRAIN_POSE_COUNT - 1) {
        sample = TRAIN_POSE_COUNT - 2;
        fraction = 1;
    }
    unsigned offset = car < TRAIN_VARIANT_COUNT ? car * TRAIN_POSE_COUNT : 0;
    const float *lo = train_samples[offset + sample];
    const float *hi = train_samples[offset + sample + 1];
    float qy = lo[2] + fraction * (hi[2] - lo[2]);
    float qw = lo[3] + fraction * (hi[3] - lo[3]);
    float norm = qy*qy + qw*qw;
    *out = (RailPose) {
        .x = lo[0] + fraction * (hi[0] - lo[0]),
        .y = TRAIN_RAIL_HEIGHT,
        .z = lo[1] + fraction * (hi[1] - lo[1]),
        .forward_x = 2*qy*qw / norm,
        .forward_z = (qw*qw - qy*qy) / norm,
    };
}

void train_get_pose(uint32_t phase, RailPose *out)
{
    train_get_car_pose(phase, 0, out);
}
