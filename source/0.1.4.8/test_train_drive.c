#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include "train_drive.c"

uint64_t train_last_active;
int32_t train_drive_lock;
uint32_t train_published_phase = 100000000;
TrainDrive train_drive_state;
uint32_t train_has_rider;

static int keys_down[256];
static int foreground_pid = 405;
static RailPedals mapped;
static int valid_frame, interact;
static unsigned park_presses;
uint64_t train_clock(void) { return 200000000; }
void train_sound_drive(uint32_t phase, float speed, int focused, int braking)
{
    (void)phase;
    (void)speed;
    (void)focused;
    (void)braking;
}
unsigned train_read_interact(uint64_t now) { (void)now; return interact; }
unsigned train_parking_press_count(void) { return park_presses; }
int train_read_vehicle_controls(uint64_t now, float *throttle, float *reverse, float *brake)
{
    (void)now;
    if (!valid_frame) return 0;
    *throttle = mapped.throttle;
    *reverse = mapped.reverse;
    *brake = mapped.brake;
    return 1;
}

static uint32_t digital_step(TrainDrive *drive, uint64_t now, unsigned keys, int focused)
{
    return rail_step(drive, now, keys, focused, &(RailPedals){0});
}

static MSABI uint16_t get_async_key(int32_t key) { return keys_down[key]; }
static MSABI void *get_foreground(void) { return (void *)1; }
static MSABI uint32_t get_window_pid(void *window, uint32_t *pid)
{
    assert(window == (void *)1);
    *pid = foreground_pid;
    return 1;
}
static MSABI uint32_t get_own_pid(void) { return 405; }

MSABI uint16_t (*rail_async_key)(int32_t) = get_async_key;
MSABI void *(*rail_foreground)(void) = get_foreground;
MSABI uint32_t (*rail_window_pid)(void *, uint32_t *) = get_window_pid;
MSABI uint32_t (*rail_own_pid)(void) = get_own_pid;

static int64_t qpc_time = -1;
static MSABI int get_frequency(int64_t *out) { *out = 10000000; return 1; }
static MSABI int get_counter(int64_t *out) { *out = qpc_time; return qpc_time >= 0; }
MSABI int (*rail_frequency)(int64_t *) = get_frequency;
MSABI int (*rail_counter)(int64_t *) = get_counter;

static void interval(TrainDrive *drive, uint64_t *time, int steps, unsigned keys)
{
    for (int i = 0; i < steps; ++i) {
        *time += 1000000;
        digital_step(drive, *time, keys, 1);
    }
}

static void test_paydirt_shortcuts(void)
{
    uint64_t time = 500000000;
    qpc_time = -1;
    train_has_rider = 0;
    train_drive_state = (TrainDrive){0};
    train_drive_tick(time);

    keys_down[0x10] = 0x8000;
    keys_down[0x75] = 0x8000;
    keys_down[0x76] = 0x8000;
    assert(train_ride_button() == 0);
    interact = 1;
    assert(train_ride_button() == 1); /* Native E binding still works. */
    interact = 0;
    train_drive_tick(time += 1000000);
    assert(!train_drive_state.automatic);

    keys_down[0x10] = 0; /* Releasing Shift first must stay blocked. */
    assert(train_ride_button() == 0);
    train_drive_tick(time += 1000000);
    assert(!train_drive_state.automatic);

    keys_down[0x75] = 0;
    keys_down[0x76] = 0;
    assert(train_ride_button() == 0);
    train_drive_tick(time += 1000000);
    keys_down[0x75] = 0x8000;
    keys_down[0x76] = 0x8000;
    assert(train_ride_button() == 1);
    train_drive_tick(time += 1000000);
    assert(train_drive_state.automatic);
}

static void test_park_gap_and_dismount(void)
{
    for (unsigned route = 0; route <= TRAIN_ROUTE_PERIMETER; ++route) {
        train_route_requested = route;
        train_freight_requested = route == TRAIN_ROUTE_PERIMETER;
        TrainDrive drive = {0};
        uint64_t now = 600000000;
        digital_step(&drive, now, 0, 1);
        interval(&drive, &now, 30, TRAIN_FORWARD);
        rail_step(&drive, now += 1000000, 0, 1, &(RailPedals){ .park_pressed = 1 });
        interval(&drive, &now, 10, 0);
        double parked = drive.phase;
        digital_step(&drive, now += RESET_INTERVAL + 1, 0, 1);
        interval(&drive, &now, 10, TRAIN_FORWARD);
        assert(drive.parking_brake && drive.phase == parked && drive.speed == 0.0f);
    }

    train_drive_state = (TrainDrive){0};
    qpc_time = -1;
    uint64_t now = 800000000;
    train_has_rider = 1;
    train_rider_last_active = now;
    train_drive_tick(now);
    assert(!train_drive_state.parking_brake);
    ++park_presses; /* Captured in the cab just before the walking hook dismounts. */
    train_has_rider = 0;
    train_drive_tick(now += 1000000);
    assert(train_drive_state.parking_brake);
    train_has_rider = 1;
    train_rider_last_active = now += 1000000;
    train_drive_tick(now);
    assert(train_drive_state.parking_brake);
    ++park_presses;
    train_route_requested = TRAIN_ROUTE_MOUNTAIN;
    train_freight_requested = 0;
    train_drive_tick(now += 1000000);
    assert(!train_drive_state.parking_brake);
    train_drive_tick(now + 1000000);
    assert(!train_drive_state.parking_brake);
}

int main(void)
{
    TrainDrive drive = {0};
    uint64_t time = 200000000;
    assert(digital_step(&drive, time, 0, 1) == 100000000);
    interval(&drive, &time, 30, TRAIN_FORWARD);
    assert(drive.speed == 6.0f && drive.phase > 100000000);
    interval(&drive, &time, 7, TRAIN_BRAKE);
    assert(drive.speed == 0);
    double parked = drive.phase;
    interval(&drive, &time, 20, 0);
    assert(drive.phase == parked);
    interval(&drive, &time, 30, TRAIN_REVERSE);
    assert(drive.speed == -4.0f && drive.phase < parked);
    interval(&drive, &time, 800, TRAIN_REVERSE);
    assert(drive.phase == 0 && drive.speed == 0);

    interval(&drive, &time, 3, TRAIN_AUTO_TOGGLE);
    assert(drive.automatic && drive.phase > 0);
    interval(&drive, &time, 1, 0);
    drive.phase = END_PHASE - 30000;
    interval(&drive, &time, 1, 0);
    assert(drive.phase == END_PHASE && drive.speed == -3);
    interval(&drive, &time, 15, 0);
    assert(drive.phase < END_PHASE);
    digital_step(&drive, time+=1000000, 0, 0);
    assert(!drive.automatic && drive.speed == 0);
    parked = drive.phase;
    interval(&drive, &time, 1, TRAIN_AUTO_TOGGLE);
    assert(!drive.automatic && drive.phase == parked);
    interval(&drive, &time, 1, 0);
    interval(&drive, &time, 1, TRAIN_AUTO_TOGGLE);
    assert(drive.automatic);
    parked = drive.phase;
    digital_step(&drive, time+RESET_INTERVAL+1, 0, 1);
    assert(drive.phase == parked && !drive.automatic && drive.speed == 0);

    RailPose pose;
    train_get_pose(100000000, &pose);
    assert(pose.x == 3.125f && pose.z == 0 && pose.forward_x > 0.999f);
    train_get_pose(END_PHASE, &pose);
    assert(pose.forward_x*pose.forward_x + pose.forward_z*pose.forward_z > .999f);
    train_get_pose(END_PHASE/2, &pose);
    assert(pose.forward_x*pose.forward_x + pose.forward_z*pose.forward_z > .999f);

    /* The car-specific collision pose uses the same table and phase as drawing. */
    const float start_centers[] = {3.125f, -3.992668f, -11.425668f, -19.748668f, -27.071668f};
    for (unsigned car = 0; car < TRAIN_VARIANT_COUNT; ++car) {
        train_get_car_pose(100000000, car, &pose);
        assert(__builtin_fabsf(pose.x - start_centers[car]) < 0.0001f);
        assert(pose.z == 0.0f && pose.forward_x > 0.999f);
        train_get_car_pose(END_PHASE, car, &pose);
        assert(pose.forward_x > 0.93f && pose.forward_z > 0.08f && pose.z > 0.4f);
        RailPose end = pose;
        train_get_car_pose(UINT32_MAX & ~TRAIN_ROUTE_MASK, car, &pose);
        assert(pose.x == end.x && pose.z == end.z);
    }

    uint32_t phase = train_drive_tick(200000000);
    keys_down[0x68] = 1;
    assert(train_drive_tick(201000000) == phase); /* low bit is stale */
    keys_down[0x68] = 0x8000;
    assert(train_drive_tick(202000000) > phase);
    parked = train_published_phase;
    foreground_pid = 406;
    assert(train_drive_tick(203000000) == parked);
    assert(train_ride_button() == 2);
    foreground_pid = 405;
    keys_down[0x76] = 0x8000;
    assert(train_ride_button() == 1);
    keys_down[0x76] = 1;
    assert(train_ride_button() == 0);
    interact = 1;
    assert(train_ride_button() == 1);
    interact = 0;
    keys_down[0x68] = 0;
    keys_down['W'] = 0x8000;
    assert(train_drive_tick(204000000) == parked);
    train_has_rider = 1;
    train_rider_last_active = 204000000;
    valid_frame = 1;
    mapped.throttle = 0.5f;
    assert(train_drive_tick(205000000) > parked);
    mapped.brake = 1.0f;
    parked = train_published_phase;
    assert(train_drive_tick(206000000) == parked);
    keys_down[0x20] = 0;
    mapped.brake = 0.0f;
    assert(train_drive_tick(207000000) == parked); /* player left the walk update */

    for (uint64_t now = 208000000; now <= 228000000; now += 1000000) {
        train_rider_last_active = now;
        train_drive_tick(now);
    }
    assert(train_drive_state.speed == 3.0f);
    park_presses++;
    for (uint64_t now = 229000000; now <= 238000000; now += 1000000) {
        train_rider_last_active = now;
        train_drive_tick(now);
    }
    assert(train_drive_state.parking_brake && train_drive_state.speed == 0);
    park_presses++;
    mapped.throttle = 0;
    mapped.reverse = 0.4f;
    for (uint64_t now = 239000000; now <= 249000000; now += 1000000) {
        train_rider_last_active = now;
        train_drive_tick(now);
    }
    assert(!train_drive_state.parking_brake && train_drive_state.speed == -1.6f);
    /* At 144 Hz the coarse clock may return the same sample for several
       frames. Every rendered frame must still advance when driving. */
    qpc_time = 249000000;
    uint32_t preceding = train_published_phase;
    for (int frame = 0; frame < 144; ++frame) {
        qpc_time += 69444;
        uint64_t coarse = (uint64_t)qpc_time / 156250 * 156250;
        train_rider_last_active = coarse;
        uint32_t current = train_drive_tick(coarse);
        assert(current < preceding);
        preceding = current;
    }
    test_paydirt_shortcuts();
    test_park_gap_and_dismount();
    puts("PASS: train motion, boarding, foreground input, and Shift+F6/F7 isolation");
    return 0;
}
