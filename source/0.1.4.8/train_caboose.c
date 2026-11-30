#include "train_caboose.h"
#include "train_loop.h"

#define HIDDEN __attribute__((visibility("hidden")))

/* Planar boundaries and heights measured on both centered C-22 models.
   Coordinates are authored units before applying the route's caboose scale. */
#define FLOOR_TOP 1.240f
#define WALK_Y 1.250f
#define DOOR_CLEAR .340f
#define DECK_OUTER 1.1925f
#define DECK_END 3.035f
#define ROOF_INNER 3.300f
#define PASSENGER_RADIUS .220f
#define PASSENGER_HEIGHT 1.650f
#define SKIN .008f

typedef struct {
    float x0, x1, y0, y1, z0, z1;
} CabinBox;

static const CabinBox obstacles[] = {
    {-1.00f, 1.00f, -.01f, FLOOR_TOP - .03f, -2.88f, 2.88f}, /* Underframe */
    {-1.1925f, -1.0375f, FLOOR_TOP, 3.175f, -2.2655f, 2.2655f},
    {1.0375f, 1.1925f, FLOOR_TOP, 3.175f, -2.2655f, 2.2655f},
    {-1.0375f, -DOOR_CLEAR, FLOOR_TOP, 3.175f, -2.2655f, -2.111f},
    {DOOR_CLEAR, 1.0375f, FLOOR_TOP, 3.175f, -2.2655f, -2.111f},
    {-1.0375f, -DOOR_CLEAR, FLOOR_TOP, 3.175f, 2.111f, 2.2655f},
    {DOOR_CLEAR, 1.0375f, FLOOR_TOP, 3.175f, 2.111f, 2.2655f},
    {-DOOR_CLEAR, DOOR_CLEAR, 3.035f, 3.175f, -2.2655f, -2.111f}, /* Lintels */
    {-DOOR_CLEAR, DOOR_CLEAR, 3.035f, 3.175f, 2.111f, 2.2655f},
    /* Outline slices follow the fixed door leaves and their hardware. The
       angled shapes leave space for the center aisle and the open stair side. */
    {-.5715f, -.3229f, 1.290f, 2.9595f, 2.2300f, 2.3881f}, /* Front */
    {-.7332f, -.3780f, 1.290f, 2.9595f, 2.3880f, 2.5462f},
    {-.8785f, -.4863f, 1.290f, 2.9595f, 2.5461f, 2.7042f},
    {-.8781f, -.5950f, 1.290f, 2.9595f, 2.7041f, 2.8623f},
    {.3309f, .5085f, 1.290f, 2.9595f, -2.4162f, -2.2255f}, /* Rear */
    {.5084f, .6860f, 1.290f, 2.9595f, -2.5206f, -2.2535f},
    {.6859f, .8634f, 1.290f, 2.9595f, -2.6197f, -2.3158f},
    {.8633f, 1.0409f, 1.290f, 2.9595f, -2.6386f, -2.3781f},
    {-DECK_OUTER, DECK_OUTER, FLOOR_TOP, 2.18f, -2.966f, -2.912f}, /* End railings */
    {-DECK_OUTER, DECK_OUTER, FLOOR_TOP, 2.18f, 2.912f, 2.966f},
    { .309f, 1.063f, FLOOR_TOP, 2.408f, -2.1035f, -.7965f}, /* Writing desk */
    { .4035f, 1.0725f, FLOOR_TOP, 3.10f, .5485f, 1.567f}, /* Stove */
    {-1.064f, -.581f, FLOOR_TOP, 1.727f, .540f, 2.060f}, /* Bench */
    {-1.085f, -.353f, 2.199f, 3.300f, -1.085f, .360f}, /* Cupola overhangs */
    { .353f, 1.085f, 2.199f, 3.300f, -1.085f, .360f},
    {-.817f, -.373f, FLOOR_TOP, 3.217f, -1.417f, -.866f}, /* Cupola ladder */
};

typedef struct {
    FootPosition origin, x, y, z;
    float scale;
} CabinPose;

typedef struct {
    float enter, exit;
    int axis;
    float normal;
} Sweep;

enum { VERTICAL_VELOCITY = 0x1008, GROUNDED = 0x100e, CABOOSE_CAR = 4 };

static float magnitude(float value)
{
    return value < 0 ? -value : value;
}

static CabinPose cabin_pose(const RailPose *car, uint32_t phase)
{
    CabinPose pose = {
        .origin = {car->x, car->y, car->z},
        .x = {car->forward_z, 0, -car->forward_x},
        .y = {0, 1, 0},
        .z = {car->forward_x, 0, car->forward_z},
        .scale = TRAIN_SCALE_FOR_CAR(CABOOSE_CAR),
    };
    if (!(phase & TRAIN_ROUTE_MASK)) return pose;

    LoopPose car_pose;
    train_loop_pose(phase, CABOOSE_CAR, &car_pose);
    float x = car_pose.rotation[0], y = car_pose.rotation[1];
    float z = car_pose.rotation[2], w = car_pose.rotation[3];
    pose.x = (FootPosition){1 - 2*(y*y + z*z), 2*(x*y + w*z), 2*(x*z - w*y)};
    pose.y = (FootPosition){2*(x*y - w*z), 1 - 2*(x*x + z*z), 2*(y*z + w*x)};
    pose.z = (FootPosition){2*(x*z + w*y), 2*(y*z - w*x), 1 - 2*(x*x + y*y)};
    pose.scale = train_loop_model_scale(phase) + CABOOSE_CAR * .00048828125f;
    return pose;
}

static float dot(FootPosition a, FootPosition b)
{
    return a.x*b.x + a.y*b.y + a.z*b.z;
}

static FootPosition local_point(const CabinPose *pose, FootPosition world)
{
    FootPosition delta = {world.x-pose->origin.x, world.y-pose->origin.y, world.z-pose->origin.z};
    return (FootPosition){dot(delta, pose->x)/pose->scale, dot(delta, pose->y)/pose->scale,
                          dot(delta, pose->z)/pose->scale};
}

static FootPosition world_point(const CabinPose *pose, FootPosition local)
{
    return (FootPosition){
        pose->origin.x + pose->scale*(local.x*pose->x.x + local.y*pose->y.x + local.z*pose->z.x),
        pose->origin.y + pose->scale*(local.x*pose->x.y + local.y*pose->y.y + local.z*pose->z.y),
        pose->origin.z + pose->scale*(local.x*pose->x.z + local.y*pose->y.z + local.z*pose->z.z),
    };
}

static int on_deck(FootPosition local)
{
    return magnitude(local.x) < DECK_OUTER - .025f && magnitude(local.z) < DECK_END - .025f;
}

static int clip(Sweep *sweep, float from, float to, float min, float max, int axis)
{
    float delta = to - from;
    if (magnitude(delta) < .00001f) return from > min && from < max;
    float entry = (min - from) / delta, exit = (max - from) / delta;
    float normal = -1;
    if (entry > exit) {
        float swap = entry;
        entry = exit;
        exit = swap;
        normal = 1;
    }
    if (entry > sweep->enter) {
        sweep->enter = entry;
        sweep->axis = axis;
        sweep->normal = normal;
    }
    if (exit < sweep->exit) sweep->exit = exit;
    return sweep->enter <= sweep->exit;
}

static int collide_walls(FootPosition from, FootPosition *to)
{
    int corrected = 0;
    for (unsigned pass = 0; pass < 3; ++pass) {
        float first = 2, boundary = 0;
        int axis = -1;
        for (unsigned i = 0; i < sizeof(obstacles)/sizeof(*obstacles); ++i) {
            const CabinBox *box = &obstacles[i];
            float x0 = box->x0 - PASSENGER_RADIUS, x1 = box->x1 + PASSENGER_RADIUS;
            float z0 = box->z0 - PASSENGER_RADIUS, z1 = box->z1 + PASSENGER_RADIUS;
            float y0 = box->y0 - PASSENGER_HEIGHT, y1 = box->y1;
            Sweep sweep = {.enter = 0, .exit = 1, .axis = -1};
            if (clip(&sweep, from.x, to->x, x0, x1, 0) &&
                clip(&sweep, from.z, to->z, z0, z1, 1) &&
                clip(&sweep, from.y, to->y, y0, y1, 2) &&
                sweep.axis >= 0 && sweep.axis < 2 && sweep.enter < first) {
                first = sweep.enter;
                axis = sweep.axis;
                boundary = axis == 0 ? (sweep.normal < 0 ? x0 : x1) :
                                       (sweep.normal < 0 ? z0 : z1);
                boundary += sweep.normal * SKIN;
            }
        }
        if (axis < 0) break;
        if (axis == 0) to->x = boundary;
        else to->z = boundary;
        corrected = 1;
    }

    /* Recover a saved or carried walker initially embedded in a fixture. */
    for (unsigned pass = 0; pass < 3; ++pass) {
        int moved = 0;
        for (unsigned i = 0; i < sizeof(obstacles)/sizeof(*obstacles); ++i) {
            const CabinBox *box = &obstacles[i];
            float x0 = box->x0 - PASSENGER_RADIUS, x1 = box->x1 + PASSENGER_RADIUS;
            float z0 = box->z0 - PASSENGER_RADIUS, z1 = box->z1 + PASSENGER_RADIUS;
            if (!(to->x > x0 && to->x < x1 && to->z > z0 && to->z < z1 &&
                  to->y > box->y0 - PASSENGER_HEIGHT && to->y < box->y1)) continue;
            const float gaps[4] = {to->x-x0, x1-to->x, to->z-z0, z1-to->z};
            unsigned face = 0;
            for (unsigned n = 1; n < 4; ++n) if (gaps[n] < gaps[face]) face = n;
            if (face < 2) to->x = face == 0 ? x0-SKIN : x1+SKIN;
            else to->z = face == 2 ? z0-SKIN : z1+SKIN;
            corrected = moved = 1;
        }
        if (!moved) break;
    }
    return corrected;
}

static void set_grounded(void *simulation)
{
    *(float *)((uint8_t *)simulation + VERTICAL_VELOCITY) = 0;
    ((uint8_t *)simulation)[GROUNDED] = 1;
}

static int access_steps(CabooseWalker *walker, void *simulation, const CabinPose *pose,
                        FootPosition before, FootPosition local, FootPosition *position,
                        int parked, unsigned button)
{
    float side = magnitude(local.x);
    int near_steps = local.z > -3.45f && local.z < -2.15f && side < 2.75f;
    if (!near_steps) button = 0;
    int pressed = button == 1 && !walker->button_held;
    walker->button_held = button != 0;
    if (!pressed || !parked) return 0;

    if (walker->supported && walker->entry_valid && side < DECK_OUTER) {
        FootPosition origin = pose->origin;
        float dx = origin.x-walker->entry_origin.x, dy = origin.y-walker->entry_origin.y;
        float dz = origin.z-walker->entry_origin.z;
        if (dx*dx + dy*dy + dz*dz < .25f) {
            *position = walker->entry_world;
            walker->entry_valid = walker->supported = 0;
            set_grounded(simulation);
            return 1;
        }
    }

    if (side < 1.18f || local.y < -2.1f || local.y > FLOOR_TOP + .27f ||
        !((uint8_t *)simulation)[GROUNDED]) return 0;
    walker->entry_world = before;
    walker->entry_origin = pose->origin;
    walker->entry_valid = walker->supported = 1;
    *position = world_point(pose, (FootPosition){0, WALK_Y, -2.60f});
    set_grounded(simulation);
    return 1;
}

int train_caboose_walk(CabooseWalker *walker, void *simulation,
                       const FootPosition *before, FootPosition *position,
                       const RailPose *old_pose, const RailPose *pose,
                       uint32_t previous_phase, uint32_t phase, int parked, unsigned button)
{
    if (magnitude(before->x - old_pose->x) > 12 || magnitude(before->z - old_pose->z) > 12) {
        *walker = (CabooseWalker){0};
        return 0;
    }
    CabinPose current = cabin_pose(pose, phase);
    CabinPose old = phase == previous_phase ? current : cabin_pose(old_pose, previous_phase);
    FootPosition start = local_point(&old, *before);
    if (magnitude(start.x) > 8 || magnitude(start.z) > 9 || start.y < -5 || start.y > 8) {
        *walker = (CabooseWalker){0};
        return 0;
    }

    if (access_steps(walker, simulation, &current, *before, start, position, parked, button)) return 1;
    FootPosition goal = *position;
    int changed = 0;
    int vertical = 0;
    if (walker->supported && on_deck(start) && magnitude(start.y - WALK_Y) < .16f && phase != previous_phase) {
        FootPosition carried = world_point(&current, start);
        goal.x += carried.x - before->x;
        goal.y += carried.y - before->y;
        goal.z += carried.z - before->z;
        vertical = changed = 1;
    }
    FootPosition local = local_point(&current, goal);
    float ungrounded_y = local.y;
    int landing = start.y >= WALK_Y - .12f && local.y <= WALK_Y + .06f;
    if (landing) local.y = WALK_Y;
    changed |= collide_walls(start, &local);
    walker->supported = 0;
    if (landing && on_deck(local)) {
        walker->supported = vertical = changed = 1;
        set_grounded(simulation);
    } else if (landing) {
        local.y = ungrounded_y;
    } else if (magnitude(local.x) < 1.0375f && magnitude(local.z) < 2.111f &&
               start.y < ROOF_INNER - PASSENGER_HEIGHT && local.y > ROOF_INNER - PASSENGER_HEIGHT) {
        local.y = ROOF_INNER - PASSENGER_HEIGHT;
        *(float *)((uint8_t *)simulation + VERTICAL_VELOCITY) = 0;
        vertical = changed = 1;
    }
    if (changed) {
        FootPosition resolved = world_point(&current, local);
        /* Pushing a trackside walker off a sloped wall stays horizontal. */
        if (!vertical) resolved.y = position->y;
        *position = resolved;
    }
    return changed;
}
