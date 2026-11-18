# Yektemak: Pixhawk (ArduPilot SITL) entegrasyonu + robot ölçekleme — Claude Code görev planı

Bu dosyayı repo köküne `docs/PLAN_PIXHAWK.md` olarak koy ve Claude Code'a şunu yaz:
> `docs/PLAN_PIXHAWK.md` dosyasını oku ve Faz 0'dan başla. Faz 0 bitince dur, kararları bana sor.

---

## 0. Rolün ve bağlam

Sen bu projede ROS 2 / Gazebo / ArduPilot konusunda deneyimli bir robotik yazılım mühendisisin. Proje sahibiyle Türkçe konuş. Kod yorumları ve log mesajları ASCII Türkçe kalsın (aşağıdaki "tuzaklar" bölümüne bak). Operatör panelindeki metinler düzgün Türkçe karakterli olsun.

**Hedef sadece simülasyon.** Fiziksel prototip ya da ürün yok. Simülasyonu olabildiğince gerçekçi ve eksiksiz hale getiriyoruz.

**Ortam:** Ubuntu 22.04, ROS 2 Humble, Gazebo Classic 11, Python 3.10. Workspace kökü `~/yektemak_ws`, repo kökü aynı zamanda workspace kökü (içinde `src/` var).

**Repo:** `github.com/genzo61/yektemak-autonomous-pallet-robot-`. Çalışma dalı `outdoor-gnss`. Yeni işi bundan türeyen **`pixhawk-sitl`** dalında yap.

## 1. Projenin şu anki durumu (önce bunları oku)

`README.md` bütün mimariyi anlatıyor, önce onu oku. Kısaca:

| Paket | İçerik |
|---|---|
| `yektemak_description` | URDF/Xacro. `ns`, `body_color`, `use_sim`, `lidar_layout` (front_rear / corners) argümanları |
| `yektemak_gazebo` | Dünyalar (warehouse, factory, port), palet/raf modelleri, `spawn_robot`, `factory.launch.py`, eski Gazebo koruması |
| `yektemak_gazebo_plugins` | C++ palet bağlayıcı plugin (`/<ns>/pallet_attacher/attach`) |
| `yektemak_navigation` | Nav2 parametre şablonu, haritalar, `robot_navigation.launch.py` (localization:=amcl/gnss, lidar_layout) |
| `yektemak_tasks` | Palet tespiti, docking, `robot_agent`, `scan_merger`, `controller_starter`, `map_explorer` |
| `yektemak_fleet` | Filo yöneticisi (görev, bölge kilitleri, trafik önceliği, batarya, otomatik akış), panel sunucusu, senaryo config'leri |
| `yektemak_gnss` | RTK alıcı modeli (FIX/FLOAT/SINGLE/NONE), WGS84↔UTM, `rtk_simulator` |
| `yektemak_bringup` | `sim_mission` (tek robot), `fleet_demo` (fabrika, 2 robot), `port_demo` (liman, 3 robot) |
| `dashboard/` | React + roslib operatör paneli (derlenmiş hali `yektemak_fleet/web` içinde) |
| `tools/` | `generate_world.py`, `generate_factory.py`, `generate_port.py` (dünya + harita + istasyonlar üretir) |

**Liman senaryosunda konum zinciri:** `rtk_simulator` → `gnss/fix` → `navsat_transform_node` → `ekf_node` (map) → `map → robotX/odom`. Sürüşü `gazebo_ros_planar_move` yapıyor, robot diferansiyel sürüşlü gibi davranıyor (vy=0).

**Testler:** `PYTHONPATH=src/yektemak_tasks:src/yektemak_fleet:src/yektemak_gnss python3 -m pytest -q src/*/test` → 23 test. Bunlar her fazdan sonra geçmeli.

## 2. Çalışma kuralları

1. **Her fazın başında planını kısaca anlat, büyük kararlarda dur ve sor.** Faz 0 sonunda mutlaka dur.
2. **Mevcut senaryoları bozma.** `fleet_demo` (fabrika) ve `port_demo` (liman) Pixhawk olmadan da çalışmaya devam etmeli. Yeni davranışı argümanla aç (ör. `autopilot:=ardupilot`, `profile:=port_large`).
3. **Her faz sonunda:** derle (`colcon build --symlink-install`), testleri çalıştır, ilgili demoyu gerçekten başlat ve doğrula, anlamlı mesajla commit at.
4. **Doğruladığını ve doğrulayamadığını ayrı ayrı raporla.** "Çalışıyor olmalı" deme. Ne ölçtün, ne gördün, onu söyle.
5. **Tek doğruluk kaynağı.** Bir ölçü birden fazla yerde kullanılıyorsa (robot boyu, palet ray aralığı vb.) tek bir config'den türet.
6. Yeni Python mantığını ROS'tan bağımsız modüllere koy ve birim testi yaz (mevcut `pallet_detection.py`, `fleet_core.py`, `rtk_model.py` gibi).

## 3. Bilinen tuzaklar (bunları biz yaşadık, tekrar yaşama)

1. **URDF/Xacro yorumlarında `: ` (iki nokta + boşluk) ve `'` (tek tırnak) kullanma.** `gazebo_ros2_control` robot tanımını YAML olarak parse ediyor ve "Couldn't parse parameter override rule" hatasıyla çöküyor. Xacro ifadeleri içindeki tırnaklar sorun değil (çıktıya geçmiyorlar). Kontrol için xacro çıktısında `grep -c "'"` sıfır olmalı.
2. **Çoklu robotta Gazebo Classic eklenti namespace'i güvenilir değil.** İkinci robotun `planar_move`, ray sensör, IMU ve kamera eklentileri ilk robotun namespace'inde açılıyor. Bu yüzden bu eklentilerde topic'ler **mutlak adla** veriliyor (`<remapping>odom:=/robot2/odom</remapping>`). Yeni Gazebo eklentisi eklersen aynısını yap ve `ros2 topic info -v` ile doğrula. Sensör ve eklenti adlarını da robota özel yap (`${ns}...`).
3. **Launch argüman adları include'lar arasında paylaşılıyor.** `gzserver.launch.py` da `params_file` tanımlıyor ve seninkini eziyor. Benzersiz adlar kullan (`slam_params_file`, `nav2_params_file`).
4. **Spawner yük altında ölüyor.** `controller_manager/spawner` zaman aşımında tekrar deneyip "already loaded" hatasıyla ölüyor ve controller aktif olmadan kalıyor. Bunun yerine `yektemak_tasks/controller_starter` kullanılıyor.
5. **Zaman aşımlarını ROS saatiyle (sim time) ölç**, duvar saatiyle değil (`self.sim_now()`). Acil durdurmada geçen süre zaman aşımına sayılmamalı (`guard()` beklenen süreyi döndürüyor).
6. **Palet altında robot asla yerinde dönmemeli.** Hata olursa önce lift inmeli, robot düz geri çıkmalı (`leave_pallet_backwards`).
7. **Eski `gzserver` açıksa launch duruyor.** Teste başlamadan önce `killall -9 gzserver gzclient` çalıştır.
8. **Panel:** `npm run build` dosya adlarını değiştiriyor. Ardından `colcon build --packages-select yektemak_fleet` şart, yoksa panel boş sayfa açıyor.
9. **`ros2 topic pub --once` yük altında mesajı kaybedebiliyor.** Test için abone bekleyip gönderen küçük bir script kullan.
10. **Haritalar:** palet istasyonları haritada boş olmalı (paletler dinamik). Liman haritası dünya geometrisinden üretiliyor.

## 4. Fazlar

### Faz 0: Keşif ve karar listesi (kod yazma, sadece incele ve sor)

- Repoyu ve README'yi oku, `port_demo`'yu çalıştırıp mevcut davranışı gör.
- ArduPilot ve Gazebo Classic seçeneklerini araştır, bu makinede ne kurulu olduğuna bak.
- Proje sahibine şu kararları **seçenekleri ve önerinle birlikte** sor:
  1. **Robot ölçüsü.** Önerim limana özel bir "büyük profil": gövde yaklaşık 1.6 × 0.9 m, yükseklik ~0.30 m, teker yarıçapı ~0.15 m, kütle ~350 kg, hız boşken 1.5 m/s, yüklüyken 1.0 m/s. Fabrika şimdiki küçük profille kalsın.
  2. **Yük tipi.** Büyük robot 1.2 × 0.8 m EUR paletin altına sığmaz. Önerim limana özel büyük bir "skid/kasa" yükü: yaklaşık 2.4 × 1.4 m, iki ray, iç açıklık robot genişliği + her yanda ~10 cm pay, ağırlık birkaç yüz kg.
  3. **ArduPilot ile Gazebo nasıl bağlanacak** (aşağıdaki Faz 3 seçenekleri).
  4. **Konumu kim versin:** Pixhawk'ın EKF3'ü mü (önerim), yoksa mevcut `robot_localization` mı?
  5. Faz 5'teki ek modüllerden hangileri isteniyor?

### Faz 1: Robot profili ve ölçekleme (tek doğruluk kaynağı)

Amaç: Robot ve yük ölçülerini tek bir dosyadan değiştirebilmek, geri kalan her şeyin buna göre otomatik ayarlanması.

- `src/yektemak_description/config/profiles/` altında profil dosyaları oluştur: `small.yaml` (bugünkü değerler, fabrika ve depo) ve `port_large.yaml` (Faz 0'da kararlaştırılan).
- Profil şunları içersin: gövde ölçüleri, yerden yükseklik, kütle ve atalet, teker yarıçapı ve genişliği, teker aralığı ve dingil mesafesi, lift platformu ölçüleri, lift stroğu, PID kazançları, LiDAR konumları (front_rear ve corners), IMU konumu, footprint (boş ve yüklü), yük modeli ölçüleri (ray aralığı, ray ucundan merkeze mesafe, tabla yüksekliği), hız ve ivme sınırları, batarya tüketimi.
- Xacro profili `xacro.load_yaml` ile okusun, `profile` argümanı eklensin (`spawn_robot`'a da).
- Aşağıdakiler profilden türetilsin, elle yazılmış sayılar kalmasın:
  - `scan_merger` gövde ve palet kutuları,
  - `laser_filter` kutusu,
  - docking parametreleri (`PalletGeometry`: ray aralığı, ray ucundan merkeze mesafe; `predock_distance`, `lidar_x`, hizalama kapısı toleransları),
  - Nav2 footprint'leri ve hızları,
  - palet bağlayıcının `max_xy_distance`'ı,
  - yük modelinin SDF'i.
- **Lift PID'ini yeni kütleye göre yeniden ayarla.** Yüklü haldeyken hedefe ulaştığını ölçerek doğrula. Bizim formülümüz: doğal frekans yaklaşık 26 rad/s, sönüm oranı yaklaşık 0.65.
- `generate_port.py` profili okusun: istasyon çerçeveleri, istasyonlar arası mesafe, bekleme noktaları ve koridor genişliği büyük robota göre ayarlansın. İstasyonlar arası mesafe en az yük uzunluğu + robot dönüş çapı olmalı. Haritayı yeniden üret.
- Paneldeki robot ve yük çizimleri ölçüleri state'ten alsın, sabit kalmasın.
- **Kabul:** `port_demo profile:=port_large` ile en az bir tam taşıma görevi (GATE → YARD) baştan sona tamamlanmalı, docking hatası < 3 cm olmalı. Fabrika ve depo demoları küçük profille aynen çalışmalı.

### Faz 2: Limana özel Nav2 hız profili

- `nav2_params.yaml` iki senaryonun ortak şablonu. Limana özel bir override (`port_nav2_overrides.yaml`) ekle. Profil hızları buraya yazılsın: RPP `desired_linear_vel`, lookahead'ler, `velocity_smoother` max hız/ivme/yavaşlama, `behavior_server` dönüş hızı. Daha geniş bir local costmap ve yeni footprint'e göre inflation da gerekecek.
- RTK hız katsayıları (`robot_agent.GNSS_SPEED`) ve yüklü hız yüzdesi config'e taşınsın.
- **Kabul:** Boş robot açık alanda yaklaşık 1.5 m/s'ye çıkmalı (`/robotX/odom` ile ölç), yüklü robot yaklaşık 1.0 m/s olmalı, docking hızı yavaş kalmalı.

### Faz 3: Pixhawk entegrasyonu (ArduPilot Rover SITL)

Simülasyonda Pixhawk = **ArduPilot SITL**: aynı ArduPilot yazılımı, PC'de çalışıyor. Hedef mimari:

```
Nav2 / robot_agent --cmd_vel--> [bridge] --MAVLink (GUIDED hız)--> ArduPilot Rover SITL (EKF3, failsafe, geofence)
                                                                   |  servo çıkışları (sol/sağ throttle)
Gazebo (planar_move) <--hız komutu-- [SITL fizik köprüsü] <--------+
Gazebo gerçek konum/IMU ---------------> [SITL fizik köprüsü] --JSON--> SITL (sensörler, GPS)
EKF3 konumu --MAVROS--> ROS: map -> robotX/odom TF
```

**Kurulum:**
- `ardupilot` reposunu `~/ardupilot` altına klonla.
- `Tools/environment_install/install-prereqs-ubuntu.sh -y` çalıştır, ardından `./waf configure --board sitl && ./waf rover` ile derle.
- `sudo apt install ros-humble-mavros ros-humble-mavros-extras`, sonra geographiclib veri setleri (`install_geographiclib_datasets.sh`).
- Kurulumu `docs/` altına bir betik ya da README bölümü olarak yaz.

**Gazebo bağlantısı (Faz 0'da kararlaştır):**
- **(A) Önerilen: kendi JSON fizik köprümüz.** SITL `--model JSON` ile başlatılır. Bir ROS 2 düğümü (`yektemak_autopilot/sitl_json_bridge`) SITL'in UDP üzerinden gönderdiği servo paketlerini alır (instance başına port `9002 + 10*I`). Sol ve sağ throttle'ı skid-steer kinematiğiyle `v, w`'ye çevirip `/robotX/cmd_vel`'e (planar_move) yayınlar. Karşılığında Gazebo'nun gerçek konumunu, hızını ve IMU'sunu JSON olarak SITL'e geri yollar. ENU↔NED ve FLU↔FRD dönüşümlerine çok dikkat et. Zaman damgası sim zamanı olmalı, kilitli adımlama (lockstep) davranışını doğrula.
- (B) Eski Gazebo Classic `ardupilot_gazebo` eklentisi (gazebo11 dalı). Bakımı az, multi-robot namespace sorunları çıkabilir. Kullanacaksan önce dene ve raporla.
- (C) ArduPilot'un kendi basit Rover fiziği ve Gazebo sadece görselleştirme. Önermiyorum, çünkü LiDAR ve palet fiziğiyle senkron olmaz.

**ArduPilot Rover ayarları:** Bir `config/ardupilot/rover_skid.parm` dosyası oluştur:
- skid-steer çıkışlar (sol/sağ throttle servo fonksiyonları),
- GUIDED mod,
- EKF3 GPS kaynakları,
- geofence (liman sınırları),
- failsafe davranışları,
- SITL'e özel gevşetilmiş arming kontrolleri (SITL'e özel olduğunu belgele).

**Parametre adlarını kurulu ArduPilot sürümüne göre doğrula**, ezbere yazma.

**GPS ve RTK:** SITL'in kendi simüle GPS'i kullanılsın. Bizim `rtk_model.py` (bölge kısıtları, bağlantı kopması, yakınsama) SITL GPS parametrelerini (uydu sayısı, gürültü, doğruluk, glitch) MAVLink ile çalışma anında değiştiren bir **"GNSS bozulma sürücüsü"**ne dönüşsün. Böylece FIX/FLOAT/SINGLE davranışı EKF3'e gerçekten yansır. Hangi parametrelerin anında değiştirilebildiğini test et. Değiştirilemiyorsa alternatif öner.

**Çift antenli RTK yönü (moving baseline):** SITL destekliyorsa aç ve EKF3 yönü GPS'ten alsın. Limanda pusula güvenilmez.

**ROS tarafı:**
- Robot başına MAVROS (`/robotX/mavros`, ayrı `fcu_url` portları, `SYSID_THISMAV` 1/2/3).
- Bir `cmd_vel → GUIDED hız setpoint` düğümü. Setpoint 20 Hz yayınlanmalı. Komut kesilirse ArduPilot'un kendi zaman aşımı robotu durdursun, bunu doğrula.
- EKF3 konumu → `map → robotX/odom` TF düğümü. EKF orijini (`SET_GPS_GLOBAL_ORIGIN`) bizim datuma (`port_stations.yaml`) ayarlansın ki EKF3 yerel çerçevesi bizim haritayla çakışsın.
- `robot_agent` ve docking aynen çalışmalı: hızlar bridge üzerinden Pixhawk'a gidiyor.
- **Acil durdurma** panelden gelince Pixhawk HOLD moduna geçsin ya da disarm olsun, kaldırılınca GUIDED'a dönsün. Panelde her robotun ArduPilot modu, arm durumu ve EKF sağlığı görünsün.
- Lift ROS tarafında (gazebo_ros2_control) kalsın. README'ye "gerçek robotta Pixhawk servo çıkışı + röle ile sürülebilir" diye not düş.

**Launch:** `port_demo.launch.py autopilot:=ardupilot` her robot için bir SITL instance'ı (`-I0..2`), fizik köprüsünü ve MAVROS'u başlatsın. `autopilot:=none` bugünkü davranış olsun.

**Kabul:**
- 1 robotla: SITL arm olur, GUIDED'a geçer, Nav2 hedefe gider, EKF3 konumu gerçek konumla < 5 cm uyuşur (FIX'te).
- Bir tam palet görevi biter.
- Panelden acil durdurmada robot HOLD'a geçip durur.
- GNSS bozulma sürücüsü FLOAT'a düşürünce EKF3 belirsizliği artar ve robot yavaşlar.
- 3 robot aynı anda arm olup görev alabilir.

### Faz 4: Güvenlik katmanı (simülasyonda)

- Nav2 `collision_monitor` (Humble'da var): önde "yavaşla" ve "dur" çokgenleri. Büyük robotta mesafeler hıza göre ayarlansın.
- Hız bölgeleri: istasyon çevresi, kren altı ve kapı geçişi için costmap filtreleri (speed filter / keepout).
- Geofence ihlali senaryosu: robot limanın dışına yönlendirilirse ArduPilot'un nasıl tepki verdiğini doğrula.
- **Kabul:** Robotun önüne aniden bir engel çıkınca (Gazebo'da spawn edilen kutu) robot yavaşlayıp duruyor, engel kalkınca devam ediyor.

### Faz 5: Ek modüller (Faz 0'da proje sahibine sor, sırayla)

1. **Sahada hareketli aktörler:** yürüyen insanlar ve dolaşan forklift/kamyon (Gazebo actor ya da scriptli modeller). Robotlar ve `collision_monitor` bunlara tepki vermeli.
2. **GNSS kesintisine karşı LiDAR odometrisi:** konteyner sokağında RTK düşünce yedek konum kaynağı (scan matching). EKF'e ek kaynak olarak girsin.
3. **Kamera ve AprilTag/ArUco:** paletlerde etiket. Palet kimliği ("palet_7") ve daha hassas docking. Panelde palet kimlikleri görünsün.
4. **Hava koşulları:** yağmur ve sis için LiDAR gürültüsü, menzil düşmesi, rastgele nokta kaybı. Panelden aç/kapat.
5. **Dış sistem API'si:** filo yöneticisine küçük bir REST API (görev oluştur, durum sorgula). Gerçek limandaki TOS/WMS entegrasyonunu temsil eder.
6. **Metrikler ve kayıt:** görev süreleri, bekleme süreleri, kat edilen mesafe, RTK durum istatistikleri. Panelde bir özet, ayrıca rosbag kaydı için launch seçeneği.
7. **10 robot için hafif filo simülatörü:** Nav2/Gazebo olmadan kinematik robotlar. Filo yöneticisi ve panel aynen çalışsın. "5 aktif, 5 şarjda yedek" politikası, şarj istasyonu sayısından fazla robot olunca şarj sırası. Trafiği bölge kilidinden şerit/kavşak rezervasyonuna geçirmek için ön çalışma (Open-RMF'yi incele).

## 5. Her faz sonunda rapor formatı

- Ne yaptın (dosyalar, kısa açıklama).
- Neyi **ölçerek doğruladın** (sayılarla: docking hatası, hız, konum hatası, görev süresi).
- Neyi doğrulayamadın ve neden.
- Bilinen sorunlar ve sonraki adım önerisi.
- Commit hash'i.


