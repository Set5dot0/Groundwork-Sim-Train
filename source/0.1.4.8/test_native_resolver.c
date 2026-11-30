#define _GNU_SOURCE
#include <assert.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/syscall.h>
#include <ucontext.h>
#include <unistd.h>
#define MSABI __attribute__((ms_abi))
typedef struct {uint64_t cap;char *ptr;uint64_t len;} String;
static uint32_t u32(const void*p){uint32_t v;memcpy(&v,p,4);return v;}
static uint16_t u16(const void*p){uint16_t v;memcpy(&v,p,2);return v;}
static uint64_t u64(const void*p){uint64_t v;memcpy(&v,p,8);return v;}
static void qword(uintptr_t p,uintptr_t v){memcpy((void*)p,&v,8);}
static MSABI void* process_heap(void){return (void*)1;}
static MSABI void* alloc_(void*h,unsigned f,size_t n){(void)h;return f&8?calloc(1,n):malloc(n);}
static MSABI void* realloc_(void*h,unsigned f,void*p,size_t n){(void)h;(void)f;return realloc(p,n);}
static MSABI int free_(void*h,unsigned f,void*p){(void)h;(void)f;free(p);return 1;}
static MSABI void* memset_(void*p,int c,size_t n){return memset(p,c,n);}
static MSABI void* memcpy_(void*p,const void*q,size_t n){return memcpy(p,q,n);}
static MSABI void* memmove_(void*p,const void*q,size_t n){return memmove(p,q,n);}
static MSABI int memcmp_(const void*p,const void*q,size_t n){return memcmp(p,q,n);}
static MSABI size_t strlen_(const char*p){return strlen(p);}
static void crash(int s,siginfo_t*i,void*p){ucontext_t*u=p;fprintf(stderr,"signal%d at%p rip=%llx\n",s,i->si_addr,(unsigned long long)u->uc_mcontext.gregs[REG_RIP]);exit(1);}
static const char*paths[]={"models/map/quarry/no17.glb","models/map/quarry/no17-tender.glb","models/map/quarry/no17-flatbed.glb","models/map/quarry/no17-hopper.glb","models/map/quarry/no17-caboose.glb","models/map/quarry/track.glb","models/map/quarry/main-loop.glb","models/map/quarry/main-bridges.glb"};
static const unsigned tile_markers[]={13,14,20,29,37,63,64,127};
static const char*tiles[]={"models/map/quarry/mountain_track_01.glb","models/map/quarry/mountain_bridge_01.glb","models/map/quarry/mountain_track_02.glb","models/map/quarry/mountain_bridge_37.glb","models/map/quarry/perimeter_track_01.glb","models/map/quarry/perimeter_track_27.glb","models/map/quarry/perimeter_bridge_01.glb","models/map/quarry/perimeter_bridge_64.glb"};
static const unsigned consist_markers[]={8,15,32};
enum { asset_count = sizeof(paths) / sizeof(paths[0]) };
static const char*stock="models/map/megacity/megacity-vehicles-train-01.glb";
int main(int argc,char**argv){
 assert(argc==4);uintptr_t bias=strtoull(argv[3],0,0),base=UINT64_C(0x140000000)+bias;
 struct sigaction sa={.sa_sigaction=crash,.sa_flags=SA_SIGINFO};sigaction(SIGSEGV,&sa,0);sigaction(SIGILL,&sa,0);
 FILE*f=fopen(argv[1],"rb");assert(f);fseek(f,0,SEEK_END);long size=ftell(f);rewind(f);unsigned char*file=malloc(size);assert(fread(file,1,size,f)==(size_t)size);fclose(f);
 unsigned pe=u32(file+0x3c),ns=u16(file+pe+6),opt=pe+24,sh=opt+u16(file+pe+20);
 for(unsigned i=0;i<ns;i++){
  const unsigned char*s=file+sh+40*i;size_t vs=u32(s+8),raw=u32(s+16),n=((vs>raw?vs:raw)+4095)&~4095UL;
  uintptr_t address=base+u32(s+12);void*p=mmap((void*)address,n,7,MAP_PRIVATE|MAP_ANONYMOUS|MAP_FIXED_NOREPLACE,-1,0);assert(p==(void*)address);memcpy(p,file+u32(s+20),raw);
 }
 if(bias){
  uintptr_t reloc=base+u32(file+opt+112+5*8),end=reloc+u32(file+opt+112+5*8+4);
  while(reloc<end){uint32_t page=u32((void*)reloc),len=u32((void*)(reloc+4));assert(len>=8);for(unsigned off=8;off<len;off+=2){unsigned entry=u16((void*)(reloc+off));if(entry>>12==10){uintptr_t p=base+page+(entry&4095);qword(p,u64((void*)p)+bias);}else assert(entry>>12==0);}reloc+=len;}
 }
 qword(base+0x97f9c00,(uintptr_t)process_heap);qword(base+0x97f9be8,(uintptr_t)alloc_);qword(base+0x97f9b88,(uintptr_t)realloc_);qword(base+0x97f9bf8,(uintptr_t)free_);
 qword(base+0x97f9300,(uintptr_t)memcpy_);qword(base+0x97f9310,(uintptr_t)memcmp_);qword(base+0x97f9318,(uintptr_t)memset_);qword(base+0x97f9320,(uintptr_t)memmove_);qword(base+0x97f9660,(uintptr_t)strlen_);
 unsigned char*teb=calloc(1,4096),*tls=calloc(1,16384);void**slots=calloc(1024,8);slots[0]=tls;memcpy(teb+0x58,&slots,8);tls[0x420]=1;assert(syscall(SYS_arch_prctl,0x1001,teb)==0);
 typedef void (MSABI *Resolver)(String*,void*,unsigned,unsigned);Resolver resolve=(Resolver)(base+0x44f8cc0);
 assert(!memcmp((const void*)resolve,"\x41\x57\x41\x56\x41\x55\x41\x54",8));
 unsigned char record[0x178]={0};qword((uintptr_t)record+0x30,(uintptr_t)"megacity-vehicles-train-01");qword((uintptr_t)record+0x38,26);
 *(uint32_t*)(record+0x14c)=0x3f802000;
 for(unsigned flags=0;flags<4;flags++){String out={0};resolve(&out,record,flags&1,flags>>1);assert(out.cap>=out.len&&out.cap<100000&&out.len==strlen(stock)&&!memcmp(out.ptr,stock,out.len));free(out.ptr);}
 uintptr_t payload=UINT64_C(0x14d100000)+bias;void*extra=mmap((void*)payload,16384,7,MAP_PRIVATE|MAP_ANONYMOUS|MAP_FIXED_NOREPLACE,-1,0);assert(extra==(void*)payload);
 f=fopen(argv[2],"rb");assert(f);assert(fread(extra,1,16384,f)>0);fclose(f);
 unsigned char*jmp=(void*)(base+0x44f8cc0);jmp[0]=0xe9;int32_t delta=payload-(base+0x44f8cc5);memcpy(jmp+1,&delta,4);memset(jmp+5,0x90,3);
 /* Every variant must work at arbitrary parked positions and all scene flags. */
 *(float*)(record+0x130)=-123.5f;*(float*)(record+0x134)=17.25f;*(float*)(record+0x138)=84.125f;
 for(unsigned variant=0;variant<asset_count;variant++)for(unsigned flags=0;flags<4;flags++){
  *(uint32_t*)(record+0x14c)=0x3f804000+variant*0x1000;String out={0};resolve(&out,record,flags&1,flags>>1);
  assert(out.cap>=out.len&&out.cap<100000&&out.len==strlen(paths[variant])&&!memcmp(out.ptr,paths[variant],out.len));free(out.ptr);
 }
 for(unsigned route=0;route<3;route++)for(unsigned i=0;i<5;i++)for(unsigned flags=0;flags<4;flags++){
  *(uint32_t*)(record+0x14c)=0x3f804000+(consist_markers[route]+i)*0x1000;String out={0};resolve(&out,record,flags&1,flags>>1);
  assert(out.cap>=out.len&&out.cap<100000&&out.len==strlen(paths[i])&&!memcmp(out.ptr,paths[i],out.len));free(out.ptr);
 }
 for(unsigned i=0;i<8;i++)for(unsigned flags=0;flags<4;flags++){
  *(uint32_t*)(record+0x14c)=0x3f804000+tile_markers[i]*0x1000;String out={0};resolve(&out,record,flags&1,flags>>1);
  assert(out.cap>=out.len&&out.cap<100000&&out.len==strlen(tiles[i])&&!memcmp(out.ptr,tiles[i],out.len));free(out.ptr);
 }
 uint32_t bad[]={0x3f802000,0x3f804001,0x3f819000,0x3f884000};for(unsigned i=0;i<4;i++){*(uint32_t*)(record+0x14c)=bad[i];String out={0};resolve(&out,record,0,0);assert(out.len==strlen(stock)&&!memcmp(out.ptr,stock,out.len));free(out.ptr);}
 *(uint32_t*)(record+0x14c)=0x3f804000;qword((uintptr_t)record+0x30,(uintptr_t)"megacity-vehicles-train-02");String out={0};resolve(&out,record,1,1);assert(out.len==50&&!memcmp(out.ptr,"models/map/megacity/megacity-vehicles-train-02.glb",50));free(out.ptr);
 assert(*(uint64_t*)(payload+0x1000)==4*(asset_count+15+8));
 assert(*(uint64_t*)(payload+0x1008)==24);
 printf("PASS native resolver at bias%#lx: 16 paths and 15 consist aliases across all four native flags; ordinal127 resolves and unregistered markers retain stock strings\n",(unsigned long)bias);
}
