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

static void interval(TrainDrive *drive, uint64_t *time, int steps, unsigned keys)
{
    for (int i = 0; i < steps; ++i) {
        *time += 1000000;
        rail_step(drive, *time, keys, 1);
    }
}

int main(void)
{
    TrainDrive drive = {0};
    uint64_t time = 200000000;
    assert(rail_step(&drive, time, 0, 1) == 100000000);
    interval(&drive, &time, 30, TRAIN_FORWARD);
    assert(drive.speed == 6.0f && drive.phase > 100000000);
    interval(&drive, &time, 7, TRAIN_BRAKE);
    assert(drive.speed == 0);
    float parked = drive.phase;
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
    rail_step(&drive, time+=1000000, 0, 0);
    assert(!drive.automatic && drive.speed == 0);
    parked = drive.phase;
    interval(&drive, &time, 1, TRAIN_AUTO_TOGGLE);
    assert(!drive.automatic && drive.phase == parked);
    interval(&drive, &time, 1, 0);
    interval(&drive, &time, 1, TRAIN_AUTO_TOGGLE);
    assert(drive.automatic);
    assert(rail_step(&drive, time+RESET_INTERVAL+1, 0, 1) == 100000000);

    RailPose pose;
    train_get_pose(100000000, &pose);
    assert(pose.x == 3.125f && pose.z == 0 && pose.forward_x > 0.999f);
    train_get_pose(END_PHASE, &pose);
    assert(pose.forward_x*pose.forward_x + pose.forward_z*pose.forward_z > .999f);
    train_get_pose(END_PHASE/2, &pose);
    assert(pose.forward_x*pose.forward_x + pose.forward_z*pose.forward_z > .999f);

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
    keys_down[0x68] = 0;
    keys_down['W'] = 0x8000;
    assert(train_drive_tick(204000000) == parked);
    train_has_rider = 1;
    train_rider_last_active = 204000000;
    assert(train_drive_tick(205000000) > parked);
    keys_down[0x20] = 0x8000;
    parked = train_published_phase;
    assert(train_drive_tick(206000000) == parked);
    keys_down[0x20] = 0;
    assert(train_drive_tick(207000000) == parked); /* player left the walk update */

    puts("PASS: drive acceleration, reverse, brake, end stops, auto reversal, foreground input, and matching curve pose");
    return 0;
}
