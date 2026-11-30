#ifndef TRAIN_CABOOSE_H
#define TRAIN_CABOOSE_H

#include "train_geometry.h"

typedef struct {
    float x, y, z;
} FootPosition;

typedef struct {
    FootPosition entry_world;
    FootPosition entry_origin;
    uint8_t supported, button_held, entry_valid;
} CabooseWalker;

int train_caboose_walk(CabooseWalker *walker, void *simulation,
                       const FootPosition *before, FootPosition *position,
                       const RailPose *old_pose, const RailPose *pose,
                       uint32_t previous_phase, uint32_t phase, int parked, unsigned button)
    __attribute__((visibility("hidden")));

#endif
