# movera_site_indoor — kapalı alan sahası

36 × 22 m raflı depo. Robot: MOVERA mecanum taşıma arabası (`movera_description/urdf/movera_cart.urdf.xacro`).
Ayrıntılar ve ölçümler: [docs/INDOOR_SLAM.md](../../docs/INDOOR_SLAM.md).

| Klasör | İçerik |
|---|---|
| `launch/site.launch.py` | `mode:=mapping` (rota sürülür, slam_toolbox haritayı çıkarır) / `mode:=navigation` (kayıtlı harita + Nav2) |
| `worlds/` | Gazebo dünyası (üretilmiş, elle düzenleme) |
| `maps/` | Ground truth: dünyanın LiDAR yüksekliğindeki kesiti, harita kalitesini ölçmek için |
| `config/` | Başlangıç pozu, keşif rotası, Nav2 görev noktaları, raf yasak bölgeleri |
| `tools/generate_warehouse.py` | Yukarıdaki üretilmiş dosyaların hepsini yazar (kurulmaz, kaynakta çalıştırılır) |

```bash
ros2 launch movera_site_indoor site.launch.py mode:=mapping gui:=false out_dir:=$HOME/movera_slam
ros2 launch movera_site_indoor site.launch.py mode:=navigation gui:=false map:=$HOME/movera_slam/slam_map_nav.yaml
python3 src/movera_site_indoor/tools/generate_warehouse.py      # dünyayı değiştirdikten sonra
```

Robot, sensör zinciri, SLAM ve Nav2 ayarları sahaya özel değildir; ortak paketlerde durur
(`movera_description`, `movera_gazebo/launch/spawn_cart.launch.py`, `movera_mapping`, `movera_navigation`).
