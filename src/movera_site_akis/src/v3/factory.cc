#include "core.hh"
#include <gz/plugin/Register.hh>
#include <gz/sim/Joint.hh>
#include <gz/sim/Model.hh>
#include <gz/sim/System.hh>
#include <gz/sim/Util.hh>
#include <gz/sim/components/DetachableJoint.hh>
#include <gz/sim/components/Model.hh>
#include <gz/sim/components/Name.hh>
#include <gz/sim/components/ParentEntity.hh>
#include <gz/msgs/stringmsg.pb.h>
#include <gz/transport/Node.hh>
#include <sdf/Element.hh>
#include <chrono>
#include <cctype>
#include <iostream>
#include <memory>
#include <mutex>
#include <set>
#include <utility>

namespace movera {
namespace sim = gz::sim;
namespace comp = gz::sim::components;
using sim::Entity;
using sim::EntityComponentManager;

struct Clamp {
  Entity parent=sim::kNullEntity, child=sim::kNullEntity, fixed=sim::kNullEntity;
  void apply(EntityComponentManager &ecm,bool enabled){
    if(enabled && fixed==sim::kNullEntity) {
      fixed=ecm.CreateEntity();
      ecm.CreateComponent(fixed,comp::DetachableJoint({parent,child,"fixed"}));
    }else if(!enabled && fixed!=sim::kNullEntity){
      ecm.RequestRemoveEntity(fixed);
      fixed=sim::kNullEntity;
    }
  }
};
class FactoryV3 final: public sim::System, public sim::ISystemConfigure,
                       public sim::ISystemPreUpdate {
  Entity world=sim::kNullEntity;
  Core core;
  std::map<string,Entity> bound;
  Clamp grip[2], lift[3];
  std::mutex mutex;
  std::vector<string> queue;
  std::set<string> watch;
  bool active=false;
  double nextScan=0,nextState=0;
  unsigned wait=0;
  gz::transport::Node::Publisher state;
  gz::transport::Node node;
  void receive(const gz::msgs::StringMsg &msg) {
    std::lock_guard<std::mutex> lock(mutex);
    if(queue.size()<100)queue.push_back(msg.data());
  }
  void commands(){
    std::vector<string> inbox;
    {std::lock_guard<std::mutex> lock(mutex);inbox.swap(queue);}
    for(auto &s:inbox){
      if(s.rfind("watch ",0)==0){watch.insert(s.substr(6));nextScan=0;}
      else core.command(s);
    }
  }
  template<class F> void models(EntityComponentManager &ecm,F f) {
    ecm.Each<comp::Model,comp::Name,comp::ParentEntity>(
      [&](const Entity &id,const comp::Model *,const comp::Name *n,
          const comp::ParentEntity *p)->bool{
        if(p->Data()==world)f(n->Data(),id);
        return true;
      });
  }
  bool bind(EntityComponentManager &ecm) {
    std::map<string,Entity> objects;
    models(ecm,[&](const string &name,Entity ent){objects[name]=ent;});
    for(auto &axis:core.axes){
      auto k=axis.first.find('/');
      string name=axis.first.substr(0,k),joint=axis.first.substr(k+1);
      if(!objects.count(name))return false;
      Entity id=sim::Model(objects.at(name)).JointByName(ecm,joint);
      if(id==sim::kNullEntity)return false;
      sim::Joint(id).EnablePositionCheck(ecm);
      bound[axis.first]=id;
    }
    auto setup=[&](Clamp &c,string a,string linkA,string b,string linkB){
      if(!objects.count(a)||!objects.count(b))return false;
      c.parent=sim::Model(objects.at(a)).LinkByName(ecm,linkA);
      c.child=sim::Model(objects.at(b)).LinkByName(ecm,linkB);
      return c.parent!=sim::kNullEntity&&c.child!=sim::kNullEntity;
    };
    for(int i=0;i<2;++i){
      string id=std::to_string(i*2+1);
      if(!setup(grip[i],"Hat_"+id,"tool","Koli_"+id,"box"))return false;
    }
    if(core.demo)for(int i=0;i<3;++i){
      string id=std::to_string(i+1);
      if(!setup(lift[i],"Cart_"+id,"lift_deck_link","stand_"+id,"link"))return false;
    }
    std::cerr<<"[MOVERA V3] "<<bound.size()<<" axes ready. /movera/v3/state\n";
    return true;
  }
  static Point point(Entity id,EntityComponentManager &ecm) {
    auto p=sim::worldPose(id,ecm).Pos();
    return {p.X(),p.Y(),p.Z()};
  }
  void sense(EntityComponentManager &ecm){
    core.users.clear();core.looseLoads.clear();
    models(ecm,[&](const string &name,Entity id){
      if(core.demo&&(name=="Cart_1"||name=="Cart_2"||name=="Cart_3"))return;
      string lower=name;
      for(char &c:lower)c=static_cast<char>(std::tolower(static_cast<unsigned char>(c)));
      if(!core.demo && (lower.rfind("stand_",0)==0 || lower.rfind("pallet",0)==0))
        core.looseLoads.push_back(point(id,ecm));
      bool accepted=watch.count(name);
      for(auto prefix:{"robot","movera","cart","amr","agv"})
        if(lower.rfind(prefix,0)==0)accepted=true;
      if(accepted)core.users.push_back(point(id,ecm));
    });
  }
public:
  void Configure(const Entity &entity, const std::shared_ptr<const sdf::Element> &sdf,
      EntityComponentManager &, sim::EventManager &) override{
    world=entity;
    core=Core(sdf->Get<bool>("demo",false).first);
    state=node.Advertise<gz::msgs::StringMsg>("/movera/v3/state");
    node.Subscribe("/movera/v3/cmd",&FactoryV3::receive,this);
  }
  void PreUpdate(const sim::UpdateInfo &info, EntityComponentManager &ecm) override{
    if(info.paused || info.dt<=std::chrono::steady_clock::duration::zero())return;
    if(!active){
      active=bind(ecm);
      if(!active && wait++%500==0)std::cerr<<"[MOVERA V3] Waiting for world models and joints\n";
      return; // allow the physics system to provide first position samples
    }
    for(auto &a:core.axes){
      auto p=sim::Joint(bound.at(a.first)).Position(ecm);
      if(!p||p->empty()||!std::isfinite(p->front())){
        if(wait++%500==0)std::cerr<<"[MOVERA V3] Missing joint feedback "<<a.first<<"\n";
        for(auto &j:bound)sim::Joint(j.second).SetVelocity(ecm,{0.});
        return;
      }
      a.second.q=p->front();
    }
    commands();
    const double now=std::chrono::duration<double>(info.simTime).count();
    if(now>=nextScan){sense(ecm);nextScan=now+.045;}
    for(int i=0;i<2;++i)core.arms[i].load=point(grip[i].child,ecm);
    if(core.demo)for(int i=0;i<3;++i)core.carts[i].load=point(lift[i].child,ecm);
    core.step(std::chrono::duration<double>(info.dt).count());
    for(auto &a:core.axes)sim::Joint(bound.at(a.first)).SetVelocity(ecm,{a.second.v});
    for(int i=0;i<2;++i)grip[i].apply(ecm,core.arms[i].latched);
    if(core.demo)for(int i=0;i<3;++i)lift[i].apply(ecm,core.carts[i].latched);
    if(now>=nextState){
      nextState=now+.2;
      gz::msgs::StringMsg msg;msg.set_data(core.json());state.Publish(msg);
    }
  }
};
} // namespace movera

GZ_ADD_PLUGIN(movera::FactoryV3,gz::sim::System,
              movera::FactoryV3::ISystemConfigure,
              movera::FactoryV3::ISystemPreUpdate)
GZ_ADD_PLUGIN_ALIAS(movera::FactoryV3,"movera::FactoryV3")
