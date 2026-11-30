#include "train_input.h"
#include <stddef.h>

#define HIDDEN __attribute__((visibility("hidden")))
#define MSABI __attribute__((ms_abi))

static const uint64_t input_max_age = 3000000;  /* 0.3 seconds */
static const uint64_t train_max_age = 40000000; /* existing marked-train window */

extern uint64_t train_clock(void) HIDDEN;
extern uint32_t train_has_rider HIDDEN;
extern uint64_t train_last_active HIDDEN;
extern uint64_t train_rider_last_active HIDDEN;
extern MSABI void *(*rail_foreground)(void) HIDDEN;
extern MSABI uint32_t (*rail_window_pid)(void *, uint32_t *) HIDDEN;
extern MSABI uint32_t (*rail_own_pid)(void) HIDDEN;

enum GameAction {
    DRIVE_THROTTLE = 15, DRIVE_REVERSE = 16, DRIVE_BRAKE = 17,
    PARKING_BRAKE = 20, PLAYER_FORWARD = 69, PLAYER_BACKWARD = 70,
    PLAYER_JUMP = 74, ENTER_EXIT_VEHICLE = 75
};
enum InputFrameOffset {
    FRAME_TICK = 0x1078, FRAME_HELD = 0x1080,
    FRAME_PRESSED = 0x1098, FRAME_ANALOG = 0x10c8
};
typedef struct {
    uintptr_t root;
    uint64_t height;
    uint64_t length;
} NativeTree;

/* Native leaf allocations stop before children. Children are accessed only
   when the corresponding tree height is nonzero. */
typedef struct {
    uintptr_t parent;
    uint16_t parent_index;
    uint16_t count;
    uint8_t keys[11];
    uint8_t padding;
    uintptr_t children[12];
} NativeActionSetNode;
typedef struct {
    uintptr_t parent;
    float values[11];
    uint16_t parent_index;
    uint16_t count;
    uint8_t keys[11];
    uint8_t padding[5];
    uintptr_t children[12];
} NativeActionMapNode;
_Static_assert(offsetof(NativeActionSetNode, count) == 0x0a, "set count");
_Static_assert(offsetof(NativeActionSetNode, keys) == 0x0c, "set keys");
_Static_assert(offsetof(NativeActionSetNode, children) == 0x18, "set children");
_Static_assert(offsetof(NativeActionMapNode, values) == 0x08, "analog values");
_Static_assert(offsetof(NativeActionMapNode, count) == 0x36, "analog count");
_Static_assert(offsetof(NativeActionMapNode, keys) == 0x38, "analog keys");
_Static_assert(offsetof(NativeActionMapNode, children) == 0x48, "analog children");

typedef union {
    float value;
    uint32_t bits;
} FloatBits;
typedef struct {
    uint32_t writer_lock;
    uint32_t sequence;
    uint64_t captured_at;
    uint64_t last_frame_tick;
    uint32_t have_frame_tick;
    uint32_t throttle_bits;
    uint32_t reverse_bits;
    uint32_t brake_bits;
    uint32_t parking_presses;
    uint32_t parking_was_down;
    uint32_t interact_pending;
    uint32_t interact_was_down;
    uint64_t interact_pressed_at;
} InputSnapshot;
static InputSnapshot input;
HIDDEN uintptr_t train_native_input_owner;
HIDDEN uint64_t train_native_input_frames;

static int within_age(uint64_t now, uint64_t previous, uint64_t limit)
{
    return previous && now >= previous && now - previous <= limit;
}

static int marked_train_active(uint64_t now)
{
    uint64_t active = __atomic_load_n(&train_last_active, __ATOMIC_ACQUIRE);
    return within_age(now, active, train_max_age);
}

static int game_focused(void)
{
    uint32_t foreground_pid = 0;
    void *window = rail_foreground();
    return window && rail_window_pid(window, &foreground_pid) &&
           foreground_pid == rail_own_pid();
}

static int valid_tree(const NativeTree *tree)
{
    return tree->length && tree->length <= 256 && tree->height <= 8 && tree->root;
}

static int action_held(const NativeTree *tree, unsigned action)
{
    if (!valid_tree(tree))
        return 0;
    const NativeActionSetNode *node = (const void *)tree->root;
    for (uint64_t level = tree->height + 1; level; --level) {
        if (node->count > 11)
            return 0;
        unsigned index = 0;
        while (index < node->count && node->keys[index] < action)
            ++index;
        if (index < node->count && node->keys[index] == action)
            return 1;
        if (level == 1 || !node->children[index])
            return 0;
        node = (const void *)node->children[index];
    }
    return 0;
}

/* Presence is separate from magnitude. Neutral analog input remains
   authoritative when the same action also appears in the held set. */
static int action_analog(const NativeTree *tree, unsigned action, float *magnitude)
{
    *magnitude = 0;
    if (!valid_tree(tree))
        return 0;
    const NativeActionMapNode *node = (const void *)tree->root;
    for (uint64_t level = tree->height + 1; level; --level) {
        if (node->count > 11)
            return 0;
        unsigned index = 0;
        while (index < node->count && node->keys[index] < action)
            ++index;
        if (index < node->count && node->keys[index] == action) {
            FloatBits sample = {.value = node->values[index]};
            if ((sample.bits & 0x7fffffff) < 0x7f800000 && sample.value > 0)
                *magnitude = sample.value > 1 ? 1 : sample.value;
            return 1;
        }
        if (level == 1 || !node->children[index])
            return 0;
        node = (const void *)node->children[index];
    }
    return 0;
}

static float action_value(const NativeTree *held, const NativeTree *analog,
                          unsigned driving_action, unsigned walking_action)
{
    float magnitude;
    if (action_analog(analog, driving_action, &magnitude))
        return magnitude;
    if (action_held(held, driving_action))
        return 1;
    if (action_analog(analog, walking_action, &magnitude))
        return magnitude;
    return action_held(held, walking_action) ? 1 : 0;
}

static void clear_interact(void)
{
    __atomic_store_n(&input.interact_pending, 0, __ATOMIC_RELEASE);
    __atomic_store_n(&input.interact_pressed_at, 0, __ATOMIC_RELEASE);
}

static void invalidate_capture(void)
{
    __atomic_add_fetch(&input.sequence, 1, __ATOMIC_ACQ_REL);
    __atomic_store_n(&input.captured_at, 0, __ATOMIC_RELAXED);
    __atomic_store_n(&train_native_input_owner, 0, __ATOMIC_RELAXED);
    __atomic_add_fetch(&input.sequence, 1, __ATOMIC_RELEASE);
    input.have_frame_tick = 0;
    input.parking_was_down = 0;
    input.interact_was_down = 0;
    clear_interact();
}

/* Walking calls this before boarding/contact. Other maps take only a clock
   and marker check, with no focus query or native-tree dereference. The first
   marked frame is processed immediately, including a pending enter press. */
void train_native_input_capture(void *simulation, const void *frame)
{
    if (!simulation || !frame ||
        __atomic_exchange_n(&input.writer_lock, 1, __ATOMIC_ACQUIRE))
        return;
    uint64_t now = train_clock();
    if (!marked_train_active(now)) {
        invalidate_capture();
        __atomic_store_n(&input.writer_lock, 0, __ATOMIC_RELEASE);
        return;
    }

    const uint8_t *bytes = frame;
    const NativeTree *held = (const void *)(bytes + FRAME_HELD);
    const NativeTree *pressed = (const void *)(bytes + FRAME_PRESSED);
    const NativeTree *analog = (const void *)(bytes + FRAME_ANALOG);
    uint64_t frame_tick = *(const uint64_t *)(bytes + FRAME_TICK);
    uintptr_t previous_owner = __atomic_load_n(&train_native_input_owner, __ATOMIC_RELAXED);
    int rider_active = __atomic_load_n(&train_has_rider, __ATOMIC_ACQUIRE);
    int focused = game_focused();

    if (previous_owner != (uintptr_t)simulation) {
        input.have_frame_tick = 0;
        input.parking_was_down = 0;
        input.interact_was_down = 0;
        clear_interact();
        rider_active = 0;
    }
    FloatBits throttle = {.value = action_value(held, analog, DRIVE_THROTTLE, PLAYER_FORWARD)};
    FloatBits reverse = {.value = action_value(held, analog, DRIVE_REVERSE, PLAYER_BACKWARD)};
    FloatBits brake = {.value = action_value(held, analog, DRIVE_BRAKE, PLAYER_JUMP)};
    if (!focused)
        throttle.value = reverse.value = brake.value = 0;

    if (!input.have_frame_tick || input.last_frame_tick != frame_tick) {
        int enter_pressed = action_held(pressed, ENTER_EXIT_VEHICLE);
        if (focused && enter_pressed && !input.interact_was_down) {
            __atomic_store_n(&input.interact_pressed_at, now, __ATOMIC_RELAXED);
            __atomic_store_n(&input.interact_pending, 1, __ATOMIC_RELEASE);
        }
        input.interact_was_down = enter_pressed || action_held(held, ENTER_EXIT_VEHICLE);
        int park_pressed = action_held(pressed, PARKING_BRAKE);
        if (focused && rider_active && park_pressed && !input.parking_was_down)
            __atomic_add_fetch(&input.parking_presses, 1, __ATOMIC_RELEASE);
        input.parking_was_down = park_pressed || action_held(held, PARKING_BRAKE);
        input.last_frame_tick = frame_tick;
        input.have_frame_tick = 1;
    }
    uint64_t pressed_at = __atomic_load_n(&input.interact_pressed_at, __ATOMIC_ACQUIRE);
    if (!focused || !within_age(now, pressed_at, input_max_age))
        clear_interact();

    __atomic_add_fetch(&input.sequence, 1, __ATOMIC_ACQ_REL);
    __atomic_store_n(&train_native_input_owner, (uintptr_t)simulation, __ATOMIC_RELAXED);
    __atomic_store_n(&input.captured_at, now, __ATOMIC_RELAXED);
    __atomic_store_n(&input.throttle_bits, throttle.bits, __ATOMIC_RELAXED);
    __atomic_store_n(&input.reverse_bits, reverse.bits, __ATOMIC_RELAXED);
    __atomic_store_n(&input.brake_bits, brake.bits, __ATOMIC_RELAXED);
    __atomic_add_fetch(&input.sequence, 1, __ATOMIC_RELEASE);
    __atomic_add_fetch(&train_native_input_frames, 1, __ATOMIC_RELAXED);
    __atomic_store_n(&input.writer_lock, 0, __ATOMIC_RELEASE);
}

static int snapshot_fresh(uint64_t now)
{
    uint64_t captured_at = __atomic_load_n(&input.captured_at, __ATOMIC_ACQUIRE);
    return within_age(now, captured_at, input_max_age);
}

int train_input_use_vehicle_context(const void *simulation)
{
    if (!__atomic_load_n(&train_has_rider, __ATOMIC_ACQUIRE) ||
        __atomic_load_n(&train_native_input_owner, __ATOMIC_ACQUIRE) != (uintptr_t)simulation)
        return 0;
    uint64_t now = train_clock();
    uint64_t last_active = __atomic_load_n(&train_rider_last_active, __ATOMIC_ACQUIRE);
    return marked_train_active(now) && within_age(now, last_active, input_max_age) &&
           game_focused();
}

int train_read_vehicle_controls(uint64_t now, float *throttle, float *reverse,
                                float *service_brake, unsigned *park_presses)
{
    *throttle = *reverse = *service_brake = 0;
    *park_presses = __atomic_load_n(&input.parking_presses, __ATOMIC_ACQUIRE);
    if (!snapshot_fresh(now) || !__atomic_load_n(&train_has_rider, __ATOMIC_ACQUIRE) ||
        !game_focused())
        return 0;
    for (unsigned attempt = 0; attempt < 8; ++attempt) {
        unsigned before = __atomic_load_n(&input.sequence, __ATOMIC_ACQUIRE);
        if (before & 1)
            continue;
        FloatBits forward = {.bits = __atomic_load_n(&input.throttle_bits, __ATOMIC_RELAXED)};
        FloatBits backward = {.bits = __atomic_load_n(&input.reverse_bits, __ATOMIC_RELAXED)};
        FloatBits braking = {.bits = __atomic_load_n(&input.brake_bits, __ATOMIC_RELAXED)};
        if (before == __atomic_load_n(&input.sequence, __ATOMIC_ACQUIRE)) {
            *throttle = forward.value;
            *reverse = backward.value;
            *service_brake = braking.value;
            return 1;
        }
    }
    return 0;
}

unsigned train_read_interact(uint64_t now)
{
    uint64_t pressed_at = __atomic_load_n(&input.interact_pressed_at, __ATOMIC_ACQUIRE);
    if (!within_age(now, pressed_at, input_max_age) || !snapshot_fresh(now) ||
        !game_focused()) {
        clear_interact();
        return 0;
    }
    return __atomic_exchange_n(&input.interact_pending, 0, __ATOMIC_ACQ_REL);
}
