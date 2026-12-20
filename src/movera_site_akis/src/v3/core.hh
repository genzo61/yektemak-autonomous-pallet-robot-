#pragma once
#include <algorithm>
#include <array>
#include <cmath>
#include <iomanip>
#include <map>
#include <sstream>
#include <string>
#include <vector>

// Pure, feedback-driven controller. SI units. No ROS / Gazebo dependencies.
namespace movera {
using std::string;
struct Point { double x=0, y=0, z=0; };
struct Axis { double q=0, v=0; };
struct Crossing {
  string name;
  double x,y,dx,dy,len,speed,delay;
  int lane; // zero based, -1 outside demo lanes
  bool moving=false, reverse=false;
  int trips=0;
  double gait=0, last=0, blend=0;
};
struct Cart {
  double home, y, a, b, exitA, exitB;
  bool fromB;
  int stage=0, cycles=0;
  double dwell=0;
  bool latched=false, blocked=false;
  Point load;
};
struct Arm {
  double x, y;
  int stage=0, cycles=0;
  double dwell=0;
  bool latched=false;
  Point load;
};
struct Core {
  static constexpr double pi=3.141592653589793;
  bool demo=false, hold=false;
  bool manual[2]={false,false};
  double clearAt[2]={-1,-1};
  double time=0,dt=.002;
  std::map<string,Axis> axes;
  std::vector<Point> users, looseLoads;
  Cart carts[3]={{3.5,4.5,10,40.5,3.5,46.5,false,0,0,0,false,false,{}},
    {49.6,13.5,13.6,44.25,10.4,49.6,true,0,0,0,false,false,{}},
    {3.5,22.5,10,44.5,3.5,49.5,false,0,0,0,false,false,{}}};
  Crossing cross[8]={
    {"Isci_1",33.9,1.1,0,1,6.65,.98,.2,0},
    {"Isci_2",1.51,13.5,1,0,5.30,1.10,1.3,-1},
    {"Isci_3",22.1,20.06,0,1,4.90,.93,2.2,2},
    {"Forklift_1",18.55,8.45,0,1,8.85,1.19,1.6,1},
    {"Forklift_2",35.4,17.55,0,1,9.15,1.30,.6,2},
    {"Servis_A",15.9,1.4,0,1,7.6,1.06,1.7,0},
    {"Servis_B",38.1,18,0,-1,9.,1.13,3.,1},
    {"Servis_C",15.5,27,1,0,6.,.86,.3,-1}};
  Arm arms[2]={{27,9,0,0,0,false,{}},{44,27,0,0,0,false,{}}};
  bool beltBack=false;
  double beltTime=0;
  int beltTrips=0;
  static string key(const char *prefix, int i){return string(prefix)+std::to_string(i+1)+"/";}
  static string track(int i){return i>=5?"ray":"travel";}
  explicit Core(bool useDemo=false):demo(useDemo) {
    for(int i=0;i<2;++i){
      axes[key("Kapi_",i)+"open"]={};
      for(auto j:{"swivel","wrist","lower","belt"}) axes[key("Hat_",2*i)+j]={};
    }
    axes["Hat_2/belt"]={};
    for(int i=0;i<8;++i){
      string n=cross[i].name+"/"; axes[n+track(i)]={};
      if(i<3){
        axes[n+"turn"]={};
        for(auto side:{"r","l"}) for(auto j:{"hip","knee","ankle","shoulder"}) axes[n+side+j]={};
      }else if(i<5) axes[n+"fork_z"]={};
    }
    if(demo) for(int i=0;i<3;++i) for(auto j:{"travel","lift"}) axes[key("Cart_",i)+j]={};
  }
  double q(const string &k) const {return axes.at(k).q;}
  double cx(int i) const {return carts[i].home+q(key("Cart_",i)+"travel");}
  bool near(const string &k,double goal,double tol=.007)const{return std::abs(q(k)-goal)<tol;}
  void drive(const string &k,double goal,double vmax,double accel=0, double gain=9) {
    auto &a=axes.at(k);
    double e=goal-a.q;
    if(accel>0)vmax=std::min(vmax,std::sqrt(1.5*accel*std::abs(e)));
    double v=std::clamp(gain*e,-vmax,vmax);
    a.v=accel>0 ? std::clamp(v,a.v-accel*dt,a.v+accel*dt) : v;
  }
  static bool settled(double &counter,bool within,double dt,double period=.2){
    counter=within?counter+dt:0;
    if(counter<period)return false;
    counter=0;return true;
  }
  void command(const string &s){
    if(s=="hold") hold=true;
    if(s=="run") hold=false;
    for(int i=0;i<2;++i){
      if(s=="open"+std::to_string(i+1)) manual[i]=true;
      if(s=="auto"+std::to_string(i+1)) manual[i]=false;
    }
  }
  void gate(int i){
    double x=i?31.7:20.6,y=i?22.5:4.5;
    bool active=demo && std::abs(cx(i*2)-x)<6.4;
    for(auto u:users)if(std::abs(u.x-x)<6.4 && std::abs(u.y-y)<2.9) active=true;
    for(auto p:looseLoads)if(std::abs(p.x-x)<2.05 && std::abs(p.y-y)<3.6) active=true;
    if(active||manual[i]) clearAt[i]=time+2.4;
    drive(key("Kapi_",i)+"open",clearAt[i]>time?3.5:0.,1.54,3.8);
  }
  void pedestrian(int i,double pos) {
    auto &c=cross[i]; string n=c.name+"/";
    drive(n+"turn",c.reverse?pi:0,3.75,14.);
    double step=std::abs(pos-c.last); c.last=pos;
    c.gait+=step*(2*pi/1.34);
    double target=std::min(1.,step/(.82*c.speed*dt));
    c.blend+=std::clamp(target-c.blend,-4*dt,4*dt);
    for(auto side:{"r","l"}){
      double phase=c.gait+(*side=='l'?pi:0);
      double knee=c.blend*(.065+.71*std::pow(std::max(0.,std::cos(phase)),2));
      double hip=-.365*c.blend*std::sin(phase)-.45*knee;
      drive(n+side+"hip",hip,3.8,0,38);
      drive(n+side+"knee",knee,5.65,0,38);
      drive(n+side+"ankle",-hip-knee,6.35,0,38);
      drive(n+side+"shoulder",.43*c.blend*std::sin(phase),4.45,0,38);
    }
  }
  void crossing(int i) {
    auto &c=cross[i];string n=c.name+"/",k=n+track(i);
    bool forklift=i==3||i==4;
    double pos=q(k),x=c.x+c.dx*pos,y=c.y+c.dy*pos;
    bool reserved=demo && c.lane>=0 && std::abs(cx(c.lane)-c.x)<5.25;
    bool stop=false;
    for(auto u:users){
      double ahead=((u.x-x)*c.dx+(u.y-y)*c.dy)*(c.reverse?-1:1);
      double side=std::abs((u.y-y)*c.dx-(u.x-x)*c.dy);
      if(side<2.45 && ahead>-.1 && ahead<(forklift&&!c.reverse?4.95:3.5)) stop=true;
    }
    if(!c.moving && time>=c.delay && !reserved && !stop &&
       (i>=3 || near(n+"turn",c.reverse?pi:0,.035))) c.moving=true;
    double goal=c.reverse?0:c.len;
    if(c.moving && near(k,goal,.005)){
      c.moving=false;c.reverse=!c.reverse;c.delay=time+(i<3?1.45:forklift?3.65:1.7);
      ++c.trips;
    }
    if(c.moving&&!stop)drive(k,goal,c.speed,i<3?2.8:1.45);
    else if(c.moving)axes.at(k).v=0;
    else drive(k,c.reverse?c.len:0.,c.speed,2.);
    if(i<3)pedestrian(i,pos);
    if(forklift)drive(n+"fork_z",!c.moving && c.delay-time>1.62?.6:.09,.42,1.2);
  }
  void cart(int i){
    auto &c=carts[i];string n=key("Cart_",i);
    double from=c.fromB?c.b:c.a,to=c.fromB?c.a:c.b;
    double goal=c.stage<2?from:c.stage<5?to:c.fromB?c.exitA:c.exitB;
    double x=cx(i),height=c.stage>=1&&c.stage<=3?.06:0;
    auto approaching=[&](double u,double dist){
      return (u-x)*(goal-x)>0 && std::abs(x-u)<dist;
    };
    c.blocked=false;
    for(auto &cr:cross) if(cr.lane==i && cr.moving && approaching(cr.x,3.95)) c.blocked=true;
    if(i!=1 && approaching(i==0?20.6:31.7,3.15) && q(key("Kapi_",i/2)+"open")<2.65)c.blocked=true;
    for(auto u:users)if(std::abs(u.y-c.y)<2.25 && approaching(u.x,3.95))c.blocked=true;
    drive(n+"travel",(c.blocked?x:goal)-c.home,1.20,1.35);
    drive(n+"lift",height,.039, .125);
    bool at=std::abs(goal-x)<.008;
    bool centered=std::hypot(c.load.x-x,c.load.y-c.y)<.075;
    bool raised=near(n+"lift",.06,.0015)&&centered&&c.load.z>.026&&c.load.z<.054;
    switch(c.stage){
      case 0: if(settled(c.dwell,at&&centered&&std::abs(c.load.z)<.012,dt,.34))++c.stage;break;
      case 1: if(settled(c.dwell,raised,dt,.26)){c.latched=true;++c.stage;}break;
      case 2: if(settled(c.dwell,at&&raised,dt,.4)){c.latched=false;++c.stage;}break;
      case 3: if(settled(c.dwell,true,dt,.2))++c.stage;break;
      case 4: if(settled(c.dwell,near(n+"lift",0,.0015)&&centered&&std::abs(c.load.z)<.012,dt,.5)){
        ++c.cycles;++c.stage;}break;
      case 5: if(settled(c.dwell,at,dt,.75)){c.stage=0;c.fromB=!c.fromB;}break;
    }
  }
  void arm(int i){
    auto &a=arms[i];string k=key("Hat_",2*i);
    double angle=std::atan2(1.60,.88),down=.731;
    bool right=a.stage<=2,lower=a.stage==1||a.stage==4;
    double swivel=right?angle:-angle,stroke=right?3.2:0;
    drive(k+"belt",stroke,.79,1.2);
    drive(k+"swivel",swivel,1.04,1.92);
    drive(k+"wrist",-swivel,1.04,1.92);
    drive(k+"lower",lower?down:0.,.55,1.4);
    bool docked=near(k+"belt",stroke,.005)&&near(k+"swivel",swivel,.003)&&near(k+"wrist",-swivel,.003);
    bool aligned=std::abs(a.load.x-a.x-(right?2.75:-.45))<.081&&
      std::abs(a.load.y-a.y)<.095&&std::abs(a.load.z-1.42)<.025;
    bool top=near(k+"lower",0,.004),bottom=near(k+"lower",down,.003);
    switch(a.stage){
      case 0: if(settled(a.dwell,docked&&aligned&&top,dt))++a.stage;break;
      case 1: if(settled(a.dwell,aligned&&bottom,dt,.16)){a.latched=true;++a.stage;}break;
      case 2: if(settled(a.dwell,top&&a.load.z>2.06,dt))++a.stage;break;
      case 3: if(settled(a.dwell,docked&&top,dt))++a.stage;break;
      case 4: if(settled(a.dwell,bottom&&aligned,dt,.18)){a.latched=false;++a.stage;}break;
      case 5: if(settled(a.dwell,top&&aligned,dt,.3)){++a.cycles;a.stage=0;}break;
    }
  }
  void step(double seconds) {
    dt=seconds;
    if(hold){for(auto &a:axes)a.second.v=0;return;}
    time+=dt;
    for(int i=0;i<2;++i)gate(i);
    for(int i=0;i<8;++i)crossing(i);
    if(demo)for(int i=0;i<3;++i)cart(i);
    for(int i=0;i<2;++i)arm(i);
    if(time>beltTime&&near("Hat_2/belt",beltBack?0:3.2,.004)){
      beltBack=!beltBack;beltTime=time+1.;++beltTrips;
    }
    drive("Hat_2/belt",time<beltTime?(beltBack?3.2:0):(beltBack?0:3.2),.615,1.25);
  }
  string json()const {
    std::ostringstream o;o<<std::fixed<<std::setprecision(5);
    o<<"{\"t\":"<<time<<",\"demo\":"<<demo<<",\"hold\":"<<hold<<",\"watched\":"<<users.size();
    o<<",\"belt2_trips\":"<<beltTrips;
    auto payload=[&](auto &a){
      o<<"{\"stage\":"<<a.stage<<",\"cycles\":"<<a.cycles<<",\"latched\":"<<a.latched
       <<",\"load\":["<<a.load.x<<","<<a.load.y<<","<<a.load.z<<"]";
    };
    for(int i=0;i<2;++i){o<<",\"arm"<<2*i+1<<"\":";payload(arms[i]);o<<"}";}
    if(demo)for(int i=0;i<3;++i){o<<",\"cart"<<i+1<<"\":";payload(carts[i]);
      o<<",\"x\":"<<cx(i)<<",\"wait\":"<<carts[i].blocked<<"}";}
    o<<",\"trips\":{";
    for(int i=0;i<8;++i)o<<(i?",":"")<<"\""<<cross[i].name<<"\":"<<cross[i].trips;
    o<<"},\"q\":{";bool comma=false;
    for(auto &a:axes){if(comma)o<<",";o<<"\""<<a.first<<"\":"<<a.second.q;comma=true;}
    o<<"}}";return o.str();
  }
};
} // namespace movera
