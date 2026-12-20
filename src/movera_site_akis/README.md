# movera_site_akis — Akış fabrikası

56 × 36 m kapalı fabrika: 9 raf adası, sevkiyat rampaları, şarj alanı, park hâlinde forklift ve
üç geçitte gidip gelen servis aracı (turuncu A, turkuaz B, sarı C). Robot: MOVERA Cart.

| Klasör | İçerik |
|---|---|
| `launch/site.launch.py` | `mode:=mapping` (SLAM; teleop ile elle ya da `survey:=true` ile otomatik) / `mode:=navigation` (harita + Nav2) / `mode:=fleet` (filo + web paneli) |
| `worlds/akis.sdf` | Trafikli dünya (servis araçları prizmatik eklemle hareket eder) |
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

Her terminalde önce `source tools/env_jazzy.sh`.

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

## Filo ve web paneli (`mode:=fleet`)

MOVERA Cart (`cart1`) sehpa taşır; siparişler filo backend'inden (REST API v2 `127.0.0.1:8091`) ve
web panelinden gelir. Panel `akis` haritasını (`Fleet_Manegment_Web/public/akis.png`) ve durakları gösterir.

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

İki dünyayı (`akis.sdf`, `sakin.sdf`), `akis_route.yaml` raf sınırlarını, rotayı, `akis_fleet.yaml` duraklarını ve haritayı birlikte
güncelle; sonra:

```bash
python3 src/movera_site_akis/tools/check_akis.py --harita-yaz   # haritayı yeniden üretir
python3 src/movera_site_akis/tools/check_akis.py                # uyum denetimi
```
