# movera_site_akis — Akış fabrikası

56 × 36 m kapalı fabrika: raf adaları, sevkiyat rampaları, şarj alanı. Robot: MOVERA Cart.
İki sürüm var, launch argümanı `surum` ile seçilir:

| `surum` | Dünya | Hareketli olanlar | Filo durakları |
|---|---|---|---|
| `v3` (varsayılan) | `worlds/akis_v3.sdf`, trafiksiz `akis_v3_sakin.sdf` | 2 otomatik kapı, 3 yürüyen işçi, 2 forklift, 3 servis aracı, 3 konveyör, 2 kol (gz eklentisi `libmovera_v3.so`) | `CH_CART`, `YUK1..3_A/B`, `SEVK_1..4` |
| `v2` | `worlds/akis.sdf`, trafiksiz `sakin.sdf` | 3 servis aracı (`akis_traffic` düğümü) | `CH_CART`, `RAF_1..6`, `SEVK_1..4` |

Her iki sürümde `map` = robotun evi (dünya 3.5, 4.5), harita 5 cm, aynı çerçeve.

## V3 fabrikası

Eklenti `src/v3/factory.cc`, ROS'suz çekirdeği `src/v3/core.hh` (birim testi `test/test_v3_core.cc`,
ideal eklem geri bildirimiyle 300 s). Paket derlenince `lib/libmovera_v3.so` olur, launch
`GZ_SIM_SYSTEM_PLUGIN_PATH`'e ekler. Gazebo dünya adı `movera_v3`.

- **Kapılar** (20.6, 4.5) ve (31.7, 22.5): `cart1` ±6.4 m (x) / ±2.9 m (y) içine girince panel kalkar,
  boşaldıktan 2.4 s sonra iner. Statik harita kapıları açık gösterir; kapalı paneli LiDAR görür.
- **İşçi, forklift, servis aracı**: `cart`/`movera`/`robot`/`amr`/`agv` önekli modelin önündeki 3.5 m'de
  (forklift 4.95 m) yeni adım atmaz; başlamış geçiş tamamlanır. Arabayı durdurmazlar, Nav2 yerel
  maliyet haritası görür.
- **Durum / komut** (gz Transport, `gz.msgs.StringMsg`): `gz topic -e -t /movera/v3/state` (5 Hz JSON:
  kapı yükseklikleri `q["Kapi_1/open"]`, geçiş sayaçları `trips`); komutlar
  `gz topic -t /movera/v3/cmd -m gz.msgs.StringMsg -p 'data: "open1"'` (`open1|auto1|open2|auto2|hold|run|watch MODEL`).
- **Duraklar** (`config/akis_v3_fleet.yaml`): V3'ün koridor yük noktaları; başlangıçta `YUK1_A`, `YUK2_B`,
  `YUK3_A`'da sehpa var (`stand_1..3`, launch ekler).

| Durak | Dünya (x, y) | Not |
|---|---|---|
| `CH_CART` | 3.5, 4.5 | Ev + şarj |
| `YUK1_A` / `YUK1_B` | 10.0 / 40.5, 4.5 | Güney koridor, arada kapı 1 |
| `YUK2_A` / `YUK2_B` | 13.6 / 44.25, 13.5 | Orta koridor |
| `YUK3_A` / `YUK3_B` | 10.0 / 44.5, 22.5 | Kuzey koridor, arada kapı 2 |
| `SEVK_1..4` | 53.7, 4.5 / 13.5 / 22.5 / 31.5 | Doğu sevkiyat rampaları |

`orders:=true` örnekleri: `YUK1_A → YUK1_B` (kapı 1'den geçer), `YUK3_A → SEVK_3` (kapı 2'den geçer).
Panel haritası `Fleet_Manegment_Web/public/akis_v3.png` (`tools/panel_map.py maps/akis_v3_truth.yaml --name akis_v3`).

| Klasör | İçerik |
|---|---|
| `launch/site.launch.py` | `surum:=v3` (varsayılan) / `surum:=v2`; `mode:=mapping` (SLAM; teleop ile elle ya da `survey:=true` ile otomatik) / `mode:=navigation` (harita + Nav2) / `mode:=fleet` (filo + web paneli) |
| `worlds/akis_v3.sdf`, `akis_v3_sakin.sdf` | V3: hareketli fabrika / aynı sabit geometri, kapılar açık |
| `src/v3/`, `config/akis_v3_*` | V3 eklentisi + çekirdeği; rota, filo düzeni, V3 yük noktaları (`akis_v3_sites.json`) |
| `maps/akis_v3_truth.*` | V3 haritası (`tools/check_akis.py --harita-yaz`) |
| `worlds/akis.sdf` | V2 trafikli dünya (servis araçları prizmatik eklemle hareket eder) |
| `worlds/sakin.sdf` | Aynı yerleşim, hareketli araçlar yok (`traffic:=false`) |
| `maps/akis_truth.*` | Dünya geometrisinden üretilmiş 5 cm harita (`tools/check_akis.py --harita-yaz`) |
| `config/akis_route.yaml` | Başlangıç pozu, keşif rotası, 8 Nav2 görev noktası, raf yasak bölgeleri |
| `config/akis_fleet.yaml` | Filo düzeni: CH_CART (ev/şarj), RAF_1..6 (raf önleri, alma), SEVK_1..4 (rampalar, bırakma), sehpalar, örnek siparişler |
| `config/akis_traffic.json` | Servis araçlarının hatları, hızları, bekleme süreleri, gz konuları |
| `movera_site_akis/traffic.py` | Servis aracı çekirdeği (ROS'suz, `test/test_traffic.py`); `scripts/akis_traffic` onu sarar |
| `tools/check_akis.py` | Dünya/rota/harita/ray uyum denetimi (kaynakta çalıştırılır, kurulmaz) |
| `tools/panel_map.py` | Nav2 haritasını web paneline çevirir (`Fleet_Manegment_Web/public/akis.png` + `.json`) |

Servis araçları robota yol verir: robot bir hatta 7,5 m yaklaşınca araç yeni sefere çıkmaz, geçişteyse
robottan uzak cebe çekilir; robot 8,5 m uzaklaşınca serbest kalır (konumu `/ground_truth/odom`'dan alır).

## Klavyeyle harita çıkarma

Her terminalde önce `source tools/env_jazzy.sh`. Komutlar varsayılan V3'ü açar; önceki fabrika için `surum:=v2` ekle.

```bash
# 1) Simülasyon + SLAM. Temiz harita için trafiksiz dünya önerilir (hareketli araçlar iz bırakır).
ros2 launch movera_site_akis site.launch.py mode:=mapping traffic:=false rviz:=true > /tmp/akis_map.log 2>&1

# 2) Klavyeyle sür (mecanum: Shift + tuş yana kayar; q/z hızı artırır/azaltır)
ros2 run teleop_twist_keyboard teleop_twist_keyboard

# 3) Fabrikayı gezdikten sonra haritayı kaydet
mkdir -p ~/movera_akis
ros2 run nav2_map_server map_saver_cli -f ~/movera_akis/akis_slam --ros-args -p use_sim_time:=true
```

Robot başlangıçta batıdaki şarj alanında (dünya 3.5, 4.5) doğuya bakar; `map` çerçevesi bu pozdur.
`survey:=true` verirsen `akis_route.yaml` rotası 0,6 m/s ile otomatik sürülür ve harita
`out_dir`'e (`~/.ros/movera_akis/akis_slam.*`) kendiliğinden yazılır.

## Navigasyon

```bash
# kendi haritanla
ros2 launch movera_site_akis site.launch.py mode:=navigation map:=$HOME/movera_akis/akis_slam.yaml
# hazır harita ile, trafikli, RViz'den kendi hedefini vermek için
ros2 launch movera_site_akis site.launch.py mode:=navigation mission:=false rviz:=true
```

`mission:=true` (varsayılan) 8 görev noktasını sırayla gezer, sonuç `out_dir/nav_result.yaml`.

## Filo ve web paneli (`mode:=fleet`, V2 durakları; V3 için yukarıya bak)

MOVERA Cart (`cart1`) sehpa taşır; siparişler filo backend'inden (REST API v2 `127.0.0.1:8091`) ve
web panelinden gelir. V2 (`surum:=v2`) panelde `akis` haritasını (`Fleet_Manegment_Web/public/akis.png`), V3 `akis_v3` haritasını gösterir. Aşağıdaki tablo V2 duraklarıdır; komutlar `surum` verilmezse V3 ile çalışır.

| Durak | Dünya (x, y) | Görev |
|---|---|---|
| `CH_CART` | 3.5, 4.5 | Ev + şarj (şarj istasyonunun önü) |
| `RAF_1` / `RAF_2` | 10.0 / 44.0, 6.47 | Güney sıra raf adalarının önü, alma |
| `RAF_3` / `RAF_4` | 27.0 / 44.0, 15.47 | Orta sıra raf adalarının önü, alma |
| `RAF_5` / `RAF_6` | 10.0 / 27.0, 24.47 | Kuzey sıra raf adalarının önü, alma |
| `SEVK_1..4` | 53.7, 4.5 / 13.5 / 22.5 / 31.5 | Doğu sevkiyat rampalarının önü, bırakma |

Başlangıçta `RAF_1`, `RAF_3`, `RAF_6`'da sehpa var. Montaj/kontrol/paketleme hücreleri durak değil.

```bash
# siparişleri panelden sen ver (hazır harita ile)
ros2 launch movera_site_akis site.launch.py mode:=fleet orders:=false > /tmp/akis_fleet.log 2>&1
# kendi SLAM haritanla
ros2 launch movera_site_akis site.launch.py mode:=fleet orders:=false map:=$HOME/movera_akis/akis_slam.yaml
```

`orders:=true` (varsayılan) iki örnek siparişi (RAF_1→SEVK_1, RAF_3→SEVK_2) ve reddedilmesi gereken
iki siparişi API'den verir; sonuç `out_dir/fleet_result.yaml`, son satır `FLEET_DEMO_DONE`. API
anahtarı `out_dir/api_key`. Kendi SLAM haritanı kullanırsan panel resmini de güncelle
(`tools/panel_map.py <harita.yaml>`).

## Dünyayı değiştirirsen

Sürümün iki dünyasını (V3: `akis_v3.sdf` + `akis_v3_sakin.sdf`; V2: `akis.sdf` + `sakin.sdf`), rota dosyasındaki
raf sınırlarını, rotayı, filo duraklarını ve haritayı birlikte güncelle; sonra:

```bash
python3 src/movera_site_akis/tools/check_akis.py --harita-yaz            # V3 haritasını yeniden üretir
python3 src/movera_site_akis/tools/check_akis.py                         # V3 uyum denetimi
python3 src/movera_site_akis/tools/check_akis.py --surum v2 [--harita-yaz]
```

V3 denetimi: sabit dünya hareketli dünyanın sabit kısmıyla aynı mı, eklenti demo kapalı mı, dünyada
sehpa/robot yok mu, geçiş hatları (SDF eklem sınırlarından) ve kapalı kapı panelleri durak/hazırlık
kutularına 10 cm'den yakın mı, kapılar açıkken her durağa yüklü yol var mı.
