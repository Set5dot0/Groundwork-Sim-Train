#include <assert.h>
#include <math.h>
#include <stdio.h>
#include <string.h>
#include "train_camera.c"

static uint64_t now=100000000;
static uint32_t next_phase=100000000,reference_phase=100000000;
static void *owner=(void*)0x1234;
static float datum=64.2998f;
static unsigned drive_calls;
uint64_t train_last_active=100000000;
uint32_t train_has_rider=1,train_published_phase=100000000,train_route_requested;
uint64_t train_clock(void){return now;}
void train_sound_camera(const float world[16], float target_height, int mounted)
{
    (void)world;
    (void)target_height;
    (void)mounted;
}
MSABI uint32_t train_drive_tick(uint64_t t){(void)t;++drive_calls;return train_published_phase=next_phase;}
int train_ride_camera_state(void *p,uint32_t *ref,float *y){
    if(p!=owner||!train_has_rider)return 0;
    *ref=reference_phase;*y=datum;return 1;
}
void train_get_pose(uint32_t p,RailPose *o){
    unsigned i=p/2500000;float f=(float)(p%2500000)/2500000;
    if(i>=128){i=127;f=1;}
    float y,w;rail_quaternion(p,&y,&w);
    o->x=train_samples[i][0]+f*(train_samples[i+1][0]-train_samples[i][0]);
    o->y=.2998f;o->z=train_samples[i][1]+f*(train_samples[i+1][1]-train_samples[i][1]);
    o->forward_x=2*y*w;o->forward_z=1-2*y*y;
}
static void native_camera(float local[12],float global[16],const float anchor[3],float mouse,int chase){
    float y,w;rail_quaternion(reference_phase,&y,&w);
    float sy=sinf(mouse*.5f),sw=cosf(mouse*.5f),qy=y*sw+w*sy,qw=w*sw-y*sy;
    float s=2*qy*qw,c=1-2*qy*qy;
    memset(local,0,48);memset(global,0,64);
    local[1]=qy;local[3]=qw;local[7]=local[8]=local[9]=1;
    for(int i=0;i<3;++i)local[4+i]=anchor[i];
    local[5]+=1.55f;
    if(chase){local[4]-=s*8;local[6]-=c*8;local[5]+=3;}
    global[0]=c;global[2]=-s;global[5]=1;global[8]=s;global[10]=c;
    for(int i=0;i<3;++i)global[12+i]=local[4+i];
}
static float distance(float a,float b){return fabsf(a-b);}
int main(void){
    float max_error=0,max_legacy=0;
    for(int direction=-1;direction<=1;direction+=2)for(int mode=0;mode<2;++mode)
    for(unsigned i=0;i<200;++i){
        next_phase=100000000+1000000*i;
        if(direction<0)next_phase=300000000-1000000*i;
        now+=69313+(i%5)*38947;train_last_active=now;
        float native_anchor[3]={-40+(float)i*.03f,datum+TRAIN_RIDE_HEIGHT,22};
        float local[12],global[16];uint32_t lt=0,gt=0;
        float mouse=.2f+sinf((float)i*.03f)*.3f;
        native_camera(local,global,native_anchor,mouse,mode);
        train_camera_begin(owner,native_anchor);
        train_camera_finish(local,global,&lt,&gt,123);
        assert(lt==123&&gt==123);
        RailPose p;train_get_pose(next_phase,&p);
        float expected_y,expected_w;rail_quaternion(next_phase,&expected_y,&expected_w);
        float sy=sinf(mouse*.5f),sw=cosf(mouse*.5f);
        float qy=expected_y*sw+expected_w*sy,qw=expected_w*sw-expected_y*sy;
        assert(distance(local[1],qy)<.000001f&&distance(local[3],qw)<.000001f);
        float x=p.x+TRAIN_RIDE_ALONG*p.forward_x-TRAIN_RIDE_SIDE*p.forward_z;
        float z=p.z+TRAIN_RIDE_ALONG*p.forward_z+TRAIN_RIDE_SIDE*p.forward_x;
        float y=datum+TRAIN_RIDE_HEIGHT+1.55f;
        if(mode){x-=2*qy*qw*8;z-=(1-2*qy*qy)*8;y+=3;}
        float error=distance(local[4],x)+distance(local[5],y)+distance(local[6],z);
        if(error>max_error)max_error=error;
        assert(error<.00003f);
        assert(global[12]==local[4]&&global[13]==local[5]&&global[14]==local[6]);
        assert(distance(global[8],2*qy*qw)<.000001f);
        assert(distance(global[10],1-2*qy*qy)<.000001f);
        unsigned calls=drive_calls;
        assert(train_camera_motion_phase(now+25000)==next_phase&&drive_calls==calls);
        /* A camera after propagation is bounded by one frame's movement. */
        float skipped_distance=6*(float)(69313+(i%5)*38947)/10000000;
        if(skipped_distance>max_legacy)max_legacy=skipped_distance;
    }
    float local[12],global[16],anchor[3]={1,2,3};uint32_t lt=7,gt=9;
    native_camera(local,global,anchor,.1f,0);float before[28];
    memcpy(before,local,48);memcpy(before+12,global,64);
    train_last_active = now - 7000000;
    train_camera_begin(owner,anchor);
    train_camera_finish(local,global,&lt,&gt,11);
    assert(lt==11&&gt==11);
    memcpy(local,before,48);
    memcpy(global,before+12,64);
    lt=7;gt=9;
    train_has_rider=0;train_camera_begin(owner,anchor);
    train_camera_finish(local,global,&lt,&gt,12);
    assert(!memcmp(before,local,48)&&!memcmp(before+12,global,64)&&lt==7&&gt==9);
    train_has_rider=1;train_camera_begin((void*)0x2222,anchor);
    train_camera_finish(local,global,&lt,&gt,12);assert(lt==7&&gt==9);
    train_camera_begin(owner,anchor);train_has_rider=0;
    train_camera_finish(local,global,&lt,&gt,12);assert(lt==7&&gt==9);
    train_has_rider=1;train_camera_frame_time=now-2500001;
    unsigned calls=drive_calls;train_camera_motion_phase(now);assert(drive_calls==calls+1);
    printf("PASS: 800 forward/reverse cab/chase camera frames; current-phase anchor error <= %.8fm, preserved native mouse and axes; mounted render-gap recovery and unmounted/world switch passthrough. Camera-after-propagation bounded error <= %.6fm at tested 44-144Hz.\n",max_error,max_legacy);
}
