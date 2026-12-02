#ifndef TRAIN_NATIVE_INPUT_H
#define TRAIN_NATIVE_INPUT_H
#include <stdint.h>
void train_native_input_capture(void *simulation, const void *frame);
int train_input_use_vehicle_context(const void *simulation);
int train_read_vehicle_controls(uint64_t now, float *throttle, float *reverse,
                                float *service_brake);
unsigned train_parking_press_count(void);
unsigned train_read_interact(uint64_t now);
extern uintptr_t train_native_input_owner;
extern uint64_t train_native_input_frames;
#endif
