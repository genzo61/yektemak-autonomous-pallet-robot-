# movera_site_outdoor — açık alan sahası

50 × 34 m çitle çevrili konteyner / stok sahası. Robot: MOVERA mecanum taşıma arabası.
Çatı yok: konum RTK-GNSS + teker + IMU (harita çerçevesindeki EKF), AMCL çalışmaz. LiDAR burada
engel algılama içindir. Konteyner yığınlarının dibinde ve yükleme sundurması altında RTK FLOAT'a
düşer. Ayrıntılar ve ölçümler: [docs/MIXED_SITE.md](../../docs/MIXED_SITE.md).

| Klasör | İçerik |
|---|---|
| `launch/site.launch.py` | Robot + Nav2 + konumlama (`localization:=gnss` varsayılan, `hybrid`) + görev |
| `worlds/` | Gazebo dünyası (üretilmiş, elle düzenleme) |
| `maps/` | Dünyanın LiDAR yüksekliğindeki kesiti (Nav2 sabit engeller); `map` = dünya = GNSS datumu |
| `config/*_stations.yaml` | Datum, RTK kalite bölgeleri (`gnss_zones`) |
| `config/*_route.yaml` | Başlangıç pozu, `map_origin`, Nav2 görev noktaları |
| `tools/generate_outdoor_site.py` | Yukarıdaki üretilmiş dosyaların hepsini yazar (kurulmaz, kaynakta çalıştırılır) |

```bash
ros2 launch movera_site_outdoor site.launch.py gui:=false                         # gnss
ros2 launch movera_site_outdoor site.launch.py gui:=false localization:=hybrid    # karşılaştırma
python3 src/movera_site_outdoor/tools/generate_outdoor_site.py                    # dünyayı değiştirdikten sonra
```

Çıktılar `out_dir` (varsayılan `~/.ros/movera_outdoor_site`): `nav_result_<mod>.yaml`,
`trajectory_<mod>.csv`, `localization_<mod>.csv`.

Eski liman demosu (`movera_bringup port_demo`, eski robot) olduğu yerde korunur.
