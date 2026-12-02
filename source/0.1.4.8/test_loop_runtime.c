#include <assert.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include "train_drive.c"

TrainDrive train_drive_state;
uint32_t train_published_phase;
uint32_t train_has_rider;
int32_t train_drive_lock;
uint64_t train_last_active;
MSABI uint16_t (*rail_async_key)(int32_t);
MSABI void *(*rail_foreground)(void);
MSABI uint32_t (*rail_window_pid)(void *, uint32_t *);
MSABI uint32_t (*rail_own_pid)(void);
MSABI int (*rail_counter)(int64_t *);
MSABI int (*rail_frequency)(int64_t *);
void train_sound_drive(uint32_t phase, float speed, int focused, int braking)
{ (void)phase; (void)speed; (void)focused; (void)braking; }
uint64_t train_clock(void) { return 100000000; }
unsigned train_read_interact(uint64_t time) { (void)time; return 0; }
unsigned train_parking_press_count(void) { return 0; }
int train_read_vehicle_controls(uint64_t time, float *throttle, float *reverse,
                                float *brake)
{ (void)time; (void)throttle; (void)reverse; (void)brake; return 0; }

static void assert_pose_continuity(uint32_t tag, uint32_t length, uint32_t units)
{
    for (unsigned car = 0; car < TRAIN_VARIANT_COUNT; ++car) {
        LoopPose before, after;
        train_loop_pose(tag | (length - units / 50), car, &before);
        train_loop_pose(tag | (units / 50), car, &after);
        float distance = hypotf(hypotf(before.x - after.x, before.z - after.z),
                                before.y - after.y);
        assert(distance > .03f && distance < .05f);
        float dot = 0;
        for (unsigned i = 0; i < 4; ++i) dot += before.rotation[i] * after.rotation[i];
        assert(fabsf(dot) > .999f);
        RailPose pose;
        train_get_car_pose(tag | (units / 50), car, &pose);
        assert(pose.y == after.y);
        assert(fabsf(hypotf(pose.forward_x, pose.forward_z) - 1) < 1e-5f);

        LoopPose last;
        train_loop_pose(tag, car, &last);
        for (uint32_t distance_ticks = units / 2; distance_ticks < length;
             distance_ticks += units / 2) {
            LoopPose next;
            train_loop_pose(tag | distance_ticks, car, &next);
            float step = hypotf(hypotf(last.x - next.x, last.z - next.z), last.y - next.y);
            assert(step > .48f && step < .52f);
            for (unsigned axis = 0; axis < 4; ++axis) assert(isfinite(next.rotation[axis]));
            assert(fabsf(next.heading - last.heading) < .1f);
            last = next;
        }
    }
}

static void assert_perimeter_lap(int reverse)
{
    const RailPedals pedals = {0};
    uint64_t now = 100000000;
    train_route_requested = TRAIN_ROUTE_PERIMETER;
    TrainDrive drive = {0};
    assert(rail_step(&drive, now, 0, 1, &pedals) == (TRAIN_PERIMETER_BITS | train_perimeter_start));
    drive.phase = train_perimeter_length / 3;
    drive.speed = reverse ? -4 : 6;
    uint32_t previous = (uint32_t)drive.phase;
    uint32_t speed_per_step = (reverse ? 4 : 6) * TRAIN_PERIMETER_METRE / 10;
    unsigned crossings = 0;
    uint32_t travelled = 0;
    unsigned key = reverse ? TRAIN_REVERSE : TRAIN_FORWARD;
    unsigned limit = train_perimeter_length / speed_per_step + 2;
    for (unsigned tick = 0; tick < limit && travelled < train_perimeter_length; ++tick) {
        uint32_t phase = rail_step(&drive, now += 1000000, key, 1, &pedals);
        assert((phase & TRAIN_ROUTE_MASK) == TRAIN_PERIMETER_BITS);
        uint32_t next = phase & ~TRAIN_ROUTE_MASK;
        uint32_t from = reverse ? next : previous;
        uint32_t to = reverse ? previous : next;
        unsigned wrap = to < from;
        uint32_t step = to + (wrap ? train_perimeter_length : 0) - from;
        assert(abs((int)step - (int)speed_per_step) <= 1);
        crossings += wrap;
        travelled += step;
        previous = next;
    }
    assert(crossings == 1 && travelled >= train_perimeter_length);
}

int main(void)
{
    TrainDrive drive = {0};
    const RailPedals pedals = {0};
    uint64_t now = 100000000;
    assert(rail_step(&drive, now, 0, 1, &pedals) == 100000000);
    train_route_requested = TRAIN_ROUTE_CIRCLE;
    assert(rail_step(&drive, ++now, 0, 1, &pedals) == (TRAIN_LOOP_BIT | train_loop_start));

    drive.phase = train_loop_length - 100000;
    drive.speed = 6;
    uint32_t phase = rail_step(&drive, now += 1000000, TRAIN_FORWARD, 1, &pedals);
    assert((phase & TRAIN_LOOP_BIT) != 0 && (phase & ~TRAIN_LOOP_BIT) < 600000);
    assert(drive.speed == 6);

    drive.phase = 100000;
    drive.speed = -4;
    phase = rail_step(&drive, now += 1000000, TRAIN_REVERSE, 1, &pedals);
    assert((phase & TRAIN_LOOP_BIT) != 0 && (phase & ~TRAIN_LOOP_BIT) > train_loop_length - 500000);
    assert(drive.speed == -4);

    drive.phase = train_loop_length - 100000;
    drive.speed = 3;
    drive.automatic = 1;
    phase = rail_step(&drive, now += 1000000, 0, 1, &pedals);
    assert((phase & ~TRAIN_LOOP_BIT) < 300000 && drive.speed == 3 && drive.automatic);

    phase = rail_step(&drive, now += 50000000, 0, 1, &pedals);
    assert((phase & ~TRAIN_LOOP_BIT) > 100000 && drive.speed == 0);
    assert(!drive.automatic);
    train_route_requested = TRAIN_ROUTE_MOUNTAIN;
    assert(rail_step(&drive, ++now, 0, 1, &pedals) == (TRAIN_MOUNTAIN_BITS | train_mountain_start));
    drive.phase = train_mountain_length - 10000;
    drive.speed = 6;
    phase = rail_step(&drive, now += 1000000, TRAIN_FORWARD, 1, &pedals);
    assert((phase & TRAIN_ROUTE_MASK) == TRAIN_MOUNTAIN_BITS);
    assert(abs((int)(phase & ~TRAIN_ROUTE_MASK) - 50000) <= 1);
    drive.phase = 10000;
    drive.speed = -4;
    phase = rail_step(&drive, now += 1000000, TRAIN_REVERSE, 1, &pedals);
    assert(abs((int)(phase & ~TRAIN_ROUTE_MASK) - ((int)train_mountain_length - 30000)) <= 1);
    drive.phase = train_mountain_length - 50000;
    drive.speed = .00001f;
    RailPedals tiny = {.throttle = drive.speed / 6};
    phase = route_phase(&drive);
    for (int i = 0; i < 2000; ++i) rail_step(&drive, now += 10000, 0, 1, &tiny);
    assert(route_phase(&drive) > phase);
    train_route_requested = TRAIN_ROUTE_CIRCLE;
    assert(rail_step(&drive, ++now, 0, 1, &pedals) == (TRAIN_LOOP_BIT | train_loop_start));
    train_route_requested = 0;
    assert(rail_step(&drive, ++now, 0, 1, &pedals) == 100000000);
    assert_pose_continuity(TRAIN_LOOP_BIT, train_loop_length, TRAIN_LOOP_METRE);
    assert_pose_continuity(TRAIN_MOUNTAIN_BITS, train_mountain_length, TRAIN_MOUNTAIN_METRE);
    assert_pose_continuity(TRAIN_PERIMETER_BITS, train_perimeter_length, TRAIN_PERIMETER_METRE);
    assert_perimeter_lap(0);
    assert_perimeter_lap(1);
    puts("PASS: four independent route starts, graded poses for all cars, low analog throttle, forward/reverse/automatic wrap, and full perimeter laps in both directions");
}
