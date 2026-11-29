# ArduPilot Rover SITL (Pixhawk simülasyonu) kurulumu

Limanda her robotun "Pixhawk"ı, ArduPilot Rover yazılımının bilgisayarda
çalışan hâli (SITL). Gazebo fiziği kendi JSON köprümüzle bağlanır.

```
Nav2 / robot_agent --cmd_vel--> autopilot_node --MAVROS (GUIDED hız)--> ArduPilot SITL (EKF3, failsafe, geofence)
Gazebo (planar_drive) <--sitl_cmd_vel-- autopilot_node <--servo (UDP 9002+10*I)--+
Gazebo odom + IMU -------------------> autopilot_node --JSON------------------> SITL (IMU, GPS, pusula)
EKF3 konumu --MAVROS--> autopilot_node --TF map -> robotX/odom
```

## Kurulum (bir kez)

Sürüm: **Rover-4.7.2**. Sudo gerekmez (ROS ve MAVROS kurulu olduğu sürece).

```bash
git clone --depth 1 --branch Rover-4.7.2 --recurse-submodules --shallow-submodules \
    https://github.com/ArduPilot/ardupilot.git ~/ardupilot
# Ubuntu 24.04 (PEP 668): sistem pip'i reddeder, derleme araclari icin venv kullan.
# venv yalnizca derlemede gerekir; launch dogrudan build/sitl/bin/ardurover'i calistirir.
python3 -m venv ~/ardupilot-venv && source ~/ardupilot-venv/bin/activate
pip install "empy==3.3.4" pexpect ptyprocess future pymavlink
cd ~/ardupilot
./waf configure --board sitl
./waf rover                      # sadece Rover (tüm araçlar değil), ~3-4 dk
# Derleme ara dosyalarını sil, sadece ikiliyi tut (~100 MB kazanç):
cd build/sitl && find . -mindepth 1 -maxdepth 1 ! -name bin -exec rm -rf {} +
```

Gerekli ROS paketleri: `ros-jazzy-mavros ros-jazzy-mavros-extras` ve GeographicLib
geoid verisi (`/usr/share/GeographicLib/geoids/egm96-5.pgm`). `tools/setup_ubuntu2404.sh`
ikisini de kurar; ayri kurmak gerekirse:

```bash
sudo apt install ros-jazzy-mavros ros-jazzy-mavros-extras
sudo /opt/ros/jazzy/lib/mavros/install_geographiclib_datasets.sh
```

ArduPilot başka bir yerdeyse: `export ARDUPILOT_HOME=/yol/ardupilot`.

Resmî yol `Tools/environment_install/install-prereqs-ubuntu.sh` (sudo apt ile
birçok paket kurar). Sadece Rover SITL için yukarıdaki venv paketleri yeterli.

## Çalıştırma

```bash
pkill -9 -f "gz sim"
ros2 launch yektemak_bringup port_demo.launch.py profile:=port_large autopilot:=ardupilot robots:=1
```

Her robot için: SITL instance `-I<i>` (MAVLink TCP `5760+10*i`, JSON fizik
UDP `9002+10*i`, `SYSID_THISMAV = i+1`), MAVROS (`/robotX/mavros`) ve
`autopilot_node` (`/robotX/autopilot`).

Elle bağlanıp bakmak için (MAVProxy gerekmez):

```bash
python3 -c "from pymavlink import mavutil; m=mavutil.mavlink_connection('tcp:127.0.0.1:5760'); m.wait_heartbeat(); print(m.flightmode)"
```

Not: SITL TCP portuna aynı anda tek istemci bağlanır (MAVROS). İkinci bir
GCS için `SERIAL1`'i açın (`--serial1 tcp:...`).

### MAVProxy ve telemetri akış hızı

Bu launch `sim_vehicle.py` kullanmaz; `ardurover` ikilisini doğrudan başlatır.
Dolayısıyla arada stream-rate isteği gönderen MAVProxy yoktur. MAVROS şu
eşlemeyle SITL'in ilk MAVLink kanalına bağlıdır:

```
MAVROS fcu_url tcp://127.0.0.1:5760  -> SERIAL0 -> MAVLink kanal 1 -> MAV1_*
robot2: 5770, robot3: 5780          -> her instance'in SERIAL0'i -> MAV1_*
```

Başlangıç logunda `SERIAL0 on TCP port 5760` ve MAVROS tarafında aynı
`FCU URL` görülmelidir. Bu nedenle ayarlanan doğru parametre grubu `MAV1_*`'dir;
`SR0_*`, `SR1_*` veya `MAV0_*` bu Rover 4.7.2 bağlantısına ait değildir.

Akış hızını doğrulamak için (aynı `ROS_DOMAIN_ID`/RMW ortamında):

```bash
ros2 topic hz /robot1/mavros/local_position/pose
ros2 topic hz /robot1/mavros/global_position/global
ros2 param get /robot1/autopilot instance
```

İlk iki konu yaklaşık 25 Hz olmalıdır. `autopilot_node`, bağlantıdan 8 saniye
sonra hem doğru `MAV1_*` grubunu hem de bağlantıya özel
`MAV_CMD_SET_MESSAGE_INTERVAL` komutlarını uygular; olası dış GCS müdahalesine
karşı 30 saniyede bir yeniler. Mesaj-bazlı komut, seri-port parametre
eşlemesinden bağımsız olduğu için asıl güvence budur. Normal `port_demo`
akışında dış GCS/MAVProxy yoktur. `sim_vehicle.py` ile elle test edilecekse
MAVProxy'yi `--no-mavproxy` ile kapatın ya da MAVProxy'de `set streamrate -1`
kullanın; aksi halde onun `REQUEST_DATA_STREAM` istekleri hızları değiştirebilir.

### CycloneDDS process sınırı

Nav2 bileşenleri ayrı process çalıştığı için CycloneDDS'in varsayılan 10
otomatik participant aralığı tek robotta bile yetmez. `port_demo.launch.py`
`MaxAutoParticipantIndex=120` ayarını otomatik verir; bu üç robot, filo ve
panel için yeterlidir. Dışarıdan ROS komutu çalıştırırken launch ile aynı
`RMW_IMPLEMENTATION` ve `ROS_DOMAIN_ID` kullanılmalıdır.

## Parametreler

`src/yektemak_autopilot/config/ardupilot/rover_skid.parm` (açıklamalı).
Yükleme sırası: ArduPilot `rover.parm` (SITL kalibrasyonları) → `rover-skid.parm`
→ bizim dosya → robota özel (profil hızları, launch üretir).

| Konu | Parametre | Değer |
|---|---|---|
| Skid-steer | `SERVO1_FUNCTION` / `SERVO3_FUNCTION` | 73 / 74 (sol / sağ gaz) |
| Mod | `INITIAL_MODE` | 15 (GUIDED) |
| Failsafe | `FS_ACTION`, `FS_GCS_ENABLE`, `FS_EKF_ACTION` | HOLD, MAVROS kalp atışı, EKF |
| Geofence | `FENCE_TYPE 4`, `FENCE_ACTION 2` | liman çokgeni, ihlalde HOLD |
| EKF3 | `EK3_SRC1_POSXY/VELXY 3`, `EK3_SRC1_YAW 3` | GPS, çift anten yönü (pusula yedek) |
| Çift anten | `GPS1_TYPE 17`, `GPS2_TYPE 18`, `SIM_GPS1_HDG 4` | moving baseline |
| **Sadece SITL** | `ARMING_SKIPCHK 1088` | RC ve log kontrolü atlanır (kumanda yok, log kapalı). Gerçek robotta 0 olmalı |

## GNSS bozulma sürücüsü

SITL GPS'inin kendi RTK modeli yok (UBLOX moving baseline tip 6 = RTK fix
bildirir) ve yatay konumu gürültüsüz. Bizim `rtk_model.py` kalitesi
(`/robotX/gnss/quality`) çalışma anında şu parametrelere yazılır
(her iki anten için):

| RTK durumu | `SIM_GPS*_ACC` (bildirilen doğruluk) | `GLTCH_X/Y` (konum hatası) | `ENABLE` |
|---|---|---|---|
| FIX | 0.02 m | 0 | 1 |
| FLOAT | sigma (~0.25 m) | sigma büyüklüğünde, yavaş değişen | 1 |
| SINGLE | ≥ 1.5 m | sigma | 1 |
| NONE | – | – | 0 (EKF ölü hesap) |

EKF3, GPS ölçüm gürültüsünü `constrain(bildirilen doğruluk, EK3_POSNE_M_NSE, 100)²`
olarak alır; yani FLOAT/SINGLE'da belirsizlik gerçekten büyür. Robot ayrıca
`robot_agent` hız katsayılarıyla (`gnss_speed_factors`) yavaşlar.

### EKF3 konumundan map → odom (FLOAT süzgeci)

`autopilot_node`, EKF3 konumundan `map → robotX/odom` dönüşümünü üretir.
FLOAT/SINGLE'da EKF3 konumu alıcının yavaş gezinen hatasını (onlarca cm)
taşır. Bu hata doğrudan uygulanırsa Nav2 kayan hedefi kovalar ve 8 cm'lik
hedef toleransı hiç sağlanamaz (3 robotlu testte robot konteyner sokağındaki
hazırlık noktasında 10 dakika salındı). Bu yüzden düzeltme GNSS kalitesine
göre süzülür:

- FIX'te τ = 0.5 s ile uygulanır (pratikte hemen).
- FLOAT/SINGLE/NONE'da τ = 30 s ile uygulanır. Kısa manevrada konum teker
  odometrisiyle ölü hesap ilerler, uzun vadede EKF3'ü izler.
- 2 m'den büyük sıçrama (EKF reseti) doğrudan uygulanır.

Panelde görünen `pos_err`, Nav2'nin kullandığı süzülmüş konumun gerçek konuma
göre hatasıdır.

### EKF failsafe sonrası devam

`FS_EKF_ACTION 1` ile EKF varyansı eşiği aşınca ArduPilot HOLD'a geçer.
Failsafe kalktığında ArduPilot modu geri çevirmez. `autopilot_node`,
`EKF failsafe cleared` mesajından sonra EKF 3 s sağlıklı kalırsa robotu
GUIDED'a döndürür. Yalnızca EKF failsafe kaynaklı HOLD'da bu yapılır.
Geofence ihlali ve panel acil durdurması kaynaklı HOLD elle kaldırılmalıdır.
3 robot + ağır CPU yükünde (RTF ~0.55) açılışta SITL IMU/EKF tutarsızlıkları
görüldü. Bu davranış olmadan robotlar kalıcı olarak HOLD'da kalıyordu.

### 3 robot ve yük altında çalışma

3 robot + ardupilot + extensions, 8 çekirdekte RTF ~0.55 ile çalışır. Ölçülen
sorunlar ve çözümleri:

| Belirti | Sebep | Çözüm |
|---|---|---|
| Robot hazırlık noktasında dakikalarca ±60° dönüyor | ArduPilot'un gördüğü dönüş hızı gecikiyor, P/I terimleri dönüş hızında 2 kat aşım üretiyor | `ATC_STR_RAT_P/I 0.05`, FF ağırlıklı kontrol (sadece SITL; tesis ideal kinematik) |
| Robot konteyner sokağında hedefe varamıyor | FLOAT'ta EKF3 gezinmesi doğrudan map TF'ine geçiyordu | map → odom FLOAT süzgeci (yukarıda) |
| Robot açılıştan sonra kalıcı HOLD'da | EKF failsafe sonrası mod geri dönmüyordu | Otomatik GUIDED dönüşü (statustext, BEST_EFFORT QoS) |
| Yüksek CPU | OpenBLAS iş parçacıkları dönerek bekliyordu, Python TF dinleyicisi | `OPENBLAS_NUM_THREADS=1` (launch), TF dinleyicisi kaldırıldı |

Bayat veri önlemek için `autopilot_node` odom/IMU aboneliklerini ve
`planar_drive` komut aboneliğini derinlik 1 ile açar.

Ölçüm (GATE_1→YARD_3, GATE_2→YARD_4, YARD_1→QUAY_1, robotları filo seçti):
3/3 görev tamamlandı, docking hataları +1.0/+0.1, +0.3/+0.1 ve -0.2/+0.1 cm.

## Gerçek robota geçiş notları

- Lift ROS tarafında kalır (simülasyonda `yektemak_lift_controller` gz eklentisi, `lift_controller/commands`). Gerçek
  robotta Pixhawk'ın boş bir servo çıkışı + röle/motor sürücüsüyle sürülebilir
  (`SERVOn_FUNCTION` = RCPassThru ya da `MAV_CMD_DO_SET_SERVO`).
- `ARMING_SKIPCHK` 0'a, `FS_THR_ENABLE` 1'e alınmalı (gerçek kumanda).
- JSON köprüsü yerine gerçek motor sürücüleri `SERVO1/3` çıkışlarına bağlanır.
