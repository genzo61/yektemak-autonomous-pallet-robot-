# Otonom hareket güvenliği ve filo güvenilirliği: ne bulundu, ne değişti

Dal: `fix/autonomy-safety-and-fleet-reliability`. Test sonuçları:
[`REGRESSION_TEST_RESULTS.md`](REGRESSION_TEST_RESULTS.md). Fiziksel model:
[`PROTOTYPE_READINESS.md`](PROTOTYPE_READINESS.md).

> **Davranış değişikliği:** Acil durdurmayı kaldırmak robotu artık hareket ettirmez. Ayrı bir yeniden
> başlatma izni gerekir ve web panelinde bunun düğmesi **henüz yok**. O güne kadar:
>
> ```bash
> curl -X POST http://127.0.0.1:8091/api/v2/restart -H "Authorization: Bearer $(cat <out_dir>/api_key)" \
>   -H "Content-Type: application/json" -d '{"robot": "all"}'
> ```
>
> Filosuz kullanımda: `ros2 topic pub --once /motion_restart std_msgs/msg/Empty`

## 1. Kök nedenler ve düzeltmeler

| # | Sorun (eski kodda nasıl doğrulandı) | Kök neden | Düzeltme |
|---|---|---|---|
| 1 | Acil durdurma sırasında gelen komut, kaldırınca uygulanıyordu (tekrar üretildi) | `command_mux` kilitliyken de komutu saklıyordu; kaldırmak izin sayılıyordu | Kilitliyken komut reddedilir, saklanmaz. Kaldırınca `restart_required`; ayrı izin + yeni komut gerekir (`motion_gate.RestartGate`). Aynı kapı mux, `robot_agent`, `autopilot_node` ve filo çekirdeğinde |
| 2 | NaN ve sonsuz hız çıkışa ulaşıyordu; saat geri gidince eski hız sürüyordu (tekrar üretildi) | Sonluluk denetimi yok; negatif yaş "taze" sayılıyor | Mux ve son halka `planar_drive` (`drive_core.hpp`) ayrı ayrı denetler; geçersiz giriş sıfır hız üretir, önceki komuta dönülmez; saat sıçramasında komut ve konum sağlığı silinir |
| 3 | %14 pilde robot kendi şarjına dönüş görevini de reddediyordu; filo 10 s'de 20 görev açıyordu, alarm yoktu (tekrar üretildi) | Pil kuralı görev türünü ayırmıyor; filo tarafında deneme sınırı yok | Taşıma reddedilir, **kendi** istasyonuna dönüş enerji yetiyorsa kabul edilir. En çok 3 deneme, 30 s ara, sonra alarm |
| 4 | Hizalama başarısız olsa da görev "ulaşıldı" dönüyordu (kod incelemesi) | `do_goto`, `dock_charger` sonucuna bakmıyordu | Varış, hizalanma, temas ve akım ayrı; başarı = hepsi (`charging.py`). `DOCK_FAILED`, `CHARGE_NOT_CONFIRMED` + alarm |
| 5 | MOVERA Cart filoda 0,80 × 0,38 m görünüyordu (tekrar üretildi) | Saha launch'ları ölçü vermiyor, küçük robot varsayılanı kalıyordu | Ölçüler `movera_cart.yaml` / profilden türetilir; robot bazlı `dims`, `profile` |
| 6 | Yük yasak bölgeye 10 cm girince denetim görmüyordu (tekrar üretildi) | Sabit 2,4 × 1,4 m gövde, yalnız 8 nokta, yük yok | Yönlü gövde + yük çokgeninin gerçek kesişimi, ara pozlar, yük kayması; Cart ve Small ayrı |
| 6b | Çalışma anında da aynı sorun: maske payı 0,85 m sabitti, yüklü yarı genişlik 1,0 m | `zone_server` yükü bilmiyordu; karma sahadaki palet robotuna yasak bölge hiç uygulanmıyordu | Pay = dönerken süpürülen yarıçap (boş 1,49 / yüklü 1,75 m); palet robotuna kendi maskesi |
| 6c | Filo trafiğinde bekletme mesafesi 2,4 m; iki yüklü arabada gövdeler daha önce değebilir | Robot ölçüsünden bağımsız sabit | Mesafe = iki dış çemberin toplamı + 0,5 m (sabit eşiğin altına inmez) |
| 7 | Başarılı `fleet_result.yaml` başarısız sayılıyordu (tekrar üretildi) | `run_trials` dosyayı tanımıyordu | `fleet_trial`: özet alanları listelerden yeniden hesaplanır; eksik, başarısız, iptal, zaman aşımı ve ret ayrı |
| 8 | Kapalı depoda köprü dünya doğrulaması hiç eşleşmiyordu | Model adı yerine dünya adı veriliyordu | `warehouse_building` |
| 9 | Akış V3'te yüklü robot kapı 1'in batısında dakikalarca gidip geliyordu (Gazebo turlarında görüldü) | Kapı 6,4 m kala açılıyor, global harita kapalı paneli 10 m'den engel sayıyordu: planlayıcı kapıyı tetiklemeden dolaşma yoluna dönüyordu | V3'ün global haritasında engel işaretleme ve silme menzili 5 m (ikisi eşit olmalı: yalnız işaretleme kısaltılınca uzaklaşılan sehpa haritadan siliniyordu); yerel harita ve `collision_monitor` aynı. `check_akis.py` uyumsuzluğu yakalar |

### Filonun pil politikası

* Yetki, görevin `source` ya da `purpose` alanına değil **hedef pozuna** bakılarak verilir: poz robotun
  kendi `home` ayarıyla aynı değilse `CHARGE_TARGET_UNAUTHORIZED`.
* Yük alınmadan önce, alma + teslim + şarj istasyonuna dönüş yolunun enerjisi denetlenir (görev kabulünde ve kaldırmadan hemen
  önce). Yetmiyorsa pil %15'in üstünde olsa bile yük alınmaz (`ENERGY_INSUFFICIENT`), robot şarja döner.
* Yüklüyken enerji teslime yetmez hale gelirse, pil seviyesinden bağımsız olarak yükle güvenli durur ve
  operatör çağrılır. Pil kritik ama teslime yetiyorsa teslim edip şarja gider. Filo yüklü robotu şarja yollamaz.
* İstasyon doluysa robot yollanmaz: `charger_blocked`. Boşalınca alarm kapanır ve gönderilir.
* Robot kendiliğinden dönerken filo da "şarja dön" derse yolculuk kesilmez, aynı dönüş tamamlanır.
* Enerji tahmini: kuş uçuşu mesafe × 1,3 × %/m (yüklüyken × 1,4) + %2 yedek. Katsayılar **ölçüm değil**.

## 2. Güvenceler ve sınırları

* Yazılım acil durdurması bir güvenlik işlevi değildir; donanım devresi zorunludur.
* Yeniden başlatma izni saklanmaz: robot ya da köprü bağlı değilse `409 ROBOT_OFFLINE`. Filodaki kilit ancak
  **robot izni onaylayınca** kalkar; o ana kadar veritabanında durur. Köprü koparsa ya da 5 s içinde onay
  gelmezse izin düşer. Filo ya da ajan yeniden
  başlarsa izin yine istenir. `command_mux` bilerek otomatik yeniden başlatılmaz: çökerse robot durur
  ve sahanın yeniden başlatılması gerekir.
* Palet robotunun (`small`) zincirinde `command_mux` **yoktur**; Nav2 `cmd_vel`'e doğrudan yazar. NaN ve
  bayat komut koruması yalnız `planar_drive`'da, acil durdurma ve izin `robot_agent`'tadır. Aynı
  korumaya kavuşması için mux bu robota da eklenmelidir.
* Gazebo "reset all" sonradan eklenen robotu siler; Nav2 ve AMCL eski durumda kalır. Sıfırlamadan sonra
  launch yeniden başlatılmalıdır.

## 3. Değişen dosyalar

| Alan | Dosyalar |
|---|---|
| Hareket zinciri | `movera_tasks/`: `command_mux.py`, `command_mux_node.py`, `motion_gate.py` (yeni), `stuck_monitor.py`, `mission_manager.py`; `movera_gazebo_plugins/src/`: `drive_core.hpp` (yeni), `planar_drive.cpp`, `lift_controller.cpp`; `autopilot_node.py` |
| Pil ve şarj | `approach.py`, `charging.py` (yeni), `robot_agent.py` |
| Filo | `fleet_core.py`, `fleet_service.py`, `runtime.py`, `settings.py`, `api/app.py`, `api/schemas.py`, `fleet_bridge.py` |
| Ölçü ve bölge | `robot_profile.py`, `zones.py`, `zone_server.py`, `trajectory_logger.py`, `tools/zone_check.py` |
| Launch | `site.launch.py` (akis, indoor, mixed), `cart_navigation.launch.py`, `robot_navigation.launch.py`, `fleet.launch.py` |
| Akış V3 | `config/akis_v3_nav.yaml`, `tools/check_akis.py` |
| Araçlar | `run_trials.py`, `fault_check.py`, `safety_chain_check.py` (yeni), `fleet_safety_check.py` (yeni) |
| Sözleşme | `openapi.yaml`, `asyncapi.yaml`, `events.schema.json`, `docs/api/README.md` |
