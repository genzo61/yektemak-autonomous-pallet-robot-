# Hibrit konumlama: kapalı alan (2D LiDAR + harita) ↔ açık alan (RTK-GNSS)

Bu belge `localization:=hybrid` modunu, karma test sahasını (`mixed`) ve ölçüm araçlarını anlatır.
Önceki modlar (`amcl`, `gnss`, `ardupilot`) olduğu gibi kaldı; hibrit mod bunların yanına eklendi.

## Neden

Eskiden konum kaynağı launch sırasında seçiliyordu:

| Mod | Nerede | Konum kaynağı |
|---|---|---|
| `amcl` | fabrika, depo | 2D LiDAR + kayıtlı harita (AMCL) |
| `gnss` | liman | RTK + IMU + tekerlek (robot_localization) |
| `ardupilot` | liman | Pixhawk EKF3 |

Robot çalışırken kapalı alandan açık alana geçemiyordu. Sektörde bu ihtiyaç yaygın: depodan
çıkıp avluya, rampaya ya da rıhtıma giden AMR'ler. Gerçek sistemde RTK ve LiDAR var, ikisinin de zayıf
olduğu yerler var:

* **RTK:** Çatı altında hiç yok. Bina yanında ve konteyner gölgesinde FLOAT oluyor (~25 cm), çok yollu
  yansımada yanlış konum verebiliyor.
* **AMCL:** Kapalı alanda çok iyi. Açık avluda yer işareti seyrek olduğu için kovaryans büyüyor ve
  yanlış eşleşmeye kayabiliyor.

## Mimari

```
 gz planar_drive ──ground_truth/odom──► wheel_odom_sim ──odom + TF odom→base (KAYAN)──┐
                                    └─► rtk_simulator ──gnss/fix, gnss/quality         │
                                                     │                                 │
                     navsat_transform ◄──────────────┘    AMCL (tf_broadcast: false)   │
                            │ odometry/gps                      │ amcl_pose            │
                            ▼                                   ▼                      │
                  ┌──────────────── localization_arbiter (hakem) ───────────────┐      │
                  │ bölge + RTK modu + tutarlılık kapısı + AMCL yeniden tohumlama│      │
                  └──┬──────────────────────┬───────────────────┬────────────────┘      │
     localization/gnss_odom     localization/lidar_pose    speed_limit_effective        │
                     │                      │                   │ (controller_server)   │
                     ▼                      ▼                                          ▼
                  ekf_map (robot_localization): odom0 = tekerlek hızı, imu0 = yön + dönüş hızı,
                                                odom1 = RTK, pose0 = AMCL  ──► TF map → odom
```

**AMCL hibrit modda iki açıdan farklı çalışıyor.** Fabrika ve depo modları değişmedi.

* **360° tarama:** Ön ve arka filtrelenmiş taramalar `scan_merger` ile birleşip
  `/<robot>/amcl_scan/scan` olarak AMCL'e gidiyor. Binadan çıkarken ön LiDAR boş avluya
  bakıyor, arka LiDAR ise binanın duvarlarını görüyor. Bu değişiklik kapalı alandaki hatayı 11 cm'den
  5.7 cm'ye indirdi.
* **Daha sıkı tarama modeli:** `sigma_hit 0.08`, `z_hit 0.9`, `z_rand 0.1` ve daha sık güncelleme.
  Şablondaki Nav2 varsayılanlarıyla AMCL, kayan odometriyle ~15 cm belirsiz kalıyordu.

**Hakemin kuralları** (`movera_localization/arbiter.py`, ROS'tan bağımsız, birim testli):

| Durum | Karar |
|---|---|
| `indoor` bölgesinde GNSS (FIX bile olsa) | reddedilir (çatı altında çok yollu yansıma) |
| GNSS FIX | kabul, σ ≥ 3 cm; `transition` bölgesinde σ × 2 |
| GNSS FLOAT | `indoor` dışında kabul, σ = 35 cm |
| GNSS SINGLE / NONE | reddedilir |
| AMCL σ > 35 cm ya da yön σ > 0.25 rad | reddedilir |
| AMCL `outdoor` bölgesinde | kabul, σ × 4 (RTK öncelikli) |
| Ölçüm füzyondan > 1 m uzak | reddedilir (yenilik kapısı) |
| RTK FIX 3 s boyunca kapıyı aşıyor | kabul edilir (EKF kaymıştır) |
| AMCL 3 s kapıyı aşıyor ve son 3 s'de FIX yok | kabul edilir (ölü hesapla kaymış EKF'yi düzeltir) |
| AMCL, RTK FIX'li füzyondan 2 s boyunca > 0.5 m uzak | AMCL füzyon pozuyla yeniden tohumlanır (`initialpose`) |
| İki kaynak da yok | `DEAD_RECKONING`: hız %40; 30 s sonra `LOST`: hız %15 |
| Sadece RTK FLOAT | hız %70 |

Hız sınırı, görev yöneticisinin isteğiyle (örneğin yüklü robot %60) birleştirilir ve en kısıtlayıcı olan
uygulanır (`speed_limit` → hakem → `speed_limit_effective` → controller_server).

**IMU kararı:** Hibrit mod `robot_localization` üzerine kuruldu ve ayrı bir IMU varsayıyor.
Sebepleri şunlar:

* AMCL'i ArduPilot EKF3'e beslemenin standart bir yolu yok.
* robot_localization ROS ekosisteminin standart aracı ve kapalı/açık alanda aynı şekilde çalışıyor.
* Pixhawk kullanılırsa IMU verisi MAVROS üzerinden aynı `imu/data` konusuna verilebilir.

`ardupilot` modu yine duruyor; açık alana özel kurulumlarda kullanılabilir.

## Karma test sahası (`mixed`)

`tools/generate_mixed.py` sahayı üretir: 32 × 18 m, tek robot. Liman 64 × 40 m ve 3 robottu; dünya
dosyası yaklaşık 5 kat küçük.

* **Kapalı depo** (12 × 12 m): Raf sırası, kolonlar ve malzeme yığınları var. İki alma paleti
  `IN_1`, `IN_2` ve `HOME` burada. Çatı olduğu için RTK yok.
* **Kapı** (3.2 m) ve geçiş bölgesi: Bina yanında RTK en fazla FLOAT.
* **Açık avlu** (18 × 18 m): `OUT_1` açık gökte, `OUT_2` konteyner gölgesinde (FLOAT). Ayrıca konteyner
  yığını, ışık direkleri ve çit direkleri var. Çit direkleri LiDAR için seyrek yer işareti sağlıyor.

Harita SLAM ile değil, dünya geometrisinden üretiliyor; liman haritası da böyle üretilmişti.
Dünya orijini, harita orijini ve GNSS datumu aynı nokta. Gerçek sahada bu, haritanın iki ölçülmüş
noktayla (örneğin bina köşesi ve avlu) GNSS'e bağlanmasına karşılık gelir.

**Kayan odometri:** Sürüş eklentisi odometriyi gerçek konumdan üretiyordu, yani odometri hiç kaymıyordu
ve konumlama testi anlamsız kalıyordu. `odom_source:=drift` seçildiğinde:

* Eklenti gerçek konumu `ground_truth/odom`'a yazar ve TF yayınlamaz.
* `wheel_odom_sim` doğrusal hıza %2 ve dönüşe %4 ölçek hatası, 0.34°/s yön sapması ve gürültü ekler.
  Kayan `odom` ve odom TF'ini bu düğüm yayınlar.

Eski modlarda varsayılan `truth`, yani davranış değişmedi.

## Çalıştırma

```bash
pkill -9 -f 'gz sim'
ros2 launch movera_bringup mixed_demo.launch.py gui:=false
# karşılaştırma:  localization:=amcl  |  localization:=gnss
# odometri:       odom:=truth (eski, kaymayan)
```

Robot sırayla `IN_1 → OUT_1` ve `IN_2 → OUT_2` görevlerini yapar, sonra `HOME`'a döner.
`mission_manager`'a, `robot_agent`'ta zaten olan `localizer` parametresi eklendi (varsayılan `amcl`).
`localization:=gnss` karşılaştırmasında AMCL beklenmesin diye `map_server` verilir. İzlemek için:

```bash
ros2 topic echo /robot1/localization/status   # kaynak, bölge, RTK modu, sapmalar, red sayıları
ros2 topic echo /robot1/localization/error    # gerçek konuma göre hata (sadece simülasyonda)
python3 tools/plot_localization.py ~/.ros/movera_mixed/localization_hybrid_*.csv
```

Sonuçlar: [migration/results_hybrid.md](migration/results_hybrid.md). Kısaca, RMS değerleri:

* Hibritte kapalı alan 5.7 cm, geçiş 11.4 cm, açık gök 3.9 cm, konteyner gölgesi 23 cm.
* Sadece AMCL dışarıda 1.5 m'yi geçiyor.
* Sadece RTK depoda paleti kaçırıyor (görev başarısız).

## Sıradaki adımlar (sektörde olup burada henüz olmayanlar)

1. **Gerçek RTK sürücüsü:** u-blox F9P için `ublox_dgnss`, Septentrio için `septentrio_gnss_driver`
   ve NTRIP istemcisi. `gnss/quality` konusunu `NavSatFix.status` ve sürücünün kendi
   tanı mesajından üretmek gerekiyor.
2. **Haritayı GNSS'e otomatik bağlama:** Avluda birkaç RTK FIX noktasıyla harita ile datum arasındaki
   dönüşümü (x, y, yön) en küçük kareler yöntemiyle kestirmek.
3. **Uzun ömürlü harita:** slam_toolbox localization ya da lifelong modu. Depo düzeni değişince
   (paletler, raflar) AMCL'in yer işaretleri bozulmasın.
4. **Bölgeye göre Nav2 ayarı:** İçeride dar toleranslar ve düşük hız, dışarıda daha yüksek hız. Bunun
   için Nav2 speed filter maskesi `mixed` haritasından üretilebilir (liman için zaten var).
5. **3D LiDAR'a geçiş** (donanım gelirse): KISS-ICP ya da FAST-LIO ile LiDAR-IMU odometrisi. Hakem
   yeni bir kaynak ekleyerek aynı kalır.
