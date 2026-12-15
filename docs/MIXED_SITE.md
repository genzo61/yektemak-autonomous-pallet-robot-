# Karma ve açık saha: MOVERA Cart ile hibrit konumlama ve RTK

İki saha paketi, ikisinde de robot MOVERA mecanum taşıma arabası (kapalı alan:
[INDOOR_SLAM.md](INDOOR_SLAM.md)):

| Paket | Saha | Varsayılan konumlama |
|---|---|---|
| `movera_site_mixed` | 46 × 24 m: 18 × 18 m depo + 5 m kapı + 26 × 24 m açık avlu | `hybrid` (LiDAR + harita ↔ RTK) |
| `movera_site_outdoor` | 50 × 34 m çitli konteyner / stok sahası, çatı yok | `gnss` (RTK + teker + IMU) |

```bash
ros2 launch movera_site_mixed site.launch.py gui:=false                       # hybrid
ros2 launch movera_site_mixed site.launch.py gui:=false localization:=amcl    # karşılaştırma
ros2 launch movera_site_mixed site.launch.py gui:=false localization:=gnss    # karşılaştırma
ros2 launch movera_site_outdoor site.launch.py gui:=false                     # gnss
python3 tools/plot_localization.py ~/.ros/movera_mixed_site/localization_hybrid.csv \
  --stations src/movera_site_mixed/config/mixed_site_stations.yaml \
  --map src/movera_site_mixed/maps/mixed_site.yaml
```

## Nasıl kurulu

**Harita.** Saha üreticisi (`tools/generate_*_site.py`) dünyayı, haritayı ve ayarları birlikte
yazar. Harita, dünyanın LiDAR yüksekliğindeki (0.24 m) kesitidir ve GNSS datumuna bağlıdır:
`map` çerçevesi dünya çerçevesidir. `route.yaml`'daki `map_origin: [0, 0, 0]` bunu söyler.
Kapalı alan sahasında ise `map`, SLAM haritasının başladığı pozdur (`map_origin` yok, `home`
kullanılır). Gerçek sahada bu, SLAM haritasının ölçülmüş iki noktayla GNSS'e bir kez
bağlanmasına karşılık gelir.

**Konumlama** (`movera_navigation/launch/cart_navigation.launch.py`, `localization:=` argümanı):

| Mod | map → odom'u yayınlayan | Girdiler |
|---|---|---|
| `amcl` (varsayılan, kapalı alan sahası) | AMCL | LiDAR + harita |
| `hybrid` | `ekf_global` (robot_localization) | teker hızları, IMU yönü, hakemden süzülmüş AMCL pozu ve RTK konumu |
| `gnss` | `ekf_global` | teker hızları, IMU yönü, RTK (navsat_transform) |

* Yerel EKF (odom → base_footprint, `/odometry/filtered`) her modda aynıdır. Harita
  çerçevesindeki EKF'nin çıktısı `/odometry/global` adını alır, ikisi karışmasın diye.
* RTK alıcısı simülatördür (`movera_gnss/rtk_simulator`). Gerçek konumu ölçer; sahanın
  `gnss_zones` bölgelerinde kalite tavanı uygular: çatı altında NONE, bina yanı ve konteyner
  dibinde FLOAT.
* `hybrid` modunda `movera_localization` hakemi kaynağı seçer. Kararı bölgeye (`indoor`,
  `transition`, `outdoor`), RTK moduna ve iki kaynağın tutarlılığına göre verir. Konum güveni
  düşünce hızı kısar (`speed_limit_effective`). Kurallar: [HYBRID_LOCALIZATION.md](HYBRID_LOCALIZATION.md).
* Her modda `localization_monitor` tahmini gerçek konumla karşılaştırır ve
  `localization_<mod>.csv`'ye yazar.

**Kontrolcü.** MPPI (Omni), `RotationShimController` içinde çalışır. Bu sahada ilk koşuda hedef
yönü yolun yönünden farklıydı (örneğin avludan dönüp depoya 180° bakarak girmek). MPPI hedefte
yerinde dönemedi, hedefin çevresinde 2–3 m'lik daireler çizdi: 5 hedef 496 s sürdü, kısa bir
denemede bir hedef 500 s'de hiç bitmedi. Shim, robot hedefe xy toleransında varınca yerinde son
yöne döndürüyor. Aynı görev 159 s'ye indi. Kapalı alan sahası da tekrar koşuldu: 5/5, 612 s
yerine 354 s.

## Karma saha (`movera_site_mixed`)

Görev: depo içi → avlu (açık gök) → konteyner gölgesi (FLOAT) → depoya dönüş (180°) → şarj.
81 m yol.

![Karma saha, hybrid](images/mixed_site_hybrid.png)

| Mod | Görev | Süre | Varış hatası (cm) |
|---|---|---|---|
| **hybrid** | **5/5** | 159 s | 11.6 / 8.4 / 8.5 / 13.3 / 10.9 |
| amcl | 5/5 | 294 s | 5.6 / 18.8 / **96.0** / 3.9 / 8.6 |
| gnss | 5/5 | 227 s | 8.0 / 18.3 / 8.4 / **40.4 / 54.1** |

Konum hatası, gerçek konuma göre RMS / p95 / maksimum (cm):

| Mod | Kapalı | Geçiş | Açık | Tümü |
|---|---|---|---|---|
| **hybrid** | **12.1 / 17.9 / 24.9** | **20.0 / 27.7 / 28.3** | 3.4 / 6.2 / 9.6 | **11.1 / 22.3 / 28.3** |
| amcl | 10.8 / 17.4 / 20.2 | 31.0 / 61.4 / 74.8 | 87.9 / 122.7 / 127.3 | 56.2 / 117.5 / 127.3 |
| gnss | 45.5 / 63.2 / 66.0 | 21.3 / 32.2 / 45.0 | 3.1 / 5.7 / 7.6 | 37.9 / 61.3 / 66.0 |
| sadece teker odometrisi | – | – | – | koşu sonunda 14 m |

![Karşılaştırma](images/mixed_site_compare.png)

* **hybrid** her bölgede en iyisi ya da ona yakın. Kaynak değişimleri kesintisiz: depoda LIDAR,
  kapıda LIDAR+GNSS (FLOAT), avluda LIDAR+GNSS (FIX). Avluda LiDAR eşleşmesi zayıfladıkça
  hakem birkaç kez yalnız GNSS'e geçti ve geri döndü. Dönüşte kapıda RTK kesilince yine LIDAR.
* **amcl** depoda hybrid kadar iyi (11 cm). Avluda LiDAR'ın göreceği şey az (birkaç direk,
  konteynerler); AMCL kayıyor ve 1 m'yi aşıyor. Konteyner gölgesindeki hedefe 96 cm hatayla
  "vardı" dedi. Depoya dönünce duvarları görüp toparlandı.
* **gnss** açıkta 3 cm. Ama çatı altında RTK yok, konum teker + IMU ile kayıyor ve depoya
  dönüşte son iki hedefte 40 ve 54 cm hata ile "vardı" dedi.
* Kapalı alandaki 12 cm, kapalı alan sahasındaki SLAM + AMCL'den (6–8 cm) kötü. Robot dururken
  hata yaklaşık 11 cm'de, hareket yönünde sabit kalıyor; AMCL robot dururken güncellenmediği
  için düzelmiyor. Eski robotta bu simülasyonda LiDAR taramasının yaklaşık 0.2 s geç geldiği
  ölçülmüştü ([results_hybrid.md](migration/results_hybrid.md)); araba daha hızlı (0.8 m/s)
  olduğu için aynı gecikme daha büyük hata verir. Bu sahada gecikmeyi ayrıca ölçmedik.
* Geçişteki 20 cm, kapı bölgesinde FLOAT RTK'nın (±20 cm) ve AMCL'nin birlikte kullanılmasından.

## Açık saha (`movera_site_outdoor`)

Görev: ana yol → doğu (yükleme sundurması önü) → güney yığın arkası → kuzey yığın arkası → şarj.
151 m yol. Konteyner yığınlarının dibi ve sundurma altı FLOAT.

![Açık saha, gnss](images/outdoor_site_gnss.png)

| Mod | Görev | Süre | Varış hatası (cm) | Konum hatası RMS / p95 / maks |
|---|---|---|---|---|
| gnss | 5/5 | 353 s | 8.7 / 9.3 / 11.9 / 6.6 / 10.6 | 3.5 / 6.0 / 33.4 cm |

* Teker odometrisi aynı yolda 10 m kaçıyor; RTK + IMU füzyonu 3.5 cm RMS'de tutuyor.
* Açıkta ham RTK hatası RMS 10.4 cm, füzyon 3.2 cm. Rota FLOAT bölgelerinden kısa geçiyor
  (koşunun yaklaşık %2'si); orada ham RTK 33.5 cm, füzyon 10.9 cm.
* 33 cm'lik tepe, robot kuzey yığın bölgesine girerken (FIX → FLOAT) ham RTK'nın 78 cm
  sıçradığı an. EKF bunun bir kısmını aldı, 0.4 s sonra toparladı.
* İlk hedefte (22, 0) robot hedefe varmadan önce bir tur attı (72 s). Nedenine bakmadık.

## Sınırlar

* Her mod bir kez koşuldu (tohumlar sabit). Sayılar eğilimi gösteriyor, istatistiksel kesinlik
  iddiası yok.
* RTK modeli bölge tavanlı bir istatistik modeli, gerçek alıcı değil.
* Ölçümler GPU'suz bir bulut konteynerinde alındı (Gazebo LiDAR'ı yazılımsal render ediyor,
  gerçek zaman oranı 1'in altında).
* Karma ve açık sahanın haritası dünya geometrisinden üretiliyor. Gerçek sahada bu harita SLAM ile
  çıkarılıp GNSS'e bağlanacak; kapalı alan sahasındaki SLAM hattı bunun ilk yarısı.

## Dosyalar

| Dosya | İçerik |
|---|---|
| `src/movera_site_mixed/tools/generate_mixed_site.py` | Karma saha dünyası, haritası, GNSS bölgeleri, görev noktaları |
| `src/movera_site_outdoor/tools/generate_outdoor_site.py` | Açık saha dünyası, haritası, GNSS bölgeleri, görev noktaları |
| `src/movera_site_*/launch/site.launch.py` | Gazebo + araba + Nav2 + konumlama + görev |
| `src/movera_navigation/launch/cart_navigation.launch.py` | Araba için Nav2 ve konumlama modları |
| `src/movera_navigation/config/cart_nav2_overrides.yaml` | AMCL, RotationShim + MPPI, maliyet haritaları |
| `tools/plot_localization.py` | Konum hatası grafiği (`--stations`, `--map`, `--title`) |
