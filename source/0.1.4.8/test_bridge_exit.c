#include <assert.h>
#include <math.h>
#include <stdio.h>
#include <string.h>

#include "train_ride.c"
#include "train_track.c"

const float train_view_headings[129];
uint32_t train_published_phase;
uint64_t train_clock(void) { return 10000000; }
unsigned train_ride_button(void) { return 0; }

uintptr_t WIN train_native_collect_track_parts(NativeParts *parts, const AuthoredMap *map,
                                              uint64_t p, float radius, const void *moving,
                                              uint8_t include_filtered)
{
    assert(0);
    return 0;
}

void WIN train_native_reserve_track_parts(NativeParts *parts, size_t length, size_t extra,
                                        size_t alignment, size_t element_size)
{
    assert(0);
}

static void finish_pose(uint32_t phase, float ride_pose[5])
{
    LoopPose pose;
    train_loop_pose(phase, 0, &pose);
    const float x = pose.rotation[0], y = pose.rotation[1];
    const float z = pose.rotation[2], w = pose.rotation[3];
    const float fx = 2 * (x*z + y*w), fz = 1 - 2 * (x*x + y*y);
    const float length = sqrtf(fx*fx + fz*fz);
    ride_pose[0] = pose.x;
    ride_pose[1] = pose.y;
    ride_pose[2] = pose.z;
    ride_pose[3] = fx / length;
    ride_pose[4] = fz / length;
}

static int solid_at(const NativeBox *box, float px, float pz, float *low, float *high)
{
    float x = box->rotation[0], y = box->rotation[1];
    float z = box->rotation[2], w = box->rotation[3];
    const float axes[3][3] = {
        {1 - 2*(y*y+z*z), 2*(x*y+w*z), 2*(x*z-w*y)},
        {2*(x*y-w*z), 1 - 2*(x*x+z*z), 2*(y*z+w*x)},
        {2*(x*z+w*y), 2*(y*z-w*x), 1 - 2*(x*x+y*y)},
    };
    const float half_size[3] = {box->half_size.x, box->half_size.y, box->half_size.z};
    *low = -INFINITY;
    *high = INFINITY;
    for (int i = 0; i < 3; ++i) {
        const float *axis = axes[i];
        const float origin = axis[0]*(px-box->center.x) - axis[1]*box->center.y +
                             axis[2]*(pz-box->center.z);
        if (fabsf(axis[1]) < .000001f) {
            if (fabsf(origin) > half_size[i])
                return 0;
        } else {
            const float m = (-half_size[i] - origin) / axis[1];
            const float n = (half_size[i] - origin) / axis[1];
            *low = fmaxf(*low, fminf(m,n));
            *high = fminf(*high, fmaxf(m,n));
        }
    }
    return *low <= *high;
}

static float check_exit(const AuthoredMap *map, uint32_t phase, int forced)
{
    WalkingPlayer player = {
        .x = -312.7571427599749f, .feet_y = 18.366363525390625f, .z = -103.7756678684795f,
        .on_foot = 1, .grounded = 1,
    };
    memcpy((unsigned char *)&player + 0x2428, map, sizeof(*map));
    assert(!train_ride_player_with_button(&player, NULL, 0, 0));
    const float ground_y = player.feet_y;
    float ride_pose[5];
    train_published_phase = TRAIN_PERIMETER_BITS | train_perimeter_start;
    finish_pose(train_published_phase, ride_pose);
    float floor_offset = ground_y - ride_pose[1];
    assert(train_ride_player_with_button(&player, ride_pose, 1, 1));
    assert(train_has_rider);
    assert(train_ride_player_with_button(&player, ride_pose, 1, 0));
    train_published_phase = TRAIN_PERIMETER_BITS | phase;
    finish_pose(train_published_phase, ride_pose);
    if (forced) {
        assert(train_ride_player_with_button(&player, ride_pose, 1, 0));
        assert(!train_ride_player_with_button(&player, NULL, 0, 0));
    } else {
        assert(train_ride_player_with_button(&player, ride_pose, 1, 1));
    }
    assert(!train_has_rider && player.grounded && player.vertical_velocity == 0);
    NativeBox records[128];
    NativeParts parts = {.capacity=128, .parts=records};
    union { uint64_t bits; float coordinates[2]; } at = {
        .coordinates = {player.x,player.z},
    };
    train_append_track_parts(&parts, map, at.bits, .05f);
    for (unsigned i = 0; i < parts.length; ++i) {
        const NativeBox *box = &parts.parts[i];
        float low, high;
        if (box->half_size.x != 2.77f || box->half_size.y != .085f ||
            !solid_at(box, player.x, player.z, &low, &high))
            continue;
        assert(ride_pose[1] + floor_offset < low - .20f);
        assert(fabsf(player.feet_y - high - .01f) < .0001f);
        printf("West Highline %s exit (%.3f, %.3f, %.3f), native deck top %.3f\n",
               forced ? "forced" : "manual", player.x, player.feet_y, player.z, high);
        return player.feet_y;
    }
    assert(fabsf(player.feet_y - (ride_pose[1] + floor_offset)) < .0001f);
    return player.feet_y;
}

int main(void)
{
    const uint32_t viaduct = 179253200;
    const AuthoredMap loading_stops = {
        .id_capacity = 40, .id_length = 40, .id = "map-7cde0c7b-fd83-5c39-b647-661e97abc8a8",
    };
    AuthoredMap other_map = loading_stops;
    other_map.id = "map-00000000-0000-0000-0000-000000000000";

    float bridge_y = check_exit(&loading_stops, viaduct, 0);
    assert(fabsf(bridge_y - check_exit(&loading_stops, viaduct, 1)) < .0001f);
    assert(fabsf(bridge_y - 19.706f) < .001f);
    assert(fabsf(check_exit(&other_map, viaduct, 0) - 19.288f) < .001f);
    assert(fabsf(check_exit(&loading_stops, train_perimeter_start, 0) - 18.36636f) < .001f);
    puts("PASS: deck-height cab exits on the shipped railway map, and unchanged trackside exits");
}
