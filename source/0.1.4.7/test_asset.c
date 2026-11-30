#include <assert.h>
#include <pthread.h>
#include <stdatomic.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define MSABI __attribute__((ms_abi))
typedef struct {uint64_t cap;unsigned char *ptr;uint64_t len;} String;
extern MSABI void *train_asset(String *,const unsigned char *,unsigned,unsigned);
extern uint64_t train_asset_redirects;
extern uint64_t train_track_redirects;
static const char stock[]="models/map/megacity/megacity-vehicles-train-01.glb";
static const char *paths[]={"models/map/quarry/no17.glb","models/map/quarry/no17-tender.glb","models/map/quarry/no17-flatbed.glb","models/map/quarry/no17-hopper.glb","models/map/quarry/no17-caboose.glb","models/map/quarry/track.glb","models/map/quarry/main-loop.glb","models/map/quarry/main-bridges.glb"};
enum { asset_count = sizeof(paths) / sizeof(paths[0]) };
static _Atomic uint64_t calls;
static _Thread_local uint64_t capacity=96;
MSABI void *mock_stock(String *out,const void *record,unsigned a,unsigned b){
 assert(record&&a==7&&b==11);
 out->ptr=malloc(128);assert(out->ptr);memset(out->ptr,0x5a,128);memcpy(out->ptr,stock,sizeof(stock)-1);
 out->cap=capacity;out->len=sizeof(stock)-1;atomic_fetch_add(&calls,1);
 return (void*)(uintptr_t)UINT64_C(0x123456789abcdef0);
}
static void u32(unsigned char*p,unsigned off,uint32_t value){memcpy(p+off,&value,4);}
static void u64(unsigned char*p,unsigned off,uint64_t value){memcpy(p+off,&value,8);}
static void record(unsigned char*r,uint32_t marker,const char*id){
 memset(r,0,0x178);u64(r,0x30,(uintptr_t)id);u64(r,0x38,strlen(id));u32(r,0x14c,marker);
 /* Deliberately arbitrary positions: markers support a parked consist on a grade. */
 u32(r,0x130,0xc2a50000);u32(r,0x134,0x42a28000);u32(r,0x138,0x42350000);
}
static void check(unsigned char*r,const char*expected){
 String out;assert(train_asset(&out,r,7,11)==(void*)(uintptr_t)UINT64_C(0x123456789abcdef0));
 assert(out.cap==capacity&&out.len==strlen(expected)&&memcmp(out.ptr,expected,out.len)==0);
 for(unsigned i=96;i<128;i++)assert(out.ptr[i]==0x5a);free(out.ptr);
}
static void *stress(void*param){
 unsigned char r[0x178];unsigned seed=(uintptr_t)param;
 for(unsigned i=0;i<200;i++){unsigned v=(i+seed)%asset_count;record(r,0x3f804000+0x1000*v,"megacity-vehicles-train-01");check(r,paths[v]);}
 return 0;
}
int main(void){
 unsigned char r[0x178];
 for(unsigned i=0;i<asset_count;i++){record(r,0x3f804000+0x1000*i,"megacity-vehicles-train-01");check(r,paths[i]);}
 for(unsigned i=0;i<5;i++){record(r,0x3f80c000+0x1000*i,"megacity-vehicles-train-01");check(r,paths[i]);}
 for(unsigned i=0;i<5;i++){record(r,0x3f813000+0x1000*i,"megacity-vehicles-train-01");check(r,paths[i]);}
 for(unsigned i=0;i<5;i++){record(r,0x3f824000+0x1000*i,"megacity-vehicles-train-01");check(r,paths[i]);}
 for(unsigned i=0;i<4;i++){uint32_t bad[]={0x3f802000,0x3f804001,0x3f819000,0xffffffff};record(r,bad[i],"megacity-vehicles-train-01");check(r,stock);}
 record(r,0x3f804000,"megacity-vehicles-train-02");check(r,stock);
 record(r,0x3f804000,"some-other-model");check(r,stock);
 record(r,0x3f804000,"megacity-vehicles-train-01");capacity=25;check(r,stock);capacity=UINT64_C(0x8000000000000000);check(r,stock);capacity=96;
 assert(train_asset_redirects==asset_count+15&&train_track_redirects==2);
 pthread_t threads[8];for(uintptr_t i=0;i<8;i++)assert(!pthread_create(&threads[i],0,stress,(void*)i));for(unsigned i=0;i<8;i++)assert(!pthread_join(threads[i],0));
 assert(train_asset_redirects==1615+asset_count&&atomic_load(&calls)==1623+asset_count);
 puts("PASS: eight old model paths plus fifteen route aliases, arbitrary positions, invalid-marker/ID/capacity misses, native return/prologue, 1600 concurrent resolver calls");
}
