# movera_site_mixed — karma saha (kapalı depo + açık avlu)

46 × 24 m: 18 × 18 m depo (çatı → RTK yok), 5 m kapı (bina yanı → RTK FLOAT), 26 × 24 m açık avlu
(RTK FIX; konteyner gölgesi FLOAT). Robot: MOVERA mecanum taşıma arabası.
Amaç, kapalı alandan açık alana ve geri geçerken konum kaynağının (2D LiDAR + harita ↔ RTK-GNSS)
kesintisiz değişmesi. Ayrıntılar ve ölçümler: [docs/MIXED_SITE.md](../../docs/MIXED_SITE.md).

| Klasör | İçerik |
|---|---|
| `launch/site.launch.py` | Robot + Nav2 + konumlama (`localization:=hybrid` varsayılan, `amcl`, `gnss`) + görev |
| `worlds/` | Gazebo dünyası (üretilmiş, elle düzenleme) |
| `maps/` | Dünyanın LiDAR yüksekliğindeki kesiti; `map` çerçevesi = dünya = GNSS datumu |
| `config/*_stations.yaml` | Datum, RTK kalite bölgeleri (`gnss_zones`), hakem bölgeleri (`localization_zones`) |
| `config/*_route.yaml` | Başlangıç pozu, `map_origin`, Nav2 görev noktaları |
| `tools/generate_mixed_site.py` | Yukarıdaki üretilmiş dosyaların hepsini yazar (kurulmaz, kaynakta çalıştırılır) |

```bash
ros2 launch movera_site_mixed site.launch.py gui:=false                        # hybrid
ros2 launch movera_site_mixed site.launch.py gui:=false localization:=amcl     # karşılaştırma
ros2 launch movera_site_mixed site.launch.py gui:=false localization:=gnss     # karşılaştırma
python3 src/movera_site_mixed/tools/generate_mixed_site.py                     # dünyayı değiştirdikten sonra
```

Çıktılar `out_dir` (varsayılan `~/.ros/movera_mixed_site`): `nav_result_<mod>.yaml`,
`trajectory_<mod>.csv`, `localization_<mod>.csv` (gerçek konuma göre hata, kaynak, bölge, RTK modu).

Eski karma demo (`movera_bringup mixed_demo.launch.py`, eski robot, `tools/generate_mixed.py`) olduğu
yerde korunur.
