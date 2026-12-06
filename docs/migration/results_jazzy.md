# Jazzy + Harmonic simülasyon doğrulaması

Tarih: 2026-11-29 · Dal: `ubuntu24-jazzy-harmonic` · Makine: 8 çekirdek, GTX 1650, Ubuntu 24.04
Ortam: `source tools/env_jazzy.sh`, tüm koşular `gui:=false`, her koşu öncesi tüm gz/ROS süreçleri kapatıldı.

## Derleme ve testler

| Adım | Sonuç |
|------|-------|
| `rm -rf build install log && colcon build --symlink-install` | 10/10 paket, 0 uyarı (2 dk 4 s) |
| `colcon test` + `colcon test-result --verbose` | 171 test, 0 hata |
| `pytest src` | 171 geçti |
| `dashboard: npm ci && npm test` | 35/35 (6 dosya) |
| `dashboard: npm run build` | Commit'li `src/movera_fleet_bridge/web` ile birebir aynı çıktı |
| `rosdep check --from-paths src --ignore-src` | Tüm bağımlılıklar kurulu |

## Senaryolar

| Senaryo | Sonuç | Ölçümler | Not |
|---------|-------|----------|-----|
| S1 Tek robot temel | GEÇTİ | `/gz/{set_pose,create,remove}` var. scan_raw 9.8 Hz, scan_rear_raw 9.9 Hz, imu 97 Hz, odom 48 Hz. TF: odom→base_footprint→base_link→{lidar_link, rear_lidar_link, imu_link, lift_platform_link, camera_link}. 0.5 m/s × 3 s → 1.50 m (sim zamanı), %13 aşım, ~2 s'de oturur. 0.5 rad/s × 3 s → 84.4°. Komut kesilince 0.5 s bekçi + ~0.15 s fren. RTF ~1.0, gz CPU ~%100 | warehouse |
| S2 Lift | GEÇTİ | Yüksüz 0→0.18 m 1.84 s, aşım yok; 0.18→0 1.84 s. Yük altında 0.17 m hedefe oturdu. | Lift `movera_lift_controller` gz eklentisinde (karar). controller_starter yalnız joint_state_broadcaster başlatır. |
| S3 Palet | GEÇTİ | Bağlama başarılı. Bağlıyken 2.06 m ileri (0.4 m/s, yavaşlama yok), 90° dönüş, 2.03 m geri. Palet-robot ofseti <0.4 mm. 0.045 m'ye iniş, ayırma başarılı; robot 1.1 m uzaklaştı, palet yerinde kaldı. FCL ve bullet ile aynı. | Robot `/gz/set_pose` ile palet altına konuldu |
| S4 SLAM | GEÇTİ | slam_toolbox lifecycle `active`. map_explorer 13/13 nokta. /map 402×243 @0.05 m, %91.3 bilinen. map→odom TF yayınlanıyor. | K1 düzeltmesi doğrulandı |
| S5 sim_mission | GEÇTİ (koşullu) | 2 koşu, 4/4 görev başarılı. Altına girme hatası 0.4 cm (README <0.5 cm ✓). Bırakma 12.8 / 5.4 / 3.4 / 7.2 cm (README 1–7 cm; 1 örnek dışarıda). Park 5.9 / 6.1 cm (README ~6 cm ✓). RTF 0.4–0.7 | Bırakmada robot durmuş (v≈0). Sapma AMCL kaynaklı: o anda AMCL hatası 8–11 cm. Nav2 lifecycle (route_server, docking_server dahil) aktif. |
| S6 fleet_demo (15 dk) | GEÇTİ | 4 görev tamam, 0 başarısız, 0 alarm, 0 çöken süreç, kalıcı kilitlenme yok. Panel :8080 HTTP 200. `/fleet/state` akıyor. "Gazebo dunyasi dogrulandi" var. RTF 0.42–0.59, gz CPU ~%122 | FCL ile ilk koşu: RTF 0.11–0.21, 3 görev. Bullet sonrası tekrarlandı. `fresh_db:=true` kullanıldı (aşağıya bakın). |
| S7 port_demo (3 robot, köşe lidarları, 10 dk) | KALDI (performans) | 0 çöken süreç, 0 alarm, robotlar hareket ediyor ama 10 dk'da 0 görev. RTF 0.11–0.19. Köşe lidarları 1.6 Hz duvar saati (= 10 Hz × RTF). Load ~38, CPU %97 | Toplam CPU doygun. Optimizasyon sonraya bırakıldı. |
| S8 ArduPilot/MAVROS | GEÇTİ (kısa) | `port_large`, `autopilot:=ardupilot robots:=1 auto:=true`: SITL `SERIAL0 on TCP port 5760`, MAVROS HEARTBEAT, EKF3 aktif, GPS bulundu, geofence yüklendi (4 köşe), akış hızları 25 Hz, robot arm + GUIDED, görev T1 ile hareket etti (3 dk izlendi; görev tamamlanana kadar beklenmedi). Açılışta bir kez "PreArm: Gyros inconsistent" (dokümanda bilinen) | İlk koşuda MAVROS 2.16 konuları `/robot1/mavros/mavros/...` altındaydı; autopilot FCU'yu göremiyor, arm olmuyordu ("Fences enabled, but none selected"). Launch namespace düzeltildi. |

## Bulunan ve doğrulama sırasında düzeltilenler

- **DART çarpışma algılayıcısı:** varsayılan FCL ile 2 robotlu factory'de RTF 0.4–0.5 idi, `bullet` ile ~1.0. Sim zamanlı karşılaştırmada dinamik aynı: 1.501 / 1.503 m, 84.4 / 84.3°, duruş 0.67 / 0.67 s.
- **CycloneDDS katılımcı indeksi:** ~40+ süreçli demolarda dışarıdan açılan düğümler `Failed to find a free participant index` ile açılamıyordu. Üst sınır 120'ye çıkarıldı (`env_jazzy.sh`).
- **CycloneDDS multicast:** LAN multicast açıkken port demosunda 74 koşan iş parçacığının 28'i `recvMC` idi (load 54). Demolarda ve `env_jazzy.sh`'de DDS loopback + unicast yapıldı: recvMC 0, load 38. Çok makineli kullanımda `CYCLONEDDS_URI` elle verilmeli.
- **Üretici tutarlılığı:** `generate_port.py --profile all` model adı sayacını sıfırlamıyordu. Düzeltildi; commit'li dünyalar üreticiyle birebir aynı.

## Kalan riskler

1. **3 robotta CPU doygunluğu (S7):** robot_agent ×3 %122, gz %77–105, scan_merger ×3 %47, planner_server ×3 %46, lifecycle_manager ×7 %44, lidar_odometry ×3 %35, rtk_simulator ×3 %32, scan_conditioner ×3 %29. Ayrıca VS Code %71 sürdü. Main'de 3 robot + ArduPilot için belgelenen RTF ~0.55'e ulaşılamadı.
2. **S5 bırakma hatası:** AMCL saçılması nedeniyle bir örnek 12.8 cm (README 1–7 cm).
3. **Kalıcı filo durumu:** `fresh_db:=true` verilmezse, öldürülen bir önceki koşunun sqlite durumu geri yüklenir. `pallet_unknown` (FLEET_RESTART) alarmı açılır ve dağıtım durur. Bu tasarım gereğidir, ama demo tekrarında şaşırtabilir.
4. **API v2 kapalı:** anahtar veya panel kullanıcısı yok (`tools/gen_api_key.py`, `tools/add_user.py`). Bu ortam ayarı, geçiş hatası değil.
5. **SITL yolu (S8) yalnız 3 dk ve 1 robotla denendi;** 3 robot + ArduPilot uzun koşu yapılmadı.

## Performans optimizasyonu (perf/optimizasyon, 2026-12-06)

Ölçüm: i5 10. nesil (8 iş parçacığı), GTX 1650, `gui:=false`.

| Bulgu | Düzeltme | Etki |
|---|---|---|
| NVIDIA sürücüsü güncellenmiş ama yeniden başlatılmamıştı (`Driver/library version mismatch`): render Intel'deydi | Yeniden başlatma | gz artık NVIDIA'da (`nvidia-smi`'de `port.world`) |
| `--headless-rendering` EGL kullanıyor, launch sadece `__GLX_VENDOR_LIBRARY_NAME` ayarlıyordu | `gz_common.py` ve `env_jazzy.sh`: `__EGL_VENDOR_LIBRARY_FILENAMES=10_nvidia.json` | Hibrit makinede EGL NVIDIA'ya sabit |
| `/clock` her 1 ms'lik adımda köprüleniyordu; boş bir rclpy düğümü `use_sim_time` ile %28 CPU yiyordu (sim saatsiz %3) | `movera_gazebo_plugins/gz_clock_publisher`: gz-transport'tan saati alıp sim zamanında 100 Hz yayınlar (`MOVERA_CLOCK_PERIOD`) | Python düğümleri 3-6 kat düştü (scan_conditioner/fleet_metrics ~%28 → ~%5) |
| `MissionManager`: `rclpy.spin_once(node)` her çağrıda düğümü global executor'a ekleyip çıkarıyordu; ayrıca BasicNavigator'ın 13 kullanılmayan action client'ı ve 6 servis client'ı her uyanışta wait set'e giriyordu | Düğüm executor'a kalıcı eklenir, kullanılmayan istemciler kapatılır | robot_agent: 3 robotta %122 → ~%55 |
| Liman robotunda 4 köşe gpu_lidar (3 robotta 12) | Çapraz 2 köşe (sol-ön + sağ-arka, 270°; birlikte 360°) | gz render yükü yarıya |

Kalan darboğaz gz'nin kendisi: robotsuz port dünyası RTF 1.0; Nav2'siz 3 çıplak robotla RTF 0.4–0.6
(ana iş parçacığı fizik + sensör render senkronu). Tam yığında 3 robot RTF 0.2–0.4.
`sim_mission` (depo, 1 robot): 2/2 görev, RTF ~0.78. Sonraki adım Gazebo tarafı (fizik adımı, sensörler).
`nice` ile ROS düğümlerini geri plana almak denendi, ölçülebilir fark yok; eklenmedi.

Açık: main'deki yeniden yapılanmadan sonra port_demo'da filo backend'i kalkmıyor
(`uv` kurulu değil, `fleet_bridge` için `websockets` modülü yok), bu yüzden `auto:=true` görev dağıtamıyor.
