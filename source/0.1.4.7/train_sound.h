#ifndef TRAIN_SOUND_H
#define TRAIN_SOUND_H

#include <stdint.h>

enum TrainSoundFlags {
    TRAIN_SOUND_ACTIVE = 1,
    TRAIN_SOUND_RIDER = 2,
    TRAIN_SOUND_FOCUS = 4,
    TRAIN_SOUND_BRAKE = 8,
    TRAIN_SOUND_LOOP = 16,
    TRAIN_SOUND_CHUFFS = 32
};

void train_sound_drive(uint32_t phase, float speed, int focused, int braking);
void train_sound_camera(const float world[16], float target_height, int mounted);

#endif
