#include <assert.h>
#include <math.h>
#include <stdio.h>
#include "train_caboose.c"

static unsigned button;
static _Alignas(float) uint8_t player[0x1020];

void train_loop_pose(uint32_t phase, unsigned car, LoopPose *out)
{
    assert(car == 4);
    float yaw = (phase & 1) ? .17f : .13f;
    float pitch = (phase & 1) ? -.027f : -.02f;
    float sy = sinf(yaw*.5f), cy = cosf(yaw*.5f);
    float sx = sinf(pitch*.5f), cx = cosf(pitch*.5f);
    *out = (LoopPose){.rotation = {sx*cy, cx*sy, -sx*sy, cx*cy}};
}

static FootPosition move(CabooseWalker *walker, const CabinPose *basis, const RailPose *pose,
                         FootPosition from, FootPosition to, int parked)
{
    FootPosition start = world_point(basis, from), end = world_point(basis, to);
    train_caboose_walk(walker, player, &start, &end, pose, pose, 0, 0, parked, button);
    return local_point(basis, end);
}

static int close_to(float a, float b) { return fabsf(a-b) < .0001f; }

int main(void)
{
    RailPose rail = {.x=12, .y=6, .z=-25, .forward_z=1};
    CabinPose cabin = cabin_pose(&rail, 0);
    CabooseWalker walker = {0};
    FootPosition outside = {2.5f, -.74f, -2.60f};
    player[GROUNDED] = 1;
    button = 1;
    FootPosition p = move(&walker, &cabin, &rail, outside, outside, 0);
    assert(close_to(p.x, outside.x) && !walker.supported);
    button = 0;
    move(&walker, &cabin, &rail, outside, outside, 1);
    button = 1;
    p = move(&walker, &cabin, &rail, outside, outside, 1);
    assert(close_to(p.x, 0) && close_to(p.y, WALK_Y) && close_to(p.z, -2.60f));
    assert(walker.supported && walker.entry_valid && player[GROUNDED]);

    button = 0;
    *(float *)(player + VERTICAL_VELOCITY) = -2;
    p = move(&walker, &cabin, &rail, p, (FootPosition){0,1.17f,-1.85f}, 1);
    assert(close_to(p.z,-1.85f) && close_to(p.y,WALK_Y));
    assert(player[GROUNDED] && !*(float *)(player + VERTICAL_VELOCITY));
    p = move(&walker,&cabin,&rail,p,(FootPosition){0,1.23f,1.82f},1);
    assert(close_to(p.z,1.82f) && close_to(p.y,WALK_Y));
    p = move(&walker,&cabin,&rail,p,(FootPosition){1.8f,1.23f,1.82f},1);
    assert(p.x > .5f && p.x < .82f && close_to(p.y,WALK_Y));

    p = move(&walker,&cabin,&rail,(FootPosition){0,WALK_Y,0},(FootPosition){0,1.84f,0},1);
    assert(close_to(p.y, ROOF_INNER-PASSENGER_HEIGHT));
    p = move(&walker,&cabin,&rail,(FootPosition){0,WALK_Y,1},(FootPosition){1.1f,WALK_Y,1},1);
    assert(p.x > .1f && p.x < .19f);
    p = move(&walker,&cabin,&rail,(FootPosition){0,WALK_Y,1.8f},(FootPosition){0,WALK_Y,2.60f},1);
    assert(close_to(p.z,2.60f));
    p = move(&walker,&cabin,&rail,p,(FootPosition){0,WALK_Y,3.20f},1);
    assert(p.z > 2.6f && p.z < 2.70f);

    /* The angled leaves block their occupied half of each deck, while the
       throat and the opposite side stairs stay in bounds. */
    FootPosition front = {0,WALK_Y,2.60f}, rear = {0,WALK_Y,-2.60f};
    p = move(&walker,&cabin,&rail,front,(FootPosition){-.8f,WALK_Y,2.60f},1);
    assert(p.x < -.06f && p.x > -.32f && close_to(p.z,front.z));
    p = move(&walker,&cabin,&rail,rear,(FootPosition){.8f,WALK_Y,-2.60f},1);
    assert(p.x > .06f && p.x < .50f && close_to(p.z,rear.z));
    p = move(&walker,&cabin,&rail,front,(FootPosition){1.10f,WALK_Y,2.60f},1);
    assert(close_to(p.x,1.10f) && close_to(p.y,WALK_Y));
    p = move(&walker,&cabin,&rail,rear,(FootPosition){-1.10f,WALK_Y,-2.60f},1);
    assert(close_to(p.x,-1.10f) && close_to(p.y,WALK_Y));
    p = move(&walker,&cabin,&rail,(FootPosition){-.075f,WALK_Y,2.58f},
             (FootPosition){-.075f,WALK_Y,1.78f},1);
    assert(close_to(p.x,-.075f) && close_to(p.z,1.78f));
    p = move(&walker,&cabin,&rail,(FootPosition){.075f,WALK_Y,-2.58f},
             (FootPosition){.075f,WALK_Y,-1.78f},1);
    assert(close_to(p.x,.075f) && close_to(p.z,-1.78f));

    p = move(&walker,&cabin,&rail,(FootPosition){0,WALK_Y,-1.75f},(FootPosition){0,1.20f,-2.60f},1);
    assert(close_to(p.z,-2.60f) && walker.supported);
    button = 1;
    p = move(&walker,&cabin,&rail,p,p,1);
    assert(close_to(p.x,outside.x) && close_to(p.y,outside.y) && close_to(p.z,outside.z));
    assert(!walker.supported && !walker.entry_valid);

    const uint32_t old_phase = TRAIN_PERIMETER_BITS, phase = TRAIN_PERIMETER_BITS | 1;
    RailPose moved = {.x=12.12f,.y=6.03f,.z=-24.56f,.forward_z=1};
    CabinPose first = cabin_pose(&rail, old_phase), next = cabin_pose(&moved, phase);
    FootPosition original = world_point(&first, (FootPosition){0,WALK_Y,-.3f});
    FootPosition target = {.x=original.x, .y=original.y-.03f, .z=original.z+.09f};
    button = 0;
    walker.supported = 1;
    assert(train_caboose_walk(&walker,player,&original,&target,&rail,&moved,old_phase,phase,0,button));
    p = local_point(&next, target);
    assert(p.z > -.23f && p.z < -.20f && close_to(p.y,WALK_Y));
    assert(walker.supported && player[GROUNDED]);
    puts("PASS: parked rear-step access/escape, both doorways, floor, furniture and walls, and on-foot movement on a translated/rotated/graded caboose");
}
