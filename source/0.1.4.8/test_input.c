#include "train_input.h"
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#define MSABI __attribute__((ms_abi))
uint32_t train_has_rider;
uint64_t train_rider_last_active;
uint64_t train_last_active;
static const void *rider_owner;
int train_ride_is_owner(const void *sim) {return train_has_rider && sim==rider_owner;}
static uint64_t now=10000000,tick;
static int focus=1;
static unsigned foreground_queries;
uint64_t train_clock(void){return now;}
static MSABI void *foreground(void){++foreground_queries;return focus?(void*)1:0;}
static MSABI uint32_t window_pid(void*w,uint32_t*p){(void)w;*p=123;return 1;}
static MSABI uint32_t own_pid(void){return 123;}
MSABI void *(*rail_foreground)(void)=foreground;
MSABI uint32_t (*rail_window_pid)(void*,uint32_t*)=window_pid;
MSABI uint32_t (*rail_own_pid)(void)=own_pid;
typedef struct {uintptr_t root;uint64_t height,length;} Tree;
static unsigned char frame[0x1220];
static uint64_t held[16],pressed[16],axes[24];
static void set(unsigned off,uint64_t*node,const unsigned char*keys,unsigned n){
 memset(node,0,128);*(uint16_t*)((char*)node+10)=n;memcpy((char*)node+12,keys,n);
 Tree tree={(uintptr_t)node,0,n};memcpy(frame+off,&tree,24);
}
static void map(const unsigned char*keys,const float*values,unsigned n){
 memset(axes,0,sizeof axes);*(uint16_t*)((char*)axes+54)=n;memcpy((char*)axes+56,keys,n);memcpy((char*)axes+8,values,4*n);
 Tree tree={(uintptr_t)axes,0,n};memcpy(frame+0x10c8,&tree,24);
}
static void capture(void*owner){*(uint64_t*)(frame+0x1078)=++tick;train_rider_last_active=now;train_native_input_capture(owner,frame);}
static void neutral(void*owner){memset(frame,0,sizeof frame);capture(owner);}
static void key(unsigned action){unsigned char k=action;set(0x1080,held,&k,1);set(0x1098,pressed,&k,1);}
int main(void){
 void*a=(void*)0x12345000,*b=(void*)0x56789000;float t,r,s;
 memset(frame,0xff,sizeof frame);capture(a);assert(foreground_queries==0&&train_native_input_frames==0);
 train_last_active=now;memset(frame,0,sizeof frame);key(75);capture(a);assert(train_read_interact(now)==1);
 neutral(a);
 neutral(a);assert(!train_read_vehicle_controls(now,&t,&r,&s));
 key(75);capture(a);assert(train_read_interact(now)==1);assert(!train_read_interact(now));
 train_native_input_capture(a,frame);assert(!train_read_interact(now));capture(a);assert(!train_read_interact(now));
 neutral(a);key(75);capture(a);now+=3000001;neutral(a);assert(!train_read_interact(now));
 rider_owner=a;train_has_rider=1;unsigned char keys[]={15,16,17,20};float vals[]={.35f,.4f,.2f};unsigned char aks[]={15,16,17};
 memset(frame,0,sizeof frame);set(0x1080,held,keys,4);unsigned char pk=20;set(0x1098,pressed,&pk,1);map(aks,vals,3);capture(a);
 assert(train_read_vehicle_controls(now,&t,&r,&s)&&t==.35f&&r==.4f&&s==.2f&&train_parking_press_count()==1);
 train_has_rider=0;assert(!train_read_vehicle_controls(now,&t,&r,&s)&&train_parking_press_count()==1);
 train_has_rider=1;
 assert(train_input_use_vehicle_context(a));assert(!train_input_use_vehicle_context(b));
 capture(a);assert(train_read_vehicle_controls(now,&t,&r,&s)&&train_parking_press_count()==1);
 neutral(a);key(20);capture(a);assert(train_read_vehicle_controls(now,&t,&r,&s)&&train_parking_press_count()==2);
 now += 45000000;neutral(a);key(15);capture(a);
 assert(train_input_use_vehicle_context(a)&&train_read_vehicle_controls(now,&t,&r,&s)&&t==1);
 train_last_active=now;
 neutral(a);key(75);capture(a);focus=0;assert(!train_read_interact(now));focus=1;neutral(a);assert(!train_read_interact(now));
 neutral(a);key(75);capture(a);neutral(b);assert(!train_read_interact(now));
 train_has_rider=0;neutral(b);key(20);capture(b);rider_owner=b;train_has_rider=1;assert(train_read_vehicle_controls(now,&t,&r,&s)&&train_parking_press_count()==2);
 /* Empty native trees can retain a nonzero dangling sentinel; length0 avoids it. */
 neutral(b);Tree empty={(uintptr_t)0x538074608,0,0};memcpy(frame+0x1098,&empty,24);capture(b);
 /* Positive analog0.0 is authoritative even when a pedal has a held bit. */
 unsigned char throttle=15;float zero=0;set(0x1080,held,&throttle,1);map(&throttle,&zero,1);capture(b);assert(train_read_vehicle_controls(now,&t,&r,&s)&&t==0);
 /* Match native searches through both internal keys and child nodes. */
 uint64_t set_root[16]={0},set_left[16]={0},set_right[16]={0};
 *(uint16_t*)((char*)set_root+10)=1;*((char*)set_root+12)=16;
 *(uint16_t*)((char*)set_left+10)=1;*((char*)set_left+12)=15;
 *(uint16_t*)((char*)set_right+10)=1;*((char*)set_right+12)=17;
 set_root[3]=(uintptr_t)set_left;set_root[4]=(uintptr_t)set_right;
 Tree nested_set={(uintptr_t)set_root,1,3};memcpy(frame+0x1080,&nested_set,24);
 uint64_t map_root[24]={0},map_left[24]={0},map_right[24]={0};
 *(uint16_t*)((char*)map_root+54)=1;*((char*)map_root+56)=16;*(float*)((char*)map_root+8)=.4f;
 *(uint16_t*)((char*)map_left+54)=1;*((char*)map_left+56)=15;*(float*)((char*)map_left+8)=.35f;
 *(uint16_t*)((char*)map_right+54)=1;*((char*)map_right+56)=17;*(float*)((char*)map_right+8)=.2f;
 map_root[9]=(uintptr_t)map_left;map_root[10]=(uintptr_t)map_right;
 Tree nested_map={(uintptr_t)map_root,1,3};memcpy(frame+0x10c8,&nested_map,24);capture(b);
 assert(train_read_vehicle_controls(now,&t,&r,&s)&&t==.35f&&r==.4f&&s==.2f);
 /* Native foot actions remain mapped fallbacks before the first mounted context sample. */
 memset(frame,0,sizeof frame);unsigned char foot[]={69,70,74};set(0x1080,held,foot,3);capture(b);assert(train_read_vehicle_controls(now,&t,&r,&s)&&t==1&&r==1&&s==1);
 now+=3000001;assert(!train_read_vehicle_controls(now,&t,&r,&s));assert(!train_input_use_vehicle_context(b));
 puts("PASS native tree input: scoped first-active-frame E, analog+held magnitude, native foot fallback, one-shot E, rider-only park, stale/focus/world expiration");
}
