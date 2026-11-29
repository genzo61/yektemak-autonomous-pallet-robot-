# Jazzy + Harmonic geçiş denetimi (ubuntu24-jazzy-harmonic ↔ main)

Tarih: 2026-11-29. Yöntem: 6 salt-okunur denetim (A1 Gazebo, A2 Navigasyon, A3 Python,
A4 Derleme/bağımlılık, A5 Panel/araçlar, A6 Kalıntı/doküman), `git diff main` (çalışma ağacı dahil).
Biçim: `dosya:satır | önem | sorun | önerilen düzeltme`. Tekrarlar birleştirildi.

## Ortam özeti
- `rosdep check --from-paths src --ignore-src -r` → "All system dependencies have been satisfied" (45 anahtar, 0 eksik).
- Kurulu: nav2 1.3.14, slam_toolbox 2.8.5, laser_filters 2.0.10, ros_gz_bridge 1.0.25, gz_ros2_control 1.2.20,
  rosbridge 2.7.1, Node 18.19.1 / npm 9.2.0, Python 3.12.3.
- Kod/launch/paketlerde gerçek Humble/Classic kalıntısı yok; gazebo_msgs taşıması tam; cmd_vel zinciri
  her yerde `Twist` (Jazzy `enable_stamped_cmd_vel` varsayılanı false) ve tutarlı; Py3.12 uyumsuzluğu yok.
- Bilinen hata (behavior_server `nav2_behaviors/X`, `nav2_navfn_planner/NavfnPlanner`) çalışma ağacında zaten `::`.

## KRİTİK
| # | Yer | Sorun | Düzeltme |
|---|-----|-------|----------|
| K1 | src/yektemak_navigation/launch/slam.launch.py:22-28 | slam_toolbox 2.8.5 lifecycle düğümü; düz `Node` unconfigured kalır → /map ve map→odom yok, SLAM çalışmaz | `LifecycleNode` + CONFIGURE/ACTIVATE (ref: slam_toolbox/launch/online_async_launch.py:40-76), `use_lifecycle_manager: False` |

## YÜKSEK
| # | Yer | Sorun | Düzeltme |
|---|-----|-------|----------|
| Y1 | src/yektemak_gazebo_plugins/src/lift_controller.cpp (CMakeLists.txt:31) | Dosya git'te izlenmiyor; temiz clone'da derleme kırılır | `git add` |
| Y2 | src/yektemak_navigation/config/nav2_params.yaml:171 | Jazzy behavior_server'da `global_frame` = global çerçeve, lokal = `local_frame` (vars. "odom"). Dosyada yok → çoklu robotta önek almamış `odom` aranır, Spin/BackUp TF hatası | `local_frame: odom`, `global_frame: map` |
| Y3 | docs/ARDUPILOT_SITL.md:29-34 | ros-humble-mavros(-extras), /opt/ros/humble/... yolları | ros-jazzy-*, /opt/ros/jazzy/... |
| Y4 | docs/ARDUPILOT_SITL.md:20 | `pip install --user` PEP 668 ile Ubuntu 24.04'te hata | venv (empy 3.3.4) veya `--break-system-packages`; mümkünse apt |

## ORTA
| # | Yer | Sorun | Düzeltme |
|---|-----|-------|----------|
| O1 | src/yektemak_gazebo_plugins/src/{planar_drive.cpp:61-69,pallet_attacher.cpp:54-62,lift_controller.cpp:51-59} | `executor_->cancel()` spin başlamadan çağrılırsa join takılır; olası "gz sim kapanmıyor" kaynağı | `while(running_) spin_some(100ms)` + atomic bayrak |
| O2 | src/yektemak_gazebo_plugins/src/pallet_attacher.cpp:136-142 | 3 s zaman aşımı sınırında palet bağlanır ama servis success=false döner | zaman aşımında iş alınmışsa sonucu bekle |
| O3 | src/yektemak_gazebo/launch/gz_common.py:76-82, sim.launch.py:41 | `ros_gz_sim create` dünya adını servisle zaman aşımlı soruyor; gz ile eşzamanlı spawn düşebilir; OnProcessExit returncode bakmıyor | `-world <ad>` ver |
| O4 | src/yektemak_navigation/config/nav2_params.yaml:162-163 | `costmap_topic`/`footprint_topic` Humble adları, sessizce yok sayılıyor | local_/global_ adlar (değer aynı) |
| O5 | src/yektemak_navigation/config/nav2_params.yaml:61 | bt_navigator `odom_topic: /odom` mutlak; çoklu robotta yanlış konu | `odom` (göreli) |
| O6 | src/yektemak_navigation/config/nav2_params.yaml (route_server yok) | nav2_bringup 1.3.14 route_server başlatıyor; tek robot yolunda configure düşerse yığın durur | ref nav2_params.yaml:336-357 bölümünü ekle |
| O7 | src/yektemak_fleet/package.xml:14 + fleet_manager.py:341 | `gz model --list` alt süreci; `gz_tools_vendor` bağımlılığı yok | exec_depend gz_tools_vendor, gz_sim_vendor |
| O8 | src/yektemak_fleet/yektemak_fleet/fleet_manager.py:331 | check_world köprü hazır olunca çalışır, dünya yüklenmeden boş liste → sahte "yanlış dünya" | boş listede yeniden dene |
| O9 | src/yektemak_gazebo_plugins/CMakeLists.txt:13 | `find_package(gz-plugin)` COMPONENTS yok; `gz-plugin::register` dolaylı geliyor | `COMPONENTS register` |
| O10 | src/yektemak_bringup/package.xml:17 | yektemak_fleet/gnss/autopilot exec_depend eksik | ekle |
| O11 | dashboard/package-lock.json:894-909, package.json | rollup opsiyonel dep `@napi-rs/lzma-linux-x64-gnu` node>=22.20 ister (Node 18: EBADENGINE uyarısı); `engines` yok | `engines` ekle; Node 22 sonraya |
| O12 | README.md:36,143,361,369 + docs/ARDUPILOT_SITL.md:45 | Classic tablo sütunu yanlış, gzserver/killall, planar_move ve lift kazanç yeri eski | güncelle |
| O13 | src/yektemak_gazebo/worlds/port_large.world | generator diff'i yalnız başlık bloğunu değiştiriyor ama dosya neredeyse tamamen değişmiş; dünya/harita/istasyon uyumsuzluğu riski | generate_*.py yeniden çalıştır, `git diff` temiz mi bak |
| O14 | src/yektemak_gazebo_plugins/src/planar_drive.cpp:146-170 | Classic kinematik hız dayatması yerine kuvvet + PI (davranış farkı) | TASARIM KARARI T2 |
| O15 | src/yektemak_navigation/launch/robot_navigation.launch.py:267-272 | behavior_server cmd_vel→cmd_vel_nav remap yok (Jazzy ref'te var); main ile aynı davranış | davranış değişikliği → sonraya |

## DÜŞÜK (sonraya)
- src/yektemak_gazebo_plugins/src/pallet_attacher.cpp:185-200 — bağlı palet silinir/ışınlanırsa DetachableJoint geçersiz varlığı tutar.
- src/yektemak_gazebo_plugins/src/planar_drive.cpp:143-202 — kütle/Izz bir kez hesaplanıyor, yük katılmıyor (yüklüyken ivme/dönüş sınırı düşük).
- src/yektemak_gazebo_plugins/src/planar_drive.cpp:37 — `tf2_ros/transform_broadcaster.h` deprecated → `.hpp`.
- src/yektemak_gazebo_plugins/src/lift_controller.cpp:125-130 — JointForceCmd doğrudan atama → `SetComponentData`.
- src/yektemak_gazebo_plugins/src/ros_util.hpp:19-26 — rclcpp init sırası (PlanarDrive gz_ros2_control'den önce) belgelenmeli.
- src/yektemak_description/urdf/yektemak_gazebo.xacro:62-63 — `robot_param(_node)` Jazzy gz_ros2_control'de ölü.
- src/yektemak_description/urdf/yektemak_gazebo.xacro:107-115 — gpu_lidar görselleri görür; collide=False dekor taramaya girebilir.
- src/yektemak_description/urdf/yektemak_gazebo.xacro:109,156,191 — sensör adı ayraçsız (`robot1front_lidar`).
- src/yektemak_gazebo/launch/gz_common.py:43-49 — PRIME değişkenleri koşulsuz, env_jazzy.sh ile yinelenmiş, dilimleme kırılgan.
- src/yektemak_gazebo/launch/gz_common.py:57-72 — `/world/<w>/control` köprüsü yok (gerekirse).
- src/yektemak_gazebo/launch/gazebo_guard.py:16,81 — pgrep deseni geniş.
- src/yektemak_fleet/yektemak_fleet/gz_entities.py:32-40 — set_pose hızı sıfırlamıyor.
- tools/generate_*.py — `<gui>` kamera bloğu yok; `real_time_update_rate` anlamsız; DART collision_detector belirtilmemiş.
- src/yektemak_gazebo/CMakeLists.txt — GZ_SIM_RESOURCE_PATH env-hook yok; `__pycache__` kuruluyor.
- src/yektemak_gazebo/package.xml:18 — `position_controllers` (lift kararına bağlı).
- package.xml'lerde bildirilmemiş dolaylı bağımlılıklar: python3-yaml, ament_index_python, launch, launch_ros, rcl_interfaces, python3-paho-mqtt, nav2_amcl/collision_monitor/lifecycle_manager/opennav_docking; extensions'ta gereksiz ros_gz_interfaces.
- src/*/setup.py — `tests_require` (setuptools 68 uyarı).
- src/yektemak_fleet/yektemak_fleet/events.py:183 — "pip install paho-mqtt" mesajı (PEP 668).
- src/yektemak_fleet/yektemak_fleet/fleet_manager.py:32 `import math`, src/yektemak_gnss/yektemak_gnss/rtk_model.py:16 `field` kullanılmıyor.
- src/yektemak_tasks/yektemak_tasks/controller_starter.py:50-52 — `continue` öncesi uyku yok.
- src/yektemak_navigation/config/port_nav2_overrides.yaml:57-61 — `max_points` deprecated → `min_points: 4`.
- src/yektemak_navigation/config/nav2_params.yaml:1 başlık "Humble"; 70-78 açık olmayan varsayılanlar; 217-225 docking `base_frame`.
- src/yektemak_fleet/launch/fleet.launch.py:69 — rosbridge tüm arayüzlere açık.
- tools/generate_port.py:347 dosya kapatılmıyor; 341 Pillow yoksa sessiz.
- tools/setup_ubuntu2404.sh:27 nvidia-prime koşulsuz, :31 rate-limit kontrolü, :52 Node 18; tools/env_jazzy.sh:20 sondaki ":".
- Yorum/doküman: fleet_sim.launch.py:38-45, port_demo.launch.py:16, fleet_demo.launch.py:28, navigation.launch.py:12,
  yektemak_robot.urdf.xacro:29, sim.launch.py:1, fleet_manager.py:423, docs/PLAN_PIXHAWK.md (tarihsel uyarı),
  docs/ARDUPILOT_SITL.md:28,183, README.md:58-61,213,250,328,367-371.

## TASARIM KARARI GEREKEN
- T1 Lift kontrolü: özel `yektemak_lift_controller` gz sistemi (şimdiki) mi, gz_ros2_control'e dönüş mü?
  lift_controller.cpp:7-9 gerekçesi eski (hız dayatan) planar_drive ile ölçülmüş olabilir.
- T2 Sürüş modeli: main kinematik hız dayatıyordu; dal kuvvet + PI kullanıyor (engelle itilebilir, ivme sınırlı).
- T3 Eklenti içi rclcpp (eklenti×robot başına executor) vs gz konuları + ros_gz_bridge.
- T4 gpu_lidar GPU/EGL gerektirir; GPU'suz yedek yol gerekli mi?
- T5 behavior_server'ı collision_monitor'dan geçirmek (O15).

## Durum (2026-11-29, düzeltme ve doğrulama sonrası)

Simülasyon sonuçları: [results_jazzy.md](results_jazzy.md).

### Düzeltilenler
| Bulgu | Commit | Not |
|-------|--------|-----|
| K1 slam_toolbox lifecycle | b61847a | S4'te `active` doğrulandı |
| Y1 lift_controller.cpp izlenmiyor | 6a29d76 | WIP temel commit'i |
| Y2 behavior_server local/global_frame | 6bebf05 | |
| Y3, Y4 ARDUPILOT_SITL (Jazzy paketleri, PEP 668 venv) | 12804fe | |
| O1 eklenti executor kapanış kilidi (NodeSpinner) | fcad2f2 | |
| O2 pallet_attacher zaman aşımı yarışı | c7e952e | |
| O3 spawn'a dünya adı | df852e5 | `create` zaten yeniden deniyor; risk düşüktü |
| O4 behavior_server konu parametre adları | a0cf17e | |
| O5 bt_navigator odom_topic göreli | 828e563 | |
| O6 route_server parametre bölümü | c051c2a | S5'te Nav2 lifecycle aktif |
| O7 gz_tools_vendor/gz_sim_vendor bağımlılığı | ebbb9c4, 1adac01 | |
| O8 dünya kontrolü boş listede yeniden deneme | 8128aa2 | S6'da "dogrulandi" |
| O9 gz-plugin COMPONENTS register | 13ab38c | |
| O10 bringup exec_depend | 006a31d | |
| O11 dashboard engines | d878a86 | `npm ci` EBADENGINE uyarısı vermedi |
| O12, O14 README Classic kalıntıları, sürüş modeli | b9fa627 | |
| O13 port_large.world tutarlılığı | aa66709 | Üretici sayacı düzeltildi; dünyalar birebir |
| T1 lift kararı: gz eklentisi kalıcı | 7c8b320 | position_controllers kaldırıldı |
| T2 sürüş kararı: kuvvet + PI kalıcı | b9fa627 | README'de belgelendi |
| (yeni) DART bullet çarpışma algılayıcısı | fad2a30 | 2 robotta RTF 0.4–0.5 → ~1.0 |
| (yeni) CycloneDDS katılımcı indeksi + loopback/unicast | 543b9c6, a1e7655 | |
| (yeni) MAVROS 2.16 namespace | a3aadf1 | S8'de arm + GUIDED doğrulandı |

### Kalanlar (sonraya)
- O15 behavior_server'ı collision_monitor'dan geçirmek (davranış değişikliği, T5).
- **Performans:** port_demo'da 3 robotta RTF 0.11–0.19 (toplam CPU doygun; Python düğümleri robot_agent,
  scan_merger, lidar_odometry, rtk_simulator, scan_conditioner ve 7 lifecycle_manager). Optimizasyon kullanıcı kararıyla sonraya.
- S5 bırakma hatası AMCL saçılmasına duyarlı (1 örnek 12.8 cm).
- T3 eklenti içi rclcpp ve köprü mimarisi; T4 GPU'suz yedek lidar yolu.
- Yukarıdaki DÜŞÜK listesinin tamamı.
- npm audit: 5 açık, hepsi geliştirme bağımlılığı (vitest, esbuild); üretimde 0.
- ArduPilot SITL yalnız kısa (3 dk, 1 robot) doğrulandı; 3 robotlu uzun koşu yapılmadı.
