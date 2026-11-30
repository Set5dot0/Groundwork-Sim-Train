#include <assert.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>

typedef struct {
    float x, y, z, forward_x, forward_z;
} RailPose;
typedef struct {
    float x, y, z;
} FootPosition;
typedef struct {
    uint8_t padding[0x608];
    FootPosition position;
    uint8_t second_padding[0x624 - 0x614];
    uint8_t on_foot;
    uint8_t third_padding[0x5380 - 0x625];
    float native_velocity_x;
} FakeSimulation;

_Static_assert(offsetof(FakeSimulation, position) == 0x608, "player translation");
_Static_assert(offsetof(FakeSimulation, on_foot) == 0x624, "player mode");
_Static_assert(offsetof(FakeSimulation, native_velocity_x) == 0x5380, "native move speed");

int rail_contact(const FootPosition *, FootPosition *, const RailPose *, const RailPose *);
uint64_t test_begin(FakeSimulation *sim, void *input);
float test_end(FakeSimulation *sim);
extern uint64_t train_collision_hits;

uint32_t train_published_phase;
uint64_t train_last_active;
uint64_t train_rider_last_active;
static uint64_t now;
static float last_ride_y;
static int ride_clears;
static int is_riding;

uint64_t train_clock(void) { return now; }

void train_get_pose(uint32_t phase, RailPose *out)
{
    *out = (RailPose){ .x = phase * 0.01f, .y = 0.2998f, .forward_z = 1.0f };
}

int train_ride_player(void *simulation, const float pose[5], int active)
{
    assert(simulation);
    if (!active) {
        ++ride_clears;
        return 0;
    }
    last_ride_y = pose[1];
    return is_riding;
}

static void sweep_cases(void)
{
    RailPose a = {0, 0.3f, 0, 0, 1};
    RailPose b = a;
    FootPosition p = {-7, 0, 0}, q = {7, 0, 0};
    assert(rail_contact(&p, &q, &a, &b));
    assert(q.x > -1.83f && q.x < -1.80f && q.y == 0.0f);
    q = (FootPosition){7, 8, 0};
    p.y = 8;
    assert(!rail_contact(&p, &q, &a, &b));
    assert(q.x == 7 && q.y == 8);

    p = (FootPosition){2.05f, 0, 0};
    q = p;
    b.x = 1.0f;
    assert(rail_contact(&p, &q, &a, &b));
    assert(q.x > 2.8f && q.x < 2.83f && q.y == 0.0f);
    q = p;
    b.x = -1.0f;
    assert(!rail_contact(&p, &q, &a, &b));

    a.forward_x = b.forward_x = 1;
    a.forward_z = b.forward_z = 0;
    b.x = 0;
    p = (FootPosition){4, 0, -5};
    q = (FootPosition){4, 0, 0};
    assert(rail_contact(&p, &q, &a, &b));
    assert(q.z > -1.83f && q.z < -1.80f && q.x == 4 && q.y == 0.0f);

    p = (FootPosition){0, 0, 0};
    q = (FootPosition){0, 0, 6};
    assert(!rail_contact(&p, &q, &a, &b));
}

static void integration_cases(void)
{
    FakeSimulation sim = {.position={-5,64,0}, .on_foot=1, .native_velocity_x=23.0f};
    uint64_t input[0x628 / sizeof(uint64_t)] = {0};
    input[0x620 / sizeof(uint64_t)] = 0x918273645u;
    now = train_last_active = 10000000;
    assert(test_begin(&sim,input) == input[0x620 / sizeof(uint64_t)]);
    sim.position.x = 0;
    assert(test_end(&sim) == 23.0f);
    assert(sim.position.x < -1.8f && sim.position.y == 64 && last_ride_y == 64.2998f);
    assert(train_collision_hits == 1);

    now += 100000;
    train_last_active = now;
    sim.position = (FootPosition){-5,64,0};
    assert(test_begin(&sim,input) == input[0x620 / sizeof(uint64_t)]);
    sim.position.x = 0;
    is_riding = 1;
    assert(test_end(&sim) == 23.0f);
    assert(sim.position.x == 0 && train_collision_hits == 1);

    is_riding = 0;
    now += 2500001;
    sim.position.x = -5;
    int cleared = ride_clears;
    assert(test_begin(&sim,input) == input[0x620 / sizeof(uint64_t)]);
    sim.position.x = 0;
    assert(test_end(&sim) == 23.0f);
    assert(sim.position.x == 0 && ride_clears > cleared && train_collision_hits == 1);

    train_last_active = now;
    sim.on_foot = 0;
    assert(test_begin(&sim,input) == input[0x620 / sizeof(uint64_t)]);
    assert(test_end(&sim) == 23.0f);
    assert(sim.position.x == 0 && train_collision_hits == 1);
}

int main(void)
{
    sweep_cases();
    integration_cases();
    puts("PASS: rail collision sweep, rotated body, moving side, vertical clearance, stale/inactive scope, rider skip, and native instruction replay.");
}
