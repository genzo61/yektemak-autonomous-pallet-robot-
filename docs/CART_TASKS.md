# MOVERA Cart görev katmanı: sehpa al, taşı, bırak

Araba, yük sehpasının altına girip tablasıyla onu kaldıran ("jacking") bir taşıma robotu.
Kaldırma tablası ve sehpa: [CART_LIFT.md](CART_LIFT.md). Bu belge, bir taşıma görevinin
gerçek bir sahada nasıl yürüdüğünü ve bunun adım adım nasıl kurulduğunu anlatır.

Görev katmanı sıfırdan yazılmadı. Eski robotun (paletin raylarının arasına giren forklift tipi)
görev yöneticisi `movera_tasks` (`mission_manager`, filo ajanı `robot_agent`) yük tipine göre
genelleştirildi: `load_type:=pallet` (eski robot, varsayılan, davranışı değişmedi) ya da
`load_type:=stand` (MOVERA Cart). Akış ortak; yalnız yük tipine özgü parçalar (algılama, yükün
altına girme, kaldırma yüksekliği, footprint, çıkış yönü) değişir. Böylece iki robot tipi aynı
görev ve filo koduyla, ileride aynı sahada çalışabilir.

## Bir taşıma görevi

```
istasyon A'daki sehpayı al  ->  istasyon B'ye bırak
```

1. **Hazırlık noktasına git** (Nav2, boş araba footprint'i). Hazırlık noktası, sehpanın
   önünde, sehpanın ekseni üzerinde, araba sehpaya değmeden durabileceği yer.
2. **Sehpayı algıla.** İstasyon kaydındaki konum kabadır (sehpayı forklift ya da insan koyar,
   ±30 cm, ±5° kayabilir). Araba sehpanın dört ayağını LiDAR ile görür ve gerçek pozunu ölçer.
   Sehpanın altında bir şey varsa (koli, insan ayağı) içeri girilmez.
3. **Altına gir** (ölçülen poza kapalı döngü, giriş boyunca ölçüm sürer). Araba ile ayaklar
   arasında her yanda 10–20 cm pay var; hizalama santimetre düzeyinde olmalı. Mecanum araba
   yanal ve yön hatasını yerinde düzeltir: ön ayaklara girmeden önceki "kapı"da hizalı değilse
   durur, yana kayar, sonra girer.
4. **Kaldır** ve tablanın gerçekten kalktığını, sehpanın yerden kesildiğini doğrula.
5. **Yüklü moda geç:** footprint sehpa boyuna (2.80 × 2.00 m) büyür; LiDAR'ın gördüğü kendi
   sehpasının ayakları taramadan çıkarılır; hız ve ivme sınırları düşer.
6. **B'nin bırakma noktasına git** (Nav2, yüklü footprint).
7. **Yere koy, tablayı indir.** Sehpanın yere oturduğunu doğrula.
8. **Altından geri çık**, boş moda dön.

Her adım zaman aşımı ve hata durumuyla biter; görev yöneticisi tekrar dener ya da görevi
nedeniyle birlikte başarısız sayar (ör. "sehpa bulunamadı", "sehpanın altı dolu",
"kaldırma doğrulanamadı").

## Adımlar

| Adım | İçerik | Durum |
|---|---|---|
| 1 | Sehpa algılama: LiDAR ile dört ayaktan sehpa pozu, altı boş mu kontrolü | **bitti** |
| 2 | Var olan görev yöneticisini MOVERA Cart'a uyarlama (`load_type:=stand`): sehpa altına girme, kaldır, yüklü mod (footprint, kendi ayaklarını taramadan çıkarma, hız), bırak, çık; karma sahada uçtan uca görev | **bitti** |
| 3 | Bırakma hassasiyeti ve haritada olmayan sehpaların konumlamaya etkisi | sırada |
| 4 | Karışık filo: eski robot + MOVERA Cart aynı sahada; filo yöneticisi görevi robot tipine göre atar (`robot_agent` zaten ortak) | |
| 5 | Filo arayüzü: görevlerin backend'den gelmesi, durum yayını (`docs/api/openapi.yaml`) | |

## 1) Sehpa algılama (`movera_tasks`)

Çekirdek ROS'tan bağımsız ve birim testli: `movera_tasks/stand_detection.py`.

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

Görev yöneticisi çekirdeği doğrudan kullanır. Ayrıca bağımsız bir düğüm (`stand_detector`) var:
RViz'de görmek, dedektörü ayrıca denemek ya da başka bir yanaşma kontrolcüsüne (ör. Nav2
opennav_docking'in dış algılama girdisi) beslemek için:

| Konu | Tip | |
|---|---|---|
| `scan_dock` (abone) | LaserScan | İki LiDAR'ın birleşik taraması, gövde kutusu çıkarılmış (`base_footprint`) |
| `stand_detector/target` (abone) | PoseStamped | Beklenen sehpa pozu = arabanın sehpanın altında duracağı poz (genelde `map`). Boş `frame_id`: dur |
| `detected_dock_pose` (yayın) | PoseStamped | Ölçülen poz, tarama zaman damgasıyla (opennav_docking'in dış algılama girdisi biçiminde) |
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
* Girişteki tek 3.1 cm / 1.2°'lik ölçüm, ayaklar LiDAR'lara en yakınken geldi. Görev yöneticisi
  giriş sırasında ölçümleri süzerek kullanır (yalnız 10 cm / 3° içindekiler, %30 ağırlıkla); tek
  bir ölçüm yörüngeyi bozmaz.
* Sehpanın altına 40 × 30 × 30 cm'lik bir koli konunca dedektör `obstructed` (iç açıklıkta 18
  nokta) dedi ve poz yayınlamayı kesti: araba sehpanın altına girmez.
* İlk denemede komşu sehpa yanlışlıkla bir depo kolonunun üstüne konmuştu; kolonun içinde doğan
  sehpa yavaşça devrilip hedef sehpayı itti ve hata zamanla 5 cm'ye çıktı. Deneme betiği artık her
  pozda sehpanın gerçek pozunu yeniden okuyor ve sehpa oynarsa bunu yazıyor.

## 2) Görev yöneticisinin MOVERA Cart'a uyarlanması

Çalıştırma (karma saha, tek araba, iki görev):

```
ros2 launch movera_site_mixed site.launch.py mode:=tasks gui:=false out_dir:=/tmp/tasks
python3 tools/cart_tasks_check.py --tasks src/movera_site_mixed/config/mixed_site_tasks.yaml \
    --out-dir /tmp/tasks --world movera_mixed_site      # gercek poza karsi dogrulama
```

Görevler, istasyonlar ve sehpaların ilk konumları `src/movera_site_mixed/config/mixed_site_tasks.yaml`
dosyasında. Sehpalar istasyon kaydından bilerek birkaç cm / derece kaydırılmış olarak konur.
Haritada yoklar, araba onları ilk kez LiDAR'la görür. Sonuç `out_dir/tasks_result.yaml`
dosyasına yazılır.

Ne değişti (eski robotun davranışı aynı, varsayılan `load_type:=pallet`):

* **`mission_manager`**:
  * `load_type:=stand` iken hazırlık noktasında sehpayı algılama çekirdeğiyle 8 taramadan ölçer.
  * Altı doluysa girmez. Sehpa bulunamazsa geri çekilip yeniden dener.
  * Altına mecanum ile girer: ileri, yana ve dönme hızları sehpa çerçevesinde verilir. Kapıda
    hizalı değilse durup düzeltir.
  * Yükü kaldırınca `load_state` (kalıcı) yayınlar, footprint'i büyütür ve hızı %50'ye indirir.
  * Her görevin sonucunu `result_file`'a yazar.
* **`scan_merger`**: `loaded_box` verilmişse yüklüyken o kutunun içini (kendi sehpasının
  ayaklarını) `/scan`'den çıkarır. AMCL ve costmap taşıdığı sehpayı engel sanmaz. Varsayılan
  boş, yani eski robotta değişiklik yok.
* **`robot_profile.cart_agent_params`**: tüm ölçüler `movera_cart.yaml`'dan türetilir; elle sayı
  yazılmaz. Bunlar kaldırma stroku, bırakma payı, hazırlık mesafesi, kapı toleransları
  (`gap_y/4`, `gap_x/boy`) ve boş/yüklü footprint.
* **Nav2 (araba)**:
  * Araba çift yönlü: `vx_min -0.8`, `PreferForwardCritic` yok. Yolun başında yerinde dönme
    kapalı olduğundan ters yöndeki hedefe geri geri gidiliyor. Eskiden geri hız 0.4 m/s'ye
    sınırlıydı; yüklü %50 sınırıyla bu 0.2 m/s ediyordu ve "hız sınırı kalkmıyor" gibi
    görünüyordu. Ölçüm (ground truth, boş): sınırsız p90 0.75 m/s, %50'de 0.40 m/s.
  * Şişirme yarıçapı 1.8 m: yüklü çevreleyen yarıçap 1.78 m, eski 1.6 m'de costmap hata basıyordu.

### Sonuçlar

Karma sahada iki görev: depodan (kapalı alan, haritada olmayan sehpa) avluya (açık alan, RTK).

| Koşu | Görev | Süre (s) | Sehpa altında, gerçek merkez hatası | Bırakma, istasyona göre |
|---|---|---|---|---|
| ilk (geri 0.4 m/s) | DEPO_A → AVLU_1 | 164 | −0.4 / 0.0 cm, 0.12° | 8.9 cm, 1.8° |
| ilk (geri 0.4 m/s) | DEPO_B → AVLU_2 | 430 | −0.5 / +0.1 cm, 0.18° | 9.6 cm, 1.2° |
| son | DEPO_A → AVLU_1 | 148 | −0.6 / +0.1 cm, 0.12° | 4.6 cm, 1.8° |
| son | DEPO_B → AVLU_2 | 222 | −0.7 / +0.1 cm, 0.13° | 6.0 cm, 2.8° |

* **Sehpanın altına girme** gerçek poza göre 1 cm'nin altında. Ayak payı yanda 20 cm, önde 10 cm.
* **Hazırlık noktası**: robot sehpaya göre 35–58 cm yana kaymış ve 6°'ye kadar dönük gelebiliyor.
  * Sebebi, depoda haritada olmayan sehpaların yanında hibrit konumun 16–33 cm sapması.
  * Algılama bu hatayı tamamen kapatıyor. Konumlamanın kendisi 3. adımın konusu.
* **Bırakma** 5–10 cm. Bu, Nav2 hedef toleransıyla (xy 0.10 m) sınırlı. İnce yaklaşma 3. adımda.
* **DEPO_B istasyonu** raflarla kolonlar arasında. Araba yüklüyken yerinde dönebilsin diye
  (çap ≈ 3.5 m) istasyon (9.0, 5.8)'den (10.5, 5.35)'e alındı. Önceki yerinde 110 s dönmeye
  çalışıp sıkışıyordu.
* **Eski robot regresyonu** (`ros2 launch movera_bringup mixed_demo.launch.py gui:=false`,
  hibrit): 2/2 görev başarılı.

## Dosyalar

| Dosya | İçerik |
|---|---|
| `src/movera_tasks/movera_tasks/stand_detection.py` | Sehpa algılama çekirdeği (ROS'suz) |
| `src/movera_tasks/movera_tasks/stand_detector.py` | Düğüm |
| `src/movera_tasks/test/test_stand_detection.py` | Birim testleri (sentetik LiDAR) |
| `tools/stand_detect_check.py` | Simülasyonda gerçek poza karşı doğruluk denemesi |
| `src/movera_description/config/cart/movera_cart.yaml` | Sehpa ölçüleri (`stand:`), tek kaynak |
| `src/movera_tasks/movera_tasks/mission_manager.py` | Görev yöneticisi, `load_type: pallet \| stand` |
| `src/movera_tasks/movera_tasks/robot_profile.py` | `cart_agent_params`: araba ölçülerinden görev parametreleri |
| `src/movera_tasks/movera_tasks/scan_merger.py` | Yüklüyken kendi sehpasını taramadan çıkarma (`loaded_box`) |
| `src/movera_site_mixed/launch/site.launch.py` | `mode:=tasks` |
| `src/movera_site_mixed/config/mixed_site_tasks.yaml` | İstasyonlar, görevler, sehpaların ilk konumları |
| `tools/cart_tasks_check.py` | Görev koşusunun gerçek poza karşı doğrulaması |
