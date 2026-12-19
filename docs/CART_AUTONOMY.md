# MOVERA Cart otonomisi: çalıştırma, izleme ve uçtan uca kontrol

Üç saha (kapalı depo, karma depo + avlu, açık saha) ve her konumlama modu için arabanın kendi
başına haritalama, navigasyon ve yük taşıma zinciri. Bu belge nasıl çalıştırılacağını, RViz ile
nasıl izleneceğini ve 2026-12-15 tarihli uçtan uca kontrolün sonuçlarını toplar.

Ayrıntılı belgeler:
* Kapalı alan SLAM ve Nav2: [INDOOR_SLAM.md](INDOOR_SLAM.md)
* Karma ve açık saha: [MIXED_SITE.md](MIXED_SITE.md)
* Hibrit konumlama: [HYBRID_LOCALIZATION.md](HYBRID_LOCALIZATION.md)
* Sehpa taşıma görevleri: [CART_TASKS.md](CART_TASKS.md)
* Karma filo (eski robot + araba, filo API'si): [MIXED_FLEET.md](MIXED_FLEET.md)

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

## Güvenlik katmanı (`collision_monitor`)

Planlayıcıdan bağımsız son kontrol. Hız zinciri:
`controller → velocity_smoother → cmd_vel_smoothed → collision_monitor → cmd_vel`.
Varsayılan açık; `safety:=false` ile kapatılabilir (karşılaştırma için).

| Alan | Şekil | Eylem |
|---|---|---|
| Yaklaşma | Arabanın güncel ayak izi (boş ya da yüklü), hız yönünde 1.5 s ileri simüle edilir | Çarpışmaya 1.5 s'den az kaldıysa hız o süreye göre kısılır |
| Dur | Boş gövde + 10 cm (2.6 × 1.6 m), son çare | Dur |
| Yavaşla | Hıza bağlı (`velocity_polygon`): yalnız 0.25 m/s üstünde, gidiş yönüne 1.2 m, yanda 0.4 m pay | %50 hız |

* **Kaynak:** birleşik `/scan`. Yüklüyken taşınan sehpanın ayakları bu taramadan zaten
  çıkarılır (±1.47 × ±1.07 m). Tarama 1 s gelmezse araba durur.
* **Hareket yönündeki engel:** asıl koruma yaklaşma alanıdır; çarpışma süresine göre yavaşlatıp
  durdurur. Yalnız çarpışmaya giden hareketi keser, uzaklaşmaya izin verir.
* **Dur alanı neden dar:** "dur" bütün hareketi keser. İlk denemelerdeki geniş alan
  (yüklü gövde + 8 cm, 3.0 × 2.2 m) 2.8 m'lik raf koridorunda hafif dönük arabanın köşesini rafa
  değdirdi. Araba ne ilerleyebildi ne geri dönebildi, kapalı alan denemesi 3/5'te kaldı.
* **Yavaşla alanı neden hıza bağlı:** sabit 4.6 × 2.5 m'lik alan raf koridorunda sürekli
  tetikleniyordu. Durur, döner ya da yavaş giderken yavaşla alanı yoktur.
* **Sehpanın altına girme:** görev yöneticisinin yanaşma komutları doğrudan `cmd_vel`'e gider.
  Monitör yalnız Nav2'den komut geldiğinde yayın yapar, yani çakışmazlar. Ayaklar dur alanının
  içinde kalacağı için yanaşma monitörden geçmez; bunun yerine yanaşmadan önce sehpanın altının
  boş olduğu LiDAR ile kontrol edilir.
* **RViz:** dur ve yavaşla alanları "Guvenlik" grubunda görünür.

Deneme aracı `tools/safety_check.py`:

```bash
ros2 launch movera_site_mixed site.launch.py gui:=false mission:=false out_dir:=/tmp/s   # safety:=false
python3 tools/safety_check.py --scenario cross --out /tmp/s/safety.yaml                  # ya da block
```

* Araba depodan avludaki (38, 0) hedefine gider; avluda 0.8 m/s ile doğuya sürer.
* **`cross`:** yaya (r 0.25 m) yolun 4 m güneyinden 1.2 m/s ile yürür. Araba geçiş çizgisine
  4 m kala yaya yürümeye başlar ve yol çizgisine arabanın ön tamponuyla aynı anda varır.
* **`block`:** arabanın 4.5 m önüne aniden palet yığını (1.2 × 1.0 m) konur ve orada kalır.
* **Ölçülen:** gövde (gerçek poz) ile engel arasındaki en küçük boşluk.
* **Ölçüm çekirdeği:** `movera_tasks/trial_metrics.py` (birim testli).

| Senaryo | Güvenlik | Hedef | En küçük boşluk | Engel yakınken en düşük hız | Monitör |
|---|---|---|---|---|---|
| Kesişen yaya | kapalı | vardı | **0.20 m** | 0.05 m/s | |
| Kesişen yaya | açık | vardı | **0.53 m** | 0.00 m/s (durdu) | yavaşla ×4 |
| Ani palet | açık | vardı (etrafından yeni yol) | 0.62 m (1) | 0.00 m/s | yaklaşma ×2, yavaşla ×6 |

(1) Palet çevreleyen daireyle ölçüldü (temkinli); gerçek boşluk daha büyük.

* **Güvenlik kapalıyken:** MPPI yayadan kaçmaya çalıştı ama 20 cm'ye kadar yaklaştı.
* **Güvenlik açıkken:** araba yayanın önünde durdu, yaya geçince devam etti.
* **Beklenen ERROR satırları:** dururken Nav2'nin "Failed to make progress" / "patience
  exceeded" basması normal; davranış ağacı kurtarıp göreve devam ediyor.

## Tekrarlı deneme (güvenlik katmanı açık)

Tek koşu şansa bağlı olabilir. `tools/run_trials.py` aynı senaryoyu N kez sıfırdan kurulan
simülasyonla koşar. Sonuçları `summary.yaml` ve `summary.md`'ye yazar: başarı oranı, hedef süresi
ve varış hatası dağılımı (p50 / p95 / en kötü), çapraz açı ve ERROR satırları.

```bash
python3 tools/run_trials.py --name mixed_hybrid --n 5 --out $HOME/trials -- movera_site_mixed site.launch.py
python3 tools/run_trials.py --name tasks --n 3 --out $HOME/trials --done "TUM GOREVLER BITTI" \
  -- movera_site_mixed site.launch.py mode:=tasks
python3 tools/run_trials.py --name cross --n 3 --out $HOME/trials \
  --client "python3 tools/safety_check.py --scenario cross --out {dir}/safety.yaml" \
  -- movera_site_mixed site.launch.py mission:=false
```

* Her deneme kendi süreç grubunda başlar ve sonunda kapatılır.
* Açık bir Gazebo varsa araç başlamaz.
* Kapanışta basılan satırlar ERROR sayısına girmez.

Sonuçlar (2026-12-15, `gui:=false`, güvenlik açık):

| Senaryo | Deneme | Hedef | Hedef süresi p50 / p95 | Varış hatası p50 / p95 / en kötü | Çapraz açı medyanı |
|---|---|---|---|---|---|
| Karma, hibrit | 3/3 | 15/15 | 31 / 49 s | 9.5 / 20.5 / 22.2 cm | 11° |
| Kapalı, AMCL (SLAM haritası) | 3/3 | 15/15 | 63 / 89 s | 7.1 / 14.0 / 16.3 cm | 6° |
| Açık, GNSS | 3/3 | 15/15 | 35 / 80 s | 8.7 / 14 / 18.0 cm | 9° |
| Sehpa taşıma (karma, 2 görev) | 2/2 | 4/4 | 172 / 192 s | | 14° |
| Kesişen yaya | 3/3 | 3/3 | | boşluk 0.36–0.45 m, temas 0 | |
| Ani palet | 2/2 | 2/2 | | boşluk 0.39–0.65 m, temas 0 | |

* **Kapalı alandaki maliyet:** güvenlik kapalıyken aynı haritada hedef başına ~45 s
  sürüyordu, açıkken p50 63 s. Fark, 2.8 m'lik koridorda yavaşla alanının tetiklenmesinden
  geliyor.
* **Kapalı alandaki ERROR'lar:** 15 hedefte 4 "Failed to make progress" basıldı; hepsini davranış
  ağacı kurtardı.
* **Engel denemeleri:** yaklaşma ve yavaşla alanları devreye girdi (ör. yaklaşma ×2,
  yavaşla ×4). Engel yanındaki en düşük hız 0.05–0.13 m/s oldu.
* **Açık sahada:** bilinen `navsat_transform` başlangıç satırı dışında ERROR yok.
* **Bu ayarlara nasıl varıldı:** ilk geniş dur alanıyla kapalı alan 3/5'te kaldı (bkz.
  yukarıda, "Dur alanı neden dar"). Düzeltmeden sonra bütün seriler yeniden koşuldu.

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

## Dayanıklılık

Konum kaybında durma ve yeniden konumlama, komut seçici (acil durdurma / elle sürüş / komut
kaybı), saha bölgeleri (yasak alan, hız), takılma izleyici, pil kuralı, şarj yanaşması ve
bırakmada ince konumlama: [CART_RESILIENCE.md](CART_RESILIENCE.md). Hata enjeksiyonu
`tools/fault_check.py` ile ölçülür.
