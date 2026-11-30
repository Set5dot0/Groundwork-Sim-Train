#include <assert.h>
#include <math.h>
#include <stdio.h>
#include "train_ride.c"

static unsigned button_state;

unsigned train_ride_button(void) { return button_state; }

static int nearly(float a, float b) { return fabsf(a - b) < 0.001f; }

int main(void)
{
    WalkingPlayer p = {.x=4.5f, .feet_y=0.12f, .z=-3.0f,
                       .heading=0.25f, .camera_yaw=0.5f,
                       .camera_pitch=-0.3f, .vertical_velocity=0.2f,
                       .on_foot=1, .grounded=1};
    float straight[5]={3.125f,0.3f,0.0f,1.0f,0.0f};
    button_state=1;
    assert(train_ride_player(&p, straight, 0)==0);
    assert(train_ride_player(&p, straight, 1)==0); /* Held when world becomes active. */
    button_state=0;
    assert(train_ride_player(&p, straight, 1)==0);
    button_state=1;
    assert(train_ride_player(&p, straight, 1)==1);
    assert(__atomic_load_n(&train_has_rider, __ATOMIC_ACQUIRE)==1);
    assert(nearly(p.x,4.5f) && nearly(p.z,0.0f) && nearly(p.feet_y,3.92f));
    assert(!p.vertical_velocity && p.grounded && nearly(p.camera_pitch,-0.3f));
    float turned[5]={10.0f,0.8f,20.0f,0.0f,1.0f};
    assert(train_ride_player(&p, turned, 1)==1);
    assert(nearly(p.x,10.0f) && nearly(p.z,21.375f));
    button_state=2;
    assert(train_ride_player(&p, turned, 1)==1);
    button_state=1;
    assert(train_ride_player(&p, turned, 1)==1);
    assert(nearly(p.x,10.0f) && nearly(p.feet_y,4.42f));
    button_state=0;
    assert(train_ride_player(&p, turned, 1)==1);
    button_state=1;
    assert(train_ride_player(&p, turned, 1)==1);
    assert(__atomic_load_n(&train_has_rider, __ATOMIC_ACQUIRE)==0);
    assert(nearly(p.x,12.6f) && nearly(p.z,21.375f) && nearly(p.feet_y,0.62f));
    assert(train_ride_player(&p, turned, 1)==0);

    p = (WalkingPlayer){.x=4.5f, .feet_y=0.12f, .z=-3.0f, .on_foot=1, .grounded=1};
    button_state=0;
    assert(train_ride_player(&p, straight, 1)==0);
    button_state=1;
    assert(train_ride_player(&p, straight, 1)==1);
    assert(__atomic_load_n(&train_has_rider, __ATOMIC_ACQUIRE)==1);
    assert(train_ride_player(&p, NULL, 0)==0);
    assert(__atomic_load_n(&train_has_rider, __ATOMIC_ACQUIRE)==0);

    /* Airborne, far side, another simulation and inactive map do not board. */
    for (int j=0; j<3; j++) {
        WalkingPlayer q = {.x=3.125f, .feet_y=0.12f, .z= j==1 ? 8.0f : -3.0f,
                           .on_foot=j==2 ? 0 : 1, .grounded=j!=0};
        button_state=0;
        assert(train_ride_player(&q, straight,1)==0);
        assert(__atomic_load_n(&train_has_rider, __ATOMIC_ACQUIRE)==0);
        button_state=1;
        assert(train_ride_player(&q, straight,1)==0);
        assert(nearly(q.feet_y,0.12f));
        train_ride_player(&q, NULL,0);
    }
    puts("PASS: ride geometry on straights and curves, F7 edge, focus loss, trackside exit, and inactive, far, airborne and vehicle gating");
}
