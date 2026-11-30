#include <stdint.h>

#define MSABI __attribute__((ms_abi))
#define HIDDEN __attribute__((visibility("hidden")))

typedef struct {
    float phase;
    float speed;
    uint64_t last_update;
    uint8_t automatic;
    uint8_t toggle_held;
    uint8_t focused;
    uint8_t initialized;
} TrainDrive;

enum TrainKeys {
    TRAIN_FORWARD = 1,
    TRAIN_REVERSE = 2,
    TRAIN_BRAKE = 4,
    TRAIN_AUTO_TOGGLE = 8
};

enum {
    SAMPLE_TIME = 2500000,
    END_PHASE = 320000000,
    UPDATE_INTERVAL = 83333,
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

extern const float train_samples[129][4] HIDDEN;
extern uint64_t train_last_active HIDDEN;
extern int32_t train_drive_lock HIDDEN;
extern uint32_t train_published_phase HIDDEN;
extern uint32_t train_has_rider HIDDEN;
HIDDEN uint64_t train_rider_last_active;
extern TrainDrive train_drive_state HIDDEN;

static float move_toward(float value, float target, float step)
{
    if (value < target - step) return value + step;
    if (value > target + step) return value - step;
    return target;
}

/* 3.125 m is the authored starting point, forty samples from the first end. */
static void reset_drive(TrainDrive *drive, uint64_t now)
{
    *drive = (TrainDrive){ .phase = 100000000.0f, .last_update = now, .initialized = 1 };
}

uint32_t rail_step(TrainDrive *drive, uint64_t now, unsigned keys, int focused)
{
    if (!drive->initialized || now < drive->last_update || now - drive->last_update > RESET_INTERVAL)
        reset_drive(drive, now);

    float dt = (float)(now - drive->last_update) / 10000000.0f;
    if (dt > 0.100f) dt = 0.100f;
    drive->last_update = now;

    if (!focused) {
        drive->speed = 0;
        drive->automatic = 0;
        drive->focused = 0;
        drive->toggle_held = 1;
        return (uint32_t)drive->phase;
    }

    unsigned toggle_down = (keys & TRAIN_AUTO_TOGGLE) != 0;
    if (drive->focused && toggle_down && !drive->toggle_held)
        drive->automatic ^= 1;
    drive->toggle_held = toggle_down;
    drive->focused = 1;

    int direction = ((keys & TRAIN_FORWARD) != 0) - ((keys & TRAIN_REVERSE) != 0);
    float target_speed;
    if (keys & TRAIN_BRAKE) {
        drive->automatic = 0;
        target_speed = 0;
    } else if (direction != 0) {
        drive->automatic = 0;
        target_speed = direction > 0 ? 6.0f : -4.0f;
    } else if (drive->automatic) {
        target_speed = drive->speed < 0 ? -3.0f : 3.0f;
    } else {
        target_speed = 0;
    }

    float acceleration = keys & TRAIN_BRAKE ? 10.0f : target_speed == 0 ? 4.0f : 2.5f;
    drive->speed = move_toward(drive->speed, target_speed, acceleration * dt);
    drive->phase += drive->speed * dt * phase_units_per_metre;

    if (drive->phase <= 0) {
        drive->phase = 0;
        drive->speed = drive->automatic ? 3.0f : 0;
    } else if (drive->phase >= END_PHASE) {
        drive->phase = END_PHASE;
        drive->speed = drive->automatic ? -3.0f : 0;
    }
    return (uint32_t)drive->phase;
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

unsigned train_ride_button(void)
{
    if (!game_focused()) return 2;
    return key_down(0x76); /* F7 */
}

MSABI uint32_t train_drive_tick(uint64_t now)
{
    uint32_t phase = __atomic_load_n(&train_published_phase, __ATOMIC_ACQUIRE);
    if (__atomic_exchange_n(&train_drive_lock, 1, __ATOMIC_ACQUIRE))
        return phase;

    if (now >= train_drive_state.last_update &&
        now - train_drive_state.last_update >= UPDATE_INTERVAL) {
        int focused = game_focused();
        unsigned keys = 0;
        if (focused) {
            keys = key_down(0x68) * TRAIN_FORWARD
                 | key_down(0x62) * TRAIN_REVERSE
                 | key_down(0x65) * TRAIN_BRAKE
                 | key_down(0x75) * TRAIN_AUTO_TOGGLE;
            uint64_t rider_tick = __atomic_load_n(&train_rider_last_active, __ATOMIC_ACQUIRE);
            if (rider_tick && now >= rider_tick && now-rider_tick <= 2500000 &&
                __atomic_load_n(&train_has_rider, __ATOMIC_ACQUIRE)) {
                keys |= key_down('W') * TRAIN_FORWARD
                      | key_down('S') * TRAIN_REVERSE
                      | key_down(0x20) * TRAIN_BRAKE;
            }
        }
        phase = rail_step(&train_drive_state, now, keys, focused);
        __atomic_store_n(&train_published_phase, phase, __ATOMIC_RELEASE);
    }

    __atomic_store_n(&train_drive_lock, 0, __ATOMIC_RELEASE);
    return phase;
}

typedef struct {
    float x, y, z;
    float forward_x, forward_z;
} RailPose;

void train_get_pose(uint32_t phase, RailPose *out)
{
    unsigned sample = phase / SAMPLE_TIME;
    float fraction = (float)(phase % SAMPLE_TIME) / SAMPLE_TIME;
    if (sample >= 128) {
        sample = 127;
        fraction = 1;
    }
    const float *lo = train_samples[sample];
    const float *hi = train_samples[sample + 1];
    float qy = lo[2] + fraction * (hi[2] - lo[2]);
    float qw = lo[3] + fraction * (hi[3] - lo[3]);
    float norm = qy*qy + qw*qw;
    *out = (RailPose) {
        .x = lo[0] + fraction * (hi[0] - lo[0]),
        .y = 0.2998f,
        .z = lo[1] + fraction * (hi[1] - lo[1]),
        .forward_x = 2*qy*qw / norm,
        .forward_z = (qw*qw - qy*qy) / norm,
    };
}
