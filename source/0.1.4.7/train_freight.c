#include "train_freight.h"
#include "train_freight_animation_data.h"
#include "train_loop.h"

#define HIDDEN __attribute__((visibility("hidden")))
#define MSABI __attribute__((ms_abi))
#define FREIGHT_PART_ORDINAL ((FREIGHT_PART_FIRST - TRAIN_SCALE_FIRST) / TRAIN_SCALE_STEP)
#define FREIGHT_STEAM_ORDINAL ((FREIGHT_STEAM_FIRST - TRAIN_SCALE_FIRST) / TRAIN_SCALE_STEP)
#define PUFF_LIFE 7600000u

/* 2*pi*radius*old perimeter scale, rounded to physical micrometres. */
static const uint32_t circumference_um[] = {4667351, 3502193, 3503873, 3505553, 3507232};
static const unsigned part_cars[] = {0,0,0,0,0,0,0,0,0,1,1,2,2,3,3,4,4};

_Static_assert(FREIGHT_ANIMATION_PART_COUNT == sizeof(part_cars) / sizeof(*part_cars),
               "mechanical marker order must match the published clip table");
_Static_assert(FREIGHT_PART_FIRST + (FREIGHT_ANIMATION_PART_COUNT - 1) * TRAIN_SCALE_STEP ==
               FREIGHT_PART_LAST, "the authored motion marker range must match the installed clips");

typedef struct {
    uint64_t born;
    float center[3];
    float strength;
} SteamPuff;

static struct {
    uint32_t sequence, active, phase, chuffs;
    int64_t distance;
    uint64_t last_emission;
    unsigned next_puff;
    SteamPuff puffs[FREIGHT_STEAM_COUNT];
} motion;

extern uint64_t train_clock(void) HIDDEN;

static float physical_scale(unsigned car)
{
    union { uint32_t bits; float value; } scale = {
        .bits = PERIMETER_SCALE_FIRST + car * TRAIN_SCALE_STEP,
    };
    return scale.value;
}

static uint32_t cycle_position(int64_t distance, uint32_t circumference)
{
    int64_t position = distance % (int64_t)circumference;
    if (position < 0) position += circumference;
    return (uint32_t)position;
}

static unsigned driver_quarter(int64_t distance)
{
    /* The source crank pins are quartered at 135 and 225 degrees. Align
       the four exhaust beats with alternate piston reversals. */
    return cycle_position(distance + circumference_um[0] / 8, circumference_um[0]) *
           4 / circumference_um[0];
}

static void rotate_vector(const float q[4], float vector[3])
{
    float cross[3] = {
        2 * (q[1] * vector[2] - q[2] * vector[1]),
        2 * (q[2] * vector[0] - q[0] * vector[2]),
        2 * (q[0] * vector[1] - q[1] * vector[0]),
    };
    vector[0] += q[3] * cross[0] + q[1] * cross[2] - q[2] * cross[1];
    vector[1] += q[3] * cross[1] + q[2] * cross[0] - q[0] * cross[2];
    vector[2] += q[3] * cross[2] + q[0] * cross[1] - q[1] * cross[0];
}

static void multiply_rotation(const float a[4], const float b[4], float out[4])
{
    out[0] = a[3]*b[0] + a[0]*b[3] + a[1]*b[2] - a[2]*b[1];
    out[1] = a[3]*b[1] - a[0]*b[2] + a[1]*b[3] + a[2]*b[0];
    out[2] = a[3]*b[2] + a[0]*b[1] - a[1]*b[0] + a[2]*b[3];
    out[3] = a[3]*b[3] - a[0]*b[0] - a[1]*b[1] - a[2]*b[2];
}

void train_freight_stack(uint32_t phase, float world[3])
{
    LoopPose engine;
    train_loop_pose(phase, 0, &engine);
    float scale = physical_scale(0);
    float stack[3] = {0, 4.09f * scale, 2.31f * scale};
    rotate_vector(engine.rotation, stack);
    world[0] = stack[0] + engine.x;
    world[1] = stack[1] + engine.y;
    world[2] = stack[2] + engine.z;
}

static void emit_puff(uint32_t phase, uint64_t now, float strength)
{
    float stack[3];
    train_freight_stack(phase, stack);
    SteamPuff *puff = &motion.puffs[motion.next_puff];
    for (unsigned i = 0; i < 3; ++i) __atomic_store(&puff->center[i], &stack[i], __ATOMIC_RELAXED);
    __atomic_store(&puff->strength, &strength, __ATOMIC_RELAXED);
    __atomic_store_n(&puff->born, now, __ATOMIC_RELAXED);
    motion.next_puff = (motion.next_puff + 1) % FREIGHT_STEAM_COUNT;
    motion.last_emission = now;
}

/* The existing drive lock guarantees one producer. Parts and camera read the
   same position and wheel distance with a sequence-checked snapshot. */
void train_freight_step(uint32_t phase, int32_t step_um, float speed)
{
    unsigned enabled = (phase & TRAIN_ROUTE_MASK) == TRAIN_PERIMETER_BITS &&
                       __atomic_load_n(&train_freight_requested, __ATOMIC_ACQUIRE);
    unsigned was_active = __atomic_load_n(&motion.active, __ATOMIC_RELAXED);
    if (!enabled && !was_active) return;

    __atomic_add_fetch(&motion.sequence, 1, __ATOMIC_ACQ_REL);
    __atomic_store_n(&motion.active, enabled, __ATOMIC_RELAXED);
    __atomic_store_n(&motion.phase, phase, __ATOMIC_RELAXED);
    if (enabled) {
        uint64_t now = train_clock();
        int64_t distance = __atomic_load_n(&motion.distance, __ATOMIC_RELAXED);
        if (!was_active) {
            distance = 0;
            step_um = 0;
            motion.last_emission = now;
        }
        __atomic_store_n(&motion.distance, distance + step_um, __ATOMIC_RELAXED);
        float magnitude = speed < 0 ? -speed : speed;
        if (magnitude >= .055f && driver_quarter(distance) != driver_quarter(distance + step_um)) {
            __atomic_add_fetch(&motion.chuffs, 1, __ATOMIC_RELAXED);
            emit_puff(phase, now, .75f + magnitude * .04f);
        } else if (magnitude < .055f && now >= motion.last_emission &&
                   now - motion.last_emission >= 18500000u) {
            emit_puff(phase, now, .43f);
        }
    } else {
        for (unsigned i = 0; i < FREIGHT_STEAM_COUNT; ++i)
            __atomic_store_n(&motion.puffs[i].born, 0, __ATOMIC_RELAXED);
        motion.next_puff = 0;
    }
    __atomic_add_fetch(&motion.sequence, 1, __ATOMIC_RELEASE);
}

int train_freight_chuffs(uint32_t phase, uint32_t *serial)
{
    uint32_t sequence = __atomic_load_n(&motion.sequence, __ATOMIC_ACQUIRE);
    if ((sequence & 1) || !__atomic_load_n(&motion.active, __ATOMIC_RELAXED) ||
        phase != __atomic_load_n(&motion.phase, __ATOMIC_RELAXED)) return 0;
    *serial = __atomic_load_n(&motion.chuffs, __ATOMIC_RELAXED);
    return sequence == __atomic_load_n(&motion.sequence, __ATOMIC_ACQUIRE);
}

static void apply_mechanical(float *transform, uint32_t phase, int64_t distance, unsigned part)
{
    unsigned car = part_cars[part];
    uint32_t circumference = circumference_um[car];
    uint32_t coordinate = cycle_position(distance, circumference) * (FREIGHT_ANIMATION_FRAME_COUNT - 1);
    unsigned frame = coordinate / circumference;
    float fraction = (float)(coordinate % circumference) / circumference;
    const float *from = freight_animation_frames[part][frame];
    const float *to = from + 7;

    LoopPose body;
    train_loop_pose(phase, car, &body);
    float translation[3];
    for (unsigned i = 0; i < 3; ++i) translation[i] = (from[i] + fraction * (to[i] - from[i])) * physical_scale(car);
    rotate_vector(body.rotation, translation);
    transform[4] = body.x + translation[0];
    transform[5] = body.y + translation[1];
    transform[6] = body.z + translation[2];

    float dot = 0;
    for (unsigned i = 3; i < 7; ++i) dot += from[i] * to[i];
    float rotation[4], length_squared = 0;
    for (unsigned i = 0; i < 4; ++i) {
        float start = from[3 + i], end = dot < 0 ? -to[3 + i] : to[3 + i];
        rotation[i] = start + fraction * (end - start);
        length_squared += rotation[i] * rotation[i];
    }
    if (!(length_squared > .5f)) return;
    float length = __builtin_sqrtf(length_squared);
    for (unsigned i = 0; i < 4; ++i) rotation[i] /= length;
    multiply_rotation(body.rotation, rotation, transform);
}

static void apply_steam(float *transform, const SteamPuff *puff, unsigned slot)
{
    uint64_t now = train_clock();
    if (!puff->born || now < puff->born || now - puff->born >= PUFF_LIFE) {
        transform[5] = -128;
        return;
    }
    float age = (float)(now - puff->born) / PUFF_LIFE;
    float drift = slot & 1 ? .24f : -.24f;
    float radius = (.21f + age * .63f) * puff->strength;
    if (age > .65f) radius *= (1.0f - age) / .35f;
    transform[0] = transform[1] = transform[2] = 0;
    transform[3] = 1;
    transform[4] = puff->center[0] + age * age * drift;
    transform[5] = puff->center[1] + age * (1.05f + puff->strength * 1.05f);
    transform[6] = puff->center[2] - age * age * .24f;
    transform[7] = radius;
    transform[8] = radius;
    /* Scale Z identifies the authored prop and remains bit-for-bit intact. */
}

MSABI void train_apply_freight_part(float *transform, unsigned ordinal)
{
    uint32_t sequence = __atomic_load_n(&motion.sequence, __ATOMIC_ACQUIRE);
    if ((sequence & 1) || !__atomic_load_n(&motion.active, __ATOMIC_RELAXED)) return;
    uint32_t phase = __atomic_load_n(&motion.phase, __ATOMIC_RELAXED);
    if (ordinal >= FREIGHT_STEAM_ORDINAL) {
        unsigned slot = ordinal - FREIGHT_STEAM_ORDINAL;
        if (slot >= FREIGHT_STEAM_COUNT) return;
        const SteamPuff *source = &motion.puffs[slot];
        SteamPuff puff;
        puff.born = __atomic_load_n(&source->born, __ATOMIC_RELAXED);
        for (unsigned i = 0; i < 3; ++i) __atomic_load(&source->center[i], &puff.center[i], __ATOMIC_RELAXED);
        __atomic_load(&source->strength, &puff.strength, __ATOMIC_RELAXED);
        if (sequence == __atomic_load_n(&motion.sequence, __ATOMIC_ACQUIRE)) apply_steam(transform, &puff, slot);
        return;
    }
    unsigned part = ordinal - FREIGHT_PART_ORDINAL;
    int64_t distance = __atomic_load_n(&motion.distance, __ATOMIC_RELAXED);
    if (part < FREIGHT_ANIMATION_PART_COUNT && sequence == __atomic_load_n(&motion.sequence, __ATOMIC_ACQUIRE))
        apply_mechanical(transform, phase, distance, part);
}
