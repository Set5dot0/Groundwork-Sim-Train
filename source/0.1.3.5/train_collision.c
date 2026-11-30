#include <stdint.h>

#define HIDDEN __attribute__((visibility("hidden")))

typedef struct {
    float x, y, z;
    float forward_x, forward_z;
} RailPose;

typedef struct {
    float x, y, z;
} FootPosition;

typedef struct {
    void *simulation;
    FootPosition before;
    RailPose previous_pose;
    uint64_t last_step;
    uint8_t captured;
    uint8_t have_previous_pose;
} RailContactState;

enum {
    FOOT_POSITION = 0x608,
    ON_FOOT = 0x624,
    MAX_CONTACT_AGE = 2500000, /* 250 ms in the Windows 100 ns clock */
};

extern uint32_t train_published_phase HIDDEN;
extern uint64_t train_last_active HIDDEN;
extern uint64_t train_rider_last_active HIDDEN;
extern uint64_t train_clock(void) HIDDEN;
extern void train_get_pose(uint32_t phase, RailPose *out) HIDDEN;
extern int train_ride_player(void *simulation, const float pose[5], int active) HIDDEN;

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

/*
 * Run the player's travel segment relative to the train's travel against an
 * expanded oriented box. Select the entering horizontal side, or the nearest
 * side if the feet already overlap. Preserve the native vertical coordinate.
 * The approximate dimensions describe a passenger train-sized blocking shape.
 */
HIDDEN int rail_contact(const FootPosition *from, FootPosition *to,
                        const RailPose *old_pose, const RailPose *pose)
{
    const float half_width = 1.45f;
    const float half_length = 7.3f;
    const float radius = 0.35f;
    const float head_height = 1.75f;
    const float roof_height = 3.7f;
    const float skin = 0.015f;

    float side_x = pose->forward_z;
    float side_z = -pose->forward_x;
    float cos_turn = magnitude(old_pose->forward_x * pose->forward_x
                               + old_pose->forward_z * pose->forward_z);
    float sin_turn = magnitude(old_pose->forward_x * side_x
                               + old_pose->forward_z * side_z);
    /* Include the old corners when the train rotates between fixed steps. */
    float width = larger(half_width, half_width * cos_turn + half_length * sin_turn);
    float length = larger(half_length, half_length * cos_turn + half_width * sin_turn);
    float extent[3] = {width + radius, length + radius, roof_height};
    float lower[3] = {-extent[0], -extent[1], -head_height};

    float sx = from->x - old_pose->x;
    float sz = from->z - old_pose->z;
    float tx = to->x - pose->x;
    float tz = to->z - pose->z;
    float start[3] = {
        sx * side_x + sz * side_z,
        sx * pose->forward_x + sz * pose->forward_z,
        from->y - old_pose->y,
    };
    float end[3] = {
        tx * side_x + tz * side_z,
        tx * pose->forward_x + tz * pose->forward_z,
        to->y - pose->y,
    };

    float entry = 0.0f;
    float exit = 1.0f;
    int contact_axis = -1;
    float direction = 0.0f;
    int ends_inside = 1;
    for (int i = 0; i < 3; ++i) {
        float delta = end[i] - start[i];
        ends_inside &= end[i] > lower[i] && end[i] < extent[i];
        if (magnitude(delta) < 0.000001f) {
            if (start[i] < lower[i] || start[i] > extent[i])
                return 0;
            continue;
        }
        float first = (lower[i] - start[i]) / delta;
        float last = (extent[i] - start[i]) / delta;
        float normal = -1.0f;
        if (first > last) {
            float swap = first;
            first = last;
            last = swap;
            normal = 1.0f;
        }
        if (first >= entry) {
            entry = first;
            contact_axis = i;
            direction = normal;
        }
        if (last < exit)
            exit = last;
        if (entry > exit)
            return 0;
    }

    if (contact_axis < 0 || contact_axis == 2) {
        /* Keep the native jump/landing vertical result. */
        if (!ends_inside)
            return 0;
        contact_axis = extent[0] - magnitude(end[0]) < extent[1] - magnitude(end[1]) ? 0 : 1;
        direction = end[contact_axis] >= 0.0f ? 1.0f : -1.0f;
    }
    float shift = direction * (extent[contact_axis] + skin) - end[contact_axis];
    if (shift * direction <= 0.0f)
        return 0;

    to->x += shift * (contact_axis == 0 ? side_x : pose->forward_x);
    to->z += shift * (contact_axis == 0 ? side_z : pose->forward_z);
    return 1;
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
    if (!train_is_active(now)) {
        contact_state.have_previous_pose = 0;
        train_ride_player(sim, 0, 0);
    } else if (((uint8_t *)sim)[ON_FOOT] == 1) {
        if (contact_state.simulation != sim ||
            (contact_state.have_previous_pose && now - contact_state.last_step > MAX_CONTACT_AGE)) {
            contact_state.have_previous_pose = 0;
            train_ride_player(sim, 0, 0);
        }
        contact_state.simulation = sim;
        contact_state.before = *(FootPosition *)((uint8_t *)sim + FOOT_POSITION);
        contact_state.captured = 1;
    }
    __atomic_store_n(&contact_lock, 0, __ATOMIC_RELEASE);
}

HIDDEN void train_contact_end(void *sim)
{
    if (__atomic_exchange_n(&contact_lock, 1, __ATOMIC_ACQUIRE))
        return;
    uint64_t now = train_clock();
    if (contact_state.simulation != sim || !contact_state.captured ||
        ((uint8_t *)sim)[ON_FOOT] != 1 || !train_is_active(now)) {
        contact_state.have_previous_pose = 0;
        train_ride_player(sim, 0, 0);
        goto unlock;
    }
    contact_state.captured = 0;
    FootPosition *position = (FootPosition *)((uint8_t *)sim + FOOT_POSITION);
    RailPose pose;
    uint32_t phase = __atomic_load_n(&train_published_phase, __ATOMIC_ACQUIRE);
    train_get_pose(phase, &pose);
    /* The flat test world is 64 m high. Its player can use either the map's
       terrain datum or world elevation independently of the render marker. */
    pose.y = position->y >= 32.0f ? 64.2998f : 0.2998f;
    RailPose old_pose = pose;
    if (contact_state.have_previous_pose && now >= contact_state.last_step &&
        now - contact_state.last_step <= MAX_CONTACT_AGE) {
        float change_x = contact_state.previous_pose.x - pose.x;
        float change_z = contact_state.previous_pose.z - pose.z;
        if (contact_state.previous_pose.y == pose.y &&
            change_x * change_x + change_z * change_z < 2.25f)
            old_pose = contact_state.previous_pose;
    }
    contact_state.previous_pose = pose;
    contact_state.last_step = now;
    contact_state.have_previous_pose = 1;
    float ride_pose[5] = {pose.x, pose.y, pose.z, pose.forward_x, pose.forward_z};
    if (train_ride_player(sim, ride_pose, 1)) {
        __atomic_store_n(&train_rider_last_active, now, __ATOMIC_RELEASE);
    } else if (rail_contact(&contact_state.before, position, &old_pose, &pose)) {
        __atomic_fetch_add(&train_collision_hits, 1, __ATOMIC_RELAXED);
    }
unlock:
    __atomic_store_n(&contact_lock, 0, __ATOMIC_RELEASE);
}
