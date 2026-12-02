#include <assert.h>
#include <math.h>
#include <stdio.h>
#include "train_ride.c"

static unsigned button_state;
static uint64_t now = 10000000;
uint32_t train_published_phase = 100000000;
const float train_view_headings[129] = {
    [40] = 1.5707963268f,
    [41] = 1.5f,
    [80] = 0.0f,
    [128] = -0.25f,
};

unsigned train_ride_button(void) { return button_state; }
uint64_t train_clock(void) { return now; }
int train_bridge_exit_floor(const void *sim, float x, float z, float rail_y, float *floor_y)
{
    /* These cases only cover the flat route. */
    assert(0);
    return 0;
}

static int nearly(float a, float b) { return fabsf(a - b) < 0.001f; }

static WalkingPlayer trackside_player(float ground)
{
    return (WalkingPlayer){
        .prefix = {[0] = 0xa5},
        .x = 0.95f, .feet_y = ground, .z = -2.8f,
        .heading = 0.25f, .camera_yaw = 0.5f, .camera_pitch = -0.3f,
        .on_foot = 1, .grounded = 1,
        .camera_mode = 1,
    };
}

static void clear(WalkingPlayer *player)
{
    train_ride_player(player, NULL, 0);
    assert(train_has_rider == 0);
    button_state = 0;
    train_published_phase = 100000000;
    now += 10000000;
}

static void boot_and_camera_cases(void)
{
    for (int elevation = 0; elevation <= 64; elevation += 64) {
        WalkingPlayer p = trackside_player((float)elevation);
        const float pose[5] = {3.125f, elevation + 0.2998f, 0.0f, 1.0f, 0.0f};
        uint64_t requests = train_boarding_requests;
        uint64_t boarded = train_boarding_count;
        button_state = 1;
        assert(train_ride_player(&p, pose, 1) == 1);
        assert(train_has_rider == 1 && train_boarding_requests == requests + 1);
        assert(train_boarding_count == boarded + 1);
        assert(nearly(p.x, pose[0] + TRAIN_RIDE_ALONG));
        assert(nearly(p.z, TRAIN_RIDE_SIDE));
        assert(nearly(p.feet_y, pose[1] + TRAIN_RIDE_HEIGHT));
        assert(p.first_person == 1 && p.camera_mode == 4 && p.grounded && !p.vertical_velocity);
        assert(nearly(p.camera_yaw, 1.5707963268f) && p.camera_pitch == 0.0f);
        assert(p.prefix[0] == 0xa5);

        /* Keeping F7 held produces one boarding and leaves the player aboard. */
        assert(train_ride_player(&p, pose, 1) == 1);
        assert(train_boarding_count == boarded + 1);
        p.camera_yaw += 0.2f;
        p.camera_pitch = -0.15f;
        train_published_phase = 200000000;
        const float turned[5] = {10.0f, elevation + 0.8f, 20.0f, 0.0f, 1.0f};
        assert(train_ride_player(&p, turned, 1) == 1);
        assert(nearly(p.x, turned[0] - TRAIN_RIDE_SIDE));
        assert(nearly(p.z, turned[2] + TRAIN_RIDE_ALONG));
        assert(nearly(p.camera_yaw, 1.5707963268f + 0.2f) && nearly(p.camera_pitch, -0.15f));
        p.first_person = 0; /* Native C changes mode; attachment must preserve it. */
        p.camera_mode = 1;
        assert(train_ride_player(&p, turned, 1) == 1 && p.first_person == 0);
        assert(p.camera_mode == 1);

        /* Foreground loss keeps the cab attachment and requires a fresh exit press. */
        button_state = 2;
        assert(train_ride_player(&p, turned, 1) == 1);
        button_state = 1;
        assert(train_ride_player(&p, turned, 1) == 1 && train_has_rider == 1);
        button_state = 0;
        assert(train_ride_player(&p, turned, 1) == 1);
        button_state = 1;
        assert(train_ride_player(&p, turned, 1) == 1 && train_has_rider == 0);
        assert(nearly(p.x, turned[0] + TRAIN_EXIT_SIDE));
        assert(nearly(p.z, turned[2] + TRAIN_RIDE_ALONG));
        assert(nearly(p.feet_y, elevation + 0.5002f) && p.first_person == 0);
        assert(p.camera_mode == 1);
        assert(nearly(p.camera_yaw, 0.2f));
        assert(train_ride_player(&p, turned, 1) == 0 && train_has_rider == 0);
        button_state = 0;
        assert(train_ride_player(&p, turned, 1) == 0);
        button_state = 1;
        assert(train_ride_player(&p, turned, 1) == 1 && train_has_rider == 1);
        clear(&p);
        assert(p.first_person == 0 && nearly(p.x, turned[0] + TRAIN_EXIT_SIDE));
    }
}

static void request_cases(void)
{
    const float pose[5] = {3.125f, 64.2998f, 0.0f, 1.0f, 0.0f};
    WalkingPlayer p = trackside_player(64.0f);
    p.grounded = 0;
    button_state = 1;
    assert(train_ride_player(&p, pose, 1) == 0);
    now += 1500000;
    button_state = 0;
    p.grounded = 1;
    assert(train_ride_player(&p, pose, 1) == 1);
    clear(&p);

    p = trackside_player(64.0f);
    p.grounded = 0;
    button_state = 1;
    assert(train_ride_player(&p, pose, 1) == 0);
    now += 10000000;
    p.grounded = 1;
    button_state = 0;
    assert(train_ride_player(&p, pose, 1) == 0 && p.feet_y == 64.0f);
    clear(&p);

    p = trackside_player(64.0f);
    p.z = -6.0f;
    button_state = 1;
    uint64_t requests = train_boarding_requests;
    assert(train_ride_player(&p, pose, 1) == 0);
    now += 10000000;
    p.z = -2.8f;
    assert(train_ride_player(&p, pose, 1) == 1);
    assert(train_boarding_requests == requests + 1);
    clear(&p);

    p = trackside_player(64.0f);
    p.grounded = 0;
    button_state = 1;
    assert(train_ride_player(&p, pose, 1) == 0);
    button_state = 2;
    assert(train_ride_player(&p, pose, 1) == 0);
    button_state = 0;
    p.grounded = 1;
    assert(train_ride_player(&p, pose, 1) == 0);
    clear(&p);
}

static void scope_cases(void)
{
    const float pose[5] = {3.125f, 64.2998f, 0.0f, 1.0f, 0.0f};
    WalkingPlayer p = trackside_player(64.0f);
    p.first_person = 1;
    p.camera_mode = 4;
    button_state = 1;
    assert(train_ride_player(&p, pose, 1) == 1);
    clear(&p);
    assert(p.first_person == 1 && nearly(p.feet_y, 64.0f));
    assert(p.camera_mode == 4);

    p = trackside_player(64.0f);
    button_state = 1;
    assert(train_ride_player(&p, pose, 1) == 1);
    p.on_foot = 0;
    p.camera_mode = 2;
    assert(train_ride_player(&p, pose, 1) == 0);
    assert(train_has_rider == 0 && p.first_person == 1 && p.camera_mode == 2);
    clear(&p);

    p = trackside_player(64.0f);
    button_state = 1;
    assert(train_ride_player(&p, pose, 0) == 0 && p.feet_y == 64.0f);
    p.on_foot = 0;
    assert(train_ride_player(&p, pose, 1) == 0 && train_has_rider == 0);
    clear(&p);

    p = trackside_player(64.0f);
    train_published_phase = 101250000;
    button_state = 1;
    assert(train_ride_player(&p, pose, 1) == 1);
    assert(nearly(p.camera_yaw, (1.5707963268f + 1.5f) * 0.5f));
    train_published_phase = UINT32_MAX & ~TRAIN_ROUTE_MASK;
    assert(train_ride_player(&p, pose, 1) == 1 && nearly(p.camera_yaw, (1.5707963268f + 1.5f) * 0.5f));
    clear(&p);
}

int main(void)
{
    boot_and_camera_cases();
    request_cases();
    scope_cases();
    puts("PASS: F7 from both boot elevations, cab floor, first-person camera and curve tracking, buffered and held boarding, release before reboarding, safe exits, focus loss, inactive and vehicle scope, and counters");
}
