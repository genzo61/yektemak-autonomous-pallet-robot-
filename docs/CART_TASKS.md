# MOVERA Cart görev katmanı: sehpa al, taşı, bırak

Araba, yük sehpasının altına girip tablasıyla onu kaldıran ("jacking") bir taşıma robotu.
Kaldırma tablası ve sehpa: [CART_LIFT.md](CART_LIFT.md). Bu belge, bir taşıma görevinin
gerçek bir sahada nasıl yürüdüğünü ve bunun adım adım nasıl kurulduğunu anlatır.

## Bir taşıma görevi

```
istasyon A'daki sehpayı al  ->  istasyon B'ye bırak
```

1. **Hazırlık noktasına git** (Nav2, boş araba footprint'i). Hazırlık noktası, sehpanın
   önünde, sehpanın ekseni üzerinde, araba sehpaya değmeden durabileceği yer.
2. **Sehpayı algıla.** İstasyon kaydındaki konum kabadır (sehpayı forklift ya da insan koyar,
   ±30 cm, ±5° kayabilir). Araba sehpanın dört ayağını LiDAR ile görür ve gerçek pozunu ölçer.
   Sehpanın altında bir şey varsa (koli, insan ayağı) içeri girilmez.
3. **Altına gir** (Nav2 docking sunucusu, ölçülen poza kapalı döngü). Araba ile ayaklar arasında
   her yanda 10–20 cm pay var; hizalama santimetre düzeyinde olmalı.
4. **Kaldır** ve tablanın gerçekten kalktığını, sehpanın yerden kesildiğini doğrula.
5. **Yüklü moda geç:** footprint sehpa boyuna (2.80 × 2.00 m) büyür; LiDAR'ın gördüğü kendi
   sehpasının ayakları taramadan çıkarılır; hız ve ivme sınırları düşer.
6. **B'nin bırakma noktasına git** (Nav2, yüklü footprint).
7. **Yere koy, tablayı indir.** Sehpanın yere oturduğunu doğrula.
8. **Altından çık** (docking sunucusunun undock'u), boş moda dön.

Her adım zaman aşımı ve hata durumuyla biter; görev yöneticisi tekrar dener ya da görevi
nedeniyle birlikte başarısız sayar (ör. "sehpa bulunamadı", "sehpanın altı dolu",
"kaldırma doğrulanamadı").

## Adımlar

| Adım | İçerik | Durum |
|---|---|---|
| 1 | Sehpa algılama: LiDAR ile dört ayaktan sehpa pozu, altı boş mu kontrolü | **bitti** |
| 2 | Sehpanın altına girme ve çıkma: Nav2 docking sunucusu (opennav_docking) + dedektör | sırada |
| 3 | Yüklü mod: footprint, kendi ayaklarını taramadan çıkarma, hız sınırları, kaldırma doğrulaması | |
| 4 | Görev yöneticisi: istasyonlar, görev kuyruğu, hata ve tekrar deneme, karma sahada uçtan uca demo | |
| 5 | Filo arayüzü: görevlerin backend'den gelmesi, durum yayını (`docs/api/openapi.yaml`) | |

## 1) Sehpa algılama (`movera_cart_tasks`)

Çekirdek ROS'tan bağımsız ve birim testli: `movera_cart_tasks/stand_detection.py`.

* LiDAR düzlemi (0.24 m) sehpanın ayaklarını keser, tablasının altından geçer. Taramada sehpa,
  2.70 × 1.90 m'lik bir dikdörtgenin köşelerinde dört küçük küme olarak görünür.
* Ayak boyundaki kümeler aday olur. Her aday çifti, aralarındaki mesafe sehpanın bir kenarına ya
  da köşegenine uyuyorsa bir poz önerir. En çok ayakla desteklenen öneri, o ayaklara ait bütün
  tarama noktalarının kare ayak yüzeyine uzaklığı en küçük olacak şekilde inceltilir (robust en
  küçük kareler). Ayak merkezini kabaca tahmin etmenin yanlılığı sonuca taşınmaz.
* En az 3 ayak gerekir (2 ayakla poz belirsiz kalır: sehpa kenarın hangi yanında?).
* Beklenen poz (istasyon kaydı) arama penceresini verir: ±1 m, ±25°. Yan yana duran sehpalar,
  duvarlar, raf dikmeleri (ayak boyunda direkler) böyle ayrılır.
* Dikdörtgen 180° simetrik; yön beklenen yöne en yakın eşdeğer seçilir.
* Sehpanın iç açıklığında nokta varsa sehpa **engelli** sayılır ve poz yayınlanmaz.

Düğüm `stand_detector` bu çekirdeği sarar:

| Konu | Tip | |
|---|---|---|
| `scan_dock` (abone) | LaserScan | İki LiDAR'ın birleşik taraması, gövde kutusu çıkarılmış (`base_footprint`) |
| `stand_detector/target` (abone) | PoseStamped | Beklenen sehpa pozu = arabanın sehpanın altında duracağı poz (genelde `map`). Boş `frame_id`: dur |
| `detected_dock_pose` (yayın) | PoseStamped | Ölçülen poz, tarama zaman damgasıyla. opennav_docking'in dış algılama girdisi |
| `stand_detector/status` (yayın) | String (JSON) | `detected` / `not_found` / `obstructed` / `poor_fit` / `no_tf`, ayak sayısı, artık |
| `stand_detector/markers` (yayın) | MarkerArray | RViz: sehpa dikdörtgeni ve ayaklar |

Sehpa bir kez bulununca `odom` çerçevesinde izlenir: sonraki taramalarda beklenen poz son
ölçümdür. Böylece araba hareket ederken harita konum hatası ölçüme karışmaz.

### Sonuçlar

Birim testleri (sentetik LiDAR, ışın izleme): 18 test. Beklenen pozdan 30 cm / 5° sapmış
sehpalar, iki LiDAR'ın birleşik taraması, araba sehpanın altındayken, bir ayağı örtülü sehpa,
yan yana üç sehpa + duvar + raf dikmeleri, altı dolu sehpa, yanlış boyda dikdörtgen. 30 gürültülü
taramada konum hatası p95 < 1.2 cm, yön < 0.4°.

Simülasyon (karma saha deposu, `tools/stand_detect_check.py`): araba beş hazırlık pozunda
(3 ya da 4 m geride, ±30 cm yanal, ±10° yön hatası) ölçer, sonra 0.15 m/s ile sehpanın altına
girer. Dedektöre verilen beklenen poz bilerek 30 cm / 5° kaydırıldı. Hata, dedektörün ölçümü
gerçek robot pozuyla dünyaya taşınıp sehpanın Gazebo'daki gerçek pozuyla karşılaştırılarak
ölçüldü (harita konum hatası karışmaz).

Açık sehpa (9, 0):

| Poz (geri / yanal / yön) | Ölçüm | Oran | Ort. (cm) | p95 (cm) | Maks. (cm) | Yön maks. |
|---|---|---|---|---|---|---|
| 3.0 m / 0 / 0° | 46 | %100 | 0.3 | 0.5 | 0.6 | 0.21° |
| 3.0 m / +0.3 m / 0° | 49 | %100 | 0.6 | 0.9 | 1.2 | 0.36° |
| 3.0 m / −0.3 m / +8° | 45 | %100 | 0.3 | 0.6 | 0.6 | 0.21° |
| 2.6 m / 0 / −10° | 45 | %98 | 0.4 | 0.8 | 0.8 | 0.17° |
| 4.0 m / +0.2 m / +5° | 44 | %100 | 0.7 | 1.3 | 1.7 | 0.44° |
| giriş (0.15 m/s) + altında | 261 | %100 | 0.3 | 0.7 | 1.0 | 0.27° |

Dar yer: sehpa (9, −6.4) depo raflarının önünde, 20 cm yanında ikinci bir sehpa (9, −4.2):

| Poz (geri / yanal / yön) | Ölçüm | Oran | Ort. (cm) | p95 (cm) | Maks. (cm) | Yön maks. |
|---|---|---|---|---|---|---|
| 3.0 m / 0 / 0° | 55 | %100 | 0.3 | 0.7 | 0.8 | 0.31° |
| 3.0 m / +0.3 m / 0° | 59 | %98 | 0.5 | 0.9 | 1.1 | 0.28° |
| 3.0 m / −0.3 m / +8° | 55 | %100 | 0.3 | 0.5 | 0.8 | 0.21° |
| 2.6 m / 0 / −10° | 56 | %100 | 0.4 | 0.7 | 0.8 | 0.31° |
| 4.0 m / +0.2 m / +5° | 55 | %100 | 0.7 | 1.6 | 1.9 | 0.36° |
| giriş (0.15 m/s) + altında | 262 | %100 | 0.3 | 0.8 | 3.1 | 1.18° |

* Ölçüm oranı neredeyse her taramada %100; hata 4 m'den bile 2 cm'nin altında.
* Girişteki tek 3.1 cm / 1.2°'lik ölçüm, ayaklar LiDAR'lara en yakınken geldi. Docking sunucusu
  ölçümleri süzdüğü için (`filter_coef`) tek bir ölçüm yörüngeyi bozmaz; 2. adımda bakılacak.
* Sehpanın altına 40 × 30 × 30 cm'lik bir koli konunca dedektör `obstructed` (iç açıklıkta 18
  nokta) dedi ve poz yayınlamayı kesti: docking başlamaz.
* İlk denemede komşu sehpa yanlışlıkla bir depo kolonunun üstüne konmuştu; kolonun içinde doğan
  sehpa yavaşça devrilip hedef sehpayı itti ve hata zamanla 5 cm'ye çıktı. Deneme betiği artık her
  pozda sehpanın gerçek pozunu yeniden okuyor ve sehpa oynarsa bunu yazıyor.

## Dosyalar

| Dosya | İçerik |
|---|---|
| `src/movera_cart_tasks/movera_cart_tasks/stand_detection.py` | Sehpa algılama çekirdeği (ROS'suz) |
| `src/movera_cart_tasks/movera_cart_tasks/stand_detector.py` | Düğüm |
| `src/movera_cart_tasks/test/test_stand_detection.py` | Birim testleri (sentetik LiDAR) |
| `tools/stand_detect_check.py` | Simülasyonda gerçek poza karşı doğruluk denemesi |
| `src/movera_description/config/cart/movera_cart.yaml` | Sehpa ölçüleri (`stand:`), tek kaynak |
