# MOVERA Cart: kaldırma tablası ve yük sehpası

Araba alçak kalıyor (güverte üstü 0.45 m). Yük, dört ayaklı bir sehpanın üstünde durur. Araba
sehpanın altına girer, üst tablasını kaldırır ve sehpayı ayaklarıyla birlikte yerden keser,
taşır, indirir ve altından çıkar. Bu sınıftaki "jacking" tipi taşıma arabalarının çalışma şekli
budur. Gerçek ölçüler yok; aşağıdaki değerler varsayım ve tek yerde duruyor:
`src/movera_description/config/cart/movera_cart.yaml` (`lift:`, `stand:`).

## Kaldırma tablası

| | |
|---|---|
| Hareket | Üst tabla (güverte plakası) dikey prizmatik eklemle 0 → 60 mm kalkar |
| Hız | 0.02 m/s (60 mm yaklaşık 3 s) |
| Kuvvet sınırı | 45 kN: (3 t faydalı yük + 80 kg tabla) × g × 1.5 |
| Kontrol | Konum PID, kazançlar 1000 kg yük için; integral daha ağır yükü taşır |
| Üst yüzey | Kauçuk kaplama varsayımı (μ = 1.0) |

* Gövdenin geri kalanı (LiDAR'lar, tamponlar, tekerler) sabit; tabla yalnız üst plaka ve dört
  kolon. LiDAR tarama düzlemi (0.24 m) etkilenmez.
* ROS arayüzü:
  * `lift_controller/commands`: `std_msgs/Float64MultiArray`, hedef yükseklik (m)
  * `joint_states`: `lift_deck_joint` konumu; `robot_state_publisher` tablanın TF'ini buradan yayınlar
  * `pallet_attacher/attach`: `std_srvs/SetBool`, sehpayı tablaya kilitle / bırak. Yalnız
    simülasyonda var; sürtünmeyle taşımanın Gazebo'da kaymasını önler. Gerçek arabada karşılığı
    sehpa merkezleme pimleri olur (varsayım).

## Yük sehpası (`movera_gazebo/models/movera_cart_stand`)

| | |
|---|---|
| Dış ölçü | 2.80 × 2.00 m |
| Ayaklar arası açıklık | 2.60 × 1.80 m (araba 2.40 × 1.40: her yanda 10–20 cm pay) |
| Alt boşluk | 0.47 m (tabla inikken 2 cm boşluk) |
| Kütle | 620 kg (sehpa + iki palet + yük) |

Tabla 60 mm kalkınca ilk 20 mm boşluğu kapatır, kalan 40 mm sehpayı yerden keser. Sehpa
`tools/generate_cart_stand.py` ile `movera_cart.yaml`'dan üretilir. Bağlayıcı yalnız adı `stand` ile
başlayan modelleri bağlar.

## Deneme (`tools/cart_lift_check.py`)

Çalışan simülasyona karşı koşulur. Sehpayı ekler, arabayı gerçek konumla altına sürer, kaldırır,
kilitler, taşır (mecanum: yana kayma + 90° dönüş), yere koyar, kilidi açar, tablayı indirir ve
geri çıkar. Navigasyon kullanılmıyor; burada ölçülen tabla ve sehpa.

```bash
ros2 launch movera_site_mixed site.launch.py gui:=false mission:=false
python3 tools/cart_lift_check.py --world movera_mixed_site --stand 9 0 0 --carry 9 -5.5 -90
```

Karma sahada iki koşu, ikisi de GEÇTİ:

| Sehpa → hedef | Tabla (yük altında) | Sehpa yükseldi | Taşırken kayma | Bırakınca | Çıkışta sürüklenme | Hedefe göre |
|---|---|---|---|---|---|---|
| (9, 0, 0°) → (9, −5.5, −90°) | 60 mm, 5.5 s | 4.0 cm | 0.0 cm / 0.05° | yerde | 0.0 cm | 1.9 cm, 0.5° |
| (13, 0, 0°) → (4, 0, 90°) | 60 mm, 6.5 s | 4.0 cm | 0.0 cm / 0.05° | yerde | 0.0 cm | 1.9 cm, 0.5° |

(Süreler duvar saati; simülasyon gerçek zamandan yavaş.)

* "Hedefe göre" hatanın çoğu, sehpanın altına girerken kalan 2 cm'lik hizalama farkı. Bu fark
  kilitlenince taşıma boyunca aynen korunuyor.
* Sıra önemli: sehpa kilitliyken tabla 0'a inemez, çünkü sehpanın ayakları tabla yaklaşık 20 mm'deyken
  yere basar. Önce yere koy, kilidi aç, sonra tablayı tamamen indir.
* İlk ayarda (integral oranı 0.2) tabla 700 kg altında 15 s (duvar) içinde 57 mm'de kaldı. Oran
  1.0'a çıkarılınca 5.5 s'de 60 mm'ye ulaştı.

## Sınırlar

* Kaldırma ve taşıma Nav2 görevine bağlı değil. "Sehpanın altına gir, kaldır, götür" bir görev
  katmanı işi; bir sonraki adım.
* Nav2 footprint'i sehpa yüklüyken büyümüyor (2.80 × 2.00). Yüklü sürüşte footprint'in
  değişmesi gerekecek.
* Araba sehpanın altındayken LiDAR'lar sehpanın ayaklarını görür (gövde kenarına 10–20 cm).
  Bunları engel saymamak (tarama filtresi ya da maliyet haritası) henüz yapılmadı.

## Dosyalar

| Dosya | Ne |
|---|---|
| `src/movera_description/config/cart/movera_cart.yaml` | `lift:` ve `stand:` değerleri |
| `src/movera_description/urdf/movera_cart.urdf.xacro` | `lift_deck_link`, `lift_deck_joint`, LiftController, PalletAttacher, JointStatePublisher |
| `src/movera_gazebo_plugins/src/lift_controller.cpp` | Konum PID; isteğe bağlı `<max_velocity>` ile rampa |
| `tools/generate_cart_stand.py` | Yük sehpası modeli |
| `tools/cart_lift_check.py` | Uçtan uca kaldır-taşı-bırak denemesi |
