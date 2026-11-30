#include <stddef.h>
#include <stdint.h>

typedef struct {
    uint8_t prefix[0x608];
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
} WalkingPlayer;

_Static_assert(offsetof(WalkingPlayer, x) == 0x608, "walking position changed");
_Static_assert(offsetof(WalkingPlayer, vertical_velocity) == 0x620, "walking velocity changed");
_Static_assert(offsetof(WalkingPlayer, grounded) == 0x626, "walking flags changed");

/* One state per active single-player simulation, on its walking tick thread. */
typedef struct {
    void *owner;
    float floor_offset;
    float along;
    float side;
    uint8_t held;
} RideState;

static RideState ride;
/* The render-side throttle reads this flag without the walking state lock. */
uint32_t train_has_rider __attribute__((visibility("hidden")));
extern unsigned train_ride_button(void) __attribute__((visibility("hidden")));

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

int train_ride_player(void *simulation, const float pose[5], int active)
{
    if (!active || !simulation || !pose) {
        ride = (RideState){0};
        __atomic_store_n(&train_has_rider, 0, __ATOMIC_RELEASE);
        return 0;
    }
    WalkingPlayer *player = simulation;
    if (ride.owner != simulation) {
        ride = (RideState){ .owner = simulation, .held = 1 };
        __atomic_store_n(&train_has_rider, 0, __ATOMIC_RELEASE);
    }
    if (player->on_foot != 1) {
        __atomic_store_n(&train_has_rider, 0, __ATOMIC_RELEASE);
        ride.held = 1;
        return 0;
    }

    /* Filter the press edge; a lost foreground window still owns the rider. */
    unsigned button = train_ride_button();
    int pressed = button == 1 && !ride.held;
    ride.held = button != 0;

    if (__atomic_load_n(&train_has_rider, __ATOMIC_RELAXED)) {
        float floor_y = pose[1] + ride.floor_offset;
        if (pressed) {
            place(player, pose, ride.along, ride.side * 2.6f, floor_y);
            __atomic_store_n(&train_has_rider, 0, __ATOMIC_RELEASE);
        } else {
            /* Leave the stock camera mode and look angles under player control. */
            place(player, pose, ride.along, 0.0f, floor_y + 3.8f);
        }
        return 1;
    }

    if (!pressed || !player->grounded) return 0;
    float x = player->x - pose[0];
    float z = player->z - pose[2];
    float along = x * pose[3] + z * pose[4];
    float side = z * pose[3] - x * pose[4];
    if (!(magnitude(along) <= 8.0f && magnitude(side) <= 3.5f)) return 0;

    float floor_y = player->feet_y;
    ride.floor_offset = floor_y - pose[1];
    ride.along = along < -6.0f ? -6.0f : along > 6.0f ? 6.0f : along;
    ride.side = side < 0.0f ? -1.0f : 1.0f;
    place(player, pose, ride.along, 0.0f, floor_y + 3.8f);
    __atomic_store_n(&train_has_rider, 1, __ATOMIC_RELEASE);
    return 1;
}
