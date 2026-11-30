#ifndef TRAIN_FREIGHT_H
#define TRAIN_FREIGHT_H

#include <stdint.h>

extern uint32_t train_freight_requested __attribute__((visibility("hidden")));

void train_freight_step(uint32_t phase, int32_t step_um, float speed) __attribute__((visibility("hidden")));
int train_freight_chuffs(uint32_t phase, uint32_t *serial) __attribute__((visibility("hidden")));
void train_freight_stack(uint32_t phase, float world[3]) __attribute__((visibility("hidden")));

#endif
