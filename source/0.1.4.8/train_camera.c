#include <stdint.h>
#include "train_geometry.h"
#include "train_sound.h"
#include "train_loop.h"
#define MSABI __attribute__((ms_abi))
#define HIDDEN __attribute__((visibility("hidden")))

extern uint64_t train_clock(void) HIDDEN;
extern MSABI uint32_t train_drive_tick(uint64_t) HIDDEN;
extern void train_get_pose(uint32_t,RailPose*) HIDDEN;
extern int train_ride_camera_state(void*,uint32_t*,float*) HIDDEN;
extern const float train_samples[129][4] HIDDEN;
extern uint64_t train_last_active HIDDEN;
extern uint32_t train_has_rider HIDDEN;
extern uint32_t train_published_phase HIDDEN;

/* Camera callbacks run inside the native camera system's mutable query.
   Only scalar state survives a callback; no component pointer is retained. */
static struct {
    void *simulation;
    float native_anchor[3],base_y;
    uint32_t reference_phase,phase;
    unsigned valid;
} frame;
HIDDEN uint64_t train_camera_frame_time;
HIDDEN uint64_t train_camera_frames;

static void rail_quaternion(uint32_t phase,float *y,float *w)
{
    unsigned i=phase/2500000;
    float f=(float)(phase%2500000)/2500000.0f;
    if(i>=128){i=127;f=1;}
    *y=train_samples[i][2]+f*(train_samples[i+1][2]-train_samples[i][2]);
    *w=train_samples[i][3]+f*(train_samples[i+1][3]-train_samples[i][3]);
    float length = __builtin_sqrtf((*y) * (*y) + (*w) * (*w));
    *y /= length;
    *w /= length;
}

void train_camera_begin(void *simulation,const float native_anchor[3])
{
    frame.valid=0;
    for (int i = 0; i < 3; ++i) frame.native_anchor[i] = native_anchor[i];
    uint64_t now=train_clock();
    uint64_t seen=__atomic_load_n(&train_last_active,__ATOMIC_ACQUIRE);
    if(!seen||now<seen||now-seen>3000000||
       !train_ride_camera_state(simulation,&frame.reference_phase,&frame.base_y)) {
        __atomic_store_n(&train_camera_frame_time,0,__ATOMIC_RELEASE);
        return;
    }
    frame.simulation=simulation;
    frame.phase=train_drive_tick(now);
    frame.valid=1;
    __atomic_store_n(&train_camera_frame_time,now,__ATOMIC_RELEASE);
    __atomic_fetch_add(&train_camera_frames,1,__ATOMIC_RELAXED);
}

/* Called by locomotive propagation. With an active mounted camera, that camera
   pass is the sole motion-clock producer. Other cars consume published phase. */
MSABI uint32_t train_camera_motion_phase(uint64_t now)
{
    uint64_t stamp=__atomic_load_n(&train_camera_frame_time,__ATOMIC_ACQUIRE);
    if(__atomic_load_n(&train_has_rider,__ATOMIC_ACQUIRE)&&stamp&&
       now>=stamp&&now-stamp<=2500000) {
        uint32_t phase = __atomic_load_n(&train_published_phase, __ATOMIC_ACQUIRE);
        unsigned route = __atomic_load_n(&train_route_requested, __ATOMIC_ACQUIRE);
        if ((phase & TRAIN_ROUTE_MASK) == train_route_tag(route)) return phase;
    }
    return train_drive_tick(now);
}

static void yaw_vector(float *x,float *z,float sine,float cosine)
{
    float original_x = *x;
    float original_z = *z;
    *x = cosine * original_x + sine * original_z;
    *z = cosine * original_z - sine * original_x;
}

static void multiply_rotation(const float a[4], const float b[4], float out[4])
{
    float value[4] = {
        a[3]*b[0] + a[0]*b[3] + a[1]*b[2] - a[2]*b[1],
        a[3]*b[1] - a[0]*b[2] + a[1]*b[3] + a[2]*b[0],
        a[3]*b[2] + a[0]*b[1] - a[1]*b[0] + a[2]*b[3],
        a[3]*b[3] - a[0]*b[0] - a[1]*b[1] - a[2]*b[2],
    };
    for (unsigned i = 0; i < 4; ++i) out[i] = value[i];
}

static void rotate_vector(const float q[4], float vector[3])
{
    float cross[3] = {
        2*(q[1]*vector[2] - q[2]*vector[1]),
        2*(q[2]*vector[0] - q[0]*vector[2]),
        2*(q[0]*vector[1] - q[1]*vector[0]),
    };
    vector[0] += q[3]*cross[0] + q[1]*cross[2] - q[2]*cross[1];
    vector[1] += q[3]*cross[1] + q[2]*cross[0] - q[0]*cross[2];
    vector[2] += q[3]*cross[2] + q[0]*cross[1] - q[1]*cross[0];
}

static void move_loop_camera(float local[12], float global[16])
{
    LoopPose car, reference;
    train_loop_pose(frame.phase, 0, &car);
    train_loop_pose(frame.reference_phase, 0, &reference);
    float y = reference.rotation[1], w = reference.rotation[3];
    float length = __builtin_sqrtf(y*y + w*w);
    float inverse_boarding_yaw[4] = {0, -y / length, 0, w / length};
    float rotation[4];
    multiply_rotation(car.rotation, inverse_boarding_yaw, rotation);

    const float scale = train_loop_model_scale(frame.phase) / TRAIN_MODEL_SCALE;
    float seat[3] = {-TRAIN_RIDE_SIDE * scale, TRAIN_RIDE_HEIGHT * scale,
                     TRAIN_RIDE_ALONG * scale};
    rotate_vector(car.rotation, seat);
    float offset[3] = {local[4] - frame.native_anchor[0], local[5] - frame.native_anchor[1],
                       local[6] - frame.native_anchor[2]};
    rotate_vector(rotation, offset);
    local[4] = car.x + seat[0] + offset[0];
    local[5] = car.y + seat[1] + offset[1];
    local[6] = car.z + seat[2] + offset[2];
    multiply_rotation(rotation, local, local);
    for (unsigned column = 0; column < 3; ++column)
        rotate_vector(rotation, global + 4 * column);
    for (unsigned i = 0; i < 3; ++i) global[12 + i] = local[4 + i];
}

void train_camera_finish(float local[12],float global[16],uint32_t *local_tick,
                         uint32_t *global_tick,uint32_t tick)
{
    uint32_t reference;
    float base_y;
    if(!frame.valid||!train_ride_camera_state(frame.simulation,&reference,&base_y)||
       reference!=frame.reference_phase||base_y!=frame.base_y ||
       ((frame.phase ^ reference) & TRAIN_ROUTE_MASK)) {
        train_sound_camera(global, frame.native_anchor[1], 0);
        return;
    }
    if (frame.phase & TRAIN_ROUTE_MASK) {
        move_loop_camera(local, global);
        *local_tick = tick;
        *global_tick = tick;
        train_sound_camera(global, base_y, 1);
        return;
    }
    RailPose pose;train_get_pose(frame.phase,&pose);
    float qy,qw,ry,rw;
    rail_quaternion(frame.phase,&qy,&qw);
    rail_quaternion(frame.reference_phase,&ry,&rw);
    float dy=qy*rw-qw*ry,dw=qw*rw+qy*ry;
    float sine=2*dy*dw,cosine=1-2*dy*dy;
    float offset[3];
    for(int i=0;i<3;++i)offset[i]=local[4+i]-frame.native_anchor[i];
    yaw_vector(&offset[0],&offset[2],sine,cosine);
    local[4]=pose.x+TRAIN_RIDE_ALONG*pose.forward_x-TRAIN_RIDE_SIDE*pose.forward_z+offset[0];
    local[5]=frame.base_y+TRAIN_RIDE_HEIGHT+offset[1];
    local[6]=pose.z+TRAIN_RIDE_ALONG*pose.forward_z+TRAIN_RIDE_SIDE*pose.forward_x+offset[2];
    float x=local[0],y=local[1],z=local[2],w=local[3];
    local[0]=dw*x+dy*z;local[1]=dw*y+dy*w;
    local[2]=dw*z-dy*x;local[3]=dw*w-dy*y;
    for(int column=0;column<3;++column)
        yaw_vector(&global[column*4],&global[column*4+2],sine,cosine);
    for(int i=0;i<3;++i)global[12+i]=local[4+i];
    *local_tick=tick;*global_tick=tick;
    train_sound_camera(global, base_y, 1);
}
