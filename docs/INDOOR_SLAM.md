# Kapalı alan: mecanum taşıma arabası, SLAM ve Nav2

Bu dal kapalı alanı ele alıyor. Sıra sahadaki gibi:

1. Robot modeli kurulur.
2. Depo gezilerek harita çıkarılır.
3. Harita temizlenip navigasyon haritası yapılır.
4. Nav2 o harita üzerinde görev yapar.

Her adım ölçülür. Gerçek dünya (ground truth) bilindiği için harita ve konum hataları
santimetre olarak raporlanır.

![MOVERA taşıma arabası](images/cart_render.png)

![Depoda](images/indoor_araba.jpg)

## Robot: MOVERA low-profile mecanum taşıma arabası

Gerçek ölçüler henüz yok. Değerler bu sınıftaki piyasa ürünlerinden (1–10 t low-profile AMR /
transfer arabası) seçilmiş tahminlerdir. Hepsi tek dosyada durur:
`src/movera_description/config/cart/movera_cart.yaml`. URDF, mesh üreticisi, simülasyon
launch'ı ve Nav2 footprint'i bu dosyadan okur.

| | |
|---|---|
| Gövde | 2.40 × 1.40 m, güverte üstü 0.45 m, 900 kg, faydalı yük 3 t (varsayım) |
| Sürüş | 4 × mecanum teker (Ø 250 mm, 9 makara / 45°). Sınırlar: ileri 1.0, yan 0.6 m/s, dönüş 0.6 rad/s |
| LiDAR | 2 × 270° 2D LiDAR, çapraz köşelerde: sol-ön +45° ve sağ-arka −135°. Yükseklik 0.24 m, 0.5° çözünürlük, 25 m, σ = 1 cm |
| IMU | 100 Hz, gyro gürültüsü ve sabit sapma (bias) var |
| Odometri | Mecanum teker odometrisi kayar: ileri %2, yan %6 (mecanum makaralar yanda daha çok kayar), dönüş %5, gyro bias |

Çapraz yerleşimde iki LiDAR'ın her biri iki kenarı görür ve birlikte 360° kapsarlar. Köşe
pahları (chamfer) ışınların gövdeye sürtmeden geçmesi için açıldı. Tamponlar ve HMI tarama
düzleminin altında ya da içeride kalır. Mesh'ler `tools/generate_cart_meshes.py` ile
üretilir (STL, ROS'suz). Logo "M"dir, başka bir markanın görseli kullanılmadı.

Üst tabla 60 mm kalkar; araba yük sehpasının altına girip onu taşır: [CART_LIFT.md](CART_LIFT.md).

## Simülasyon zinciri

```
gz: planar_drive (mecanum, cmd_vel x/y/yaw) ──> ground_truth/odom (sadece ölçüm için)
gz: scan_fl_raw, scan_rr_raw ──> scan_merger ──> /scan (360°, base_footprint, 0.1° kutu, hareket telafili)
gz: imu ──> imu/data ┐
wheel_odom_sim (holonomik, kayan) ──> wheel/odom ┴─> robot_localization EKF ──> odom → base_footprint
slam_toolbox (mapping) | AMCL Omni (navigation) ──> map → odom
```

* `scan_merger` iki taramayı açıyı en yakın kutuya yuvarlayarak birleştirir.
  * Önceden aşağı yuvarlıyordu (floor). Bu, haritada 0.4° dönme ve ~16 cm konum hatası yapıyordu.
  * Hareket telafisi her taramayı kendi zaman damgasındaki pozdan birleşik taramanın anına taşır.
* EKF tekerlekten vx, vy ve dönüş hızını, IMU'dan dönüş hızını alır.

## Dünya: kapalı depo (`src/movera_site_indoor/tools/generate_warehouse.py`)

![Depo](images/indoor_depo_genel.jpg)

36 × 22 m bir depo üretilir. İçinde şunlar var:

* 3 sıra çift derin raf (2 blok). Raf gözlerinde ve zeminde paletli yükler, bir kısmı boş.
* Kolonlar, 4 rampa kapısı, ofis, şarj istasyonu, hazırlık ve sevkiyat paletleri, forklift.

Koridorlar:

* Raf arası koridorlar 2.8 m. Araba bu koridorlarda dönemez, yalnızca boyuna sürülür.
* Bloklar arasındaki çapraz koridor 4.3 m. 2.4 × 1.4 m gövdenin dönmesi için 2.83 m'lik bir
  daire gerekir; dönüşler burada ve ana koridorlarda yapılır. İlk düzende çapraz koridor da
  2.8 m'ydi ve Nav2 kavşakta sıkışıyordu.

![Raf koridoru](images/indoor_koridor.jpg)

Üretici aynı dünyadan şunları da yazar:

* Ground truth haritası: LiDAR yüksekliğinde 5 cm kesit. Haritanın ölçülmesi bununla yapılır.
* Keşif rotası (221 m). Bir mecanum manevrası içerir: geri gelip yana kayarak rampaya yanaşır.
* Nav2 görev noktaları.
* Raf blokları için yasak bölgeler.

## 1) Haritalama

```bash
ros2 launch movera_site_indoor site.launch.py mode:=mapping gui:=false out_dir:=$HOME/movera_slam
```

1. `survey_driver` rotayı 0.6 m/s ile sürer.
2. Rota bitince slam_toolbox'ın pose-graph'ını (`serialize_map`) ve haritayı
   (`map_saver_cli`) kaydeder.
3. `trajectory_logger` gerçek konum, teker, EKF ve SLAM pozlarını CSV'ye yazar.

slam_toolbox 2.8 (lifecycle) ayarları `movera_mapping/config/slam_toolbox_cart.yaml` dosyasında:
Huber kaybı, 0.25 m / 0.2 rad'da bir tarama, döngü kapama araması 5 m.

```bash
ros2 run movera_mapping map_report --slam $HOME/movera_slam/slam_map.yaml \
  --truth src/movera_site_indoor/maps/indoor_warehouse_truth.yaml \
  --route src/movera_site_indoor/config/indoor_warehouse_route.yaml \
  --csv $HOME/movera_slam/trajectory_mapping.csv --out $HOME/movera_slam/report \
  --clean $HOME/movera_slam/slam_map_clean.yaml --nav $HOME/movera_slam/slam_map_nav.yaml
```

### Sonuç (224 m, 560 s)

![SLAM haritası ve hata](images/indoor_slam_overlay.png)

| Harita ölçümü | Değer |
|---|---|
| Duvar hatası ortalama / medyan / p95 | 3.8 / 0.0 / 10.0 cm |
| Hücrelerin 5 cm / 10 cm içinde olanı | %80.3 / %95.0 |
| Kapsama (görülen yüzeylerin 10 cm içinde) | %95.1 |
| Haritanın global kayması (ICP) | −6.2, 8.3 cm, −0.27° |
| Kayma giderilince ortalama / p95 / 5 cm içinde | 2.9 / 10.0 cm / %91.1 |

Harita hücresi 5 cm olduğu için medyan hata 0, p95 ise tam iki hücredir. Harita kendi içinde
3 cm tutarlı. Gerçeğe göre kalan hatanın çoğu haritanın bütün olarak 0.27° dönük olmasından
geliyor: başlangıçtan 30 m uzakta bu yaklaşık 14 cm eder.

![Yörünge](images/indoor_slam_trajectory.png)

| Konum kestirimi (gerçeğe göre) | RMS hata | Yön RMS |
|---|---|---|
| Teker odometrisi (kayan) | 11.8 m | 66° |
| EKF (teker + IMU) | 38.3 cm | 0.72° |
| SLAM (map → base_footprint) | **6.6 cm** (maks 17.4 cm) | 0.41° |
| SLAM, global dönüklük giderilince | 3.4 cm | 0.25° |

Odometri 224 m'de 12 m kaçıyor. SLAM bunu 7 cm'de tutuyor.

### Aynı veriyle ayar denemesi

Simülasyonu her seferinde baştan koşmak ayar karşılaştırması için uygun değil. Odometri kayması
koşudan koşuya değişiyor ve aynı ayar 4 ile 10 cm arası sonuç verebiliyor. Bunun yerine bir kez
bag kaydedilip aynı veri farklı ayarlarla tekrar koşulur:

```bash
ros2 launch movera_site_indoor site.launch.py mode:=mapping record:=true gui:=false out_dir:=/tmp/s
python3 tools/bag_strip_map_tf.py /tmp/s/bag /tmp/s/bag_nomap      # kayıttaki map->odom'u at
ROS_DOMAIN_ID=41 tools/slam_replay.sh /tmp/s/bag_nomap deneme.yaml /tmp/r1 1.5
```

Kayıttaki ayarlarla yapılan tekrar canlı koşunun sonucunu aynen verdi (6.6 cm, −0.27°). Denenen
değişiklikler ve sonuçları:

| Değişiklik | Global dönme | SLAM RMS | Dönme giderilince |
|---|---|---|---|
| mevcut ayar | −0.27° | 6.6 cm | 3.6 cm |
| `minimum_angle_penalty` 1.0 (odometri yönüne çekim yok) | −0.27° | 6.7 cm | 3.6 cm |
| `fine_search_angle_offset` 0.1° | +0.40° | 8.1 cm | 4.0 cm |
| + daha gevşek döngü kapama (yanıt 0.40, zincir 6) | +0.40° | 8.2 cm | 4.1 cm |
| `correlation_search_space_smear_deviation` 0.05 | −0.33° | 10.7 cm | 5.3 cm |

Dönmenin işareti ayardan ayara değişiyor, yani sistematik bir hata değil; ±0.3° civarında kalan
bir yön belirsizliği. Bu kayıtta hiçbir değişiklik mevcut ayarı geçmedi. AMCL
aynı haritada konumlandığı için bu dönüklük Nav2'yi etkilemez.

### Jiroskop sapmasına dayanıklılık (`fine_search_angle_offset` 0.1°)

Sonraki koşular aynı ayarla çok farklı çıktı: SLAM RMS 3.8 / 12.4 / 22 / 25 / 30 cm. Fark
koşudan koşuya değişen IMU sapmasından geliyor. Gazebo jiroskop sapmasını her koşuda rastgele
seçiyor; EKF'nin yön hatası koşu sonunda 0.2° ile 4.8° arasında değişti ve SLAM RMS bununla
birlikte büyüdü. SLAM pozunun yön hatası EKF'ninkini yarı yarıya izliyordu. Tarama eşleştirici
yön kaymasını düzeltmiyordu:

* İnce aramanın açı çözünürlüğü `fine_search_angle_offset` kadar (0.2°).
* İki düğüm arasında (0.25 m) sapmanın eklediği yön hatası 0.01°'nin altında.
* Eşleştirici bu kadar küçük farkı göremeyip odometrinin yönünü seçiyor, hata birikiyor.

Aynı kaydı farklı jiroskoplarla denemek için `tools/bag_strip_map_tf.py --gyro-bias` kayıttaki
odom → base_footprint'e sabit bir sapma ekler (−0.00015 rad/s, 560 s'de −4.8°):

| Ayar | sapma yok | −0.00015 rad/s | +0.00015 rad/s |
|---|---|---|---|
| `fine_search_angle_offset` 0.2° (eski) | 8.8 cm, 0.25° | 31.0 cm, 0.72° | 16.5 cm, −0.42° |
| **0.1° (yeni)** | **9.0 cm, 0.33°** | **7.7 cm, 0.39°** | **11.2 cm, 0.40°** |
| 0.05° | | 9.5 cm, 0.41° | |
| tarama tamponu 40 / 20 m (0.2° ile) | | 17.1 cm, 0.56° | |

Hücrelerde SLAM yörüngesinin RMS hatası ve haritanın global dönüklüğü var. 0.1° kötü jiroskopta
hatayı 2–4 kat azaltıyor, sapmasız kayıtta fark yok. Önceki denemedeki 0.1° sonucu (8.1 cm)
sapması küçük tek bir kayıttan geliyordu.

**Bilinen sınır:** birleşik tarama robot merkezinden yayılıyormuş gibi işlenir. Köşedeki
LiDAR'ın gördüğü yüklerin içi bu yüzden "boş" işaretlenebilir. Dış hatlar doğru çıkar, metrik
de sadece görülen yüzeyleri sayar.

## 2) Navigasyon haritası

`--clean`:
* 2 hücre ve altındaki tekil benekleri siler.
* Boş alanın içinde kalmış küçük bilinmeyen delikleri doldurur.
* Duvara ya da bilinmeyene değen hiçbir şeye dokunmaz.

`--nav` buna ek olarak raf bloklarını yasak bölge yapar. Gerekçesi:

* LiDAR 0.24 m'de raf gözlerinin altını görür, harita raf sırasını tek tek ayak ve yük
  noktaları olarak verir.
* NavFn robotu nokta kabul ederek planladığı için yol raf gözlerinin arasından geçebiliyordu.
  Bir denemede robot koridordan yana kayıp iki yükün arasına sıkıştı.
* Sahada da raflar navigasyon haritasında elle kapatılır. Burada bu iş üreticideki
  `keepout` dikdörtgenleriyle otomatik yapılıyor.

## 3) Nav2

```bash
ros2 launch movera_site_indoor site.launch.py mode:=navigation gui:=false \
  map:=$HOME/movera_slam/slam_map_nav.yaml out_dir:=$HOME/movera_nav
```

`movera_navigation/launch/cart_navigation.launch.py` ve `config/cart_nav2_overrides.yaml`:

* **AMCL** `OmniMotionModel` kullanır, 180 ışın.
* **MPPI** `Omni` modeli kullanır. Hız sınırları: vx ±0.8, vy ±0.3, wz ±0.6 (yanal sınırın nedeni: [CART_AUTONOMY.md](CART_AUTONOMY.md)).
  * Araba çift yönlüdür (gövde ve çapraz LiDAR'lar önden-arkadan simetrik), `PreferForwardCritic`
    kullanılmaz. Geri hız 0.4 iken ters yöndeki hedefe yarım hızla gidiliyordu
    ([CART_TASKS.md](CART_TASKS.md)).
  * Tam dikdörtgen footprint ile çarpışma kontrolü yapılır.
  * `PathAngleCritic` mod 1'de çalışır: robot yolun yönüne hizalanır ama ileri ya da geri
    fark etmez. Yön toleransı 0.2 rad, ağırlık 10 (önce 4); `TwirlingCritic` ağırlığı 2 (önce 3).
    * Varsayılan mod (0) robotu yola çeviriyor, 2.4 m'lik gövde koridora çapraz giriyordu.
    * 45°'lik tolerans ve yüksek Twirling ağırlığıyla gövde koridorda yan yatıyordu. Yasak
      bölgeye değince MPPI'nin bütün yörüngeleri ilk adımdan çarpışmalı sayıldı ve robot
      kilitlendi. MPPI yalnızca footprint'in dış hattını kontrol eder.
  * Hız `/odometry/filtered`'dan okunur. `controller_server`'ın varsayılan `odom` konusu bu
    zincirde yok; o hâlde MPPI her döngüde sıfır hızdan başlıyor ve robot 2.5 cm/s'de sürünüyordu.
  * MPPI, `RotationShimController` içinde çalışır (`rotate_to_goal_heading: true`). Robot hedefe
    xy toleransında varınca shim kontrolü alır ve yerinde son yöne döner. Bu karma sahada çıktı:
    hedef yönü yolun yönünden farklı olduğunda (örneğin doğudan gelip 180° dönmesi gerektiğinde)
    MPPI yerinde dönemiyor ve hedefin çevresinde 2–3 m'lik daireler çiziyordu (bir hedef 200 s
    sürdü, biri hiç bitmedi). Yola başlarken dönme kapalıdır (`angular_dist_threshold` > π),
    çünkü mecanum yana ya da geri gidebilir.
* **Planlayıcı:** NavFn, bilinmeyen alana girmez.
* **velocity_smoother** sınırları MPPI ile aynıdır.
* `nav_mission` 5 hedefe sırayla gider ve varış hatasını gerçek konuma göre ölçer.

Raf koridorundaki hedefler koridor boyunca bakar, çünkü araba 2.8 m'lik koridorda dönemez.

### Sonuç: 5/5 hedef

![Navigasyon yörüngesi](images/indoor_nav_trajectory.png)

| Hedef (dünya x, y, yön) | Yer | Süre | Varış hatası (gerçeğe göre) |
|---|---|---|---|
| 31.5, 6.0, 0° | Doğu rampa önü | 72 s | 4.6 cm / 5.1° |
| 18.85, 13.5, 180° | Çapraz koridor ile 2. koridorun kavşağı | 104 s | 13.6 cm / 1.4° |
| 7.2, 19.5, 180° | Kuzeybatı, ofis önü | 92 s | 9.7 cm / 3.9° |
| 24.5, 8.5, 0° | 1. raf koridorunun içi | 125 s | 10.1 cm / 1.6° |
| 3.5, 3.0, 0° | Başlangıç | 219 s | 2.3 cm / 3.7° |

Toplam 188 m, 635 s. AMCL konum hatası RMS 7.7 cm, haritanın global dönüklüğü giderilince
5.8 cm. Aynı yolda EKF 73 cm, teker odometrisi 14 m kaçıyor.

Hedef toleransı haritaya göre 10 cm. Gerçeğe göre ölçülen varış hatası buna haritanın global
dönüklüğünü de ekliyor, kavşaktaki 13.6 cm'nin bir kısmı bundan geliyor.

**RotationShim ile tekrar (aynı harita):** 5/5. Süreler 49 / 47 / 42 / 53 / 163 s (toplam 354 s,
önce 612 s). Varış hataları 2.3 / 6.6 / 5.3 / 20.4 / 10.2 cm. Hedeflerin çevresindeki ileri geri
gidip gelmeler azaldı. 4. hedefteki 20 cm'yi tek koşuda gördük, tekrarlanıp tekrarlanmadığını
bilmiyoruz.

**Çift yönlü sürüş + yanal hız 0.3 ile tekrar (yeni SLAM haritası):** 5/5. Süreler
58 / 42 / 28 / 57 / 39 s (toplam 224 s). Varış hataları 10.6 / 1.2 / 11.4 / 12.2 / 11.4 cm.
Gövde ile hareket yönü arasındaki açının medyanı 4° (önce 38°); yolun %62'si geri geri.
Ayrıntılar: [CART_AUTONOMY.md](CART_AUTONOMY.md).

**Henüz iyi olmayanlar:**

* Kaldırma tablası eklendikten sonra iki tekrar koşu: 5/5 (52 / 46 / 42 / 108 / 148 s) ve bir koşuda
  ilk 4 hedef başarılı, ancak 2. ve 4. hedefte global planlayıcı birkaç kez yol bulamadı
  (robot duvara yakın, başlangıç hücresi şişirilmiş bölgede) ve kurtarma davranışları çalıştı
  (142 ve 168 s). LiDAR'lar tablayı görmüyor; bu koşudan koşuya değişen bir davranış.

* Son hedef 219 s sürdü (RotationShim ile 163 s). Robot başlangıç noktasına batı duvarı ile
  kolonlar arasından yanaşırken ileri geri gidip geldi. Bu sırada MPPI 21 kez çözüm bulamadı.
* ~~MPPI gövdeyi yolun yönüne her zaman hizalamıyor (güney koridorda 55° çapraz).~~ Yanal hız
  sınırı 0.3 ve `PathAngleCritic` ağırlığı 10 ile çözüldü (medyan 4°, 30°'yi aşan süre %2).
* MPPI kapalı alanda koşu başına 14–18 kez çözüm bulamıyor (`Optimizer fail to compute path`).
  Bir koşuda sabır süresi doldu, kurtarma davranışı robotu çıkardı.
* Sıradaki adım yön bilgili bir planlayıcı (Smac Hybrid / Lattice, omni) ile yolun kendi
  yönünü vermek ve `PathAlignCritic`'i `use_path_orientations` ile kullanmak.

## 4) Filo: sehpa taşıma ve web panelinden sipariş (`mode:=fleet`)

SLAM haritası üzerinde MOVERA Cart (`cart1`) sehpa taşır. Siparişler filo backend'inden gelir:
REST API v2 `127.0.0.1:8091` ya da web paneli `http://localhost:8080`.

```bash
ros2 launch movera_site_indoor site.launch.py mode:=fleet gui:=false rviz:=true \
  map:=$HOME/movera_slam/slam_map_nav.yaml out_dir:=$HOME/indoor_fleet orders:=false
```

* `orders:=true` (varsayılan): `order_client` örnek siparişleri verir. Sonuç
  `out_dir/fleet_result.yaml`'a yazılır, son satır `FLEET_DEMO_DONE`. API anahtarı `out_dir/api_key`.
* **Harita:** önce 1) ve 2) adımlarıyla `slam_map_nav.yaml` üretilmelidir. Harita yoksa launch
  durur ve bunu söyler.
* **Çerçeve:** saha düzeni `config/indoor_warehouse_fleet.yaml`'da dünya çerçevesinde yazılır
  (üretici: `generate_warehouse.py`). SLAM `map` çerçevesi robotun haritalamaya başladığı pozdur
  (`home`). Launch istasyonları bu çerçeveye çevirir (`movera_mapping.route.stations_to_frame`,
  birim testli) ve filoya `out_dir/fleet_layout.yaml` olarak verir.

| İstasyon | Dünya (x, y, yön) | Yük | Not |
|---|---|---|---|
| `CH_CART` | 3.5, 3.0, 0° | | park / şarj (home) |
| `DEPO_A` | 4.5, 6.2, 90° | sehpa A | batı bölgesi, güneyden girilir |
| `DEPO_B` | 11.5, 19.6, 0° | sehpa B | kuzey ana koridor, batıdan girilir |
| `SEVK_1` | 33.8, 6.0, 0° | boş | doğu bölgesi |
| `SEVK_2` | 24.0, 19.6, 0° | boş | kuzey ana koridor |

* **Neden bu yerler:** yüklü araba (2.84 × 2.04 m) 2.8 m'lik raf arası koridorlarda dönemez.
  Bu yüzden istasyonlar batı bölgesinde, kuzey ana koridorda ve doğu bölgesinde.
* **Panel haritası:** üretici `<panel>/public/indoor_warehouse.png + .json` dosyalarını SLAM
  çerçevesinde yazar (`MOVERA_WEB_DIR`, varsayılan `web/`). Panel reposuna eklenmelidir. Karma
  saha üreticisi de artık `mixed_site.png + .json` yazar.

### İlk deneme (2026-12-19, WSL2, 8 çekirdek, 7 GB RAM)

* **Çalışanlar:** filo, panel ve köprü ayağa kalktı; `cart1` bağlandı. Ret kodları doğru çıktı
  (`PICK_EMPTY`, `DROP_OCCUPIED`, 2/2). Siparişler `cart1`'e atandı. Panel haritası sunuldu.
  Gerçek harita SLAM çerçevesine kaydırılınca `map_report` duvar hatası 0.0 cm verdi; çerçeve
  çevirisi doğru.
* **Bitmeyen:** sehpa taşıma. Nav2 her denemede "Transform data too old (map → odom)" ile
  durdu. Makine aşırı yüklüydü: load average 20, Gazebo RTF 0.64–0.87. Python düğümlerinin her
  biri yaklaşık %36 CPU yiyordu, `robot_agent` %73.
* **Aynı makinede haritalama da bozuk çıktı:** SLAM RMS 524 cm, EKF bir köşede 90° kaçırdı.
  `map_saver_cli` de kayıt zaman aşımına uğradı.
* **Sonuç:** uçtan uca taşıma ölçümü daha güçlü bir ortamda tekrarlanacak.

### İkinci deneme (2026-12-19, WSL2, 8 çekirdek, 13 GB RAM)

* **Asıl neden yük değil, saatti.** WSL sistem saati her 5.5 s'de +7.9 s ileri, −8.4 s geri
  atlıyordu (Windows saati 8 s ileri; Hyper-V saati Windows'a, `systemd-timesyncd` NTP'ye
  çekiyordu). Her sıçramada CycloneDDS bütün konuları 5.5–44 s susturdu. Teker odometrisi bu
  sırada dönüşleri kaçırdı, EKF eski dönüş hızıyla savruldu, `planar_drive` komut zaman aşımına
  düştü. Windows saati eşitlenip `systemd-timesyncd` kapatılınca (bkz. `docs/WSL_SETUP.md`)
  aynı rota: duvar hatası 3.5 / 0.0 / 10.0 cm, SLAM RMS 8.4 cm (hizalı 6.1 cm), EKF yön RMS
  3.25°, komut zaman aşımı 0.
* **`/clock` seyreltme (`clock_hz`, saha launch'larında varsayılan 100):** gz her fizik
  adımında (2 ms) saat yayınlıyordu; use_sim_time kullanan her rclpy düğümü saniyede 500 mesaj
  işliyordu. Saat artık `/clock_raw`'a köprülenir, `movera_gazebo_plugins/clock_throttle` 100 Hz
  `/clock` yayınlar. Python düğümleri %40–58'den %10–20 CPU'ya, haritalamada load average
  6.7'den 2.1'e indi. `clock_hz:=0` eski davranış; `factory.launch.py` varsayılanı 0 (eski demolar
  değişmez).
* **Filo:** ret kodları 2/2. `DEPO_A → SEVK_1` 207.6 s'de tamamlandı. `DEPO_B → SEVK_2`
  başarısız: boş araba SEVK_1'den kuzeye çıkarken raf bloğu (x 29.35) ile doğu bölgesindeki
  cisim (x 32.45–34.45, y 10.7–11.45) arasındaki ~3.1 m geçitte sıkıştı; 1.6 × 2.6 m araba
  orada dönemiyor, kurtarma davranışları da başarısız. SEVK_1'in yeri değişmeli.

## Dosyalar

| Dosya | Ne |
|---|---|
| `src/movera_description/config/cart/movera_cart.yaml` | Robotun tüm ölçü ve sensör değerleri (tek kaynak) |
| `src/movera_description/urdf/movera_cart.urdf.xacro` | URDF: mesh görseller, kutu + teker küre çarpışma, 2 LiDAR, IMU, planar_drive, kaldırma tablası |
| `tools/generate_cart_meshes.py` | Gövde, güverte, tampon, logo, LiDAR, mecanum teker STL'leri |
| `src/movera_site_indoor/` | Saha paketi: dünya, ground truth, rota/görev noktaları/yasak bölgeler, `site.launch.py`, dünya üreticisi (`tools/generate_warehouse.py`) |
| `src/movera_gazebo/launch/spawn_cart.launch.py` | Robot + köprü + teker odometrisi + EKF + scan_merger |
| `tools/slam_replay.sh`, `tools/bag_strip_map_tf.py` | Kayıtlı bag ile SLAM'i tekrar koşup ayar karşılaştırma |
| `src/movera_mapping/` | Rota takipçisi, harita okuma/yazma/temizleme/yasak bölge, harita ve yörünge metrikleri, rapor, görev koşucusu (çekirdekler ROS'suz ve testli) |
| `src/movera_navigation/launch/cart_navigation.launch.py` | Araba için Nav2 (AMCL + MPPI Omni) |
