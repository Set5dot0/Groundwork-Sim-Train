#ifndef TRAIN_GEOMETRY_H
#define TRAIN_GEOMETRY_H

#include <stdint.h>

typedef struct {
    float x, y, z;
    float forward_x, forward_z;
} RailPose;

void train_get_pose(uint32_t phase, RailPose *out);
void train_get_car_pose(uint32_t phase, unsigned car, RailPose *out);

#define TRAIN_RAIL_HEIGHT 0.2998f
/* Quarry No. 17 after converting metres to +Z forward and centering its
   horizontal visual bounds. The existing map scale also identifies the train. */
#define TRAIN_MODEL_SCALE 1.001953125f
#define LOOP_TRAIN_MODEL_SCALE 1.005859375f
#define TRAIN_SCALE_FOR_CAR(index) (TRAIN_MODEL_SCALE + (index) * 0.00048828125f)
#define TRAIN_HALF_WIDTH (1.3355f * TRAIN_MODEL_SCALE)
#define TRAIN_HALF_LENGTH (4.245f * TRAIN_MODEL_SCALE)
#define TRAIN_BODY_BOTTOM (-0.025f * TRAIN_MODEL_SCALE)
#define TRAIN_BODY_TOP (4.04f * TRAIN_MODEL_SCALE)

/* Physical plank top and clear footprint; coupler-bound body bounds differ. */
#define FLATBED_DECK_HALF_WIDTH (1.186f * TRAIN_SCALE_FOR_CAR(2))
#define FLATBED_DECK_HALF_LENGTH (4.000f * TRAIN_SCALE_FOR_CAR(2))
#define FLATBED_DECK_TOP (1.290f * TRAIN_SCALE_FOR_CAR(2))
#define FLATBED_DECK_HEIGHT (TRAIN_RAIL_HEIGHT + FLATBED_DECK_TOP)

/* Cab floor point checked against the supplied model's triangles. The feet
   clear the footplate by 20 mm and the eye looks through the front spectacle. */
#define TRAIN_RIDE_ALONG (-2.13f * TRAIN_MODEL_SCALE)
#define TRAIN_RIDE_SIDE (-0.65f * TRAIN_MODEL_SCALE)
#define TRAIN_RIDE_HEIGHT (1.6045f * TRAIN_MODEL_SCALE)
#define TRAIN_BOARDING_SIDE (TRAIN_HALF_WIDTH + 2.0f)
#define TRAIN_BOARDING_ALONG (TRAIN_HALF_LENGTH + 0.5f)
#define TRAIN_EXIT_SIDE (TRAIN_HALF_WIDTH + 0.75f)

#endif
