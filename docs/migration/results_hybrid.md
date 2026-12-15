# Hibrit konumlama ölçümleri (karma saha, tek robot)

Tarih: 2026-12-14. Senaryo: `ros2 launch movera_bringup mixed_demo.launch.py gui:=false`, iki görev
(`IN_1 → OUT_1`, `IN_2 → OUT_2`) ve sonunda `HOME`'a dönüş. Odometri kayıyor (`odom:=drift`).
Hata, `localization_monitor` ile ölçüldü: gerçek konum (Gazebo) ile `map → base_footprint` tahmini
arasındaki fark, 5 Hz. Bölge, robotun **gerçek** konumundan belirlendi.

![Karma saha](../images/karma_saha.jpg)

## Sonuç

RMS / p95 / maksimum konum hatası (cm):

| Koşu | Görev | Kapalı | Geçiş | Açık | Tümü |
|---|---|---|---|---|---|
| **hibrit** (360° AMCL + RTK + hakem) | **2/2** | **5.7 / 9.6 / 12.6** | **11.4 / 19.6 / 24.3** | 12.9 / 32.2 / 54.3 | **9.8 / 21.1 / 54.3** |
| hibrit, AMCL sadece ön LiDAR | 2/2 | 11.0 / 15.0 / 16.7 | 25.4 / 52.0 / 63.5 | 11.6 / 27.1 / 45.7 | 14.8 / 29.4 / 63.5 |
| sadece AMCL (`localization:=amcl`) | 2/2 | 11.9 / 17.3 / 37.5 | 45.2 / 99.0 / 118.8 | 147.2 / 234.4 / 393.6 | 87.2 / 200.1 / 393.6 |
| sadece RTK (`localization:=gnss`) | **1/2** | 21.0 / 30.1 / 31.4 | 17.8 / 30.1 / 46.1 | 2.4 / 4.5 / 6.4 | 18.0 / 30.1 / 46.1 |
| sadece tekerlek odometrisi | – | – | – | – | koşu sonunda 663 cm |

Açık alanın ayrıntısı (hibrit koşu):

| Açık alan | Füzyon RMS | Ham AMCL RMS | Ham RTK RMS |
|---|---|---|---|
| Açık gök (RTK FIX) | 3.9 cm | 34.4 cm | 7.6 cm |
| Konteyner gölgesi (RTK en fazla FLOAT) | 23.0 cm | 65.4 cm | 42.2 cm |

![Hibrit koşu](../images/hibrit_konum.png)
![Karşılaştırma](../images/hibrit_karsilastirma.png)

**Okuma:**

* **Sadece AMCL:** Depoda iyi. Avluda yer işareti seyrek olduğu için 1.5–4 m kayıyor. Görev yine de
  bitti, çünkü palete yanaşma LiDAR ile göreli yapılıyor. Ama dışarıda bir hedefe 4 m yanlış gitmek
  sahada kabul edilemez.
* **Sadece RTK:** Dışarıda en iyisi (açık gökte 2.4 cm). Depoda RTK yok ve ölü hesap kayıyor: robot
  `IN_2` paletine 35 cm yanlış geldi, üç denemede de hizalanamadı ve **görev başarısız oldu**.
* **Hibrit:** Her bölgede en iyi kaynağı kullanıyor, geçişte ikisini birlikte. Konteyner gölgesinde
  ham RTK (42 cm) ve ham AMCL'den (65 cm) daha iyi sonuç veriyor (23 cm). Kapıdan geçerken konum
  zıplamıyor ve Nav2 yeniden başlamıyor.
* **360° AMCL** (ön + arka tarama birleşik) en büyük kazancı sağladı: depoda 11 → 5.7 cm, geçişte
  25 → 11 cm. Binadan çıkarken ön LiDAR boş avluya bakıyor, arka LiDAR ise binanın duvarlarını görüyor.
* Palet altına girme hatası hibritte ±0.5 cm, eski depo demosuyla aynı.

## Bu ölçümlerin sınırları

* Ölçümler GPU'suz bir bulut konteynerinde alındı: Gazebo LiDAR'ı yazılımsal render ediyor ve
  gerçek zaman oranı yaklaşık 0.5.
* Bu ortamda LiDAR taraması kendi zaman damgasından yaklaşık **0.2 s sonraki** sahneyi gösteriyor.
  AMCL pozu gerçek konumla 0.2 s kaydırılarak karşılaştırılınca hata 10.2 cm'den 4.9 cm'ye iniyor.
  LiDAR'ın kendi konumu ise doğru (ölçülen 0.48 m, URDF'te 0.47 m). Kapalı alandaki 5–6 cm'nin bir
  kısmı bu simülasyon gecikmesinden geliyor; GPU'lu makinede daha düşük olması beklenir.
* RTK modeli (`movera_gnss`) bölge tavanlı bir istatistik modeli, gerçek alıcı değil. FLOAT kayması
  ±20 cm'ye kadar çıkabiliyor.
* Her koşu bir kez yapıldı (tohumlar sabit). Sayılar eğilimi gösteriyor, istatistiksel kesinlik iddiası
  yok.

## Tekrar üretmek

```bash
ros2 launch movera_bringup mixed_demo.launch.py gui:=false log_dir:=/tmp/mixed               # hibrit
ros2 launch movera_bringup mixed_demo.launch.py gui:=false log_dir:=/tmp/mixed localization:=amcl
ros2 launch movera_bringup mixed_demo.launch.py gui:=false log_dir:=/tmp/mixed localization:=gnss
python3 tools/plot_localization.py /tmp/mixed/localization_hybrid_*.csv /tmp/mixed/localization_amcl_*.csv \
    /tmp/mixed/localization_gnss_*.csv --labels hibrit "sadece AMCL" "sadece RTK" -o karsilastirma.png
```

`plot_localization.py` bölge tablosunu Markdown olarak da basar.
