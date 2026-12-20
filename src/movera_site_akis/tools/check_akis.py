#!/usr/bin/env python3
"""Akis sahasi denetimi ve gercek harita ureticisi (Gazebo/ROS gerektirmez, kaynakta calistirilir).

  python3 src/movera_site_akis/tools/check_akis.py              # dunya, rota, harita, ray uyumu
  python3 src/movera_site_akis/tools/check_akis.py --harita-yaz # maps/akis_truth.* yeniden uret

Dunyalari (worlds/akis.sdf, sakin.sdf) degistirirsen ikisini, raf sinirlarini (config/akis_route.yaml
keepout), rotayi ve haritayi birlikte guncelle. Servis araclarinin kinematik testi test/test_traffic.py.
"""
from pathlib import Path
from collections import deque
import json
import math
import sys
import xml.etree.ElementTree as ET
import yaml
import numpy as np

ROOT=Path(__file__).resolve().parents[1]
HATLAR=json.loads((ROOT/'config/akis_traffic.json').read_text(encoding='utf-8'))
CFG=yaml.safe_load((ROOT/'config/akis_route.yaml').read_text())
PATH=[p[:2] for p in CFG['route']]
# Yüklü sehpa, dıştan 2.84 x 2.04 metre, her kenarda ilave 5 cm.
R=math.hypot(1.47,1.07)
HZ=0.24

def parse(name):
    root=ET.parse(ROOT/'worlds'/name).getroot()
    assert root.tag=='sdf' and root.get('version')=='1.9'
    world=root.find('world')
    ms={m.get('name'):m for m in world.findall('model')}
    assert len(ms)==len(world.findall('model'))
    for m in ms.values():
        link=m.find('link')
        for typ in ('collision','visual'):
            names=[p.get('name') for p in link.findall(typ)]
            assert len(names)==len(set(names))
    return ms

def pose(k):
    v=list(map(float,k.findtext('pose','0 0 0 0 0 0').split()))
    assert len(v)==6 and all(map(math.isfinite,v)) and v[3]==v[4]==0.
    return v[0],v[1],v[2],v[5]

def rects(ms):
    for name,m in ms.items():
        if name=='ground_plane' or m.find('link/collision') is None:continue
        X,Y,Z,yaw=pose(m)
        assert m.findtext('static')=='true'
        for q in m.findall('link/collision'):
            x,y,z,a=pose(q)
            x,y=x*math.cos(yaw)-y*math.sin(yaw),x*math.sin(yaw)+y*math.cos(yaw)
            a+=yaw
            box=q.findtext('geometry/box/size')
            if box:
                l,d,h=map(float,box.split())
            else:
                l=d=2*float(q.findtext('geometry/cylinder/radius'))
                h=float(q.findtext('geometry/cylinder/length'))
            assert min(l,d,h)>0
            if z+Z+h/2<.005 or z+Z-h/2>2.8: continue
            u=(abs(math.cos(a))*l+abs(math.sin(a))*d)/2
            v=(abs(math.sin(a))*l+abs(math.cos(a))*d)/2
            yield (X+x-u,Y+y-v,X+x+u,Y+y+v)

def raster(boxes,step,extra):
    nx,ny=round(58/step),round(38/step)
    x=-1.+(np.arange(nx)+.5)*step
    y=-1.+(np.arange(ny)+.5)*step
    r=np.zeros((ny,nx),np.uint8)
    for a,b,c,d in boxes:
        xs=np.where((x>=a-extra-step/2)&(x<=c+extra+step/2))[0]
        ys=np.where((y>=b-extra-step/2)&(y<=d+extra+step/2))[0]
        r[np.ix_(ys,xs)]=1
    return r

def harita(boxes):
    r=raster(boxes,.05,0)
    r[:20,:]=r[-20:,:]=r[:,:20]=r[:,-20:]=1
    pgm=b'P5\n1160 760\n255\n'+((1-r[::-1])*254).astype(np.uint8).tobytes()
    x,y,angle=CFG['home']
    assert angle==0.
    info=dict(image='akis_truth.pgm',mode='trinary',resolution=.05,
              origin=[-1.-x,-1.-y,0.],negate=0,occupied_thresh=.65,free_thresh=.196)
    img=ROOT/'maps/akis_truth.pgm'
    meta=ROOT/'maps/akis_truth.yaml'
    if '--harita-yaz' in sys.argv:
        img.write_bytes(pgm)
        meta.write_text(yaml.safe_dump(info,sort_keys=False))
    assert img.read_bytes()==pgm and yaml.safe_load(meta.read_text())==info, 'Harita güncel değil'
    print('Harita doğru • 1160 × 760 • 5 cm • hareketli araçlar hariç')

def erisim(boxes,hedefler):
    """Kare genisletilmis (yuklu donus yaricapi) 10 cm izgarada home'dan erisilemeyen hedefler."""
    r=raster(boxes,.10,R+.05)
    def pt(p):return (round((p[1]+1)*10),round((p[0]+1)*10))
    todo=deque([pt(PATH[0])])
    assert r[todo[0]]==0
    r[todo[0]]=2
    while todo:
        j,i=todo.popleft()
        for y,x in ((j-1,i),(j+1,i),(j,i-1),(j,i+1)):
            if 0<=y<r.shape[0] and 0<=x<r.shape[1] and not r[y,x]:
                r[y,x]=2
                todo.append((y,x))
    return [p for p in hedefler if r[pt(p)]!=2]

def baglanti(boxes):
    # Bütün geçitler sürekli kapalı varsayılır. Kare genişletme diskten daha tutucudur.
    r=raster(boxes,.10,R+.05)
    def pt(p):return (round((p[1]+1)*10),round((p[0]+1)*10))
    todo=deque([pt(PATH[0])])
    assert r[todo[0]]==0
    r[todo[0]]=2
    while todo:
        j,i=todo.popleft()
        for y,x in ((j-1,i),(j+1,i),(j,i-1),(j,i+1)):
            if 0<=y<r.shape[0] and 0<=x<r.shape[1] and not r[y,x]:
                r[y,x]=2
                todo.append((y,x))
    assert all(r[pt(p)]==2 for p in PATH)
    print('Üç servis hattının tamamı kapalıyken de erişilebilir hedef sayısı • 8/8 (10 cm ızgara)')

def uzaklik(a,b):
    return math.hypot(max(a[0]-b[2],b[0]-a[2],0.),max(a[1]-b[3],b[1]-a[3],0.))

def kontrol():
    ana=parse('akis.sdf')
    dur=parse('sakin.sdf')
    assert all(ET.tostring(m).strip()==ET.tostring(ana[k]).strip() for k,m in dur.items())
    assert set(ana)-set(dur)=={t['name'] for t in HATLAR}
    assert [p[:2] for p in CFG['nav_goals']]==PATH[1:] and PATH[0]==PATH[-1]==CFG['home'][:2]
    engel=list(rects(dur))+CFG['keepout']
    harita(engel)
    yollar=[]
    for t in HATLAR:
        m=ana[t['name']]
        x,y,z,a=pose(m)
        assert m.findtext('static')=='false' and [x,y]==t['a']
        assert m.findtext('plugin/topic')==t['topic']
        assert m.findtext('joint/parent')=='world' and m.find('joint').get('type')=='prismatic'
        L=float(m.findtext('joint/axis/limit/upper'))
        assert math.dist((x+L*math.cos(a),y+L*math.sin(a)),t['b'])<1e-4
        assert m.findtext('joint/axis/xyz')=='1 0 0'
        assert m.findtext('plugin/use_velocity_commands')=='true' and 0<t['speed']<float(m.findtext('plugin/cmd_max'))
        z0=pose(m.find('link/collision'))[2]
        l,d,h=map(float,m.findtext('link/collision/geometry/box/size').split())
        assert abs(HZ-z0)<h/2 and abs(l-1.50)<1e-6 and abs(d-1.08)<1e-6
        assert any(abs(pose(v)[2]-HZ)<float(v.findtext('geometry/box/size').split()[2])/2
                   for v in m.findall('link/visual') if v.find('geometry/box') is not None)
        u,v=(.75,.54) if t['a'][1]==t['b'][1] else (.54,.75)
        x1,y1=t['b']
        sweep=(min(x,x1)-u,min(y,y1)-v,max(x,x1)+u,max(y,y1)+v)
        assert min(uzaklik(sweep,r) for r in engel+yollar)>.10
        yollar.append(sweep)
    print('Ray sınırları, çarpışmalar, 24 cm tarama düzlemi ve konu adları uyumlu.')
    parcalar=[]
    for (x,y),(u,v) in zip(PATH,PATH[1:]):
        assert x==u or y==v
        parcalar.append((min(x,u),min(y,v),max(x,u),max(y,v)))
    bos=min(uzaklik(a,b) for a in parcalar for b in engel)
    assert bos>R+.2
    print(f'Rota • {sum(map(math.dist,PATH,PATH[1:])):.1f} m • yüklü dönüş yarıçapı {R:.3f} m')
    print(f'Sabit engellere en az merkez mesafesi {bos:.3f} m • dönüş sonrası geometrik pay {bos-R:.3f} m')
    baglanti(engel+yollar)
    filo(engel,yollar)


# Filo duzeni (config/akis_fleet.yaml). Sehpa 2.8 x 2.0 m; yuklu dis sinir 2.84 x 2.04 + 5 cm pay.
# Hazirlik noktasi istasyondan yaw yonunde PREDOCK geride (robot_profile.cart_agent_params).
PREDOCK=3.07
SEHPA=(2.84/2+.05,2.04/2+.05)

def sehpa_kutusu(x,y,yaw):
    c,s=abs(math.cos(yaw)),abs(math.sin(yaw))
    u,v=c*SEHPA[0]+s*SEHPA[1],s*SEHPA[0]+c*SEHPA[1]
    return (x-u,y-v,x+u,y+v)

def filo(engel,yollar):
    F=yaml.safe_load((ROOT/'config/akis_fleet.yaml').read_text(encoding='utf-8'))
    st=F['stations']
    assert F['frame']=='world' and F['home']==CFG['home'] and F['map']=='akis'
    assert st[F['robots']['cart1']['home']]['type']=='charge'
    for o in F['orders']+F['expect_rejected']:
        assert o['pick'] in st and o['drop'] in st
    assert set(F['initial_pallets'].values())==set(F['stands'])
    for n,s in F['initial_pallets'].items():
        x,y,yd=F['stands'][s]
        assert math.dist((x,y),(st[n]['x'],st[n]['y']))<.15 and abs(math.radians(yd)-st[n]['yaw'])<.1
    kutular={};hazirlik={}
    for n,s in st.items():
        yaw=s['yaw']
        assert abs(yaw-round(yaw/(math.pi/2))*math.pi/2)<1e-3, f'{n}: yaw 90 derecenin kati olmali'
        # sarj noktasina yanasilmaz, park edilir: hazirlik noktasi = kendisi
        d=0. if s['type']=='charge' else PREDOCK
        px,py=s['x']-d*math.cos(yaw),s['y']-d*math.sin(yaw)
        kutular[n]=sehpa_kutusu(s['x'],s['y'],yaw)
        hazirlik[n]=(px,py)
        # yuklu araba hem istasyonda hem hazirlik noktasinda (geri cikis) engel/hatlara degmemeli
        for k in (kutular[n],sehpa_kutusu(px,py,yaw)):
            bos=min(uzaklik(k,r) for r in engel+yollar)
            assert bos>.10, f'{n}: engele / servis hattina {bos:.2f} m'
    for a in st:
        for b in st:
            if a<b: assert uzaklik(kutular[a],kutular[b])>.5, f'{a}-{b} sehpalari cok yakin'
    # en kotu durum: diger butun istasyonlar dolu, servis hatlari kapali
    # Hazirlik noktasinda donmeye yer olmayabilir: mecanum araba once yana kayar (yon degismez),
    # kaydigi alan engellere degmemeli, vardigi noktadan home'a yuklu donusle yol olmali.
    for n,s in st.items():
        diger=[k for m,k in kutular.items() if m!=n and st[m]['type']!='charge']
        engeller=engel+yollar+diger
        (px,py),yaw=hazirlik[n],s['yaw']
        ok=False
        for isaret in (1,-1):
            for k in range(31):
                d=isaret*k*.1
                qx,qy=px-d*math.sin(yaw),py+d*math.cos(yaw)
                a,b=sehpa_kutusu(px,py,yaw),sehpa_kutusu(qx,qy,yaw)
                supur=(min(a[0],b[0]),min(a[1],b[1]),max(a[2],b[2]),max(a[3],b[3]))
                if min(uzaklik(supur,r) for r in engeller)<=.10: break
                if not erisim(engeller,[(qx,qy)]):
                    ok=True; break
            if ok: break
        assert ok, f'{n}: hazirlik noktasindan yuklu cikis yok'
    print(f'Filo • {len(st)} istasyon • sehpa ve hazirlik noktalari engellerden >10 cm, '
          'diger istasyonlar doluyken hepsine yuklu yol var')


if __name__=='__main__':
    kontrol()
