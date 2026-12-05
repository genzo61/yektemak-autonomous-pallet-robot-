# Faz 6: ERP entegrasyonu

Filo yöneticisi ERP/WMS sistemleriyle (SAP, Odoo, Logo, Mikro, Netsis…) şu yollarla konuşur:

- **REST API v2**: Kimlik doğrulamalı, senkron çalışır. Sipariş verilir, durumu sorgulanır, iptal edilir. Stok ve robot bilgisi okunur.
- **Olaylar**: Sipariş ve palet hareketleri webhook ile itilir (HMAC-SHA256 imzalı). İstenirse MQTT ile de yayınlanır. Kaçırılan olaylar `GET /events` ile çekilir.
- **Kalıcı veri**: Görevler, palet konumları, ID sayacı, e-stop ve alarmlar sqlite'ta tutulur. Yeniden başlatmada hiçbiri kaybolmaz.

Tasarım ve gerekçeler: [PLAN_PHASE6.md](PLAN_PHASE6.md). API sözleşmesi: [api/openapi.yaml](api/openapi.yaml).

```
ERP ──HTTPS (reverse proxy)──► API v2 :8091 ─┐
 ▲                                           │ servis kilidi
 └──── webhook (imzalı) ◄── outbox ◄── sqlite ◄── FleetCore ◄── ROS (ajanlar, panel)
```

## 1. Kurulum

Ek paket gerekmez; kullanılan her şey Python stdlib'de var (sqlite3, http.server, hmac). MQTT için isteğe bağlı olarak `pip install paho-mqtt` kurulabilir.

```bash
colcon build --symlink-install --packages-select yektemak_fleet yektemak_extensions yektemak_tasks yektemak_description
```

### 1.1 API anahtarları

Anahtarlar repoya girmez. Sunucu, anahtarın kendisini değil yalnızca SHA-256 özetini saklar.

```bash
uv run --project fleet python fleet/scripts/gen_api_key.py sap-prod erp          # ERP sistemi
uv run --project fleet python fleet/scripts/gen_api_key.py kontrol-odasi operator
uv run --project fleet python fleet/scripts/gen_api_key.py bt-yonetici admin
```

Komutun yazdığı satırları `~/.config/yektemak/api_keys.yaml` dosyasına ekleyin:

```yaml
keys:
  - {name: sap-prod, role: erp, sha256: 2a13...}
  - {name: kontrol-odasi, role: operator, sha256: 9f0c...}
```

```bash
chmod 600 ~/.config/yektemak/api_keys.yaml
```

Dosya yerine ortam değişkeni de kullanılabilir: `YEKTEMAK_API_KEYS="ad:rol:sha256,..."`. Dosyanın yerini değiştirmek için `YEKTEMAK_API_KEYS_FILE` ayarlanır.

Hiç anahtar tanımlı değilse API v2 açılmaz ve log'a hata yazılır. Filo yöneticisi yine de çalışmaya devam eder.

| Rol | Yetki |
|---|---|
| `erp` | Sipariş oluşturma, sorgulama ve iptal; robot, istasyon, palet ve olay okuma |
| `operator` | erp'nin yetkileri + e-stop, alarmlar, palet kurtarma (relocate), görev atamayı başlatma/duraklatma |
| `admin` | operator'ün yetkileri + çalışma modu, otomatik üretim, webhook outbox yönetimi |

Anahtar gönderilmezse 401, rol yetmezse 403 döner.

### 1.2 ERP lokasyon eşlemesi

İstasyonların ERP'deki lokasyon kodları `src/yektemak_fleet/config/erp_locations.yaml` (fabrika) ve `port_erp_locations.yaml` (liman) dosyalarında tutulur:

```yaml
site: FAC01
locations:
  IN_1: FAC-IN-01
  ST_3: FAC-ST-03
```

API ve olaylar her konumu iki koddan biriyle değil ikisiyle birlikte taşır (`station` + `erp_location`). Siparişte istasyon adı (`pick`) ya da ERP kodu (`pick_location`) verilebilir. Aynı kod iki istasyona verilemez. Eşlemede bilinmeyen bir istasyon varsa filo açılışta hata verir.

### 1.3 Webhook / MQTT

Ayarlar `~/.config/yektemak/webhooks.yaml` dosyasındadır (git dışı). Başka bir dosya kullanmak için `events_file` parametresi verilir.

```yaml
webhooks:
  - name: sap
    url: https://erp.example.com/hooks/yektemak
    secret_env: YEKTEMAK_WEBHOOK_SECRET_SAP   # ya da secret: ...
    events: ["order.*", "pallet.moved"]       # varsayılan: hepsi
    max_attempts: 20
mqtt:
  enabled: false
  host: localhost
  port: 1883
  topic_prefix: yektemak                      # yektemak/<site>/events/<tip>, QoS 1
```

### 1.4 Çalıştırma

```bash
ros2 launch yektemak_bringup port_demo.launch.py profile:=port_large gui:=false   # ya da fleet_demo
# Gazebo'suz, 10 robotluk hafif filo:
ros2 launch yektemak_extensions light_fleet.launch.py mode:=erp
```

| Argüman (`fleet.launch.py`) | Varsayılan | Etkisi |
|---|---|---|
| `mode` | `manual` | `manual`: otomatik üretimi operatör açıp kapatır, ERP siparişleri kabul edilir. `erp`: otomatik üretim hiç çalışmaz. `auto`: ERP siparişleri 409 `MODE_CONFLICT` ile reddedilir. Mod kalıcıdır. |
| `db_path` | `~/.local/share/yektemak/fleet_<senaryo>.db` | Kalıcı verinin yeri. Boş verilirse bellekte çalışır (eski davranış). |
| `fresh_db` | `false` | Açılışta veritabanını siler (demo için) |
| `resume_dispatch_on_restore` | `false` | Yeniden başlatmadan sonra görev atamanın operatör onayını beklemeden başlaması |
| `sync_sim_pallets` | `true` | Gazebo baştan açıldıysa paletleri kayıtlı konumlarına taşır |
| `api_host` / `api_port` | `127.0.0.1` / `8091` | API v2 bind adresi |
| `cors_origins` | boş | Virgülle ayrılmış izinli origin listesi (tarayıcıdan erişim için) |
| `rosbridge_address` | boş (tüm arayüzler) | Üretimde `127.0.0.1` verin (bkz. §7) |

## 2. Yeniden başlatma davranışı

- Görevler, palet konumları, ID sayacı (`T<n>`), istatistikler, mod, alarmlar ve idempotency kayıtları korunur.
- **Görev atama duraklatılmış başlar.** Panelde ya da `/fleet/state` içinde `dispatch_paused_reason: "restore"` görünür. Operatör sahayı kontrol eder, sonra atamayı başlatır: `POST /api/v2/admin/dispatch {"on": true}` ya da panel komutu `{"cmd": "dispatch", "on": true}`. Otomatik üretim de bu onayı bekler. Duraklatılmışken gelen siparişler kabul edilir ve kuyrukta bekler.
- **E-stop kalıcıdır.** Yeniden başlatma e-stop'u asla kaldırmaz; e-stop durumu latched olarak yeniden yayınlanır. Yalnızca açık bir `on: false` komutu kaldırır.
- **Yarım kalmış görevler** (`assigned/running/cancelling`) 60 sn boyunca robota bağlı kalır:
  - Ajan aynı görevi bildirirse görev kaldığı yerden devam eder.
  - Ajan boşta olduğunu bildirirse ya da süre dolarsa görev `failed` olur; hata kodu `FLEET_RESTART` ya da (robot hiç bağlanmadıysa) `ROBOT_LOST` olur.
  - Robot yüklüyse palet robotta görünür ve `pallet_recovery` alarmı açılır. Kayıtta palet robottaydı ama robot şimdi boş bildiriyorsa palet `unknown` olur ve `pallet_unknown` alarmı açılır.
  - Filo kapalıyken biten bir görevin sonucunu ajan 30 sn boyunca tekrar bildirir; filo bu sonucu bir kez uygular.

## 3. API örnekleri

```bash
API=http://127.0.0.1:8091/api/v2
ERP="Authorization: Bearer $ERP_KEY"
OPS="Authorization: Bearer $OPS_KEY"
```

**Sipariş oluşturma** (senkron doğrulama; `Idempotency-Key` önerilir):

```bash
curl -s -X POST $API/orders -H "$ERP" -H "Content-Type: application/json" \
  -H "Idempotency-Key: SO-2026-000123-v1" -d '{
    "external_ref": "SO-2026-000123",
    "pick_location": "FAC-IN-01", "drop_location": "FAC-ST-03",
    "priority": 7, "deadline": "2026-11-21T14:30:00Z",
    "pallet": {"sku": "SKU-42", "lot": "L2026-11", "weight_kg": 640},
    "metadata": {"erp_line": 10}}'
# 201 Created, Location: /api/v2/orders/T57
# {"id": "T57", "state": "queued", "pick": {"station": "IN_1", "erp_location": "FAC-IN-01", ...}, ...}
```

Aynı istek yeniden gönderilirse:

- **Aynı `Idempotency-Key` ve aynı gövde:** Saklanan cevap aynen döner, başlıkta `Idempotent-Replayed: true` olur, ikinci bir görev açılmaz. Anahtar, API anahtarı sahibine göre ayrılır ve 7 gün saklanır.
- **Aynı anahtar, farklı gövde:** 409 `IDEMPOTENCY_KEY_REUSED`.
- **Anahtar yok, `external_ref` zaten var:**
  - Gövde aynıysa 200 ve mevcut sipariş döner (`Idempotent-Replayed: true`).
  - Gövde farklıysa 409 `DUPLICATE_EXTERNAL_REF`; hata gövdesindeki `details.existing_order_id` mevcut siparişi gösterir.
- 409 durum çakışmaları (ör. `PICK_EMPTY`) geçicidir ve saklanmaz; aynı anahtarla daha sonra yeniden denenebilir. 201 ve 422 cevapları saklanır.

**Reddedilen sipariş** (görev açılmaz, sebep kodlu döner):

```bash
curl -s -X POST $API/orders -H "$ERP" -H "Content-Type: application/json" \
  -d '{"external_ref": "SO-9", "pick": "ST_3", "drop": "ST_4"}'
# 409 {"error": {"code": "PICK_EMPTY", "message": "ST_3 istasyonunda palet yok", "field": "pick", "details": {}}}
```

**Sorgulama ve iptal:**

```bash
curl -s $API/orders/T57 -H "$ERP"
curl -s "$API/orders?external_ref=SO-2026-000123" -H "$ERP"
curl -s "$API/orders?state=running&limit=50" -H "$ERP"          # sayfalama: &after=<next>
curl -s -X DELETE $API/orders/T57 -H "$ERP"
# 200 + state=cancelled (sıradaydı) | 202 + state=cancelling (çalışıyor; sonuç order.cancelled olayıyla gelir)
# 409 ORDER_FINISHED (zaten bitmiş)
```

Çalışan bir sipariş iptal edilirse robot güvenli bir noktada durur (navigasyon sırasında ya da adımlar arasında). Palet robottaysa robotta kalır ve `pallet_recovery` alarmı açılır.

**Stok, robotlar ve olay akışı:**

```bash
curl -s $API/stations -H "$ERP"                       # erp_location, pallet, reserved_by
curl -s "$API/pallets?location=FAC-ST-01" -H "$ERP"   # ERP kodu, station:<ad>, robot:<ad>, unknown
curl -s $API/robots -H "$ERP"
curl -s "$API/events?after_seq=1040&limit=200" -H "$ERP"
```

**Operatör işlemleri:**

```bash
curl -s -X POST $API/estop -H "$OPS" -H "Content-Type: application/json" -d '{"robot": "all", "on": true}'
curl -s $API/alarms -H "$OPS"
# Palet robotta kaldı: forkliftle indirildikten sonra konumu kaydet (alarm kendiliğinden çözülür)
curl -s -X POST $API/pallets/pallet_3/relocate -H "$OPS" -H "Content-Type: application/json" \
  -d '{"location": "FAC-ST-04", "note": "forklift ile indirildi"}'
curl -s -X POST $API/admin/dispatch -H "$OPS" -H "Content-Type: application/json" -d '{"on": true}'
```

**Yönetici işlemleri:**

```bash
curl -s -X POST $API/admin/mode -H "Authorization: Bearer $ADMIN_KEY" -H "Content-Type: application/json" -d '{"mode": "erp"}'
curl -s "$API/admin/outbox?status=dead" -H "Authorization: Bearer $ADMIN_KEY"
curl -s -X POST $API/admin/outbox/812/retry -H "Authorization: Bearer $ADMIN_KEY"
curl -s http://127.0.0.1:8091/healthz                 # anahtarsız
```

### 3.1 Hata kodları

| HTTP | Kod | Anlamı |
|---|---|---|
| 422 | `INVALID_FIELD`, `INVALID_JSON` | Alan eksik veya geçersiz (priority 0–9, deadline ISO 8601, metadata ≤2 KB…) |
| 422 | `UNKNOWN_STATION`, `UNKNOWN_LOCATION`, `UNKNOWN_ROBOT` | Bilinmeyen istasyon, ERP kodu ya da robot |
| 422 | `SAME_STATION`, `NOT_PALLET_STATION` | Alma ve bırakma aynı istasyon / şarj istasyonu verilmiş |
| 409 | `PICK_EMPTY`, `DROP_OCCUPIED`, `STATION_RESERVED` | İstasyonun anlık durumu uygun değil |
| 409 | `PALLET_MISMATCH` | `pallet.id` alma istasyonundaki paletle eşleşmiyor |
| 409 | `OVERWEIGHT` | Palet ağırlığı robotların taşıma kapasitesini (`payload_kg`) aşıyor |
| 409 | `DUPLICATE_EXTERNAL_REF`, `IDEMPOTENCY_KEY_REUSED` | Tekrar gönderilen sipariş |
| 409 | `MODE_CONFLICT` | Filo `auto` modunda |
| 409 | `ORDER_FINISHED`, `ROBOT_STILL_LOADED`, `ALARM_RESOLVED` | İptal, kurtarma ya da alarm işlemi artık geçerli değil |
| 401 / 403 / 404 / 413 | `UNAUTHORIZED`, `FORBIDDEN`, `NOT_FOUND`, `PAYLOAD_TOO_LARGE` | |

Siparişlerin `failure_code` değerleri: `PICK_FAILED`, `DROP_FAILED`, `NAV_FAILED`, `CANCELLED_BY_ERP`, `CANCELLED_BY_OPERATOR`, `FLEET_RESTART`, `ROBOT_LOST`, `UNKNOWN`.

**Ağırlık kapasitesi.** Robot profillerinde `payload_kg` tanımlı (small 500 kg, port_large 2000 kg). Ağırlık siparişte ya da palet kaydında varsa atama, kapasitesi yetmeyen robotu seçmez.

**Sıralama.** Görevler şu sırayla atanır:

1. Teslim saati geçmiş siparişler
2. Yüksek öncelikli siparişler
3. Teslim saati erken olanlar
4. Önce gelen

Teslim saati duvar saatidir; simülasyon zamanından etkilenmez.

## 4. Olaylar

Tipler: `order.accepted`, `order.assigned`, `order.picked`, `order.delivered`, `order.failed`, `order.cancelled`, `pallet.moved`, `alarm.raised`, `alarm.resolved`.

Otomatik üretim, tır sevkiyatı ve operatör kurtarması da `pallet.moved` üretir; olaydaki `reason` alanı hareketin sebebini söyler (`order`, `auto_ship`, `manual`, `restore`). Böylece ERP stoğu her hareketi görür.

```json
{"id": "evt_8f2c...", "seq": 1042, "type": "pallet.moved", "spec": "1.0",
 "occurred_at": "2026-11-21T12:00:03.120Z", "sim_t": 512.5, "site": "FAC01", "source": "yektemak-fleet",
 "data": {"pallet": {"id": "pallet_3", "sku": "SKU-42", "lot": "L2026-11", "weight_kg": 640},
          "from": {"kind": "robot", "station": null, "robot": "robot2", "erp_location": null},
          "to":   {"kind": "station", "station": "ST_2", "robot": null, "erp_location": "FAC-ST-02"},
          "reason": "order", "order_id": "T57", "external_ref": "SO-2026-000123"}}
```

**Teslim kuralları:**

- Olay, durum değişikliğiyle aynı transaction'da outbox'a yazılır.
- Teslim garantisi en az bir kezdir. Alıcı tekrarları olayın `id` alanıyla (`X-Yektemak-Delivery` başlığıyla aynı değer) ayıklamalıdır.
- Her abone olayları `seq` sırasıyla alır. Teslim edilemeyen olay tekrar denenirken sonraki olaylar bekler. Bekleme süreleri 2 s, 4 s, 8 s… diye katlanır, en fazla 5 dk olur (±%20 sapma ile).
- `max_attempts` dolunca olay `dead` olur ve `webhook_dead` alarmı açılır (abone başına tek alarm). Sonraki olaylar gönderilmeye devam eder. ERP, `seq` değerindeki boşluğu fark edip eksikleri `GET /events?after_seq=<son seq>` ile çekmelidir.
- Başarı 2xx cevabıdır. 408, 429, 5xx ve ağ hataları tekrar denenir; diğer 4xx cevapları kalıcı hata sayılır.

**İmza doğrulama** (ERP tarafı, Python):

```python
import hashlib, hmac, time

def verify(secret: str, headers: dict, body: bytes, tolerance=300) -> bool:
    ts = headers["X-Yektemak-Timestamp"]
    if abs(time.time() - int(ts)) > tolerance:          # tekrar oynatma koruması
        return False
    mac = hmac.new(secret.encode(), f"{ts}.".encode() + body, hashlib.sha256).hexdigest()
    return hmac.compare_digest("sha256=" + mac, headers["X-Yektemak-Signature"])
```

Başlıklar: `X-Yektemak-Event` (tip), `X-Yektemak-Delivery` (olay id), `X-Yektemak-Timestamp` (unix sn), `X-Yektemak-Signature`. İmza, gövdenin JSON'a çözülmüş ve yeniden kodlanmış hâli üzerinden değil, ham gövde baytları üzerinden doğrulanmalıdır.

## 5. Mock ERP

`fleet/scripts/mock_erp.py` bir ERP'nin yapacağı işi taklit eder:

- Kendi stok defterini tutar.
- Sipariş verir.
- İmzalı webhook'ları alır ve doğrular.
- Boşlukları `GET /events` ile doldurur.
- Mutabakat yapar: kendi defterini filonun palet konumlarıyla karşılaştırır.

**Uçtan uca kabul testi** (Gazebo ve ROS gerekmez; sahte saat ve sahte ajanlarla çalışır):

```bash
python3 -m pytest src/yektemak_fleet/test/test_erp_e2e.py -q -s
# E2E: 24 siparis {'done': 22, 'cancelled': 1, 'failed': 1}, ... outbox {... 'dead': 2 ...}, erp {... 'gap_fills': 1 ...}
```

Senaryo şu adımları içerir:

- 24 sipariş
- 1 başarısız bırakma: palet robotta kalır, alarm açılır, operatör paleti relocate ile kaydeder
- 1 çalışan sipariş iptali
- 150 sn webhook kesintisi: dead olaylar oluşur, ERP boşluğu doldurur
- 1 filo yeniden başlatması: aynı `Idempotency-Key` ile tekrar gönderilen sipariş tek görev kalır, görev ataması operatör onayıyla başlar

Sonunda ERP stok defteri ile filonun palet konumları birebir eşit olmalıdır.

**Canlı filo ile:**

```bash
# 1) webhooks.yaml'a mock ERP'yi ekleyin:
#    webhooks: [{name: mock-erp, url: http://127.0.0.1:8099/hook, secret_env: MOCK_ERP_SECRET}]
export MOCK_ERP_SECRET=$(python3 -c "import secrets; print(secrets.token_hex(16))")
ros2 launch yektemak_extensions light_fleet.launch.py mode:=erp fresh_db:=true
# 2) başka terminalde (erp rollü anahtar):
MOCK_ERP_KEY=yk_... python3 fleet/scripts/mock_erp.py --orders 20
# MUTABAKAT: ERP stogu == filo palet konumlari
```

## 6. Yedekleme ve bakım

```bash
sqlite3 ~/.local/share/yektemak/fleet_port_large.db ".backup /yedek/fleet-$(date +%F).db"
```

- WAL modu açık olduğu için yedek, filo çalışırken alınabilir.
- Açılışta `PRAGMA quick_check` çalıştırılır; dosya bozuksa filo başlamaz.
- Şema sürümü `PRAGMA user_version` ile tutulur. Yeni sürüm migration'ları açılışta kendiliğinden uygulanır. Yazılımdan daha yeni bir şema bulunursa filo başlamaz.

## 7. Güvenlik notları

- API v2 varsayılan olarak `127.0.0.1`'e bağlanır. Dışarıdan erişim TLS'li bir reverse proxy üzerinden verilmelidir:
  ```nginx
  location /api/v2/ { proxy_pass http://127.0.0.1:8091; proxy_set_header Host $host; }
  ```
- **API v1** (`fleet_api`, :8090) kimlik doğrulaması yapmaz. Artık varsayılan olarak yalnızca `127.0.0.1`'e bağlanır, CORS da izin listesine bağlıdır. ERP entegrasyonu için kullanılmamalıdır; gerekmiyorsa kapatın.
- **rosbridge** (:9090) kimlik doğrulaması yapmaz. Erişebilen herkes `/fleet/command` üzerinden görev, e-stop ve kurtarma komutu gönderebilir. Üretimde `rosbridge_address:=127.0.0.1` verilmeli, panel kimlik doğrulamalı bir proxy arkasından sunulmalıdır. Operatör paneli artık rosbridge kullanmaz (canlı veri oturumlu `/api/v2/ws`); rosbridge varsayılan olarak kapalıdır (`rosbridge:=true`).
- Webhook gizli anahtarları ve API anahtarları git dışındaki dosyalarda ya da ortam değişkenlerinde tutulur. `.gitignore` şunları dışlar: `api_keys*.yaml`, `webhooks*.yaml`, `*.db`.

## 8. Sınırlamalar ve sonraki fazlar

- **Zincirli siparişler** (henüz boş bir istasyondan alma, ör. "palet gelince ilerlet") Faz 6'da `PICK_EMPTY` ile reddedilir. Faz 8 için not: siparişe `depends_on: <order_id | external_ref>` eklenecek; bağımlı sipariş, önceki sipariş `done` olunca kuyruğa girecek.
- Atama hâlâ basit: öncelik ve teslim saatine göre sıralar, en yakın uygun robotu seçer. Akıllı atama ve fırsat şarjı Faz 8'de gelecek.
- Tek site, tek filo yöneticisi süreci. HA, VDA 5050, OPC UA ve gerçek SAP/Odoo/Logo adaptörleri kapsam dışı. Olay zarfı ve servis arayüzü genel tutuldu; adaptörler `GET /events` ve webhook üzerine kurulabilir.
