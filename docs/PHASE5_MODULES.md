# Faz 5 ileri simülasyon modülleri

Faz 5 özellikleri `yektemak_extensions` paketindedir. Normal fabrika demosu
değişmeden kalır. Liman demosunda özellikler varsayılan olarak açıktır:

```bash
ros2 launch yektemak_bringup port_demo.launch.py \
  profile:=port_large autopilot:=ardupilot extensions:=true actors:=true
```

`extensions:=false` eski liman davranışını, `actors:=false` hareketli çevre
modelleri olmadan algı/API/metrik modüllerini çalıştırır.

## Modüller

- `environment_manager`: iki yaya ve bir forklifti (proje kararı: az aktör) çarpışma geometrili
  kinematik Gazebo modelleri olarak doğurur ve rotalarında hareket ettirir. Yayalar şarj
  alanı ile saha/kapı arasındaki koridorları keser, forklift konteyner bloğu ile rıhtım
  arasındaki yolda gidip gelir.
- `scan_conditioner`: açık/yağmur/sis koşullarında LiDAR gürültüsü, rastgele
  nokta kaybı ve menzil sınırı uygular. Açık/yağmur/sis menzilleri sırasıyla
  30/18/9 metredir.
- `lidar_odometry`: birleşik 360 derece taramaları nokta-doğru (point-to-line)
  ICP ile hizalar (scan matching) ve gövde hızını (vx, vy, wz) yayınlar. Teker
  odometrisi sadece ICP başlangıç tahminidir. Ortak nokta oranı %50'nin altında
  ya da çizgiye dik RMSE 8 cm'nin üstünde olan eşleşmeler yayınlanmaz.
  Kovaryans `rmse² · H⁻¹` ile hesaplanır. Böylece konteyner sokağı gibi uzun
  paralel duvarlarda, sokak yönündeki gözlenemeyen hareket kendiliğinden büyük
  varyans alır ve EKF o eksende LiDAR'a güvenmez. GNSS tabanlı
  `robot_localization` EKF'ine `odom2` hız kaynağı olarak bağlanır. ArduPilot
  modunda EKF3 birincil konum kaynağı kalır, LiDAR odometrisi tanı topic'i
  olarak yayınlanır.
  Köşe LiDAR'lı robotta ICP birleşik `/scan` yerine tek bir ham LiDAR'da
  (`scan_front_left_raw`) çalışır. Birleşik tarama dört sensörün farklı
  anlardaki son taramalarını hareket telafisi olmadan birleştirir ve hızla
  orantılı hata üretir (ölçüm: p95 0.94 m/s). Ölçülen doğruluk (3 robot, tam
  görev, hareket halindeyken 2320 örnek): vx hata medyanı 0.021 m/s, p95 0.10 m/s;
  wz medyanı 0.015 rad/s; red oranı %0.2. Sıfır başlangıç tahminiyle de aynı
  sonuç alınır, yani ICP teker odometrisine yaslanmaz.
- `pallet_perception`: **simüle fiducial dedektörü**. Kamera görüntüsü
  işlenmez. Bilinen palet konumlarından, robot kamerasının görüş konisi
  (1.35 rad, 8 m) içindeki palet kimliklerini `/fleet/perception` üzerinde
  yayınlar. Robotlara gerçek bir Gazebo RGB kamerası (`/robotX/camera/image_raw`,
  6 Hz) yalnızca `extensions:=true` iken eklenir. Gerçek ArUco/AprilTag tespiti
  için sonraki adım bu görüntüyü `cv2.aruco` ile işlemektir.
- `fleet_metrics`: görev süresi, robot yolu ve RTK durum sürelerini
  `/fleet/metrics` ile ve `/tmp/yektemak_metrics.json` dosyasında yayınlar.
- `fleet_api`: TOS/WMS benzetimi için port 8090'da REST API sunar.
- `light_fleet`: Nav2 ve Gazebo olmadan on robotu kinematik olarak simüle eder.

Panelde hava seçimi, güvenlik test engeli, kamera palet kimlikleri, operasyon
metrikleri ve hafif filo şarj politikası gösterilir.

## REST API

```bash
curl http://localhost:8090/healthz
curl http://localhost:8090/api/v1/state
curl http://localhost:8090/api/v1/metrics

curl -X POST http://localhost:8090/api/v1/tasks \
  -H 'Content-Type: application/json' \
  -d '{"pick":"GATE_1","drop":"YARD_3","robot":"auto"}'

curl -X POST http://localhost:8090/api/v1/environment \
  -H 'Content-Type: application/json' -d '{"weather":"fog"}'
```

## Güvenlik kabul senaryosu

Panelde **Test engeli** düğmesi CH_1 önüne çarpışmalı bir kutu koyar.
Collision monitor, profilden türetilen üç katmanı uygular: uzun yavaşlama
poligonu, yakın stop poligonu ve zamana bağlı footprint yaklaşımı. Engeli
**Engeli kaldır** ile silince Nav2 aynı göreve devam eder. Liman sınırı ayrıca
Nav2 keepout filtresi ve ArduPilot çokgen geofence ile iki katmanlı korunur;
Pixhawk sınır ihlalinde HOLD'a geçer.

## Rosbag

```bash
ros2 launch yektemak_bringup port_demo.launch.py record:=true
```

Seçili filo, TF, odometri, GNSS ve LiDAR topic'leri varsayılan olarak
`/tmp/yektemak_bag` altına kaydedilir.

## 10 robot hafif simülasyonu

```bash
ros2 launch yektemak_extensions light_fleet.launch.py
```

İlk beş robot aktif, beş robot yedektir. Yedekler panelde **Yedek** durumunda
görünür ve filo yöneticisi onlara görev atamaz. Şarj gereken yedekler varış
sırasına göre FIFO şarj kuyruğuna girer. Aynı anda en fazla üç robot şarj olur,
diğerleri sırada bekler. Boştaki aktif bir robotun bataryası filo eşiğinin
(`battery_low`, %30) altına düşünce, en az %80 dolu en dolu yedekle yer
değiştirir. Hazır yedek yoksa filo yöneticisi robotu şarja yollar ve robot
orada gerçek ajan gibi şarj olur. Filo yöneticisi, panel, REST API ve metrik
topic'leri gerçek simülasyonla aynıdır.

Parametreler (`light_fleet`): `active_limit` 5, `charger_count` 3, `speed`
1.5 m/s, `drain_per_m` %0.25/m, `charge_per_s` %0.6/s.

## Şerit/kavşak rezervasyonu ve Open-RMF

`ReservationTable`, kaynak başına tek sahip ve FIFO kuyruk sağlayan ROS'tan
bağımsız ön çalışmadır. Mevcut bölge kilitlerini şerit ve kavşak kimliklerine
genellemek için kullanılabilir. Open-RMF tam entegrasyonu bu simülasyon için
gereksiz ağır bulundu: RMF trafik çizelgesi, lift/kapı adaptörleri ve robot
adapter yaşam döngüsü ayrı bir dağıtım getirir. Çok markalı gerçek filo hedefi
oluştuğunda sonraki adım, istasyon grafiğini RMF nav graph'a dönüştürüp mevcut
robot agent'ı `rmf_fleet_adapter` komut katmanının altına almaktır.
