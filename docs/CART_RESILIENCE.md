# MOVERA Cart: işler ters gittiğinde kendi başına çıkma

Robotun "tam otonom" sayılması için yalnız A'dan B'ye gitmesi yetmez. Konum kaybolduğunda,
komut zinciri koptuğunda, LiDAR'ın görmediği bir şeye takıldığında ya da pil azaldığında da
kendi başına güvenli kalması gerekir. Bu belge bu katmanları, nasıl test edildiklerini ve
hata enjeksiyonu sonuçlarını anlatır.

Hepsi `cart_navigation.launch.py` içinde varsayılan olarak açıktır. Kapatmak için
`cmd_mux:=false`, `guard:=false` ya da `zones:=false` verilir; bunlar önceki zinciri geri getirir.
Eski robot (namespace'li `robot_navigation.launch.py`) ve eski demolar değişmedi.

```
Nav2 (controller -> smoother -> collision_monitor) ─ cmd_vel_auto ─┐
görev katmanı (yanaşma, çıkış, ince konumlama)     ─ cmd_vel_dock ─┤
elle sürüş (manuel mod)                            ─ cmd_vel_teleop┤─ command_mux ─ cmd_vel ─ tekerlek
acil durdurma (estop, latched)                     ────────────────┤      (bekçi: 0.5 s)
konum bekçisi (localization/health)                ────────────────┘
```

## 1. Konum bekçisi (`movera_localization/localization_guard`)

Robotun kullandığı konum (map -> base TF'i) her taramada haritayla karşılaştırılır: LiDAR uç
noktalarının ne kadarı haritadaki bir duvarın 15 cm yakınına düşüyor (`scan_match.py`).

* **Neden kovaryans değil:** Robot itilince ya da kaldırılıp başka yere konunca AMCL çoğu zaman
  yanlış yerde *emin* kalır. Eşleşme oranı ise hemen düşer.
* **Karar:** Oran 0.35'in altında 1.5 s kalırsa ya da 0.55'in altında 10 s kalırsa `LOST` olur.
  Kısa düşüşler (geçen bir yaya) `DEGRADED` olarak kalır. Açık alanda yeterli yapı yoksa
  (30'dan az uç nokta) karar verilmez (`UNKNOWN`), hibritte konumu RTK taşır.
* **Kayıpta:** `command_mux` Nav2 komutlarını keser, görev katmanı hedefi iptal edip bekler.
  Robot durunca bekçi şu sırayla arar:
  1. son sağlam pozun 3 m çevresi,
  2. sonuç çıkmazsa bütün serbest alan (0.4 m / 10° kaba ızgara, sonra ince iyileştirme).
* **Kabul koşulu:** Skor en az 0.75 olmalı ve 1.5 m'den uzak ikinci adaydan en az 0.08 yüksek
  olmalı. Simetrik bir koridorda karar verilmez; robot bekler ve operatör RViz'den
  `2D Pose Estimate` verir.
* **Sonuç kabul edilirse:** AMCL'e `initialpose`, hibritte `ekf_global`'e `set_pose` verilir.
  2 s oturma süresinden sonra tekrar puanlanır. Bu tohum tutmazsa sonraki deneme önsel poz
  kullanmadan bütün haritada arar.
* **Açılış:** Konum doğrulanana kadar otonom hareket yok. Robot başka yerde açılmışsa aynı arama
  çalışır. `pose_file` verilirse son sağlam poz oraya yazılır ve sonraki açılışta ilk aday olur
  (gerçek robotta kapatıp açma).
* **Hibrit hakemin küçük düzeltmeleri** (AMCL'i RTK pozuna yeniden tohumlama) yeniden doğrulama
  tetiklemez. 0.5 m / 15°'den büyük dış tohumlar (operatör) doğrulanır.

## 2. Hareket komutu seçici (`movera_tasks/command_mux`)

Tekerleğe tek bir yerden, kurallarla komut gider (çekirdek `command_mux.py`):

1. **Acil durdurma** (`estop`, latched Bool): sıfır komut. Etkinken gelen komutlar reddedilir ve
   saklanmaz. **Kaldırmak hareket başlatmaz:** robot `restart_required` durumunda bekler; hareket için
   ayrı bir yeniden başlatma izni (`motion_restart`, `std_msgs/Empty`, latched değil; filoda
   `POST /api/v2/restart`) **ve** izinden sonra gelen yeni bir komut gerekir. Bu yazılım durdurmasıdır;
   gerçek robotta sürücü gücünü kesen donanımsal acil durdurma zorunludur (bkz.
   `PROTOTYPE_READINESS.md`).
2. **Manuel mod** (`manual_mode`): yalnız `cmd_vel_teleop` geçer, 0.4 m/s ve 0.5 rad/s ile sınırlıdır.
   Komut 0.3 s gelmezse durur (ölü adam). Konum kilidi elle sürüşü engellemez, operatör robotu
   kurtarabilir.
3. **Otonom:** önce görev katmanının göreli manevraları (`cmd_vel_dock`: yanaşma, sehpanın altından
   çıkış), sonra Nav2 (`cmd_vel_auto`). Konum kilidi yalnız Nav2'yi keser; yanaşma LiDAR ve
   odometriyle yapıldığı için harita konumuna dayanmaz.
4. **Geçersiz giriş:** NaN / sonsuz hız ya da zaman gelirse robot durur, önceki komuta dönülmez. ROS
   saati geri giderse (simülasyon sıfırlama) komutlar ve konum sağlığı silinir.
5. **Bayat giriş** (0.5 s) yok sayılır. Seçicinin kendisi çökerse tekerlek sürücüsünün bekçisi
   (`planar_drive` `cmd_timeout` 0.5 s) robotu durdurur.

`cmd_mux/status` her 0.5 s'de bir otonom sürüşün neden kilitli olduğunu yayınlar.
`mission_manager`, `robot_agent` ve `nav_mission` bunu dinler: kilitliyken Nav2 hedefini iptal
eder, kilit kalkınca aynı hedefi yeniden verir.

Filo modunda acil durdurma ve izin filodan gelir (`/<robot>/agent/estop`, `/<robot>/agent/restart`).
`site.launch.py mode:=fleet` bunları `estop_topic` ve `restart_topic` olarak verir. Zincirin tamamı
(komut → gerçek hız) `tools/safety_chain_check.py`, filo akışı `tools/fleet_safety_check.py` ile ölçülür.

## 3. Saha bölgeleri (`movera_mapping/zone_server`)

Sahaya özgü `config/<saha>_zones.yaml`:

* **Yasak bölge** (`keepout`): Nav2 `KeepoutFilter` maskesine (iki maliyet haritası) yazılır.
  Filtreler şişirme katmanından sonra uygulandığı ve planlayıcı robot merkezine göre çalıştığı
  için bölge, footprint'in dönerken süpürdüğü yarıçap kadar genişletilir (`robot_profile.swept_radius`):
  araba boşken 1.49 m, yüklüyken (`load_state`) 1.75 m. Karma sahada palet robotu kendi maskesini
  kullanır (`/robot1/keepout_filter_mask`, 0.59 / 0.75 m).
* **Hız bölgesi** (`speed`): Robot merkezi hangi bölgedeyse o yüzde geçerlidir, üst üste
  binenlerde en düşüğü. Görev isteğiyle (yüklü %50 vb.) birleşir.
  Hız zinciri: görev (`speed_limit`) → `zone_server` → (hibritte konum hakemi) → `controller_server`.

Karma saha (`mixed_site_zones.yaml`):

| Bölge | Ne | Değer |
|---|---|---|
| Depo içi | hız | %60 |
| Kapı geçişi | hız | %40 |
| Yaya toplanma alanı (avlu, 23.5–27 × 1.5–5.5 m) | yasak | |

## 4. Takılma izleyici (`movera_tasks/stuck_monitor`)

2D LiDAR yalnız kendi düzlemini (0.24 m) görür. Bu düzlemin altında ya da üstünde kalan bir
engel (alçak palet, raf çıkıntısı, çatal ucu) taramada yoktur. Robot dayanır ve iter. MPPI küçük
ileri komutlar vermeyi sürdürür; denetleyici hata vermediği için Nav2'nin kurtarma davranışları
çoğu zaman hiç başlamaz.

* **Tespit:** Nav2 sürüyorken (seçicinin kaynağı `auto`, tekerleğe giden komut son 1 s içinde
  sıfırdan farklı) robot 8 s boyunca 15 cm'den fazla ilerlemez ve 0.35 rad'dan fazla dönmezse
  takılmış sayılır.
* **Neden komut ile ölçülen hız karşılaştırılmıyor:** İlk sürüm böyleydi ve simülasyonda hiç
  tetiklenmedi. MPPI örneklerini ölçülen hızdan başlatıyor; robot itip kalınca kontrolcünün
  istediği hız da ~0.02 m/s'ye düşüyor.
* **Güvenlik katmanının durdurması takılma sayılmaz:** collision_monitor robotu durduruyorsa
  tekerleğe giden komut sıfırdır ve engel zaten görünüyordur.
* **Sadece etkin sürüş süresi sayılır:** Nav2'nin kurtarma beklemeleri sayacı durdurur ama
  sıfırlamaz. 10 s'den uzun bir bekleme (ör. yaya için durma) ise sıfırlar.
* **Tepki 1, geçici yasak daire:** Robotun ittiği yöne bir daire konur (`blocked_zones/add`).
  Yön, tekerleğe giden son komutun ortalamasından alınır; komut yoksa planlanan yolun yönü
  kullanılır. Daire 0.6 m yarıçaplıdır; aynı yerde tekrar takılınca 0.3 m büyür (en çok 1.2 m),
  çünkü engelin genişliği bilinmiyor. Daire gövdenin tamamından, köşeler dahil, en az 0.1 m
  uzakta durur (Nav2 footprint'i + pay: 1.30 × 0.80 m yarı ölçü). Değseydi Nav2 robotu
  "çarpışmada" sayardı. Daire 120 s sonra kendiliğinden kalkar.
* **Tepki 2, kaçış:** Ardından robot itme yönünün tersine 0.4 m, 0.15 m/s ile çekilir. Kaçış
  yalnız birleşik tarama o şeridi (gövde + 0.3 m pay) boş görürse yapılır; yoksa sadece daire
  konur. Komut `command_mux`'un `dock` girişinden gider ve Nav2'nin önüne geçer. Acil durdurma
  ve elle sürüş yine önceliklidir. Sonra Nav2 daireyi görüp etrafından yeni yol planlar.
* **Simülasyon düzeltmesi:** `planar_drive` eklentisinin PI denetleyicisinde integral sınırı
  kuvvet tavanının çok üstündeydi (anti-windup yoktu). Engele dayanan robotta integral şişiyor,
  itme kuvveti onlarca saniye tavanda kalıyordu. Bu sürtünme dönmeyi ve geri gitmeyi de
  kilitliyordu. İntegral artık kuvvet tavanıyla sınırlı.
* **Gerçek robotta:** "İlerleme" teker odometrisinden değil, IMU / LiDAR odometrisinden
  ölçülmelidir. Kayan teker hareket ediyormuş gibi görünür.

## 5. Pil kuralı ve şarj yanaşması (`robot_agent`, çekirdek `approach.py`)

Filo düşük pilde (%30) robotu şarja yollar. Robotun kendi kuralı, filo bağlantısı koptuğunda
ya da filo geç kaldığında devreye girer:

* **Pil kritikse (%15):** yeni görev alınmaz (`pil kritik, görev alınmadı`). %40'a kadar şarj
  edilmeden de görev alınmaz.
* **Yük henüz alınmadıysa** görev bırakılır; filo görevi başka robota verebilir.
* **Yük alındıysa** teslim edilir (yük yolda bırakılmaz), sonra şarja gidilir.
* **Boşta kalan robot** zaten park / şarj noktasına döner. Filo bağlantısı kopsa da bu böyledir.
* **Şarj teması:** Araba şarj noktasına ince konumlanır. Yalnız 5 cm içindeyse şarj olur, aksi
  halde bir kez daha dener ve "operatör kontrolü gerekli" der.

## 6. İnce konumlama (bırakma ve şarj)

Nav2 hedef toleransı (xy 0.10 m) bir sehpa bırakma ya da şarj teması için geniş. Nav2 vardıktan
sonra mecanum araba kalan hatayı (ileri, yan, yön) gövde hızlarıyla doğrudan kapatır:

* Kontrol yasası `approach.approach_step`. Konum ve yön birlikte kapatılır.
* Hız en fazla 0.10 m/s'dir.
* Tolerans 1.5 cm / 0.8°.

Geri besleme map -> base TF'idir, yani doğruluk konumlamanın doğruluğuyla sınırlıdır.
`fine_position` yalnız arabada açıktır (`cart_agent_params`). Eski robot diferansiyeldir ve
yana kayamaz.

## Hata enjeksiyonu (`tools/fault_check.py`)

```bash
python3 tools/run_trials.py --name kidnap --n 2 --out $HOME/trials \
  --client "python3 tools/fault_check.py --scenario kidnap --out {dir}/fault.yaml" \
  -- movera_site_mixed site.launch.py mission:=false
```

Araba evden (3.5, 0) avludaki hedefe (30, −6) gider. Hata, gerçek x belli bir değeri geçince
verilir. Ölçümler Gazebo'daki gerçek konuma göredir.

| Senaryo | Ne yapılır | Başarı ölçütü |
|---|---|---|
| `kidnap` | Sürerken robot (9.0, 0.5, 69°)'ye ışınlanır (teker odometrisi görmez) | yeniden konumlama hatası < 0.3 m, hedefe varış |
| `kidnap_idle` | Dururken ışınlanır (kapalıyken yeri değişti), sonra görev verilir | aynı |
| `estop` | Sürerken 8 s acil durdurma, kaldırma, 3 s sonra yeniden başlatma izni | durma, beklerken ve izinden önce hız < 0.05 m/s, varış |
| `manual` | Sürerken manuel mod, 3 s elle ileri 0.3 m/s, sonra otonom | elle 0.3–1.5 m, varış |
| `cmd_loss` | Sürerken `command_mux` süreci 8 s dondurulur (SIGSTOP) | tekerlek bekçisi durdurur, varış |
| `stuck` | Avluda (x > 27) robotun 3.5 m önüne LiDAR düzleminin üstünde asılı bir kiriş (0.28–0.53 m) konur | takılma tespiti, varış |

### Sonuçlar

Karma saha, hibrit konumlama, `gui:=false`. Hatalar gerçek konuma (Gazebo) göredir.

| Senaryo | Deneme | Sonuç |
|---|---|---|
| `kidnap` (sürerken) | 3/3 | Kayıp 1.9–2.1 s'de görüldü, robot 2.1–2.3 s'de durdu (0.8–1.0 m yol). Yeniden konumlama hatası 2–9 cm, < 0.4°. Hedefe 3.8–8.4 cm. |
| `kidnap_idle` | 2/2 | Kayıp 3.4–5.1 s'de görüldü, global arama 5.6–7.2 s'de buldu (1.6–2.9 cm). Hedefe 5.8–7.3 cm. |
| `estop` | 3/3 | 0.48 m/s'den 0.18–0.21 s'de, 6 cm'de durdu. Beklerken en büyük hız 0.005 m/s. |
| `manual` | 1/1 | 0.22 s'de durdu, elle 0.87 m sürüldü, sonra otonom devam etti. |
| `cmd_loss` | 2/2 | Teker bekçisi 0.64–0.65 s'de, 0.28 m'de durdurdu. |
| `stuck` (asılı kiriş) | 6/6 (son kod) | Takılma bulundu, robot geri kaçıp dolandı. Olay başına 1–7 tespit, hedefe 5–10 cm, görev 143–256 s. |

Bölgeler (`tools/zone_check.py`, 5 deneme, 25 hedef; eski köşe noktası yöntemi, yüksüz ölçü ve 0.85 m
pay ile): yasak bölgeye giriş 0 örnek. Hız p95:
depo içi 0.52 m/s (sınır 0.48), kapı 0.35 (sınır 0.32), dışarı 0.80 (sınır 0.80).

Bırakma ve park (`cart_tasks_check`):

| | Önce (ince konumlama yok) | Şimdi |
|---|---|---|
| Bırakma, istasyona göre | 4.6–9.6 cm, 1.2–2.8° | 1.1–3.1 cm, 0.1–1.0° (8 bırakma) |
| Park / şarj noktası | – | Tahmini 1.3–1.5 cm, gerçek 11–13.5 cm |

Park ve şarjdaki fark kapalı alandaki AMCL sapmasıdır. İnce konumlama tahmini konumu düzeltir;
konum ne kadar yanlışsa sonuç da o kadar yanlış olur (bkz. Bilinen sınırlar).

Regresyon (bu daldaki son kodla): karma hibrit 10/10, kapalı alan AMCL 5/5, açık alan GNSS 5/5,
güvenlik (kesişen yaya, yol kapalı) 2/2, görev modu 2/2, eski karma demo (eski robot, palete yanaşma) 2/2 görev.
Filo modunda (`mode:=fleet`) araba 4 denemede siparişlerinin hepsini bitirdi ve şarja yanaştı
("Şarj teması var", tahmini 1.3 cm). Eski robot (robot1) ise 3 denemenin 1'inde görevini
bitirdi. Birinde paleti yanlış ölçüp (3.0 m) palet önünde kaldı, birinde Nav2'si açılışta kalktı
(`bt_navigator` etkinleşme zaman aşımı). İkisi de eski robotun yolunda; bu dal o koda
dokunmuyor (yalnız ortak `planar_drive` eklentisi değişti, eski demo onunla geçti).

## Bilinen sınırlar

* **Global yeniden konumlama simetride karar vermez.** Böyle bir durumda robot bekler,
  operatör konum verir. Bu bilerek seçildi: yanlış yere emin olmaktansa durmak.
* **Takılma "ilerleme yok" ile ölçülür.** Gerçek robotta teker kayması bunu gizler; IMU / LiDAR
  odometrisi gerekir.
* **İnce konumlamanın doğruluğu konumlamaya bağlıdır.** Konum hatası bırakmaya aynen geçer:
  açık alanda (RTK) 1–3 cm, kapalı alanda park/şarj noktasında 11–13 cm. "Şarj teması" da
  tahmini konuma göre karar veriyor. Gerçek şarj teması için istasyonda bir işaret (reflektör,
  AprilTag) ve Nav2 yanaşma (docking) sunucusu gerekir.
* **Takılma kurtarması kaba.** Görünmeyen engelin genişliği bilinmediği için robot birkaç kez
  dayanıp geri çekilebilir (olay başına 1–7 tespit). Asıl çözüm engeli görmek: 3D LiDAR ya da
  derinlik kamerası, ya da tampon (bumper) anahtarı.
* **Hız sınırı yan hızla birlikte biraz aşılabilir.** Nav2'nin yüzde sınırı ileri ve yan
  eksenlere ayrı uygulanır; bileşke hız sınırın ~%7 üstüne çıkabiliyor.
* **Donanım katmanı yok.** Bunlar: gerçek acil durdurma devresi, güvenlik sınıflı LiDAR alanları,
  motor ve kaldırma sürücüleri. Buradaki acil durdurma yazılımdır; gerçek robotta donanım
  devresinin yanına eklenir, onun yerine geçmez.
