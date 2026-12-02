#include <stddef.h>
#include <stdint.h>
#include "train_geometry.h"
#include "train_loop.h"

typedef struct {
    uint8_t prefix[0xff0];
    float x;
    float feet_y;
    float z;
    float heading;
    float camera_yaw;
    float camera_pitch;
    float vertical_velocity;
    uint8_t on_foot;
    uint8_t first_person;
    uint8_t grounded;
    uint8_t before_camera_mode[0x31ab - 0x100f];
    uint8_t camera_mode;
} WalkingPlayer;

_Static_assert(offsetof(WalkingPlayer, x) == 0xff0, "walking position changed");
_Static_assert(offsetof(WalkingPlayer, vertical_velocity) == 0x1008, "walking velocity changed");
_Static_assert(offsetof(WalkingPlayer, grounded) == 0x100e, "walking flags changed");
_Static_assert(offsetof(WalkingPlayer, camera_mode) == 0x31ab, "camera mode changed");

/* Pose arguments use the normalized locomotive's horizontal center. */

/* One state per active single-player simulation, on its walking tick thread. */
typedef struct {
    void *owner;
    uintptr_t map_id;
    float floor_offset;
    float along;
    float side;
    float last_heading;
    uint32_t reference_phase;
    float last_pose[5];
    uint64_t request_until;
    uint8_t held;
    uint8_t first_person_before;
    uint8_t camera_mode_before;
    uint8_t awaiting_release;
} RideState;

static RideState ride;
static uint32_t view_sequence,view_reference_phase,view_base_bits;
static uintptr_t view_owner, view_map_id;
/* The render-side throttle reads this flag without the walking state lock. */
uint32_t train_has_rider __attribute__((visibility("hidden")));
uint64_t train_boarding_requests __attribute__((visibility("hidden")));
uint64_t train_boarding_count __attribute__((visibility("hidden")));
extern unsigned train_ride_button(void) __attribute__((visibility("hidden")));
extern uint64_t train_clock(void) __attribute__((visibility("hidden")));
extern uint32_t train_published_phase __attribute__((visibility("hidden")));
extern const float train_view_headings[129] __attribute__((visibility("hidden")));
extern int train_bridge_exit_floor(const void *, float, float, float, float *)
    __attribute__((visibility("hidden")));
static float locomotive_heading(void);

static uintptr_t session_map_id(const void *simulation)
{
    uintptr_t map_id;
    /* Authored map object at 0x2428, with its installed ID at 0x278. */
    __builtin_memcpy(&map_id, (const uint8_t *)simulation + 0x26a0, sizeof map_id);
    return map_id;
}

__attribute__((visibility("hidden")))
int train_ride_is_owner(const void *simulation)
{
    return simulation &&
           __atomic_load_n(&train_has_rider, __ATOMIC_ACQUIRE) &&
           __atomic_load_n(&view_owner, __ATOMIC_ACQUIRE) == (uintptr_t)simulation &&
           ((const WalkingPlayer *)simulation)->on_foot == 1 &&
           __atomic_load_n(&view_map_id, __ATOMIC_RELAXED) == session_map_id(simulation);
}

/* A stable cab reference, copied during the camera query. No ECS pointers escape. */
int train_ride_camera_state(void *simulation, uint32_t *phase, float *base_y)
{
    if (!train_ride_is_owner(simulation))
        return 0;
    for (unsigned attempt = 0; attempt < 8; ++attempt) {
        uint32_t sequence = __atomic_load_n(&view_sequence, __ATOMIC_ACQUIRE);
        if (sequence & 1) continue;
        uintptr_t owner = __atomic_load_n(&view_owner, __ATOMIC_RELAXED);
        uint32_t reference = __atomic_load_n(&view_reference_phase, __ATOMIC_RELAXED);
        union { float f; uint32_t u; } base = {
            .u = __atomic_load_n(&view_base_bits, __ATOMIC_RELAXED)
        };
        if (sequence != __atomic_load_n(&view_sequence, __ATOMIC_ACQUIRE)) continue;
        if (owner != (uintptr_t)simulation ||
            !__atomic_load_n(&train_has_rider, __ATOMIC_ACQUIRE)) return 0;
        *phase = reference;
        *base_y = base.f;
        return 1;
    }
    return 0;
}

static void publish_camera_reference(void *simulation,uint32_t phase,float base_y)
{
    union { float f; uint32_t u; } bits = {.f=base_y};
    __atomic_fetch_add(&view_sequence,1,__ATOMIC_ACQ_REL);
    __atomic_store_n(&view_owner,(uintptr_t)simulation,__ATOMIC_RELAXED);
    __atomic_store_n(&view_map_id,ride.map_id,__ATOMIC_RELAXED);
    __atomic_store_n(&view_reference_phase,phase,__ATOMIC_RELAXED);
    __atomic_store_n(&view_base_bits,bits.u,__ATOMIC_RELAXED);
    __atomic_fetch_add(&view_sequence,1,__ATOMIC_RELEASE);
}

static void restore_world_look(WalkingPlayer *player)
{
    /* Mounted mouse yaw stays in the boarding frame; render adds rail rotation. */
    float turn = locomotive_heading() - ride.last_heading;
    if (ride.reference_phase & TRAIN_ROUTE_MASK) {
        while (turn > 3.14159265f) turn -= 6.28318531f;
        while (turn < -3.14159265f) turn += 6.28318531f;
    }
    player->camera_yaw += turn;
}

static float magnitude(float value)
{
    return value < 0.0f ? -value : value;
}

static void place(WalkingPlayer *player, const float pose[5], float along, float side,
                  float feet_y)
{
    player->x = pose[0] + along * pose[3] - side * pose[4];
    player->z = pose[2] + along * pose[4] + side * pose[3];
    player->feet_y = feet_y;
    player->vertical_velocity = 0.0f;
    player->grounded = 1;
}

static void step_down(WalkingPlayer *player, const float pose[5])
{
    place(player, pose, ride.along, ride.side * TRAIN_EXIT_SIDE, pose[1] + ride.floor_offset);
    if (ride.reference_phase & TRAIN_ROUTE_MASK)
        train_bridge_exit_floor(player, player->x, player->z, pose[1], &player->feet_y);
}

static float locomotive_heading(void)
{
    uint32_t phase = __atomic_load_n(&train_published_phase, __ATOMIC_ACQUIRE);
    if (phase & TRAIN_ROUTE_MASK) {
        float heading = train_loop_heading(phase);
        while (heading > 3.14159265f) heading -= 6.28318531f;
        while (heading < -3.14159265f) heading += 6.28318531f;
        return heading;
    }
    unsigned sample = phase / 2500000;
    if (sample >= 128)
        return train_view_headings[128];
    float fraction = (float)(phase % 2500000) / 2500000.0f;
    return train_view_headings[sample] + fraction *
        (train_view_headings[sample + 1] - train_view_headings[sample]);
}

static void clear_ride(void *simulation)
{
    if (train_ride_is_owner(simulation)) {
        WalkingPlayer *player = simulation;
        if (player->on_foot == 1) {
            restore_world_look(player);
            step_down(player, ride.last_pose);
            player->first_person = ride.first_person_before;
            player->camera_mode = ride.camera_mode_before;
        }
    }
    ride = (RideState){0};
    __atomic_store_n(&train_has_rider, 0, __ATOMIC_RELEASE);
}

__attribute__((visibility("hidden")))
int train_ride_player_with_button(void *simulation, const float pose[5], int active, unsigned button)
{
    if (!active || !simulation || !pose) {
        clear_ride(simulation);
        return 0;
    }
    WalkingPlayer *player = simulation;
    uintptr_t map_id = session_map_id(simulation);
    if (ride.owner != simulation || ride.map_id != map_id) {
        ride = (RideState){ .owner = simulation, .map_id = map_id };
        __atomic_store_n(&train_has_rider, 0, __ATOMIC_RELEASE);
    }
    if (player->on_foot != 1) {
        /* A stock vehicle transition already owns its camera mode and angles. */
        __atomic_store_n(&train_has_rider, 0, __ATOMIC_RELEASE);
        ride.held = 1;
        ride.request_until = 0;
        return 0;
    }

    /* Filter the press edge; a lost foreground window still owns the rider. */
    int pressed = button == 1 && !ride.held;
    ride.held = button != 0;

    if (__atomic_load_n(&train_has_rider, __ATOMIC_RELAXED)) {
        if (pressed) {
            restore_world_look(player);
            step_down(player, pose);
            player->first_person = ride.first_person_before;
            player->camera_mode = ride.camera_mode_before;
            ride.request_until = 0;
            ride.awaiting_release = 1;
            __atomic_store_n(&train_has_rider, 0, __ATOMIC_RELEASE);
        } else {
            float heading = locomotive_heading();
            player->heading = heading;
            place(player, pose, ride.along, TRAIN_RIDE_SIDE,
                  pose[1] + TRAIN_RIDE_HEIGHT);
        }
        for (int i = 0; i < 5; ++i)
            ride.last_pose[i] = pose[i];
        return 1;
    }

    if (ride.awaiting_release) {
        if (button == 0)
            ride.awaiting_release = 0;
        return 0;
    }
    uint64_t now = train_clock();
    if (pressed)
        __atomic_fetch_add(&train_boarding_requests, 1, __ATOMIC_RELAXED);
    if (button == 1)
        ride.request_until = now + 7500000;
    if (button == 2) {
        ride.request_until = 0;
        return 0;
    }
    if (!ride.request_until || now > ride.request_until || !player->grounded)
        return 0;
    float x = player->x - pose[0];
    float z = player->z - pose[2];
    float along = x * pose[3] + z * pose[4];
    float side = z * pose[3] - x * pose[4];
    if (!(magnitude(along) <= TRAIN_BOARDING_ALONG &&
          magnitude(side) <= TRAIN_BOARDING_SIDE)) return 0;
    uint32_t phase = __atomic_load_n(&train_published_phase, __ATOMIC_ACQUIRE);
    if ((phase & TRAIN_ROUTE_MASK) && magnitude(player->feet_y - pose[1]) > 1.75f)
        return 0;

    float floor_y = player->feet_y;
    ride.floor_offset = floor_y - pose[1];
    ride.along = TRAIN_RIDE_ALONG;
    ride.side = side < 0.0f ? -1.0f : 1.0f;
    ride.first_person_before = player->first_person;
    ride.camera_mode_before = player->camera_mode;
    ride.last_heading = locomotive_heading();
    ride.reference_phase = phase;
    ride.request_until = 0;
    player->first_person = 1;
    player->camera_mode = 4;
    player->heading = ride.last_heading;
    player->camera_yaw = ride.last_heading;
    player->camera_pitch = 0.0f;
    place(player, pose, ride.along, TRAIN_RIDE_SIDE, pose[1] + TRAIN_RIDE_HEIGHT);
    for (int i = 0; i < 5; ++i)
        ride.last_pose[i] = pose[i];
    publish_camera_reference(simulation,ride.reference_phase,pose[1]);
    __atomic_store_n(&train_has_rider, 1, __ATOMIC_RELEASE);
    __atomic_fetch_add(&train_boarding_count, 1, __ATOMIC_RELAXED);
    return 1;
}

int train_ride_player(void *simulation, const float pose[5], int active)
{
    unsigned button = 0;
    if (active && simulation && pose && ((const WalkingPlayer *)simulation)->on_foot == 1)
        button = train_ride_button();
    return train_ride_player_with_button(simulation, pose, active, button);
}
