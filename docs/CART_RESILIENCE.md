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

1. **Acil durdurma** (`estop`, latched Bool): sıfır komut. Kaldırılana kadar kilitli kalır, öncesinde
   gelmiş komutlar silinir.
2. **Manuel mod** (`manual_mode`): yalnız `cmd_vel_teleop` geçer, 0.4 m/s ve 0.5 rad/s ile sınırlıdır.
   Komut 0.3 s gelmezse durur (ölü adam). Konum kilidi elle sürüşü engellemez, operatör robotu
   kurtarabilir.
3. **Otonom:** önce görev katmanının göreli manevraları (`cmd_vel_dock`: yanaşma, sehpanın altından
   çıkış), sonra Nav2 (`cmd_vel_auto`). Konum kilidi yalnız Nav2'yi keser; yanaşma LiDAR ve
   odometriyle yapıldığı için harita konumuna dayanmaz.
4. **Bayat giriş** (0.5 s) yok sayılır. Seçicinin kendisi çökerse tekerlek sürücüsünün bekçisi
   (`planar_drive` `cmd_timeout` 0.5 s) robotu durdurur.

`cmd_mux/status` her 0.5 s'de bir otonom sürüşün neden kilitli olduğunu yayınlar.
`mission_manager`, `robot_agent` ve `nav_mission` bunu dinler: kilitliyken Nav2 hedefini iptal
eder, kilit kalkınca aynı hedefi yeniden verir.

Filo modunda acil durdurma filodan gelir (`/<robot>/agent/estop`). `site.launch.py mode:=fleet`
bunu `estop_topic` olarak verir.

## 3. Saha bölgeleri (`movera_mapping/zone_server`)

Sahaya özgü `config/<saha>_zones.yaml`:

* **Yasak bölge** (`keepout`): Nav2 `KeepoutFilter` maskesine (iki maliyet haritası) yazılır.
  Filtreler şişirme katmanından sonra uygulandığı ve planlayıcı robot merkezine göre çalıştığı
  için bölge 0.85 m genişletilir (gövde yarı genişliği 0.7 m + dönerken köşe payı).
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

LiDAR düzleminin (0.24 m) altında kalan bir engel taramada görünmez: robot iter, Nav2'nin
ilerleme denetçisi "Failed to make progress" der, kurtarma davranışları aynı yolu tekrar dener.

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
* **Tepki:** Planlanan yolun yönünde 0.6 m yarıçaplı geçici bir yasak daire konur
  (`blocked_zones/add`). Daire gövdenin tamamından, köşeler dahil, en az 0.1 m uzakta durur
  (Nav2 footprint'i + pay: 1.30 × 0.80 m yarı ölçü). Daire gövdeye değseydi Nav2'nin geri
  gitme kurtarması robotu "çarpışmada" sayıp hiç başlamazdı. Nav2 daireyi görüp etrafından yeni
  yol planlar. Daire 120 s sonra kendiliğinden kalkar; engel kaldırılınca yol yeniden açılır.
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
| `estop` | Sürerken 8 s acil durdurma, sonra kaldırma | durma, beklerken hız < 0.05 m/s, varış |
| `manual` | Sürerken manuel mod, 3 s elle ileri 0.3 m/s, sonra otonom | elle 0.3–1.5 m, varış |
| `cmd_loss` | Sürerken `command_mux` süreci 8 s dondurulur (SIGSTOP) | tekerlek bekçisi durdurur, varış |
| `stuck` | Avluda (x > 27) robotun 3.5 m önüne LiDAR düzleminin üstünde asılı bir kiriş (0.28–0.53 m) konur | takılma tespiti, varış |

SONUCLAR_BURAYA

## Bilinen sınırlar

* **Global yeniden konumlama simetride karar vermez.** Böyle bir durumda robot bekler,
  operatör konum verir. Bu bilerek seçildi: yanlış yere emin olmaktansa durmak.
* **Takılma "ilerleme yok" ile ölçülür.** Gerçek robotta teker kayması bunu gizler; IMU / LiDAR
  odometrisi gerekir.
* **İnce konumlamanın doğruluğu konumlamaya bağlıdır.** Haritadaki hata bırakmaya aynen geçer.
  Daha iyisi için istasyonda bir işaret (reflektör, AprilTag) gerekir.
* **Hız sınırı yan hızla birlikte biraz aşılabilir.** Nav2'nin yüzde sınırı ileri ve yan
  eksenlere ayrı uygulanır; bileşke hız sınırın ~%7 üstüne çıkabiliyor.
* **Donanım katmanı yok.** Bunlar: gerçek acil durdurma devresi, güvenlik sınıflı LiDAR alanları,
  motor ve kaldırma sürücüleri. Buradaki acil durdurma yazılımdır; gerçek robotta donanım
  devresinin yanına eklenir, onun yerine geçmez.
