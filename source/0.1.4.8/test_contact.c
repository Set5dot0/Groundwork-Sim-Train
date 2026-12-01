#include <assert.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>

#include "train_geometry.h"
typedef struct {
    float x, y, z;
} FootPosition;
typedef struct {
    uint8_t padding[0xff0];
    FootPosition position;
    uint8_t second_padding[0x100c - 0xffc];
    uint8_t on_foot;
    uint8_t third_padding[0x64b0 - 0x100d];
    float native_velocity_x;
} FakeSimulation;

_Static_assert(offsetof(FakeSimulation, position) == 0xff0, "player translation");
_Static_assert(offsetof(FakeSimulation, on_foot) == 0x100c, "player mode");
_Static_assert(offsetof(FakeSimulation, native_velocity_x) == 0x64b0, "native move speed");

int rail_contact(const FootPosition *, FootPosition *, const RailPose *, const RailPose *, unsigned);
uint64_t test_begin(FakeSimulation *sim, void *input);
float test_end(FakeSimulation *sim);
extern uint64_t train_collision_hits;

uint32_t train_published_phase;
uint32_t train_caboose_parked = 1;
uint64_t train_last_active;
uint64_t train_rider_last_active;
static uint64_t now;
static float last_ride_y;
static float last_ride_z;
static int ride_clears;
static int is_riding;
static const void *ride_owner;

int train_ride_is_owner(const void *sim) { return is_riding && sim == ride_owner; }

/* The PE integration test covers the native input frame at this entry. */
void train_input_capture_gate(void) {}
unsigned train_ride_button(void) { return 0; }

uint64_t train_clock(void) { return now; }

void train_get_car_pose(uint32_t phase, unsigned car, RailPose *out)
{
    static const float offsets[] = {0, -7.117668f, -14.550668f, -22.873668f, -30.196668f};
    assert(car < sizeof offsets / sizeof offsets[0]);
    *out = (RailPose){
        .x = phase * 0.01f, .y = TRAIN_RAIL_HEIGHT, .z = offsets[car], .forward_z = 1.0f
    };
}

int train_ride_player(void *simulation, const float pose[5], int active)
{
    assert(simulation);
    if (!active) {
        ++ride_clears;
        return 0;
    }
    last_ride_y = pose[1];
    last_ride_z = pose[2];
    return is_riding;
}

int train_ride_player_with_button(void *simulation, const float pose[5], int active, unsigned button)
{
    (void)button;
    return train_ride_player(simulation, pose, active);
}

static void sweep_cases(void)
{
    RailPose a = {0, 0.3f, 0, 0, 1};
    RailPose b = a;
    FootPosition p = {-7, 0, 0}, q = {7, 0, 0};
    assert(rail_contact(&p, &q, &a, &b, 1));
    assert(q.x > -1.71f && q.x < -1.70f && q.y == 0.0f);
    q = (FootPosition){7, 8, 0};
    p.y = 8;
    assert(!rail_contact(&p, &q, &a, &b, 1));
    assert(q.x == 7 && q.y == 8);

    p = (FootPosition){2.35f, 0, 0};
    q = p;
    b.x = 1.0f;
    assert(rail_contact(&p, &q, &a, &b, 1));
    assert(q.x > 2.70f && q.x < 2.71f && q.y == 0.0f);
    q = p;
    b.x = -1.0f;
    assert(!rail_contact(&p, &q, &a, &b, 1));

    a.forward_x = b.forward_x = 1;
    a.forward_z = b.forward_z = 0;
    b.x = 0;
    p = (FootPosition){4, 0, -5};
    q = (FootPosition){4, 0, 0};
    assert(rail_contact(&p, &q, &a, &b, 1));
    assert(q.z > -1.71f && q.z < -1.70f && q.x == 4 && q.y == 0.0f);

    p = (FootPosition){0, 0, 0};
    q = (FootPosition){0, 0, 6};
    assert(!rail_contact(&p, &q, &a, &b, 1));

    /* The full-length body still blocks a crossing near its nose, including
       a player's feet above the old approximate roof but below the asset top. */
    a = b = (RailPose){0, 0.3f, 0, 0, 1};
    p = (FootPosition){-5, 4.25f, 4.1f};
    q = (FootPosition){5, 4.25f, 4.1f};
    assert(rail_contact(&p, &q, &a, &b, 1));
    assert(q.x > -1.71f && q.x < -1.70f && q.y == 4.25f);
    p.y = q.y = 4.6f;
    q.x = 5;
    assert(!rail_contact(&p, &q, &a, &b, 1));

    /* The train's end faces prevent crossing either longitudinal end. */
    p = (FootPosition){0, 0, -15};
    q = (FootPosition){0, 0, 15};
    assert(rail_contact(&p, &q, &a, &b, 1));
    assert(q.z > -4.63f && q.z < -4.61f);
}

static void consist_cases(void)
{
    RailPose old_poses[5], poses[5];
    for (unsigned car = 0; car < 5; ++car) {
        train_get_car_pose(0, car, &old_poses[car]);
        poses[car] = old_poses[car];
    }
    for (unsigned car = 0; car < 5; ++car) {
        FootPosition start = {-5.0f, 0, poses[car].z};
        FootPosition end = {5.0f, 0, poses[car].z};
        assert(rail_contact(&start, &end, old_poses, poses, 5));
        assert(end.x < -1.4f && end.x > -1.8f && end.y == start.y);
    }

    /* Overlapping expanded bounds leave an escape across the train, never
       alternating between two neighboring car end faces. */
    for (unsigned car = 1; car < 5; ++car) {
        static const float gaps[] = {0, -4.35f, -9.89f, -19.17f, -26.53f};
        FootPosition start = {0, 0, gaps[car]};
        FootPosition end = start;
        assert(rail_contact(&start, &end, old_poses, poses, 5));
        assert(end.x < -1.4f || end.x > 1.4f);
        assert(end.y == start.y && end.z == start.z);
        FootPosition resolved = end;
        assert(!rail_contact(&resolved, &end, old_poses, poses, 5));
    }

    /* A side approach through the coupler gap stays on the original side. */
    FootPosition start = {-4, 0, -9.89f}, end = {4, 0, -9.89f};
    assert(rail_contact(&start, &end, old_poses, poses, 5));
    assert(end.x < -1.4f && end.z == start.z);

    /* A jump over the flatbed is ignored above its measured model. */
    start = (FootPosition){-4, 1.7f, poses[2].z};
    end = (FootPosition){4, 1.7f, poses[2].z};
    assert(!rail_contact(&start, &end, old_poses, poses, 5));

    /* From outside, a long sweep cannot tunnel through the caboose. */
    start = (FootPosition){0, 0, -40};
    end = (FootPosition){0, 0, -11};
    assert(rail_contact(&start, &end, old_poses, poses, 5));
    assert(end.z < -34.1f && end.z > -34.2f);

    /* The flatbed may translate and rotate while the walker stands still. */
    for (unsigned car = 0; car < 5; ++car)
        poses[car].x += 0.3f;
    poses[2].forward_x = 0.02f;
    poses[2].forward_z = 0.9998f;
    start = (FootPosition){1.77f, 0, poses[2].z};
    end = start;
    assert(rail_contact(&start, &end, old_poses, poses, 5));
    assert(end.x > 2.03f && end.y == start.y);
}

static void curve_and_end_cases(void)
{
    /* Poses from the packaged drawing table at both travel stops. */
    const RailPose ends[2][5] = {
        {
            {-26.875000f, 0.2998f, 0, 1, 0},
            {-33.992668f, 0.2998f, 0, 1, 0},
            {-41.425668f, 0.2998f, 0, 1, 0},
            {-49.748668f, 0.2998f, 0, 1, 0},
            {-57.071668f, 0.2998f, 0, 1, 0},
        }, {
            {68.244881f, 0.2998f, 7.204420f, 0.934058f, 0.357122f},
            {61.517982f, 0.2998f, 4.884147f, 0.955652f, 0.294498f},
            {54.344509f, 0.2998f, 2.945258f, 0.973356f, 0.229299f},
            {46.180317f, 0.2998f, 1.342702f, 0.987904f, 0.155066f},
            {38.914265f, 0.2998f, 0.448825f, 0.996031f, 0.089003f},
        },
    };
    for (unsigned end = 0; end < 2; ++end) {
        for (unsigned car = 0; car < 5; ++car) {
            const RailPose *p = &ends[end][car];
            FootPosition before = {p->x + 4 * p->forward_z, 0, p->z - 4 * p->forward_x};
            FootPosition after = {p->x - 4 * p->forward_z, 0, p->z + 4 * p->forward_x};
            assert(rail_contact(&before, &after, ends[end], ends[end], 5));
            float side = (after.x - p->x) * p->forward_z - (after.z - p->z) * p->forward_x;
            assert(side > 1.4f && side < 1.8f && after.y == before.y);
            before = after;
            assert(!rail_contact(&before, &after, ends[end], ends[end], 5));
        }
    }
}

static void integration_cases(void)
{
    FakeSimulation sim = {.position={-5,64,0}, .on_foot=1, .native_velocity_x=23.0f};
    sim.padding[0x608] = 0x75;
    uint64_t input[0x10a0 / sizeof(uint64_t)] = {0};
    input[0x1098 / sizeof(uint64_t)] = 0x918273645u;
    now = train_last_active = 10000000;
    assert(test_begin(&sim,input) == input[0x1098 / sizeof(uint64_t)]);
    sim.position.x = 0;
    assert(test_end(&sim) == 23.0f);
    assert(sim.position.x < -1.70f && sim.position.y == 64 && last_ride_y == 64.2998f);
    assert(last_ride_z == 0.0f);
    assert(sim.padding[0x608] == 0x75);
    assert(train_collision_hits == 1);

    now += 100000;
    train_last_active = now;
    sim.position = (FootPosition){-5,64,0};
    assert(test_begin(&sim,input) == input[0x1098 / sizeof(uint64_t)]);
    sim.position.x = 0;
    is_riding = 1;
    ride_owner = &sim;
    assert(test_end(&sim) == 23.0f);
    assert(sim.position.x == 0 && train_collision_hits == 1);

    /* Move the consist after a render pause and a missing start callback. */
    int before_clears = ride_clears;
    train_published_phase = 300;
    now += 6000000;
    assert(test_end(&sim) == 23.0f);
    assert(ride_clears == before_clears);
    assert(test_begin(&sim,input) == input[0x1098 / sizeof(uint64_t)]);
    assert(train_rider_last_active == now);
    assert(test_end(&sim) == 23.0f);
    assert(ride_clears == before_clears && train_rider_last_active == now);
    train_published_phase = 0;
    is_riding = 0;
    now += 2500001;
    sim.position.x = -5;
    int cleared = ride_clears;
    assert(test_begin(&sim,input) == input[0x1098 / sizeof(uint64_t)]);
    sim.position.x = 0;
    assert(test_end(&sim) == 23.0f);
    assert(sim.position.x == 0 && ride_clears > cleared && train_collision_hits == 1);

    train_last_active = now;
    sim.on_foot = 0;
    assert(test_begin(&sim,input) == input[0x1098 / sizeof(uint64_t)]);
    assert(test_end(&sim) == 23.0f);
    assert(sim.position.x == 0 && train_collision_hits == 1);
}

int main(void)
{
    sweep_cases();
    consist_cases();
    curve_and_end_cases();
    integration_cases();
    puts("PASS: all five walking hitboxes, coupler overlap, moving and rotated bodies, vertical clearance, stale/inactive scope, mounted render-gap recovery, and native instruction replay.");
}
