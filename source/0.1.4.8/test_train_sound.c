#include <assert.h>
#include <math.h>
#include <stdio.h>
#include "train_sound.c"
#include "train_freight.c"

uint64_t train_last_active;
uint32_t train_freight_requested;
static uint64_t now = 100000000;
static uint32_t last_phase;

uint64_t train_clock(void) { return now; }

void train_get_pose(uint32_t phase, RailPose *pose)
{
    last_phase = phase;
    *pose = (RailPose){.x = 10, .y = TRAIN_RAIL_HEIGHT, .z = 50, .forward_x = 1};
}

int main(void)
{
    float view[16] = {[0] = .36f, [2] = -.48f, [12] = 7, [13] = 66, [14] = 3};
    train_last_active = now;
    train_sound_drive(301234560, -3.75f, 1, 1);
    train_sound_camera(view, 64.3f, 1);
    volatile const SoundTelemetry *packet = &train_sound_telemetry;
    assert(packet->sequence == 2 && packet->magic == 0x31534e54 && packet->version == 2);
    assert(packet->flags == 15 && packet->clock == now);
    assert(packet->phase == 301234560 && last_phase == packet->phase && packet->speed == -3.75f);
    assert(fabsf(packet->engine[0] - 12.3145f) < 1e-4f && packet->engine[2] == 50);
    assert(fabsf(packet->engine[1] - 68.34769f) < 1e-4f);
    assert(packet->listener[0] == 7 && packet->listener[1] == 66 && packet->listener[2] == 3);
    assert(fabsf(packet->right[0] - .6f) < 1e-6f && fabsf(packet->right[1] + .8f) < 1e-6f);

    train_sound_drive(100000000, 0, 1, 0);
    view[13] = 2;
    train_sound_camera(view, 2, 0);
    assert(packet->flags == (TRAIN_SOUND_ACTIVE | TRAIN_SOUND_FOCUS));
    assert(fabsf(packet->engine[1] - 4.34769f) < 1e-4f);

    /* Looking straight up may produce a degenerate horizontal pan vector. */
    view[0] = view[2] = 0;
    train_sound_camera(view, 1, 0);
    assert(packet->right[0] == 0 && packet->right[1] == 0);
    now += 3000001;
    train_sound_camera(view, 1, 0);
    assert(packet->flags == 0 && packet->clock == now && packet->sequence == 8);
    train_last_active = now;
    view[13] = NAN;
    train_sound_camera(view, 1, 0);
    assert(packet->flags == 0);

    view[13] = 2;
    train_sound_drive(TRAIN_LOOP_BIT | (train_loop_length - 200000), 3.75f, 1, 0);
    train_sound_camera(view, 100, 1);
    assert(packet->flags == (TRAIN_SOUND_ACTIVE | TRAIN_SOUND_FOCUS | TRAIN_SOUND_RIDER | TRAIN_SOUND_LOOP));
    assert(packet->phase == 0 && packet->speed == 3.75f);
    assert(last_phase == (TRAIN_LOOP_BIT | (train_loop_length - 200000)));
    assert(packet->engine[1] < 6);
    train_sound_drive(TRAIN_LOOP_BIT | 100000, 3.75f, 1, 0);
    train_sound_camera(view, 100, 1);
    assert(packet->phase == 300000);
    train_sound_drive(TRAIN_LOOP_BIT | (train_loop_length - 100000), -3.75f, 1, 0);
    train_sound_camera(view, 100, 1);
    assert(packet->phase == 500000 && packet->speed == -3.75f);

    train_sound_drive(TRAIN_MOUNTAIN_BITS | (train_mountain_length - 20000), 3.75f, 1, 0);
    train_sound_camera(view, 100, 1);
    assert(packet->phase == 500000);
    train_sound_drive(TRAIN_MOUNTAIN_BITS | 10000, 3.75f, 1, 0);
    train_sound_camera(view, 100, 1);
    assert(packet->phase == 800000);
    train_sound_drive(TRAIN_MOUNTAIN_BITS | (train_mountain_length - 10000), -3.75f, 1, 0);
    train_sound_camera(view, 100, 1);
    assert(packet->phase == 1000000 && packet->speed == -3.75f);
    __atomic_store_n(&loop_distance, 0xffff0000, __ATOMIC_RELAXED);
    train_sound_drive(TRAIN_MOUNTAIN_BITS | 10000, 3.75f, 1, 0);
    train_sound_camera(view, 100, 1);
    assert(packet->phase == 0xffff0000u + 200000u);
    uint32_t travelled = packet->phase;
    train_sound_drive(TRAIN_PERIMETER_BITS | (train_perimeter_length - 20000), 3.75f, 1, 0);
    train_sound_camera(view, 100, 1);
    assert(packet->flags == (TRAIN_SOUND_ACTIVE | TRAIN_SOUND_FOCUS | TRAIN_SOUND_RIDER | TRAIN_SOUND_LOOP));
    assert(packet->phase == travelled);
    train_sound_drive(TRAIN_PERIMETER_BITS | 10000, 3.75f, 1, 0);
    train_sound_camera(view, 100, 1);
    assert(packet->phase == travelled + 300000);
    train_sound_drive(TRAIN_PERIMETER_BITS | (train_perimeter_length - 10000), -3.75f, 1, 0);
    train_sound_camera(view, 100, 1);
    assert(packet->phase == travelled + 500000 && packet->speed == -3.75f);

    train_freight_requested = 1;
    uint32_t start = TRAIN_PERIMETER_BITS | (train_perimeter_length - 20000);
    train_sound_drive(start, 4, 1, 0);
    train_sound_camera(view, 0, 1);
    assert((packet->flags & TRAIN_SOUND_CHUFFS) && packet->chuff_serial == 0);
    train_sound_drive(TRAIN_PERIMETER_BITS | 20000, 4, 1, 0);
    train_sound_camera(view, 0, 1);
    assert(motion.distance == 400000 && packet->chuff_serial == 0);
    train_sound_drive(TRAIN_PERIMETER_BITS | 60000, 4, 1, 0);
    train_sound_camera(view, 0, 1);
    assert(motion.distance == 800000 && packet->chuff_serial == 1 && packet->reserved == 0);

    float transform[12] = {0};
    train_apply_freight_part(transform, FREIGHT_PART_ORDINAL);
    LoopPose body;
    train_loop_pose(TRAIN_PERIMETER_BITS | 60000, 0, &body);
    float dot = 0;
    for (unsigned i = 0; i < 4; ++i) dot += body.rotation[i] * transform[i];
    assert(fabsf(fabsf(dot) - cosf(3.1415926535f * .8f / 4.667351f)) < .0001f);
    assert(hypotf(hypotf(transform[4]-body.x, transform[5]-body.y), transform[6]-body.z) > 1.6f);

    transform[9] = 1.0576171875f;
    train_apply_freight_part(transform, FREIGHT_STEAM_ORDINAL);
    assert(fabsf(transform[4] - packet->engine[0]) < .0001f &&
           fabsf(transform[5] - packet->engine[1]) < .0001f &&
           fabsf(transform[6] - packet->engine[2]) < .0001f);
    float born_y = transform[5], born_scale = transform[7];
    now += 3800000;
    train_apply_freight_part(transform, FREIGHT_STEAM_ORDINAL);
    assert(transform[5] > born_y + .75f && transform[7] > born_scale && transform[9] == 1.0576171875f);
    now += 3800000;
    train_apply_freight_part(transform, FREIGHT_STEAM_ORDINAL);
    assert(transform[5] == -128);

    train_sound_drive(TRAIN_PERIMETER_BITS | 20000, -4, 1, 0);
    train_sound_camera(view, 0, 1);
    assert(motion.distance == 400000 && packet->chuff_serial == 2);
    train_freight_requested = 0;
    train_sound_drive(TRAIN_PERIMETER_BITS | 10000, 0, 1, 0);
    train_sound_camera(view, 0, 1);
    assert(!(packet->flags & TRAIN_SOUND_CHUFFS) && packet->chuff_serial == 0);
    puts("PASS: all legacy odometers, signed wheel phase across the perimeter seam, forward and reverse chuffs, and steam/audio emitted at the same stack coordinates");
}
