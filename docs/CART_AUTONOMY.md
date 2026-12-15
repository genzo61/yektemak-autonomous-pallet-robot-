# MOVERA Cart otonomisi: çalıştırma, izleme ve uçtan uca kontrol

Üç saha (kapalı depo, karma depo + avlu, açık saha) ve her konumlama modu için arabanın kendi
başına haritalama, navigasyon ve yük taşıma zinciri. Bu belge nasıl çalıştırılacağını, RViz ile
nasıl izleneceğini ve 2026-12-15 tarihli uçtan uca kontrolün sonuçlarını toplar.

Ayrıntılı belgeler:
* Kapalı alan SLAM ve Nav2: [INDOOR_SLAM.md](INDOOR_SLAM.md)
* Karma ve açık saha: [MIXED_SITE.md](MIXED_SITE.md)
* Hibrit konumlama: [HYBRID_LOCALIZATION.md](HYBRID_LOCALIZATION.md)
* Sehpa taşıma görevleri: [CART_TASKS.md](CART_TASKS.md)

## Çalıştırma

Her komut `gui:=false` ile başsız çalışır. `rviz:=true` izleme görünümünü de açar.

```bash
# Kapalı alan: robot rotayı kendisi sürüp haritalar, sonra o haritayla gezer
ros2 launch movera_site_indoor site.launch.py mode:=mapping gui:=false out_dir:=$HOME/indoor_slam
ros2 run movera_mapping map_report --slam $HOME/indoor_slam/slam_map.yaml \
  --truth src/movera_site_indoor/maps/indoor_warehouse_truth.yaml \
  --route src/movera_site_indoor/config/indoor_warehouse_route.yaml \
  --csv $HOME/indoor_slam/trajectory_mapping.csv --out $HOME/indoor_slam/report \
  --clean $HOME/indoor_slam/slam_map_clean.yaml --nav $HOME/indoor_slam/slam_map_nav.yaml
ros2 launch movera_site_indoor site.launch.py mode:=navigation gui:=false rviz:=true \
  map:=$HOME/indoor_slam/slam_map_nav.yaml

# Karma saha: hibrit (varsayılan), amcl ya da gnss; SLAM + GNSS georef; sehpa taşıma
ros2 launch movera_site_mixed site.launch.py gui:=false rviz:=true
ros2 launch movera_site_mixed site.launch.py gui:=false localization:=amcl
ros2 launch movera_site_mixed site.launch.py gui:=false mode:=mapping out_dir:=$HOME/mixed_slam
ros2 launch movera_site_mixed site.launch.py gui:=false mode:=tasks rviz:=true

# Açık saha: RTK-GNSS (varsayılan) ya da hibrit
ros2 launch movera_site_outdoor site.launch.py gui:=false rviz:=true
ros2 launch movera_site_outdoor site.launch.py gui:=false localization:=hybrid
```

Görevli koşular sonucu `out_dir`'e yazar: `nav_result*.yaml` (navigasyon), `tasks_result.yaml`
(sehpa taşıma), `trajectory_*.csv` (gerçek, teker, EKF ve harita pozları).

## RViz izleme görünümü

![RViz izleme görünümü](images/cart_rviz.png)

`rviz:=true`, `movera_navigation/launch/cart_rviz.launch.py`'yi açar. Bu launch tek başına da,
çalışan bir simülasyona ya da gerçek robota bağlanmak için kullanılabilir:
`ros2 launch movera_navigation cart_rviz.launch.py use_sim_time:=false`.

* **Kamera** arabayı izler, üstten bakar (`Target Frame: base_footprint`).
* **Harita, LiDAR:** harita; birleşik tarama `/scan` (kırmızı); iki ham LiDAR (kapalı, açılabilir).
* **Nav2:** global ve yerel costmap, global plan, arabanın ayak izi. Yüklüyken ayak izi sehpa
  boyuna büyür.
* **Konumlama:** AMCL parçacıkları, hakemin füzyon pozu, RTK pozu; isteğe bağlı EKF.
* **Görev:**
  * Arabanın yanında durum yazısı. İçeriği: konum kaynağı ve bölge, LiDAR / GNSS sapması,
    RTK modu, hız ve hız sınırı, yüklü mü, görev ya da haritalama durumu.
  * Sehpa algılama işaretleri; SLAM poz grafiği (kapalı).
* **Durum yazısının kaynağı:** `movera_tasks status_marker` düğümü. Biçimlendirme ROS'suz ve
  birim testli (`status_text.py`). Gelmeyen konunun satırı yazılmaz.
* **Araçlar:** Nav2 paneli, `2D Pose Estimate`, `Nav2 Goal`.
* **Değiştirme:** görünüm `tools/generate_cart_rviz.py` ile üretilir; değişiklik o dosyada yapılır.

## Uçtan uca kontrol (2026-12-15)

Tek araba, `gui:=false`. Varış hatası gerçek konuma göre ölçüldü. "Çapraz açı", araba 0.3 m/s'nin
üstünde giderken gövde ile hareket yönü arasındaki açıdır; ileri ve geri fark etmez.

### Haritalama

| Saha | Sonuç |
|---|---|
| Kapalı (224 m, 560 s) | SLAM yörüngesi RMS 5.3 cm, duvar hatası ort. 3.8 cm, global dönüklük 0.04° |
| Karma, SLAM + GNSS georef (171 m) | 918 RTK FIX çifti, artık 2.5 cm. Georef haritada duvar hatası ort. 2.2 / p95 10 cm. SLAM, dönüklük giderilince 5.0 cm |

### Navigasyon (5 hedef)

| Saha | Konumlama | Sonuç | Süre | Varış hatası | Çapraz açı medyanı / > 30° |
|---|---|---|---|---|---|
| Kapalı | AMCL (SLAM haritası) | 5/5 | 224 s | 1–12 cm | 4° / %2 |
| Karma | hibrit | 5/5 | 159 s | 5–9 cm | 11° / %3 |
| Karma | hibrit, SLAM + georef haritası | 5/5 | 180 s | 5–11 cm | |
| Karma | yalnız AMCL | 5/5 | 147 s | 5–102 cm (1) | 18° / %1 |
| Karma | yalnız GNSS | 5/5 | 172 s | 7–43 cm (2) | 12° / %2 |
| Açık | GNSS | 5/5 | 197 s | 7–14 cm | 7° / %2 |
| Açık | hibrit | 5/5 | 201 s | 8–14 cm | |

(1) Avluda LiDAR'ın tutunacağı yer az. Konteyner gölgesindeki hedefte AMCL 1 m kayıyor; bu,
[MIXED_SITE.md](MIXED_SITE.md)'de bilinen sınır.
(2) Depodaki hedeflerde RTK yok; GNSS tek başına kapalı alan için değil.

### Sehpa taşıma (karma saha, `mode:=tasks`)

| Görev | Süre | Sehpa altında merkez hatası | Bırakma hatası |
|---|---|---|---|
| DEPO_A → AVLU_1 | 147 s | −0.4 cm, 0.11° | 3.0 cm |
| DEPO_B → AVLU_2 | 172 s | −0.4 cm, 0.15° | 7.0 cm |

**Eski robot** (`ros2 launch movera_bringup mixed_demo.launch.py gui:=false`, hibrit): 2/2.

## Kontrolde bulunan ve düzeltilen sorunlar

### 1. SLAM haritası jiroskop sapmasına duyarlıydı

* **Belirti:** aynı ayarla kapalı alan haritalaması 3.8 ile 30 cm arası SLAM hatası verdi.
* **Sebep:** Gazebo jiroskop sapmasını her koşuda rastgele seçiyor. SLAM, odometrinin yavaş yön
  kaymasını düzeltmiyordu. İnce aramanın açı çözünürlüğü 0.2°, düğüm başına kayma ise 0.01°'nin
  altındaydı.
* **Düzeltme:** `fine_search_angle_offset` 0.1°. Kötü jiroskopta hata 2–4 kat azaldı, iyi
  jiroskopta değişmedi.
* **Deneme yöntemi:** aynı kayda bilinen bir sapma eklenerek denendi
  (`tools/bag_strip_map_tf.py --gyro-bias`). Ayrıntı: [INDOOR_SLAM.md](INDOOR_SLAM.md).
* **Yanlış ilk şüphe:** önce kaldırma tablası eklem durumunun 500 Hz yayınından şüphelenildi. Bu
  doğru çıkmadı (aynı sapmalı koşular 50 Hz ile de bozuktu). Yine de 500 Hz gereksiz bir yüktü:
  `LiftController` artık tabla durumunu 50 Hz yayınlıyor (`joint_state_rate`) ve gz
  `JointStatePublisher` kaldırıldı.

### 2. Araba yola hizalanmadan çapraz gidiyordu

* **Belirti:** MPPI omni modelde gövdeyi yola hizalamadan hedefe çapraz bir çizgide gidiyordu.
  Karma sahada zamanın yarısında 30°'den fazla, kapalı alanda medyan 38°.
* **Neden önemli:**
  * 2.4 m'lik gövde koridorda daha geniş bir alan süpürüyor.
  * Mecanum yana giderken 3 kat fazla kayıyor.
  * Açık avluda AMCL kaydı ve yalnız-AMCL modu 2/5'e düştü.
* **Düzeltme:** gerçek mecanum AMR'lerde olduğu gibi yanal hız ileri hızdan düşük tutuldu:
  * `vy_max` 0.5 → 0.3 (velocity smoother da)
  * `PathAngleCritic` ağırlığı 4 → 10
  * `TwirlingCritic` 3 → 2
* **Sonuç:** çapraz açı medyanı 4–18°, 30°'yi aşan süre %1–3. Yalnız-AMCL 5/5 oldu, karma hibrit
  183 s'den 159 s'ye indi.
* **İşe yaramayan deneme:** `PathAngleCritic`'in referansını uzaklaştırmak
  (`offset_from_furthest` 20) çapraz gitmeyi artırdı (medyan 39°).
* **Yanal hareket:** sehpanın altına girerken yanal hizalama Nav2'den değil, görev
  yöneticisinden gelir (±0.1 m/s). Bu yüzden etkilenmez.

### 3. Hız sınırı kalkınca araba yavaş kalıyordu

Çift yönlü sürüş ile çözüldü ([CART_TASKS.md](CART_TASKS.md)). Bu kontrolde ters yöndeki hedeflere
yolun %20–62'si geri geri gidildi.

## Bilinen sınırlar

* **SLAM koşudan koşuya değişiyor.** Tek koşunun sonucu jiroskop sapmasına bağlı. Sapma
  0.00015 rad/s'de kalan hata 8–11 cm (sentetik denemede).
* **Kapalı alanda MPPI** koşu başına 14–18 kez çözüm bulamıyor. Robot kurtarma davranışıyla
  devam ediyor, bir koşuda bir kez sabır süresi doldu.
* **Açık sahada başlangıç hatası:** robot_localization 3.8.3 `navsat_transform`, elle verilen
  datum işlenmeden gelen ilk 1–2 GNSS ölçümünde "Latitude … more than 20d from N pole" hatası
  basıp o ölçümleri atıyor. Zararsız bir başlangıç yarışı, paketin kendi içinde.
* **Yalnız-AMCL modu** açık alanda 1 m'ye kadar kayabiliyor. Karşılaştırma modu; sahada hibrit
  kullanılır.
