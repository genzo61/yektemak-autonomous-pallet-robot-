#include "../src/v3/core.hh"
#include <cassert>
#include <iostream>
using namespace movera;
// This test uses ideal axis feedback and a payload fixture, not DART.
void fixtures(Core &c){
  for(int i=0;i<3;++i){
    auto &v=c.carts[i];
    double lift=c.q(Core::key("Cart_",i)+"lift");
    if(v.latched)v.load.x=c.cx(i);
    if(std::abs(v.load.x-c.cx(i))<.1)v.load.z=std::max(0.,lift-.020);
  }
  for(int i=0;i<2;++i){
    auto &a=c.arms[i];string n=Core::key("Hat_",2*i);
    if(!a.latched)a.load={a.x-.45+c.q(n+"belt"),a.y,1.42};
    else {
      double r=std::hypot(.88,1.6),phi=c.q(n+"swivel");
      a.load={a.x+1.15+r*std::sin(phi),a.y+.88-r*std::cos(phi),2.151-c.q(n+"lower")};
    }
  }
}
void tick(Core &c,double dt) {
  c.step(dt);for(auto &a:c.axes){a.second.q+=dt*a.second.v;assert(std::isfinite(a.second.q));}
}
int main(int argc,char**) {
  Core c(true);
  for(auto &v:c.carts)v.load={v.fromB?v.b:v.a,v.y,0};
  assert(c.axes.size()==54);
  double dt=.002;
  int waits[3]={},doors[2]={};
  for(int t=0;t<150000;++t){
    fixtures(c);tick(c,dt);
    if(argc>1 && t%50==0)std::cout<<c.json()<<"\n";
    for(int i=0;i<3;++i){
      if(c.carts[i].blocked)++waits[i];
      if(i==1)continue;
      double h=c.q(Core::key("Kapi_",i/2)+"open");
      if(std::abs(c.cx(i)-(i?31.7:20.6))<1.60){assert(h>2.6);++doors[i/2];}
    }
    for(int i=0;i<8;++i){
      auto &b=c.cross[i];if(b.lane<0)continue;
      double y=b.y+b.dy*c.q(b.name+"/"+Core::track(i));
      double dy=c.carts[b.lane].y-y;
      double span=i<3?.55:i<5?(dy>=0?2.31:1.1):.75;
      if(std::abs(c.cx(b.lane)-b.x)<2.21)assert(std::abs(dy)>1.1+span);
    }
  }
  for(auto &b:c.cross)assert(b.trips>=5);
  for(auto &a:c.arms)assert(a.cycles>=8);
  assert(c.beltTrips>=10);
  for(auto &v:c.carts)assert(v.cycles>=4);
  assert(doors[0]&&doors[1]);
  assert(waits[0]+waits[1]+waits[2]>0);
  std::cerr<<"300 s | deliveries";
  for(auto &v:c.carts)std::cerr<<" "<<v.cycles;
  std::cerr<<" | arm returns "<<c.arms[0].cycles<<" "<<c.arms[1].cycles
           <<" | belt 2 trips "<<c.beltTrips<<" | yield time (s)";
  for(auto v:waits)std::cerr<<" "<<v*dt;
  std::cerr<<"\n";
  Core external(false);assert(external.axes.size()==48);
  external.users={{20.6,4.5,0}};
  for(int t=0;t<3000;++t)tick(external,dt);
  assert(external.near("Kapi_1/open",3.5)&&external.near("Kapi_2/open",0));
  external.users.clear();external.command("open2");
  for(int t=0;t<3000;++t)tick(external,dt);
  assert(external.near("Kapi_1/open",0)&&external.near("Kapi_2/open",3.5));
  external.command("hold");double old=external.time;
  for(int t=0;t<1000;++t)tick(external,dt);
  assert(old==external.time);
  external.command("auto2");external.command("run");
  for(int t=0;t<3000;++t)tick(external,dt);
  assert(external.near("Kapi_2/open",0));
  external.looseLoads={{31.7,22.5,0}};
  for(int t=0;t<3200;++t)tick(external,dt);
  assert(external.near("Kapi_2/open",3.5));
  Core fail(true);
  for(int t=0;t<9000;++t) tick(fail,dt);
  for(auto &v:fail.carts)assert(!v.latched&&v.cycles==0);
  for(auto &a:fail.arms)assert(!a.latched&&a.cycles==0);
  std::cerr<<"OK | external trigger, hold/run, auto close, missing loads\n";
}
