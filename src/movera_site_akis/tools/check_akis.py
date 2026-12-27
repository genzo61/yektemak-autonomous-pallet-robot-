#!/usr/bin/env python3
"""Akis sahasi denetimi ve gercek harita ureticisi (Gazebo/ROS gerektirmez, kaynakta calistirilir).

  python3 src/movera_site_akis/tools/check_akis.py              # V3: dunya, rota, harita, filo uyumu
  python3 src/movera_site_akis/tools/check_akis.py --harita-yaz # V3: maps/akis_v3_truth.* yeniden uret
  python3 src/movera_site_akis/tools/check_akis.py --surum v2   # V2 (akis.sdf/sakin.sdf, akis_truth)

V2: dunyalari (worlds/akis.sdf, sakin.sdf) degistirirsen ikisini, raf sinirlarini (config/akis_route.yaml
keepout), rotayi ve haritayi birlikte guncelle. Servis araclarinin kinematik testi test/test_traffic.py.
V3: worlds/akis_v3.sdf (hareketli, V3 eklentisi) ve akis_v3_sakin.sdf (ayni sabit geometri, kapilar acik)
birlikte; hareketli modellerin hatlari SDF eklemlerinden okunur, cekirdek testi test/test_v3_core.cc.
"""
from pathlib import Path
from collections import deque
import json
import math
import re
import sys
import xml.etree.ElementTree as ET
import yaml
import numpy as np

ROOT=Path(__file__).resolve().parents[1]
SURUM=sys.argv[sys.argv.index('--surum')+1] if '--surum' in sys.argv else 'v3'
assert SURUM in ('v2','v3'), '--surum v2 | v3'
# surum -> (hareketli dunya, sabit dunya, rota, filo, harita adi)
DOSYA={'v2':('akis.sdf','sakin.sdf','akis_route.yaml','akis_fleet.yaml','akis_truth'),
       'v3':('akis_v3.sdf','akis_v3_sakin.sdf','akis_v3_route.yaml','akis_v3_fleet.yaml','akis_v3_truth')}[SURUM]
HATLAR=json.loads((ROOT/'config/akis_traffic.json').read_text(encoding='utf-8'))
CFG=yaml.safe_load((ROOT/f'config/{DOSYA[2]}').read_text())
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
    ad=DOSYA[4]
    info=dict(image=f'{ad}.pgm',mode='trinary',resolution=.05,
              origin=[-1.-x,-1.-y,0.],negate=0,occupied_thresh=.65,free_thresh=.196)
    img=ROOT/f'maps/{ad}.pgm'
    meta=ROOT/f'maps/{ad}.yaml'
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

def baglanti(boxes,mesaj='Üç servis hattının tamamı kapalıyken de erişilebilir hedef sayısı'):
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
    print(f'{mesaj} • {len(PATH)-1}/{len(PATH)-1} (10 cm ızgara)')

def uzaklik(a,b):
    return math.hypot(max(a[0]-b[2],b[0]-a[2],0.),max(a[1]-b[3],b[1]-a[3],0.))

def rota(engel):
    parcalar=[]
    for (x,y),(u,v) in zip(PATH,PATH[1:]):
        assert x==u or y==v
        parcalar.append((min(x,u),min(y,v),max(x,u),max(y,v)))
    bos=min(uzaklik(a,b) for a in parcalar for b in engel)
    assert bos>R+.2
    print(f'Rota • {sum(map(math.dist,PATH,PATH[1:])):.1f} m • yüklü dönüş yarıçapı {R:.3f} m')
    print(f'Sabit engellere en az merkez mesafesi {bos:.3f} m • dönüş sonrası geometrik pay {bos-R:.3f} m')

def kontrol():
    if SURUM=='v3':
        return kontrol_v3()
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
    rota(engel)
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

def filo(engel,yollar,gecici=()):
    """gecici: kapilar / yol veren gecisler; sehpa kutusu degmemeli ama yol aramada engel sayilmaz."""
    gecici=list(gecici)
    F=yaml.safe_load((ROOT/f'config/{DOSYA[3]}').read_text(encoding='utf-8'))
    st=F['stations']
    assert F['frame']=='world' and F['home']==CFG['home'] and F['map']==('akis' if SURUM=='v2' else 'akis_v3')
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
            bos=min(uzaklik(k,r) for r in engel+yollar+gecici)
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
                if min(uzaklik(supur,r) for r in engeller+gecici)<=.10: break
                if not erisim(engeller,[(qx,qy)]):
                    ok=True; break
            if ok: break
        assert ok, f'{n}: hazirlik noktasindan yuklu cikis yok'
    print(f'Filo • {len(st)} istasyon • sehpa ve hazirlik noktalari engellerden'
          f'{"/kapı ve geçiş hatlarından" if gecici else ""} >10 cm, diger istasyonlar doluyken hepsine yuklu yol var')



# --- V3: hareketli fabrika (V3 eklentisi src/v3) -------------------------------------------------
# Gecis yapan modeller: prizmatik 'ray'/'travel' eklemiyle model x ekseninde gidip gelirler.
# Isciler 'turn' eklemiyle donerler: kutulari merkez etrafinda simetrik alinir.
GECEN=('Servis_A','Servis_B','Servis_C','Forklift_1','Forklift_2','Isci_1','Isci_2','Isci_3')
KAPILAR=('Kapi_1','Kapi_2')
# Hucre icindeki konveyor/kol ve kolileri arabanin ulasamadigi hucre citinin icinde kalir.
HUCRE_ICI=('Hat_1','Hat_2','Hat_3','Koli_1','Koli_3')

def model_kutusu(m,simetrik=False):
    """Modelin tum link carpismalarinin dunyadaki kutusu (tarama/govde yuksekligi 0-2.8 m)."""
    X,Y,_,yaw=pose(m)
    pts=[]
    for link in m.findall('link'):
        lx,ly,lz,la=pose(link) if link.find('pose') is not None else (0.,0.,0.,0.)
        for q in link.findall('collision'):
            x,y,z,a=pose(q)
            x,y=lx+x*math.cos(la)-y*math.sin(la),ly+x*math.sin(la)+y*math.cos(la)
            a+=la
            box=q.findtext('geometry/box/size')
            if box:
                l,d,h=map(float,box.split())
            elif q.find('geometry/cylinder') is not None:
                l=d=2*float(q.findtext('geometry/cylinder/radius'))
                h=float(q.findtext('geometry/cylinder/length'))
            else:
                l=d=2*float(q.findtext('geometry/sphere/radius')); h=l
            if lz+z+h/2<.005 or lz+z-h/2>2.8: continue
            u=(abs(math.cos(a))*l+abs(math.sin(a))*d)/2
            v=(abs(math.sin(a))*l+abs(math.cos(a))*d)/2
            pts+= [(x-u,y-v),(x+u,y+v)]
    xs=[p[0] for p in pts]; ys=[p[1] for p in pts]
    a,b,c,d=min(xs),min(ys),max(xs),max(ys)
    if simetrik:
        r=max(abs(a),abs(b),abs(c),abs(d)); a,b,c,d=-r,-r,r,r
    # model cercevesinden dunyaya (yaw 90 derecenin kati)
    cs=[(a,b),(a,d),(c,b),(c,d)]
    w=[(X+x*math.cos(yaw)-y*math.sin(yaw),Y+x*math.sin(yaw)+y*math.cos(yaw)) for x,y in cs]
    return (min(p[0] for p in w),min(p[1] for p in w),max(p[0] for p in w),max(p[1] for p in w))

def gecis_hatti(m):
    """Modelin bastan sona supurdugu dunya kutusu."""
    _,_,_,yaw=pose(m)
    j=[j for j in m.findall('joint') if j.findtext('parent')=='world' and j.get('type')=='prismatic']
    assert len(j)==1 and j[0].findtext('axis/xyz')=='1 0 0', m.get('name')
    L=float(j[0].findtext('axis/limit/upper'))
    assert float(j[0].findtext('axis/limit/lower'))<=1e-9 and L>0
    k=model_kutusu(m,simetrik=m.get('name').startswith('Isci'))
    dx,dy=L*math.cos(yaw),L*math.sin(yaw)
    return (min(k[0],k[0]+dx),min(k[1],k[1]+dy),max(k[2],k[2]+dx),max(k[3],k[3]+dy))

def kontrol_v3():
    ana=parse_v3(DOSYA[0])
    dur=parse(DOSYA[1])
    dur['__world__']=ET.parse(ROOT/'worlds'/DOSYA[1]).getroot().find('world').get('name')
    sites=json.loads((ROOT/'config/akis_v3_sites.json').read_text(encoding='utf-8'))
    assert CFG['world']==sites['world']=='movera_v3' and CFG['home']==sites['home']
    assert ana['__world__']==dur['__world__']=='movera_v3'
    del ana['__world__'],dur['__world__']
    hareketli=set(GECEN)|set(KAPILAR)|set(HUCRE_ICI)
    assert set(ana)-set(dur)==hareketli, sorted(set(ana)^set(dur))
    # sabit modeller iki dunyada ayni (yaya gecidi isaretleri yalniz gorsel)
    for k,m in dur.items():
        if ET.tostring(m).strip()!=ET.tostring(ana[k]).strip():
            assert m.find('link/collision') is None and ana[k].find('link/collision') is None, k
    for n in hareketli:
        assert ana[n].findtext('static')!='true', n
    eklenti=ET.parse(ROOT/'worlds'/DOSYA[0]).getroot().find('world/plugin[@name="movera::FactoryV3"]')
    assert eklenti is not None and eklenti.get('filename')=='libmovera_v3.so' and eklenti.findtext('demo')=='false'
    assert not any(n.lower().startswith(('stand','pallet','cart','movera','robot','amr','agv')) for n in ana), \
        'akis_v3.sdf yuk/robot icermemeli: sehpalari launch ekler'
    engel=list(rects(dur))+CFG['keepout']
    harita(engel)
    yollar=[gecis_hatti(ana[n]) for n in GECEN]
    kapilar=[model_kutusu(ana[n]) for n in KAPILAR]
    for n,(a,b,c,d) in zip(KAPILAR,kapilar):
        k=next(k for k in sites['doors'] if f"Kapi_{k['id']}"==n)
        assert math.dist(((a+c)/2,(b+d)/2),k['center'])<.3, n
    print(f'V3 • {len(GECEN)} geçiş hattı, 2 kapı, eklenti (demo kapalı) • sabit dünya hareketli dünyayla uyumlu')
    rota(engel)
    baglanti(engel,'Kapılar açık, geçişler yol verirken erişilebilir hedef sayısı')
    filo(engel,[],yollar+kapilar)
    planlanabilir(engel)
    kapi_menzili()

# Otomatik kapi robot yaklasinca acilir. Global harita kapali paneli daha uzaktan isaretlerse planlayici
# kapiyi hic tetiklemeden dolasma yoluna doner; robot iki yol arasinda gidip gelir ve pili bitirir.
def kapi_menzili():
    tetik=float(re.search(r'abs\(u\.x-x\)<([\d.]+)',(ROOT/'src/v3/core.hh').read_text()).group(1))
    ortak=ROOT.parent/'movera_navigation/config/cart_nav2_overrides.yaml'
    al=lambda f:yaml.safe_load(f.read_text())['global_costmap']['global_costmap']['ros__parameters'].get(
        'obstacle_layer',{}).get('scan',{})
    tarama={**al(ortak),**al(ROOT/'config/akis_v3_nav.yaml')}
    menzil=tarama['obstacle_max_range']
    assert menzil<=tetik-1, f'global engel menzili {menzil} m, kapi tetigi {tetik} m: kapali kapi yolu keser'
    # silme menzili isaretlemeden uzunsa sehpa uzaklasinca haritadan silinir, robot ona geri doner
    sil=tarama['raytrace_max_range']
    assert sil<=menzil, f'silme menzili {sil} m > isaretleme {menzil} m: sehpalar haritadan silinir'
    print(f'Kapılar • {tetik} m kala açılır, global haritaya engel en çok {menzil} m öteden işlenir')

# config/akis_v3_nav.yaml: global haritada ayak izi payi -> NavFn ic yaricapi (yarim genislik 0.77 + pay)
def planlanabilir(engel):
    pay=yaml.safe_load((ROOT/'config/akis_v3_nav.yaml').read_text())['global_costmap']['global_costmap'][
        'ros__parameters']['footprint_padding']
    ic=.77+pay
    F=yaml.safe_load((ROOT/f'config/{DOSYA[3]}').read_text(encoding='utf-8'))
    st=F['stations']
    # butun sehpalar yerinde (hedefin kendi sehpasi dahil: almaya gelirken o da durur)
    sehpalar=[sehpa_kutusu(s['x'],s['y'],s['yaw']) for s in st.values() if s['type']!='charge']
    r=raster(engel+sehpalar,.10,ic)
    def pt(p):return (round((p[1]+1)*10),round((p[0]+1)*10))
    ev=pt(F['home'][:2])
    assert r[ev]==0, 'ev noktasi planlayici icin engelde'
    todo=deque([ev]); r[ev]=2
    while todo:
        j,i=todo.popleft()
        for y,x in ((j-1,i),(j+1,i),(j,i-1),(j,i+1)):
            if 0<=y<r.shape[0] and 0<=x<r.shape[1] and not r[y,x]:
                r[y,x]=2; todo.append((y,x))
    for n,s in st.items():
        if s['type']=='charge': continue
        q=(s['x']-PREDOCK*math.cos(s['yaw']),s['y']-PREDOCK*math.sin(s['yaw']))
        assert r[pt(q)]==2, f'{n}: hazirlik noktasina (ic yaricap {ic:.2f} m, butun sehpalar yerinde) plan yok'
    print(f'Planlayıcı • iç yarıçap {ic:.2f} m (pay {pay} m): bütün sehpalar yerindeyken her hazırlık noktasına yol var')

def parse_v3(name):
    """V3 dunyasi: hareketli modeller cok linkli; link/eklem adlari ayni modelde tekil."""
    root=ET.parse(ROOT/'worlds'/name).getroot()
    assert root.tag=='sdf' and root.get('version')=='1.9'
    world=root.find('world')
    ms={m.get('name'):m for m in world.findall('model')}
    assert len(ms)==len(world.findall('model'))
    for m in ms.values():
        for typ in ('link','joint'):
            names=[p.get('name') for p in m.findall(typ)]
            assert len(names)==len(set(names)), m.get('name')
    ms['__world__']=world.get('name')
    return ms


if __name__=='__main__':
    kontrol()
