#include <stdint.h>
#include "train_geometry.h"
#include "train_marker.h"
#include "train_loop.h"
#include "train_caboose.h"

#define HIDDEN __attribute__((visibility("hidden")))

typedef struct {
    float half_width, half_length;
    float bottom, top;
} CarBounds;

typedef struct {
    RailPose pose;
    float width, length;
    float feet_min, feet_max;
} ContactBox;

typedef struct {
    float first, last;
    int axis;
    float normal;
    int starts_inside;
} ContactInterval;

/* Body bounds come from the installed, centered GLB meshes. The scale here
   includes the authored marker scale, just as each visual transform does. */
#define CAR_BOUNDS(index, width, length, top) { \
    (width) * TRAIN_SCALE_FOR_CAR(index), (length) * TRAIN_SCALE_FOR_CAR(index), \
    -0.025f * TRAIN_SCALE_FOR_CAR(index), (top) * TRAIN_SCALE_FOR_CAR(index) \
}
static const CarBounds car_bounds[TRAIN_VARIANT_COUNT] = {
    {TRAIN_HALF_WIDTH, TRAIN_HALF_LENGTH, TRAIN_BODY_BOTTOM, TRAIN_BODY_TOP},
    CAR_BOUNDS(1, 1.1415f, 2.670f, 3.0765121f), /* Tender */
    CAR_BOUNDS(2, 1.3860f, 4.560f, 1.3000000f), /* F-20 flatbed */
    CAR_BOUNDS(3, 1.1765f, 3.560f, 3.1060000f), /* Hopper */
    CAR_BOUNDS(4, 1.2560f, 3.560f, 4.1190000f), /* Caboose */
};
#undef CAR_BOUNDS

typedef struct {
    void *simulation;
    FootPosition before;
    RailPose previous_pose;
    uint64_t last_step;
    uint32_t previous_phase;
    uint8_t captured;
    uint8_t have_previous_pose;
    CabooseWalker caboose;
} RailContactState;

enum {
    FOOT_POSITION = 0xff0,
    ON_FOOT = 0x100c,
    MAX_CONTACT_AGE = 2500000, /* 250 ms in the Windows 100 ns clock */
};

static const float radius = 0.35f;
static const float head_height = 1.75f;
static const float skin = 0.015f;

extern uint32_t train_published_phase HIDDEN;
extern uint32_t train_caboose_parked HIDDEN;
extern uint64_t train_last_active HIDDEN;
extern uint64_t train_rider_last_active HIDDEN;
extern uint64_t train_clock(void) HIDDEN;
extern void train_get_car_pose(uint32_t phase, unsigned car, RailPose *out) HIDDEN;
extern int train_ride_player(void *simulation, const float pose[5], int active) HIDDEN;
extern int train_ride_player_with_button(void *simulation, const float pose[5], int active, unsigned button) HIDDEN;
extern int train_ride_is_owner(const void *simulation) HIDDEN;
extern unsigned train_ride_button(void) HIDDEN;

static RailContactState contact_state;
static int contact_lock;
HIDDEN uint64_t train_collision_hits;

static float magnitude(float value)
{
    return value < 0.0f ? -value : value;
}

static float larger(float a, float b)
{
    return a > b ? a : b;
}

static ContactBox contact_box(const CarBounds *bounds, const RailPose *from, const RailPose *to)
{
    float cos_turn = magnitude(from->forward_x * to->forward_x
                               + from->forward_z * to->forward_z);
    float sin_turn = magnitude(from->forward_x * to->forward_z
                               - from->forward_z * to->forward_x);
    /* Bound the old corners in the current car's axes during a fixed step. */
    return (ContactBox){
        .pose = *to,
        .width = larger(bounds->half_width, bounds->half_width * cos_turn
                        + bounds->half_length * sin_turn) + radius,
        .length = larger(bounds->half_length, bounds->half_length * cos_turn
                         + bounds->half_width * sin_turn) + radius,
        .feet_min = bounds->bottom - head_height,
        .feet_max = bounds->top,
    };
}

static void horizontal_components(const RailPose *pose, float x, float z,
                                  float *side, float *along)
{
    *side = x * pose->forward_z - z * pose->forward_x;
    *along = x * pose->forward_x + z * pose->forward_z;
}

static int clip_axis(ContactInterval *interval, float start, float delta,
                     float min, float max, int axis)
{
    if (magnitude(delta) < 0.000001f)
        return start >= min && start <= max;

    float first = (min - start) / delta;
    float last = (max - start) / delta;
    float normal = -1.0f;
    if (first > last) {
        float swap = first;
        first = last;
        last = swap;
        normal = 1.0f;
    }
    if (first >= interval->first) {
        interval->first = first;
        interval->axis = axis;
        interval->normal = normal;
    }
    if (last < interval->last)
        interval->last = last;
    return interval->first <= interval->last;
}

static int sweep_box(const ContactBox *box, const RailPose *old_pose,
                     const FootPosition *from, const FootPosition *to,
                     ContactInterval *interval)
{
    const RailPose *pose = &box->pose;
    float start_side, start_along, end_side, end_along;
    horizontal_components(pose, from->x - old_pose->x, from->z - old_pose->z,
                          &start_side, &start_along);
    horizontal_components(pose, to->x - pose->x, to->z - pose->z,
                          &end_side, &end_along);

    float start_y = from->y - old_pose->y;
    *interval = (ContactInterval){
        .first = 0.0f, .last = 1.0f, .axis = -1,
        .starts_inside = magnitude(start_side) < box->width
            && magnitude(start_along) < box->length
            && start_y > box->feet_min && start_y < box->feet_max,
    };
    return clip_axis(interval, start_side, end_side - start_side, -box->width, box->width, 0)
        && clip_axis(interval, start_along, end_along - start_along, -box->length, box->length, 1)
        && clip_axis(interval, start_y, to->y - pose->y - start_y,
                     box->feet_min, box->feet_max, 2);
}

static int inside_box(const ContactBox *box, const FootPosition *point)
{
    float y = point->y - box->pose.y;
    if (y <= box->feet_min || y >= box->feet_max)
        return 0;
    float side, along;
    horizontal_components(&box->pose, point->x - box->pose.x, point->z - box->pose.z,
                          &side, &along);
    return magnitude(side) < box->width && magnitude(along) < box->length;
}

static int inside_any(const ContactBox *boxes, unsigned count, const FootPosition *point)
{
    for (unsigned i = 0; i < count; ++i)
        if (inside_box(&boxes[i], point))
            return 1;
    return 0;
}

/* Return the far end of the connected group of intervals that contains zero.
   Overlapping envelopes between couplers need one common exit. */
static float connected_exit(const ContactInterval *intervals, unsigned count)
{
    float exit = 0.0f;
    for (unsigned pass = 0; pass < count; ++pass) {
        float previous_exit = exit;
        for (unsigned i = 0; i < count; ++i)
            if (intervals[i].first <= exit && intervals[i].last > exit)
                exit = intervals[i].last;
        if (exit == previous_exit)
            break;
    }
    return exit;
}

/* Trace a horizontal ray from a point that is already inside one or more
   current envelopes. Include clearance in the ray, so getting out of one
   car cannot put the walker just inside its neighbor. */
static float exit_distance(const ContactBox *boxes, unsigned count, const FootPosition *point,
                           float ray_x, float ray_z)
{
    ContactInterval intervals[TRAIN_VARIANT_COUNT];
    unsigned used = 0;
    for (unsigned i = 0; i < count; ++i) {
        const ContactBox *box = &boxes[i];
        float y = point->y - box->pose.y;
        if (y <= box->feet_min || y >= box->feet_max)
            continue;
        float side, along, side_motion, along_motion;
        horizontal_components(&box->pose, point->x - box->pose.x, point->z - box->pose.z,
                              &side, &along);
        horizontal_components(&box->pose, ray_x, ray_z, &side_motion, &along_motion);
        float width = box->width + skin, length = box->length + skin;
        ContactInterval interval = {.first = 0.0f, .last = 1000.0f};
        if (clip_axis(&interval, side, side_motion, -width, width, 0)
            && clip_axis(&interval, along, along_motion, -length, length, 1))
            intervals[used++] = interval;
    }
    return connected_exit(intervals, used);
}

static void escape_consist(const ContactBox *boxes, unsigned count, FootPosition *point)
{
    float best = 1000.0f, best_x = 0, best_z = 0;
    for (unsigned i = 0; i < count; ++i) {
        if (!inside_box(&boxes[i], point))
            continue;
        const RailPose *pose = &boxes[i].pose;
        const float ray_x[4] = {pose->forward_z, -pose->forward_z, pose->forward_x, -pose->forward_x};
        const float ray_z[4] = {-pose->forward_x, pose->forward_x, pose->forward_z, -pose->forward_z};
        for (unsigned face = 0; face < 4; ++face) {
            float distance = exit_distance(boxes, count, point, ray_x[face], ray_z[face]);
            if (distance < best) {
                best = distance;
                best_x = ray_x[face];
                best_z = ray_z[face];
            }
        }
    }
    point->x += best * best_x;
    point->z += best * best_z;
}

/* Sweep the walking player relative to each vehicle. Resolve the first side
   contact, preserving vertical movement. When pressed between cars, escape
   their joined envelopes instead of alternating between the two end faces. */
HIDDEN int rail_contact(const FootPosition *from, FootPosition *to, const RailPose *old_poses,
                        const RailPose *poses, unsigned count)
{
    ContactBox boxes[TRAIN_VARIANT_COUNT];
    ContactInterval intervals[TRAIN_VARIANT_COUNT];
    unsigned indices[TRAIN_VARIANT_COUNT];
    unsigned used = 0;
    if (count > TRAIN_VARIANT_COUNT)
        return 0;
    for (unsigned i = 0; i < count; ++i) {
        boxes[i] = contact_box(&car_bounds[i], &old_poses[i], &poses[i]);
        if (sweep_box(&boxes[i], &old_poses[i], from, to, &intervals[used]))
            indices[used++] = i;
    }

    /* Only merge a starting overlap if the point was already strictly inside.
       At an exact face, an inward movement can still be the first contact. */
    int starts_inside = 0;
    for (unsigned i = 0; i < used; ++i)
        starts_inside |= intervals[i].starts_inside;
    float leave_time = starts_inside ? connected_exit(intervals, used) : -1.0f;
    float hit_time = 2.0f;
    unsigned hit = 0;
    for (unsigned i = 0; i < used; ++i) {
        const ContactInterval *interval = &intervals[i];
        if (interval->axis >= 0 && interval->axis < 2
            && interval->first > leave_time && interval->first < hit_time) {
            hit_time = interval->first;
            hit = i;
        }
    }

    int corrected = 0;
    if (hit_time <= 1.0f) {
        const ContactBox *box = &boxes[indices[hit]];
        const ContactInterval *interval = &intervals[hit];
        float side, along;
        horizontal_components(&box->pose, to->x - box->pose.x, to->z - box->pose.z, &side, &along);
        int side_hit = interval->axis == 0;
        float shift = interval->normal * ((side_hit ? box->width : box->length) + skin)
            - (side_hit ? side : along);
        to->x += shift * (side_hit ? box->pose.forward_z : box->pose.forward_x);
        to->z += shift * (side_hit ? -box->pose.forward_x : box->pose.forward_z);
        corrected = 1;
    }
    if (inside_any(boxes, count, to)) {
        escape_consist(boxes, count, to);
        corrected = 1;
    }
    return corrected;
}

static int train_is_active(uint64_t now)
{
    uint64_t active = __atomic_load_n(&train_last_active, __ATOMIC_ACQUIRE);
    return active != 0 && now >= active && now - active <= MAX_CONTACT_AGE;
}

HIDDEN void train_contact_begin(void *sim)
{
    if (__atomic_exchange_n(&contact_lock, 1, __ATOMIC_ACQUIRE))
        return;
    contact_state.captured = 0;
    uint64_t now = train_clock();
    int mounted = train_ride_is_owner(sim);
    if (!mounted && !train_is_active(now)) {
        contact_state.have_previous_pose = 0;
        contact_state.caboose = (CabooseWalker){0};
        train_ride_player(sim, 0, 0);
    } else if (((uint8_t *)sim)[ON_FOOT] == 1) {
        if (contact_state.simulation != sim ||
            (contact_state.have_previous_pose && now - contact_state.last_step > MAX_CONTACT_AGE)) {
            contact_state.have_previous_pose = 0;
            contact_state.caboose = (CabooseWalker){0};
            if (!mounted)
                train_ride_player(sim, 0, 0);
        }
        contact_state.simulation = sim;
        contact_state.before = *(FootPosition *)((uint8_t *)sim + FOOT_POSITION);
        contact_state.captured = 1;
        if (mounted)
            __atomic_store_n(&train_rider_last_active, now, __ATOMIC_RELEASE);
    } else {
        /* A stock vehicle's E press must not become a caboose boarding
           request when the player next becomes on foot. */
        (void)train_ride_button();
    }
    __atomic_store_n(&contact_lock, 0, __ATOMIC_RELEASE);
}

HIDDEN void train_contact_end(void *sim)
{
    if (__atomic_exchange_n(&contact_lock, 1, __ATOMIC_ACQUIRE))
        return;
    uint64_t now = train_clock();
    int mounted = train_ride_is_owner(sim);
    if (contact_state.simulation != sim || !contact_state.captured ||
        ((uint8_t *)sim)[ON_FOOT] != 1 || (!mounted && !train_is_active(now))) {
        contact_state.have_previous_pose = 0;
        contact_state.caboose = (CabooseWalker){0};
        if (!mounted || ((uint8_t *)sim)[ON_FOOT] != 1)
            train_ride_player(sim, 0, 0);
        goto unlock;
    }
    contact_state.captured = 0;
    FootPosition *position = (FootPosition *)((uint8_t *)sim + FOOT_POSITION);
    uint32_t phase = __atomic_load_n(&train_published_phase, __ATOMIC_ACQUIRE);
    RailPose locomotive;
    train_get_car_pose(phase, 0, &locomotive);
    /* The flat test world is 64 m high. Its player can use either the map's
       terrain datum or world elevation independently of the render marker. */
    int loop = (phase & TRAIN_ROUTE_MASK) != 0;
    if (!loop)
        locomotive.y = (position->y >= 32.0f ? 64.0f : 0.0f) + TRAIN_RAIL_HEIGHT;
    uint32_t previous_phase = phase;
    if (contact_state.have_previous_pose && now >= contact_state.last_step &&
        now - contact_state.last_step <= MAX_CONTACT_AGE) {
        float change_x = contact_state.previous_pose.x - locomotive.x;
        float change_z = contact_state.previous_pose.z - locomotive.z;
        float change_y = contact_state.previous_pose.y - locomotive.y;
        if (((contact_state.previous_phase ^ phase) & TRAIN_ROUTE_MASK) == 0 &&
            change_x * change_x + change_y * change_y + change_z * change_z < 2.25f)
            previous_phase = contact_state.previous_phase;
    }
    contact_state.previous_pose = locomotive;
    contact_state.previous_phase = phase;
    contact_state.last_step = now;
    contact_state.have_previous_pose = 1;
    float ride_pose[5] = {locomotive.x, locomotive.y, locomotive.z, locomotive.forward_x, locomotive.forward_z};
    /* Native E is a consumed edge. Route the same sample to both entrances. */
    unsigned button = train_ride_button();
    if (train_ride_player_with_button(sim, ride_pose, 1, button)) {
        contact_state.caboose = (CabooseWalker){0};
        __atomic_store_n(&train_rider_last_active, now, __ATOMIC_RELEASE);
    } else {
        RailPose poses[TRAIN_VARIANT_COUNT], old_poses[TRAIN_VARIANT_COUNT];
        for (unsigned car = 0; car < TRAIN_VARIANT_COUNT; ++car) {
            if (car == 0) {
                poses[car] = locomotive;
            } else {
                train_get_car_pose(phase, car, &poses[car]);
                if (!loop) poses[car].y = locomotive.y;
            }
            if (previous_phase != phase) {
                train_get_car_pose(previous_phase, car, &old_poses[car]);
                if (!loop) old_poses[car].y = locomotive.y;
            } else {
                old_poses[car] = poses[car];
            }
        }
        unsigned caboose = TRAIN_VARIANT_COUNT - 1;
        int contact = rail_contact(&contact_state.before, position, old_poses, poses, caboose);
        contact |= train_caboose_walk(&contact_state.caboose, sim, &contact_state.before, position,
                                       &old_poses[caboose], &poses[caboose], previous_phase, phase,
                                       __atomic_load_n(&train_caboose_parked, __ATOMIC_ACQUIRE), button);
        if (contact)
            __atomic_fetch_add(&train_collision_hits, 1, __ATOMIC_RELAXED);
    }
unlock:
    __atomic_store_n(&contact_lock, 0, __ATOMIC_RELEASE);
}
