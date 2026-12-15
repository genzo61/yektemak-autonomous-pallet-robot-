# Karma filo: palet robotu + MOVERA Cart aynı sahada

Eski palet robotu (`robot1`) ve MOVERA Cart (`cart1`) karma sahada (kapalı depo + açık avlu)
birlikte çalışır. Siparişler filo backend'ine (`fleet/`) REST API ile gelir. Filo her siparişi,
alma istasyonundaki yükü taşıyabilen robota atar: palet palet robotuna, sehpa arabaya gider.

```bash
ros2 launch movera_site_mixed site.launch.py mode:=fleet gui:=false out_dir:=$HOME/mixed_fleet
ros2 launch movera_site_mixed site.launch.py mode:=fleet orders:=false   # siparişleri kendin ver
```

Düzen: `src/movera_site_mixed/config/mixed_site_fleet.yaml` (istasyonlar, ilk yükler, robotlar,
örnek siparişler).

## Yük tipi

| | Palet robotu (`robot1`) | MOVERA Cart (`cart1`) |
|---|---|---|
| Yük | palet (`pallet`) | 4 ayaklı yük sehpası (`stand`) |
| Sürüş | diferansiyel | mecanum |
| LiDAR | ön + arka | 2 çapraz 270° (`/scan`'de birleşik) |
| ROS adları | namespace `/robot1`, çerçeveler `robot1/...` | namespace yok (`/scan`, `/cmd_vel`, `base_link`) |
| Konumlama | hibrit (AMCL + RTK, hakem) | hibrit (AMCL + RTK, hakem) |

* **İstasyonun yük tipi:** her istasyonun bir `load` alanı vardır (`pallet` ya da `stand`,
  verilmezse `pallet`).
* **Robotun yük tipleri:** robotun `load_types` listesi vardır (filo ayarı `load_types`,
  verilmezse `[pallet]`).
* **Atama:** filo yalnız uygun robotlar arasından, alma istasyonuna en yakın olanı seçer. Uygun
  robot meşgulse sipariş bekler; başka tipteki boş robota verilmez.
* **Kapasite:** robot başına `robot_payload_kg`. Ağırlık kontrolü yalnız o yük tipini taşıyan
  robotlar arasında yapılır.

Siparişte robota giden mesaj `load_type` taşır. `robot_agent` aynı koddur; yükün altına girme
(palet ya da sehpa ölçümü) `load_type` parametresine göre seçilir.

### Ret kodları (HTTP 422)

| Kod | Ne zaman |
|---|---|
| `LOAD_MISMATCH` | Alma ve bırakma istasyonları farklı yük tipinde (ör. paleti sehpa yerine bırakma) |
| `LOAD_TYPE_UNSUPPORTED` | İstenen robot bu yükü taşıyamıyor ya da filoda bu yükü taşıyan robot yok |

`GET /api/v2/robots` her robot için `load_types`, `GET /api/v2/stations` her istasyon için `load`
döndürür. Canlı durumda (`/api/v2/ws`, `fleet.state`) da aynı alanlar vardır. Sözleşme:
[api/openapi.yaml](api/openapi.yaml), [api/events.schema.json](api/events.schema.json).

## Trafik ve güvenlik

* **Palet istasyonları:** palet istasyonları (`inbound`, `outbound`) filonun bölge kilidini ve
  bekleme noktalarını kullanır.
* **Sehpa istasyonları:** sehpa istasyonları (`buffer`, `yard`) kilitsizdir.
* **Yakınlaşma:** iki robot 2.4 m'den fazla yakınlaşırsa filonun trafik kuralı düşük öncelikli
  robotu bekletir. Arabanın `collision_monitor`'ü de diğer robotu LiDAR'da engel olarak görür.
* **RTK yokken:** hibrit konumlamada `robot_agent` RTK yokken durmaz
  (`rtk_required:=false`), çünkü kapalı alanda konumu hakem verir. Yalnız RTK kullanan limanda
  eski davranış korunur.

## Sipariş istemcisi (`order_client`)

ERP'nin yapacağını yapar ve ROS'a bağlı değildir:

1. Robotlar bağlanıp boşa düşene kadar bekler.
2. `expect_rejected` listesindeki siparişlerin beklenen kodla reddedildiğini doğrular.
3. Siparişleri `Idempotency-Key` ile gönderir.
4. Siparişler bitene kadar izler.
5. Sonucu `out_dir/fleet_result.yaml`'a yazar. Son satır `FLEET_DEMO_DONE <başarılı>/<toplam>`
   olur.

API anahtarı her açılışta rastgele üretilir:

* Anahtarın kendisi `out_dir/api_key` dosyasına yazılır (izin 600).
* Özeti `out_dir/api_keys.yaml` dosyasına yazılır; filo yalnız bu özeti okur.

Elle sipariş vermek için:

```bash
KEY=$(cat $HOME/mixed_fleet/api_key)
curl -s -X POST http://127.0.0.1:8091/api/v2/orders -H "Authorization: Bearer $KEY" \
  -H 'Content-Type: application/json' \
  -d '{"external_ref": "WMS-1", "pick": "DEPO_A", "drop": "AVLU_1"}'
curl -s http://127.0.0.1:8091/api/v2/robots -H "Authorization: Bearer $KEY"
```

## Sonuç

2026-12-15, `ros2 launch movera_site_mixed site.launch.py mode:=fleet gui:=false`, hibrit
konumlama, arabada güvenlik katmanı açık. Sonuç: **3/3 sipariş tamamlandı**, 2/2 ret doğru
koddu.

| Sipariş | Robot | Bitiş (duvar saati, kabulden) | Not |
|---|---|---|---|
| `DEMO-RED-1` P_IN → AVLU_1 | | ret 422 `LOAD_MISMATCH` | beklenen |
| `DEMO-RED-2` DEPO_A → AVLU_1, robot1 istendi | | ret 422 `LOAD_TYPE_UNSUPPORTED` | beklenen |
| `DEMO-PAL-1` P_IN → P_OUT | robot1 | 736 s | palet altında merkez hatası 0.4 cm; ilk hizalama denemesi kapıdan geçemedi, geri çekilip yeniden ölçtü |
| `DEMO-STD-1` DEPO_A → AVLU_1 | cart1 | 419 s | sehpa altında merkez hatası 0.4 cm |
| `DEMO-STD-2` DEPO_B → AVLU_2 | cart1 | 884 s | cart1 boşalınca atandı; robot1'e verilmedi |

* **Eşzamanlı çalışma:** iki robot aynı anda çalıştı. İkisi de depodan kapı geçişiyle avluya
  çıktı; RTK NONE → FLOAT → FIX geçişleri iki robotta da sorunsuzdu.
* **Kapanış öncesi ERROR:** yalnız 2 tane, Nav2'nin hedef iptalinde bastığı zararsız "Failed to
  get result for follow_path in node halt" satırı.
* **Bu denemede düzeltilen hata:** `fleet_bridge` düğümündeki `handle` metodu rclpy'nin
  `Node.handle` özelliğini eziyordu ve güncel rclpy'de düğüm hiç açılmıyordu. Metodun adı
  `handle_fleet_msg` yapıldı.

**Ortam notları:**

* `fleet_bridge` için `websockets` gerekir (`package.xml`: `python3-websockets`). Conda/RoboStack
  ortamında yoksa: `pip install websockets` (denendi: 17.4).
* Filo backend'i workspace kökündeki `fleet/` projesinden `uv run` ile başlar. Workspace kökü
  repodan farklıysa ya bağlantı kurulur (`ln -s <repo>/fleet <ws>/fleet`) ya da
  `MOVERA_FLEET_CMD` ayarlanır.
