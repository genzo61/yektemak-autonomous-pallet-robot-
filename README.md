# MOVERA — Otonom Palet Taşıma Robotu (ROS 2 Jazzy + Gazebo Harmonic)

Depoda kendi konumunu bulan, paleti LiDAR ile tespit edip altına giren, kaldırıp hedefe taşıyan ve bırakan otonom bir AMR'nin simülasyonu.

![Depo genel görünüm](docs/images/depo_genel.jpg)

| Robot | Yüklü taşıma | SLAM haritası |
|---|---|---|
| ![Robot](docs/images/robot.jpg) | ![Palet taşıma](docs/images/palet_tasima.jpg) | ![Harita](docs/images/slam_harita.png) |

## Kurulum (Ubuntu 24.04 + ROS 2 Jazzy + Gazebo Harmonic)

`ubuntu24-jazzy-harmonic` dalı projeyi Ubuntu 24.04'e taşır. Humble + Gazebo Classic 11 sürümü
`main` dalında duruyor (Ubuntu 22.04).

```bash
sudo bash tools/setup_ubuntu2404.sh      # ROS 2 Jazzy, Gazebo Harmonic, Nav2, ros_gz, gz_ros2_control, Node
source tools/env_jazzy.sh                # her yeni terminalde (NVIDIA offload dahil)
colcon build --symlink-install
source tools/env_jazzy.sh
git clone https://github.com/genzo61/Fleet_Manegment_Web.git web   # panel ayrı repoda; web/ git dışıdır
(cd web && npm ci && npm run build)      # panel -> web/dist (filo backend'i sunar)
curl -LsSf https://astral.sh/uv/install.sh | sh   # filo backend'i (fleet/) uv ile calisir
(cd fleet && uv sync --frozen)
```

Panel başka bir klasördeyse launch dosyaları onu `MOVERA_PANEL_DIR=<panel>/dist` ile bulur.

Windows'ta WSL2 ile kurulum (bellek ayarı, ekran kartı, kaldırma): [docs/WSL_SETUP.md](docs/WSL_SETUP.md).

Classic'ten Harmonic'e değişenler:

| Classic (Humble) | Harmonic (Jazzy) |
|---|---|
| `gazebo_ros` gzserver/gzclient | `gz sim` (`movera_gazebo/launch/gz_common.py`) |
| `spawn_entity.py` | `ros_gz_sim create` |
| `libgazebo_ros_ray_sensor` / imu / camera | gz `gpu_lidar` / `imu` / `camera` + `ros_gz_bridge` (topic adları aynı) |
| `gazebo_ros2_control` + `position_pid` lift | `movera_lift_controller` gz eklentisi: kuvvetle PID, profilden aynı kazançlar, konu yine `lift_controller/commands`. `gz_ros2_control` sadece `joint_states` için |
| `libmovera_planar_drive.so` (gövde hızını zorlar) | gz-sim sistemi; gövdeye kuvvet/tork uygular (PI hız takibi). Harmonic'te model hız komutu lift eklemini donduruyordu |
| `libmovera_pallet_attacher.so` | aynı davranış, gz-sim `DetachableJoint` ile |
| `/gazebo/set_entity_state`, `/spawn_entity`, `/delete_entity` | `/gz/set_pose`, `/gz/create`, `/gz/remove` (`movera_fleet_bridge/gz_entities.py`) |
| `Gazebo/Blue` malzeme scriptleri | URDF rengi (`body_color` → `movera_body`) |
| `killall -9 gzserver gzclient` | `pkill -9 -f 'gz sim'` |

`tools/env_jazzy.sh` varsayılan DDS olarak CycloneDDS seçer (Fast DDS ile tek robotta bile Nav2
lifecycle aktivasyonu takıldı). Nav2 Jazzy: plugin adları `paket::Sınıf` biçiminde, `plugin_lib_names`
listesi yok, haritayı launch argümanı verir.

CycloneDDS bu makinede **yalnız loopback + unicast** çalışacak şekilde ayarlanır (`env_jazzy.sh`,
`fleet_demo`/`port_demo`). LAN multicast ile ~90 süreç her paketle uyanıyordu, ayrıca simülasyon
trafiği yerel ağa sızıyordu. Gerçek robot ya da çok makineli kurulumda `CYCLONEDDS_URI`'yi kendiniz verin.
Dünyalar DART fiziğini `bullet` çarpışma algılayıcısıyla kullanır (varsayılan FCL'de 2 robotta RTF 0.4–0.5 idi).

**Jazzy doğrulama durumu (2026-11-29):** tek robot, lift, palet, SLAM, iki palet görevi ve 2 robotlu filo
demosu (15 dk, RTF 0.42–0.59) geçti. 3 robotlu `port_demo`'da toplam CPU doyuyor (RTF 0.11–0.19);
optimizasyon bekliyor. ArduPilot SITL ile 1 robot kısa testte arm + GUIDED oldu ve göreve başladı. Ayrıntılar:
[docs/migration/results_jazzy.md](docs/migration/results_jazzy.md),
[docs/migration/AUDIT_JAZZY.md](docs/migration/AUDIT_JAZZY.md).

Demoyu tekrar başlatırken önceki (yarıda kesilmiş) koşunun filo durumu sqlite'tan geri yüklenir ve
paletler için kurtarma alarmı açılır. Temiz başlangıç için `fresh_db:=true` verin.

Hibrit dizüstünde (Intel + NVIDIA, PRIME on-demand) launch dosyaları Gazebo'yu NVIDIA'da render eder.
`gui:=false` iken sunucu `--headless-rendering` ile çalışır (LiDAR'lar GPU'da render edilir).

## Docker ile (başlıksız, tek komut)

```bash
cp .env.example .env        # parolaları değiştirin (isteğe bağlı; varsayılanlar sadece yerel deneme içindir)
docker compose up --build   # fleet (FastAPI) + web (nginx) + ros (Gazebo gui:=false, Nav2, ajanlar, köprü)
```

`web` imajı [web reposundan](https://github.com/genzo61/Fleet_Manegment_Web) derlenir (varsayılan: GitHub'daki `main`). Yerel bir kopyadan derlemek için
`MOVERA_WEB_CONTEXT=./web` verin.

Panel: http://localhost:8080 (kullanıcı `admin`, parola `MOVERA_ADMIN_PASSWORD`). Simülasyonsuz, sadece
backend + panel: `MOVERA_FLEET_CLOCK=wall docker compose up --build fleet web`.

| İmaj | Dockerfile | Notlar |
|---|---|---|
| `movera-fleet` | `fleet/Dockerfile` | çok aşamalı (uv), root olmayan, `/healthz` sağlık kontrolü, veri `/data` biriminde |
| `movera-web` | [web reposu](https://github.com/genzo61/Fleet_Manegment_Web) `Dockerfile` | Vite derlemesi + nginx-unprivileged; `/api/` (REST + WS) `FLEET_UPSTREAM`'e aktarılır |
| `movera-ros` | `src/docker/Dockerfile` | `ros:jazzy-ros-base`, rosdep, colcon; root olmayan, Gazebo + köprü süreç sağlık kontrolü |

Geliştirme ortamı: `.devcontainer/` (ROS 2 Jazzy + uv + Node 22; VS Code "Reopen in Container").

**CI** (`.github/workflows/ci.yml`): yol filtreleriyle yalnız değişen parça çalışır; fleet (ruff, mypy, pytest
kapsam ≥ %80, OpenAPI güncel mi), ros (colcon build + test). Web paneli ve mobil uygulamanın CI'ı kendi
repolarında çalışır. main dalına push'ta imajlar
GHCR'a (`ghcr.io/<sahip>/movera-*`) yayınlanır. Elle tetiklenen `sim-smoke` işi compose ile başlıksız
simülasyonu kaldırıp robotların hazır olmasını bekler. `pre-commit install` yerel kontrolleri kurar
(`.pre-commit-config.yaml`); Dependabot haftalık güncelleme açar.

## Ne yapıyor?

Tek komutla robot şu döngüyü insan müdahalesi olmadan tamamlar: park alanından çıkar, Nav2 ile paletin önüne gider, ön LiDAR ile paletin iki rayını bulup konumunu ölçer, rayların arasından paletin altına girer, lift'i kaldırır, yük moduna geçer (büyük footprint, %60 hız), paleti bırakma istasyonuna taşır, indirir, altından çıkar ve sıradaki göreve geçer. Bütün görevler bitince parka döner.

Başsız (headless) Gazebo testinde iki palet görevinin ölçülen sonuçları şöyle: paletin altına girme hatası 0.5 cm'nin altında, bırakma hatası 1–7 cm, parka dönüş hatası yaklaşık 6 cm.

## Filo yönetimi (2 robot + operatör paneli)

![Operatör paneli](docs/images/panel_v2_genel_bakis.png)

36 × 24 m'lik bir fabrikada iki robot, merkezi bir filo yöneticisi ve tarayıcıda çalışan bir React operatör paneli var. Malzeme akışı şöyle: **mal kabul** (IN, tırdan gelen paletler) → **depo** (ST) → **üretim hattı** (PL) → **sevkiyat** (OUT). Ayrıca her robotun bir şarj istasyonu (CH) var.

Filo backend'i (`fleet/`, FastAPI) ROS'tan bağımsız ayrı bir süreçtir; launch dosyası onu `uv run` ile başlatır ve `fleet_bridge` düğümü ROS konularını ona WebSocket ile taşır. rosbridge artık gerekmez (`rosbridge:=true` ile isteğe bağlı açılır).

**Tek komutla tam demo:**

```bash
ros2 launch movera_bringup fleet_demo.launch.py
# tarayıcıda: http://localhost:8080
```

| Argüman | Etkisi |
|---|---|
| `auto:=true` | Otomatik üretim açılışta açık olur |
| `gui:=false` | Gazebo penceresi kapanır, sistem hafifler |
| `rviz:=true` | İki robotu aynı haritada gösteren RViz açılır |

Robotlar ve Nav2 yaklaşık bir dakikada ayağa kalkar. Panelde iki robot kartı "Hazır" olunca görev verebilirsin.

**Panel girişi.** Panel kullanıcı adı ve parolayla açılır. Kullanıcılar veritabanında (PostgreSQL ya da filo sqlite dosyası) tutulur, parola sadece PBKDF2 özeti olarak saklanır; oturum HttpOnly çerezde tutulur. İlk admin'i script ile oluştur, sonrakileri paneldeki **Kullanıcılar** ekranından ekle:

```bash
uv run --project fleet python fleet/scripts/add_user.py ali admin   # roller: admin | operator | technician | erp | viewer
```

| Rol | Yapabildikleri |
|---|---|
| `admin` | Her şey: kullanıcılar, lisans, çalışma modu, entegrasyon, denetim kaydı |
| `operator` | Filo kontrolü (e-stop, robot gönderme, atama), sipariş, alarm çözme |
| `technician` | Bakım iş emirleri, alarm çözme; filo kontrolü yok |
| `erp` | Sipariş ve envanter (ERP lokasyon); robotlara/e-stop'a müdahale edemez |
| `viewer` | Sadece izleme |

**PostgreSQL (isteğe bağlı).** `DATABASE_URL` verilirse kullanıcılar, lisans ve denetim kaydı PostgreSQL'de tutulur (pgAdmin ile görülebilir). Verilmezse filo sqlite dosyası kullanılır. Eski `~/.config/movera/users.yaml` varsa ve tablo boşsa ilk açılışta içe aktarılır.

```bash
docker compose -f fleet/docker/compose.postgres.yml up -d          # ya da var olan PostgreSQL'de bir veritabanı
export DATABASE_URL=postgresql+psycopg://movera:movera@localhost:5433/movera
(cd fleet && uv run alembic upgrade head)
uv run --project fleet python fleet/scripts/add_user.py ali admin
```

**Ürün lisansı.** Lisans Ed25519 ile imzalı tek satırlık bir metindir (müşteri, bitiş tarihi, en fazla kullanıcı/robot, açık modüller: `insights`, `maintenance`, `analytics`, `erp`). Panelde **Lisans** ekranından ya da `PUT /api/v2/license` ile yüklenir. Lisans yoksa demo modu çalışır (3 kullanıcı, tüm modüller). Süre bitince 14 gün tolerans tanınır, sonra panel salt okunur olur; **acil durdurma her zaman çalışır**. Lisans üretmek (yalnız lisans veren taraf; özel anahtar `~/.config/movera/license_signing_key`, repoya girmez, yedekleyin):

```bash
uv run --project fleet python fleet/scripts/gen_license.py sign --customer "Müşteri A.Ş." --site "Akış" \
    --expires 2028-01-01 --max-users 10 --max-robots 4 --modules insights,maintenance,analytics,erp
```

**Panelden neler yapılır?**
- **Genel bakış:** KPI şeridi (aktif sipariş, saatlik palet, filo kullanımı, açık alarm) ve yakınlaştırılabilir canlı harita var. Robotlar yön oku ve durum gifiyle çizilir; bölge kilitleri ve trafik beklemeleri de haritada görünür. Bir robota dokununca ayrıntısı açılır.
- **Siparişler:** Siparişler filtrelenebilir. Her siparişin zaman çizelgesi vardır (kabul → atandı → alındı → teslim). Siparişler onaylı olarak iptal edilebilir, elle de sipariş verilebilir.
- **Alarm merkezi:** Palet robotta kalırsa kurtarma sihirbazı çalışır: robot boşaltılır, paletin konduğu istasyon seçilir, kayıt onaylanır.
- **Diğer ekranlar:** robotlar (RTK, Pixhawk, kapasite), envanter (ERP kodları, CSV), entegrasyon sağlığı (yalnız admin: webhook, dead olaylar) ve analitik.
- **Her ekranda:** onaylı **ACİL DURDUR**, e-stop / "atama duraklatıldı" / "veri bayat" bantları, TR/EN dil seçimi, koyu/açık tema, tablet düzeni.
- Haritada önce paletli bir istasyona, sonra boş bir istasyona dokunursan sipariş formu açılır. Robot seçmezsen filo, palete en yakın boştaki robotu seçer.
- **Otomatik üretim** açıkken filo akışı kendisi yürütür: mal kabulden depoya, depodan üretime, üretimden sevkiyata. Üretim hattındaki palet 45 sn "işlenir". Sevkiyattaki palet 30 sn sonra tırla gider, mal kabule yeni palet olarak geri gelir. Böylece demo sonsuz döngüde çalışır.
- Robot kartındaki **Durdur** o robotu, üst çubuktaki **ACİL DURDUR** bütün filoyu durdurur (ikisi de onay ister). Kaldırınca robotlar kaldıkları yerden devam eder. Acil durdurma kalıcıdır: filo yeniden başlasa bile sürer.
- Bataryası %30'un altına düşen robota görev verilmez, şarja gider. %80'e gelince tekrar görev alır. Batarya simüle ediliyor: yol aldıkça, yüklüyken daha hızlı düşer.

**Nasıl çalışıyor?**

| Parça | Görevi |
|---|---|
| `fleet/` (`movera_fleet`) | Filo backend'i: görev kuyruğu, robot seçimi, bölge kilitleri, palet takibi, batarya politikası, otomatik üretim, kalıcılık, REST API v2 + canlı WebSocket (FastAPI, ROS'tan bağımsız, birim testli) |
| `movera_fleet_bridge/fleet_bridge.py` | ROS köprüsü: ROS konularını filo backend'ine taşır, `/fleet/state`'i saniyede 2 kez yayınlar |
| `movera_tasks/robot_agent.py` | Her robotta bir tane: filodan görev alır, Nav2 + LiDAR docking ile yapar, durumunu ve bataryasını bildirir |
| [Web paneli](https://github.com/genzo61/Fleet_Manegment_Web) | React operatör paneli (ayrı repo): canlı durumu `/api/v2/ws`'den okur, bütün komutları oturumlu REST API v2 ile gönderir (filo backend'i aynı kökenden sunar) |

**Bölge kilitleri (trafik yönetimi).** Mal kabul, depo, üretim ve sevkiyat sıraları birer bölgedir. Bir robot bir bölgede palet alırken ya da bırakırken diğer robot o bölgeye girmez: ana koridordaki bekleme noktasında sırasını bekler (panelde bölge kesikli çizgiyle "Robot X çalışıyor" diye görünür). Robot bölgeden 4 m uzaklaşınca kilit sıradaki robota geçer. Bu, dar istasyon sıralarında iki robotun karşı karşıya gelip kilitlenmesini önler. Ana koridorda ise robotlar birbirini LiDAR ile görüp Nav2 ile kaçar.

Bütün mesajlar `std_msgs/String` içinde JSON taşır. Böylece panel ek mesaj paketi derlemeden doğrudan konuşabilir. Komut satırından görev vermek için:

```bash
ros2 topic pub --once /fleet/command std_msgs/msg/String "{data: '{\"cmd\":\"create_task\",\"pick\":\"IN_1\",\"drop\":\"ST_3\"}'}"
ros2 topic echo /fleet/state
```

**Paneli değiştirmek istersen:** panel [Fleet_Manegment_Web](https://github.com/genzo61/Fleet_Manegment_Web) reposunda, mobil uygulama
[Fleet_Manegment_Mobile](https://github.com/genzo61/Fleet_Manegment_Mobile) reposunda geliştirilir. İkisi de backend'le sadece REST API v2 üzerinden konuşur
ve API istemcisini `api/openapi.yaml` kopyasından üretir. Backend'de uç nokta değişirse önce
`cd fleet && uv run python -m movera_fleet.api.export`, sonra o repolarda `npm run sync:api && npm run gen:api`.
Panelin uçtan uca testleri bu reponun `fleet/` klasörünü `FLEET_DIR` ile bulur.

Filo backend'i tek başına (simülasyonsuz, duvar saatiyle):

```bash
cd fleet
uv run movera-fleet --stations ../src/movera_fleet_bridge/config/stations.yaml --panel-dir ../web/dist --panel-port 8080   # web/ = panel reposunun kopyası
uv run pytest        # backend testleri
```

**Fabrikayı değiştirmek:** `tools/generate_factory.py` dosyasındaki istasyonları, rafları ve duvarları düzenleyip çalıştır. İstasyon listesi `movera_fleet_bridge/config/stations.yaml` dosyasına da yazılır. Haritayı yeniden çıkarmak için:

```bash
W=$(ros2 pkg prefix movera_gazebo)/share/movera_gazebo/worlds/factory.world
ros2 launch movera_gazebo sim.launch.py world:=$W x:=0 y:=0
ros2 launch movera_navigation scan_filter.launch.py
ros2 launch movera_navigation slam.launch.py
ros2 run movera_tasks map_explorer --ros-args --params-file \
  $(ros2 pkg prefix movera_tasks)/share/movera_tasks/config/factory_explore.yaml
ros2 run nav2_map_server map_saver_cli -f src/movera_navigation/maps/factory
```

**Koridor trafiği.** İki görevdeki robot birbirine 2.4 m'den fazla yaklaşırsa öncelikli olan devam eder, diğeri durup yol verir. Önce yüklü robot geçer, ikisi de aynıysa görevi daha eski olan. Aralarındaki mesafe 3.2 m'yi geçince bekleyen robot devam eder. Panelde bekleyen robotun kartında "Yol veriyor" rozeti ve haritada sarı kesikli halka görünür. Kilitlenmeye karşı bir robot en fazla 25 sn bekletilir. Yol verme sadece Nav2 sürüşünü durdurur, palet altındaki docking ve lift hareketleri asla yarıda kesilmez.

**Palet altında güvenlik.** Robot paletin altındayken bir hata olursa (lift kalkamazsa, palet kilitlenemezse) önce lift'i indirir, sonra **düz geri** çıkar. Palet altındayken asla yerinde dönmez, parka dönüş de ancak paletten çıktıktan sonra başlar. Acil durdurmada geçen süre zaman aşımlarına sayılmaz, durdurma kaldırılınca robot kaldığı yerden devam eder.

**Önce eski Gazebo'yu kapat.** Daha önceki bir denemeden kalma bir `gz sim` açıksa yeni launch kendi Gazebo'sunu açamaz ve robotları o **eski dünyaya** ekler. Robotlar fabrika haritasıyla başka bir dünyada konum bulmaya çalışır, panelde saçma yerlerde görünür ve tıkanırlar. Launch artık bu durumu algılayıp duruyor ve şu komutu öneriyor:

```bash
pkill -9 -f 'gz sim'
```

Filo yöneticisi de açılışta Gazebo'da fabrika dünyasının yüklü olduğunu doğrular ve sonucu panelin olay akışına yazar.

**Performans.** Gazebo, iki Nav2 yığını ve rosbridge birlikte ağır bir yük. Bilgisayar zorlanırsa ilk iş `gui:=false` ile Gazebo penceresini kapat, panel haritayı zaten gösteriyor.

## Karma ve açık saha: mecanum araba, hibrit konumlama ve RTK (tek robot)

![Karma saha, hybrid](docs/images/mixed_site_hybrid.png)

İki saha paketi, robot MOVERA taşıma arabası:

* `movera_site_mixed`: 18 × 18 m depo (RTK yok) + 5 m kapı (RTK FLOAT) + açık avlu (RTK FIX).
  Robot depodan avluya çıkıp geri döner. Konum kaynağı, kapalı alanda LiDAR + harita ile açık
  alanda RTK arasında kesintisiz değişir (`localization:=hybrid`).
* `movera_site_outdoor`: 50 × 34 m çitli konteyner sahası, sadece RTK + teker + IMU
  (`localization:=gnss`).

Ölçülen sonuçlar:

* Karma saha, hybrid: 5/5 hedef, varış hatası 8–13 cm, konum hatası RMS 11 cm. Aynı yolda
  sadece RTK kapalı alanda 46 cm'ye çıkıyor, teker odometrisi 14 m kaçıyor.
* Açık saha, gnss: 5/5 hedef, konum hatası RMS 3.5 cm.
* Karma saha SLAM ile haritalanıp RTK ile GNSS'e bağlandı (`mode:=mapping`, sonra `georef`):
  duvar hatası ortalama 3.3 cm, global kayma 2 cm'nin altında. Bu haritayla hybrid 5/5 hedef,
  konum hatası RMS 7.3 cm.

```bash
ros2 launch movera_site_mixed site.launch.py gui:=false            # localization:=amcl|gnss ile karşılaştır
ros2 launch movera_site_outdoor site.launch.py gui:=false
```

Ayrıntılar ve ölçümler: [docs/MIXED_SITE.md](docs/MIXED_SITE.md).

## Eski karma demo: kapalı depo ↔ açık avlu, hibrit konumlama (eski robot)

![Karma saha](docs/images/karma_saha.jpg)

32 × 18 m'lik küçük bir saha (`tools/generate_mixed.py`): çatılı depo (RTK yok), kapı ve
bina yanı (RTK FLOAT), açık avlu (RTK FIX, konteyner gölgesinde FLOAT). Robot paleti depodan
alıp avluya taşır, sonra geri döner. Konum kaynağı çalışırken değişir:

* İçeride 2D LiDAR + harita (AMCL) kullanılır.
* Kapıda AMCL ve RTK birlikte kullanılır.
* Dışarıda RTK kullanılır.

İkisini `movera_localization` hakemi süzüp tek bir robot_localization EKF'sine verir. Odometri
gerçekçi olsun diye kayar (`odom:=drift`).

```bash
pkill -9 -f 'gz sim'
ros2 launch movera_bringup mixed_demo.launch.py gui:=false        # localization:=amcl|gnss ile karşılaştır
ros2 topic echo /robot1/localization/status
python3 tools/plot_localization.py ~/.ros/movera_mixed/localization_hybrid_*.csv
```

Ayrıntılar ve kurallar: [docs/HYBRID_LOCALIZATION.md](docs/HYBRID_LOCALIZATION.md);
ölçümler: [docs/migration/results_hybrid.md](docs/migration/results_hybrid.md).

## Kapalı depo: mecanum taşıma arabası, SLAM → Nav2 (tek robot)

![MOVERA taşıma arabası](docs/images/cart_render.png)

2.4 × 1.4 m low-profile mecanum araba. İki 270° LiDAR'ı çapraz köşelerde, IMU'su var ve teker
odometrisi kayıyor. 36 × 22 m raflı depoda iki adım çalışır:

1. 221 m'lik rotayı gezip slam_toolbox ile harita çıkarır.
2. Bu haritayı temizler, raflara yasak bölge koyar ve Nav2'yi (AMCL Omni + MPPI Omni) çalıştırır.

Ground truth bilindiği için hata ölçülür:

* Harita duvar hatası ortalama 3.8 cm (hücrelerin %95'i 10 cm içinde).
* SLAM konum hatası RMS 6.6 cm. Aynı yolda teker odometrisi 12 m kaçıyor.
* Nav2 5 hedefin 5'ine de vardı, varış hatası 2–14 cm.

Üst tablası 60 mm kalkar. Araba dört ayaklı bir yük sehpasının altına girer, onu yerden keser,
taşır ve bırakır ([docs/CART_LIFT.md](docs/CART_LIFT.md)).

![Depo](docs/images/indoor_depo_genel.jpg)

```bash
ros2 launch movera_site_indoor site.launch.py mode:=mapping gui:=false out_dir:=$HOME/movera_slam
ros2 run movera_mapping map_report --slam $HOME/movera_slam/slam_map.yaml \
  --truth src/movera_site_indoor/maps/indoor_warehouse_truth.yaml \
  --route src/movera_site_indoor/config/indoor_warehouse_route.yaml \
  --csv $HOME/movera_slam/trajectory_mapping.csv --out $HOME/movera_slam/report \
  --nav $HOME/movera_slam/slam_map_nav.yaml
ros2 launch movera_site_indoor site.launch.py mode:=navigation gui:=false \
  map:=$HOME/movera_slam/slam_map_nav.yaml out_dir:=$HOME/movera_nav
```

Aynı haritada filo ve web panelinden sipariş (sehpa taşıma):

```bash
ros2 launch movera_site_indoor site.launch.py mode:=fleet gui:=false rviz:=true \
  map:=$HOME/movera_slam/slam_map_nav.yaml out_dir:=$HOME/indoor_fleet orders:=false
```

Ayrıntılar ve ölçümler: [docs/INDOOR_SLAM.md](docs/INDOOR_SLAM.md).

Üç sahada (kapalı / karma / açık) haritalama, navigasyon ve sehpa taşıma; RViz izleme görünümü
(`rviz:=true`) ve uçtan uca kontrol sonuçları: [docs/CART_AUTONOMY.md](docs/CART_AUTONOMY.md).

## Liman senaryosu: açık alan, RTK-GNSS, 4 köşe LiDAR, 3 robot

![Liman paneli](docs/images/liman_panel.jpg)

| Şarjdaki 3 robot (4 köşe LiDAR) | Liman sahası |
|---|---|
| ![Robotlar](docs/images/liman_robotlar.jpg) | ![Saha](docs/images/liman_saha.jpg) |

**Pixhawk SITL ile liman (`autopilot:=ardupilot`).** Her robotun kartında RTK durumu ve Pixhawk modu (GUIDED, ARM, EKF sağlığı, konum hatası) görünür.

| Operatör paneli (3 robot, Pixhawk · GUIDED) | Gazebo liman sahası |
|---|---|
| ![Pixhawk liman paneli](docs/images/pixhawk_liman_panel.png) | ![Pixhawk liman Gazebo](docs/images/pixhawk_liman_gazebo.png) |

64 × 40 m'lik açık bir liman sahası. Akış şöyle: **giriş kapısı** (GATE, tırdan gelen paletler) → **konteyner sahası** (YARD, iki konteyner bloğunun arasındaki "sokak") → **konteyner doldurma** (CNT, kapısı açık konteynerler) → **rıhtım** (QUAY, kren altında gemiye yükleme). Sahada 3 robot ve 3 şarj istasyonu var.

```bash
pkill -9 -f 'gz sim'
ros2 launch movera_bringup port_demo.launch.py
# tarayıcıda: http://localhost:8080
```

İleri simülasyon modülleri limanda varsayılan olarak açıktır: hareketli iki yaya
ve bir forklift (`actors:=false` ile kapatılır); yağmur/sis LiDAR modeli; LiDAR odometrisi; RGB kamera ve
palet fiducial kimliği; REST API; metrikler ve isteğe bağlı rosbag. Ayrıntılı
kullanım için [Faz 5 modülleri](docs/PHASE5_MODULES.md) belgesine bakın.

Nav2/Gazebo yükü olmadan 10 robotluk filo ve 5 aktif + 5 şarj yedeği politikasını
çalıştırmak için:

```bash
ros2 launch movera_extensions light_fleet.launch.py
```

| Argüman | Etkisi |
|---|---|
| `robots:=2` | Robot sayısı (1–3). Bilgisayar zorlanırsa azalt |
| `gui:=false` | Gazebo penceresi kapalı, çok daha hafif |
| `auto:=true` | Otomatik akış açılışta başlar |
| `profile:=port_large` | Büyük liman robotu (1.6 × 0.9 m, 350 kg, 1.5 m/s boş / 1.0 m/s yüklü) + 2.4 × 1.4 m iki raylı skid yük. Varsayılan `small` eski demo |
| `autopilot:=ardupilot` | Her robotta Pixhawk = ArduPilot Rover SITL (EKF3 konum, GUIDED hız, geofence, failsafe). Kurulum: [docs/ARDUPILOT_SITL.md](docs/ARDUPILOT_SITL.md) |
| `extensions:=false` / `actors:=false` | Faz 5 modülleri / hareketli aktörler kapalı |
| `rmw:=fastrtps` | DDS seçimi (varsayılan CycloneDDS, aşağıya bakın) |

**Robot profili (tek doğruluk kaynağı).** `src/movera_description/config/profiles/{small,port_large}.yaml`
gövde, teker, lift, LiDAR, footprint, yük, docking, hız ve batarya değerlerini tutar.
URDF (xacro `profile` argümanı), lift PID'i (`kp = m·w²`, `kd = 2·z·w·m`, w≈26 rad/s, z≈0.65),
`scan_merger`/`laser_filter` kutuları, docking geometrisi, Nav2 footprint ve hızları,
palet bağlayıcı toleransı, skid modeli ve liman istasyon yerleşimi
(`tools/generate_port.py`: istasyon aralığı ≥ yük boyu + yüklü dönüş çapı) bundan türetilir
(`movera_tasks/robot_profile.py`, birim testli). Ölçülen: büyük profilde GATE_1 → YARD_3
docking hatası −0.5 / +0.2 cm, boş 1.5 m/s, yüklü 1.0 m/s.

**Güvenlik katmanları (liman).** Nav2 `collision_monitor`: kısa durma çokgeni, uzun yavaşlama
çokgeni (%40) ve dinamik footprint'li (boş/yüklü) `approach` (çarpışmaya 1.2 s kala dur).
Costmap filtreleri: keepout (kapı boşluğu + rıhtım kenarı) ve hız bölgeleri (istasyon çevresi
%40, kren altı %50, giriş bölgesi %60). Kapı boşluğu haritada da sanal duvardır. ArduPilot
modunda ikinci katman çokgen geofence (ihlalde HOLD). Ölçülen: önüne ani kutu çıkınca 1.22 m/s'den
yavaşlayıp kutuya ~43 cm kala durdu, kutu kalkınca devam etti.

**DDS: CycloneDDS (varsayılan).** Fast DDS ile 3 robotta gzserver içindeki `cmd_vel`
aboneliği yük altında mesaj almayı bıraktı; eski `planar_move` son docking komutunu (0.02 m/s)
sonsuza dek uyguladı, yüklü robot dönemedi ve kapıdan sahanın dışına süründü. Aynı senaryo
CycloneDDS ile sorunsuz. Ayrıca sürüş artık kendi eklentimiz `movera_planar_drive`: komut
0.5 s gelmezse robot durur. Komut satırından izlerken: `export RMW_IMPLEMENTATION=rmw_cyclonedds_cpp`.

**Ek kurulum:** `sudo apt install -y ros-jazzy-robot-localization`

**Konum bulma: RTK-GNSS + IMU + odometri.** Açık sahada duvar az olduğu için AMCL yerine gerçek RTK'lı AMR'lerdeki zincir kullanılıyor. `rtk_simulator` RTK alıcısını taklit edip `gnss/fix` (NavSatFix) yayınlar. `navsat_transform_node` bunu harita koordinatına çevirir, `ekf_node` da IMU yönü ve tekerlek odometrisiyle birleştirip `map → robotX/odom` dönüşümünü yayınlar. Dünyanın orijini GNSS datumudur (40.965° K, 27.000° D), Gazebo'nun x ekseni doğuyu, y ekseni kuzeyi gösterir.

**RTK durumları gerçek alıcı gibi davranır:**

| Durum | Ne zaman | Hata | Robot |
|---|---|---|---|
| FIX | Açık gökyüzü, taze baz istasyonu düzeltmesi | ~1.5 cm | Tam hız |
| FLOAT | Konteyner sokağı, kren altı, ofis yanı, düzeltme 5–30 sn eski ya da bağlantı dönünce yakınsama | ~25 cm + yavaş kayma | %35 hız |
| SINGLE | Düzeltme 30 sn'den eski, konteyner içi | ~1.8 m | %15 hız (emekleyerek çıkar) |
| Sinyal yok | Nadir, kısa alıcı kesintisi | konum yok | Durur, sinyal gelince devam eder |

Baz istasyonu bağlantısı ara sıra kendiliğinden kopar. Panelin üst şeridindeki **RTK baz istasyonu** düğmesiyle istasyonu elle de kapatabilirsin: robotlar önce FLOAT'a, 30 sn sonra SINGLE'a düşer ve yavaşlar. Açınca birkaç saniye yakınsayıp FIX'e döner. Her robotun RTK durumu, hata payı ve uydu sayısı kartında görünür. Docking ve lift RTK'dan etkilenmez, çünkü onlar paletin kendisine göre LiDAR ile yapılır.

Testte ölçülen konum hatası FIX'te yaklaşık **2.5 cm**, FLOAT'ta yaklaşık 30 cm.

**4 köşe LiDAR.** Her köşede çapraz yöne bakan, 270° görüşlü bir 2D LiDAR var, yani kör nokta yok. `scan_merger` dördünü tek bir 360° taramada birleştirir. `scan` Nav2 için (taşınan paletin izdüşümü temizlenmiş), `scan_dock` docking için (sadece robotun kendi gövdesi temizlenmiş). Fabrika senaryosu ön ve arka LiDAR düzeniyle çalışmaya devam eder (`lidar_layout:=front_rear`).

**Liman sahasını değiştirmek:** `tools/generate_port.py` dosyasını düzenleyip çalıştır. Dünya, harita (dünya geometrisinden), istasyonlar, bölgeler, GNSS gölge bölgeleri ve panel haritası birlikte üretilir.

## Öngörüler (makine öğrenmesi) ve bakım

Filo backend'i görev geçmişi ve telemetriden modeller eğitir. Bunlar `fleet/src/movera_fleet/intelligence/` altında, yalnızca numpy ile yazıldı: modeller küçük, eğitim yaklaşık 150 ms sürer, imaj hafif kalır. Öneriler danışman niteliğindedir; filo çekirdeğinin davranışını değiştirmez.

| Modül | Yöntem | API |
|---|---|---|
| ETA tahmini | Ridge regresyon (mesafe, bölge, öncelik, günün saati), 5 katlı çapraz doğrulama, özellik önemi | `GET /insights/eta` |
| Talep tahmini | Holt-Winters, hafta içi/hafta sonu profil regresyonu ve mevsimsel naif arasından son gün geri testiyle otomatik seçim, %80 aralık | `GET /insights/forecast` |
| Anomali tespiti | Robot başına günlük görev süresi/ETA, hata oranı ve batarya tüketiminin medyan/MAD z skoru (robotun kendi geçmişi ve aynı gün filo) | `GET /insights/anomalies` |
| Batarya sağlığı | Görevdeyken tüketim hızından SoH eğilimi, %80 eşiğine kalan gün | `GET /insights/battery` |
| Filo boyutlandırma | M/M/c kuyruğu (Erlang C): robot sayısına göre kullanım ve bekleme, "ne olur" analizi | `GET /insights/sizing` |
| Trafik ısı haritası | Konum izleri ve iki robotun 2,5 m'den yakın geçtiği sıkışıklık noktaları | `GET /insights/heatmap` |
| Bakım (CMMS) | Çalışma saati / km / şarj çevrimi planları, iş emirleri; anomali, batarya ve geciken planlardan otomatik iş emri | `GET /maintenance`, `POST /maintenance/work-orders` |

Panelde **Öngörüler** ve **Bakım** ekranları var; mobil uygulamada da aynı adlı sekmeler bulunuyor (teknisyen iş emrini sahadan kapatabilir). Durum, veritabanının yanındaki `<db>.insights.json` dosyasına yazılır.

| Panel: Öngörüler | Panel: Bakım | Mobil |
|---|---|---|
| ![Öngörüler](docs/images/insights/web-insights.png) | ![Bakım](docs/images/insights/web-maintenance.png) | ![Mobil öngörüler](docs/images/insights/mobile-insights.png) ![Mobil bakım](docs/images/insights/mobile-maintenance.png) |

Boş bir sistemde modelleri görmek için sentetik geçmiş üretilebilir. Son robota bilerek batarya yıpranması ve yavaşlama eklenir; modellerin bunu bulması beklenir:

```bash
movera-fleet --config fleet.yaml --demo-history 14     # 14 günlük demo geçmişi
```

## ERP entegrasyonu (Faz 6)

Filo yöneticisi ERP/WMS sistemleriyle kimlik doğrulamalı bir REST API üzerinden konuşur. Bu API
(**v2**, varsayılan `127.0.0.1:8091`) fleet_manager sürecinin içinde çalışır.

- **Siparişler:** Doğrulama senkron yapılır. Geçerli sipariş `201` ve görev ID'si alır; geçersiz olan
  hemen `409/422` ve kodlu bir red sebebi alır. `Idempotency-Key` ve `external_ref` aynı siparişin iki
  görev açmasını engeller.
- **Olaylar:** Sipariş ve palet hareketleri imzalı webhook ile ERP'ye bildirilir (HMAC-SHA256, sıralı,
  tekrar denemeli). Kaçırılan olaylar `GET /events` ile çekilir; MQTT yayını isteğe bağlıdır.
- **Kalıcı veri:** Görevler, palet konumları, ID sayacı, e-stop ve alarmlar sqlite'ta tutulur, yeniden
  başlatmada korunur. Yeniden başlatmadan sonra görev atama, operatör onay verene kadar duraklatılmış
  başlar.
- **Palet takibi:** Bırakma başarısız olursa palet robotta görünür ve operatör için kurtarma alarmı
  açılır. Çalışan görev güvenli bir noktada iptal edilebilir.
- **Lokasyon eşleme:** İstasyon ↔ ERP lokasyon kodu eşlemesi `config/*erp_locations.yaml`
  dosyalarındadır.
- **Roller:** `erp` < `operator` < `admin`. API anahtarları repoya girmez (`fleet/scripts/gen_api_key.py`).

```bash
uv run --project fleet python fleet/scripts/gen_api_key.py sap erp   # çıkan satırı ~/.config/movera/api_keys.yaml'a ekle
ros2 launch movera_extensions light_fleet.launch.py mode:=erp
curl -s -X POST http://127.0.0.1:8091/api/v2/orders -H "Authorization: Bearer $KEY" \
  -H "Content-Type: application/json" -H "Idempotency-Key: SO-1-v1" \
  -d '{"external_ref": "SO-1", "pick_location": "PRT-GATE-01", "drop_location": "PRT-YARD-03"}'
python3 fleet/scripts/mock_erp.py --orders 20     # Mock ERP: sipariş + webhook + stok mutabakatı
```

Kurulum, curl örnekleri, webhook doğrulama ve Mock ERP: [docs/PHASE6_ERP.md](docs/PHASE6_ERP.md).
Tasarım: [docs/PLAN_PHASE6.md](docs/PLAN_PHASE6.md). API sözleşmesi: [docs/api/openapi.yaml](docs/api/openapi.yaml).

## Kurulum

Bkz. yukarıdaki **Kurulum (Ubuntu 24.04 + ROS 2 Jazzy + Gazebo Harmonic)**. Repo kökü doğrudan
workspace'tir (içinde `src/` var). Ubuntu 22.04 + Humble için `main` dalını kullanın.

## Kullanım

**Tam otonom demo (önerilen):**

```bash
ros2 launch movera_bringup sim_mission.launch.py
# başka terminalde durumu izle:
ros2 topic echo /mission/status
```

Çalışırken yeni görev eklemek için:

```bash
ros2 topic pub --once /mission/request std_msgs/msg/String "{data: 'pick_1:drop_2'}"
```

**Sadece navigasyon** (RViz'de "Nav2 Goal" ile hedef verebilirsin):

```bash
ros2 launch movera_bringup sim_navigation.launch.py
```

**Haritayı yeniden çıkarma:**

```bash
ros2 launch movera_bringup sim_mapping.launch.py
ros2 run movera_tasks map_explorer          # robotu rotada otomatik gezdirir
# (ya da: ros2 run teleop_twist_keyboard teleop_twist_keyboard)
ros2 run nav2_map_server map_saver_cli -f src/movera_navigation/maps/warehouse
```

Haritayı yeniden çıkarırsan palet istasyonlarını haritadan temizlemen gerekir (aşağıdaki "Tasarım kararları" bölümüne bak).

**Tek robotlu depo demosu (ilk sürüm):** `ros2 launch movera_bringup sim_mission.launch.py`

**Elle test komutları:**

```bash
ros2 launch movera_gazebo sim.launch.py                    # sadece Gazebo + robot
ros2 launch movera_description display.launch.py           # sadece RViz'de model
ros2 topic pub --once /lift_controller/commands std_msgs/msg/Float64MultiArray "{data: [0.10]}"
ros2 service call /pallet_attacher/attach std_srvs/srv/SetBool "{data: true}"
```

`gui:=false` ile Gazebo arayüzü, `rviz:=false` ile RViz kapatılabilir.

## Paketler

| Paket | İçerik |
|---|---|
| `movera_description` | URDF/Xacro: gövde, 4 teker, lift (prismatic), LiDAR'lar, IMU, ros2_control; robot profilleri (`config/profiles`); mecanum taşıma arabası (`movera_cart.urdf.xacro`, mesh'ler `tools/generate_cart_meshes.py`) |
| `movera_gazebo` | Depo dünyası, palet ve raf modelleri, simülasyon launch'ı |
| `movera_gazebo_plugins` | Palet bağlayıcı ve komut bekçili düzlemsel sürüş (`planar_drive`) Gazebo plugin'leri (C++) |
| `movera_navigation` | LiDAR filtresi, slam_toolbox, Nav2 parametreleri, harita, RViz; mecanum araba için Nav2 (`cart_navigation.launch.py`) |
| `movera_site_indoor` | Kapalı alan sahası: depo dünyası ve üreticisi, ground truth, rota, görev noktaları, `site.launch.py` (`mode:=mapping \| navigation`) |
| `movera_site_mixed` | Karma saha (depo + avlu): dünya ve üreticisi, GNSS'e bağlı harita, RTK / hakem bölgeleri, görev noktaları, `site.launch.py` (`localization:=hybrid \| amcl \| gnss`) |
| `movera_site_outdoor` | Açık saha (konteyner sahası): dünya ve üreticisi, GNSS'e bağlı harita, RTK bölgeleri, görev noktaları, `site.launch.py` (`localization:=gnss \| hybrid`) |
| `movera_mapping` | Kapalı alan SLAM: rota takipçisi, harita temizleme ve yasak bölge, ground truth'a göre harita/yörünge metrikleri, `map_report`, `nav_mission` (çekirdekler ROS'suz, testli) |
| `movera_tasks` | LiDAR palet tespiti, docking, görev yöneticisi, haritalama gezgini |
| `movera_bringup` | Tek robot (mapping / navigation / mission) ve filo (`fleet_sim`, `fleet_demo`) launch dosyaları |
| `movera_gnss` | RTK-GNSS alıcı modeli ve simülatörü, WGS84 ↔ UTM dönüşümü |
| `movera_localization` | Hibrit konumlama: AMCL ↔ RTK kaynak hakemi (bölge, RTK modu, tutarlılık kapısı, AMCL yeniden tohumlama, hız sınırı), kayan tekerlek odometrisi simülatörü, konum hatası izleyicisi |
| `movera_fleet_bridge` | ROS köprüsü (`fleet_bridge`), filo launch dosyaları, istasyon/filo ayarları, ERP lokasyon eşlemesi |
| `movera_autopilot` | ArduPilot Rover SITL bağlantısı: JSON fizik köprüsü, GUIDED hız, EKF3 → TF, geofence/arm/HOLD denetçisi, GNSS bozulma sürücüsü |
| `movera_extensions` | Faz 5: aktörler, hava/LiDAR koşulları, LiDAR odometrisi, palet kimliği, metrikler, REST API v1 (yerel, kimliksiz), 10 robot hafif filo |
| `fleet/` | Filo backend'i (Python 3.12, FastAPI, ROS'suz): çekirdek, sqlite kalıcılık, REST API v2, canlı WebSocket, webhook/MQTT olayları |
| [Fleet_Manegment_Web](https://github.com/genzo61/Fleet_Manegment_Web) | Ayrı repo: React + TypeScript operatör paneli (Tailwind, shadcn/ui, TanStack Query/Router, üretilmiş API istemcisi) |
| [Fleet_Manegment_Mobile](https://github.com/genzo61/Fleet_Manegment_Mobile) | Ayrı repo: Expo (React Native) operatör uygulaması: giriş, canlı robotlar, sipariş, alarmlar, bakım |
| `docs/api/` | API sözleşmesi: `openapi.yaml` (koddan üretilir), `asyncapi.yaml`, `events.schema.json` |

`fleet/scripts/mock_erp.py` Mock ERP'dir; `fleet/scripts/gen_api_key.py` API anahtarı, `fleet/scripts/add_user.py` panel kullanıcısı üretir.

Ek olarak `tools/generate_world.py` depo dünyasını, palet ve raf modellerini üretir. Dünyayı değiştirmek istersen ölçüleri bu dosyada düzenleyip çalıştırman yeterli.

## Robot

| Özellik | Değer |
|---|---|
| Gövde | 0.80 × 0.38 × 0.10 m, 80 kg, yerden 4 cm |
| Teker | 4 adet, Ø 0.20 m (dış genişlik 0.48 m) |
| Lift | 0.68 × 0.30 m platform, 0–18 cm strok (görevde 17 cm kullanılır), PID pozisyon kontrol (palet yerden ~13 cm kalkar, raylar LiDAR düzleminin üstüne çıkar) |
| LiDAR | Ön ve arka tampon, yerden 11 cm, her biri ±100°, 20 m |
| IMU | Gövde merkezi, 100 Hz |
| Palet | 1.20 × 0.80 m, iki raylı (iç aralık 0.60 m), yükle 55 kg |

## Tasarım kararları

**LiDAR neden alçakta?** Robot paleti kaldırınca palet tablası robotun üstünü kapatır. LiDAR yukarıda olsaydı yüklüyken kör kalırdı. Yerden 11 cm yükseklikte palet tablasının altında kalıyor ve yüklüyken de görmeye devam ediyor. Bu yükseklikte rafların sadece direkleri görüneceği için raflara zemin seviyesinde sarı koruma bariyerleri eklendi (gerçek depolarda da bulunur).

**İki scan konusu.** `/scan_raw` ham veridir ve docking bunu kullanır, çünkü palet raylarını görmesi gerekir. `/scan` ise robotun etrafındaki palet izdüşümü kutusu çıkarılmış halidir ve SLAM, AMCL ile costmap bunu kullanır. Böylece taşınan paletin rayları "engel" sanılmaz.

**Palet istasyonları haritada boş.** Paletler hareket ettiği için haritaya statik engel olarak girmemeli. Aksi halde robot palet altındayken "başlangıç engel içinde" hatası alınır. Paletleri navigasyon sırasında LiDAR anlık olarak görür.

**Neden planar_drive + palet bağlayıcı?** Gazebo'da 4 tekerli skid-steer teması kararsızdır, bu yüzden robotu `movera_planar_drive` gz-sim sistemi sürer (navigasyon tarafında `vy = 0` tutulur, yani robot diferansiyel sürüşlü gibi davranır). Classic sürümü gövde hızını doğrudan dayatıyordu; Harmonic'te model hız komutu lift eklemini dondurduğu için eklenti artık gövdeye **kuvvet/tork** uygular ve hızı bir PI denetleyiciyle izler (komut 0.5 s gelmezse durur). Sonuç: ivme sınırlıdır ve robot bir engel tarafından itilebilir; bu bilinçli bir tercihtir. Sürtünme paleti güvenle taşıyamadığı için lift kalkınca `movera_gazebo_plugins` paleti gz-sim `DetachableJoint` ile kilitler. Gerçek robotta bu işi yük ağırlığı ve sürtünme yapar, servis yoksa görev yöneticisi bu adımı atlar.

**Docking.** LiDAR iki ray ucunu (aralarında yaklaşık 68 cm) bulur ve aralarındaki açıklığın boş olduğunu doğrular. Bundan palet merkezini ve yönünü hesaplar. Robot palet ekseni boyunca Stanley benzeri bir kontrolcüyle ilerler. Raylara girmeden önce bir hizalama kapısı vardır: yanal hata 3.5 cm'den ya da açı hatası 3°'den büyükse robot geri çekilir, paleti yeniden ölçer ve tekrar dener. Algoritmanın birim testleri `movera_tasks/test` altında, `python3 -m pytest src/movera_tasks/test` ile çalışır.

## Bilinen tuzaklar (bunlarla karşılaştık)

1. **URDF yorumlarında `: ` ve `'` kullanma.** `gz_ros2_control` (Classic'te gazebo_ros2_control) robot tanımını YAML olarak parse eder. `<!-- IMU: gövde -->` gibi masum bir yorum bile "Couldn't parse parameter override rule" hatasıyla her şeyi çökertir.
2. **Launch argüman adları çakışabilir.** Classic'te `gzserver.launch.py` da `params_file` adlı bir argüman tanımlıyordu. ROS 2'de launch argümanları include'lar arasında paylaşıldığı için senin argümanın sessizce ezilir. Bu yüzden argümanlar `slam_params_file` ve `nav2_params_file` olarak adlandırıldı.
3. **Lift PID'i yükü kaldıracak kadar güçlü olmalı.** Düşük kazançla lift 55 kg yük altında sadece 4 cm kalkıyordu. Kazançlar profilden (`config/profiles/*.yaml`) `movera_gazebo.xacro` içindeki `LiftController` bloğuna gelir.
4. **Teker sürtünmesi düşük olmalı** (Classic planar_move ile gözlendi), aksi halde tekerler fren yapar ve yüklü robot devrilmeye çalışır.
5. **Çoklu robotta Gazebo eklenti namespace'i güvenilir değil (Classic).** İkinci robotun `planar_move` ve sensör eklentileri ilk robotun namespace'inde açılıyor, iki robotun odometrisi aynı topic'e akıyordu. Bu yüzden bu eklentilerde topic'ler mutlak adla veriliyor (`/robot2/odom` gibi). Sensör ve eklenti adları da robota özel.
6. **Spawner yük altında controller'ı aktif etmeden ölebiliyor.** Servis çağrısı zaman aşımına düşünce tekrar deniyor, controller "zaten yüklü" olduğu için hata verip ölüyor. Lift controller yüklü ama aktif olmayan halde kalıyor. Bu yüzden `movera_tasks/controller_starter` kullanılıyor: durumu sorup eksik adımları tamamlıyor.
7. **Panel derlemesinden sonra sayfayı yenile.** `npm run build` dosya adlarını değiştirir; filo backend'i `web/dist`'i (ya da `MOVERA_PANEL_DIR`) doğrudan sunduğu için yeniden başlatma gerekmez, ama açık sekme eski dosyaları ister.

## Gerçek robota geçiş için notlar

Simülasyondaki arayüzler gerçek robotta da aynı kalacak şekilde seçildi: `/cmd_vel`, `/odom`, `/scan_raw`, `/imu/data` ve `/lift_controller/commands`. Gerçek tarafta yapılacaklar şunlar:
- Motor ve lift sürücüleri için bir `ros2_control` hardware interface'i yazmak (CANopen veya RS485 sürücüler ya da bir STM32 köprüsü).
- Gerçek LiDAR'ın sürücüsünü `/scan_raw` olarak yayınlamak.
- Odometri ile IMU'yu `robot_localization` EKF ile birleştirmek.
- Güvenlik katmanını (acil durdurma, güvenlik lazer alanları, watchdog) eklemek.
