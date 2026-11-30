#include <assert.h>
#include <math.h>
#include <stdio.h>
#include "train_camera.c"

uint64_t train_last_active;
uint32_t train_has_rider = 1;
uint32_t train_published_phase;
uint32_t train_route_requested = 1;

static uint32_t reference;
static void *simulation = (void*)4;

uint64_t train_clock(void) { return 100000000; }
MSABI uint32_t train_drive_tick(uint64_t now)
{
    (void)now;
    return train_published_phase;
}

int train_ride_camera_state(void *owner, uint32_t *phase, float *base_y)
{
    if (owner != simulation) return 0;
    *phase = reference;
    *base_y = 1.0f;
    return 1;
}

void train_get_pose(uint32_t phase, RailPose *pose)
{
    (void)phase;
    *pose = (RailPose){.forward_z = 1};
}

void train_sound_camera(const float world[16], float target_height, int mounted)
{
    (void)world; (void)target_height; (void)mounted;
}

static void frame_at(uint32_t phase, float local[12], uint32_t expected_tick)
{
    uint32_t local_tick = 0, global_tick = 0;
    float anchor[3] = {0, 1, 0};
    float global[16] = {1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1};
    local[0] = local[1] = local[2] = 0;
    local[3] = 1;
    local[4] = local[6] = 0;
    local[5] = 2.55f;
    train_published_phase = phase;
    train_camera_begin(simulation, anchor);
    train_camera_finish(local, global, &local_tick, &global_tick, 50);
    assert(local_tick == expected_tick && global_tick == expected_tick);
    if (expected_tick)
        for (unsigned i = 0; i < 3; ++i) assert(local[4 + i] == global[12 + i]);
}

static void seam_camera(uint32_t tag, uint32_t start, uint32_t length, uint32_t units)
{
    reference = tag | start;
    float before[12], after[12];
    frame_at(tag | (length - units / 50), before, 50);
    frame_at(tag | (units / 50), after, 50);
    float distance = hypotf(hypotf(before[4] - after[4], before[6] - after[6]),
                            before[5] - after[5]);
    assert(distance > .02f && distance < .06f);
    float dot = 0;
    for (unsigned i = 0; i < 4; ++i) dot += before[i] * after[i];
    assert(fabsf(dot) > .999f);
    LoopPose pose;
    train_loop_pose(tag | (units / 50), 0, &pose);
    assert(after[5] > pose.y + 1 && after[5] < pose.y + 5);
}

int main(void)
{
    train_last_active = train_clock();
    seam_camera(TRAIN_LOOP_BIT, train_loop_start, train_loop_length, TRAIN_LOOP_METRE);
    train_route_requested = TRAIN_ROUTE_MOUNTAIN;
    float local[12];
    frame_at(TRAIN_MOUNTAIN_BITS | train_mountain_start, local, 0);
    seam_camera(TRAIN_MOUNTAIN_BITS, train_mountain_start, train_mountain_length, TRAIN_MOUNTAIN_METRE);
    train_route_requested = TRAIN_ROUTE_PERIMETER;
    frame_at(TRAIN_PERIMETER_BITS | train_perimeter_start, local, 0);
    seam_camera(TRAIN_PERIMETER_BITS, train_perimeter_start, train_perimeter_length, TRAIN_PERIMETER_METRE);
    puts("PASS: all camera profiles follow absolute rail height and cross the seam without a jump, and ignore stale boarding state on route changes");
}
