# Faz 6 – ERP entegrasyon temeli (PLAN, rev.2)

> Durum: onaylandı (2026-11-21). Uygulama dalı: `erp-integration`. API sözleşmesi: [api/openapi_v2.yaml](api/openapi_v2.yaml).

## Rev.2 değişiklikleri (kullanıcı kararı, aşağıdaki bölümlerin önüne geçer)
1. **wall_clock:** core'a ayrı `wall_clock` (varsayılan `time.time`) enjekte edilir; `clock` sim zamanı kalır.
   `deadline` duvar saatidir; dispatch sıralaması ve "geçmiş deadline" kontrolü `wall_clock` ile.
   Test: sim saati ileri giderken duvar saati sabit → deadline geçmiş sayılmaz (ve tersi).
2. **Kalıcı e-stop:** robot bazlı + `all` e-stop durumu DB'de (`meta.estop`); açılışta latched olarak yeniden
   yayınlanır (`/<robot>/agent/estop`). Restart e-stop'u asla kaldırmaz; sadece açık bir `estop on=false` kaldırır.
   E-stop mantığı fleet_manager'dan core'a (`core.set_estop`) taşınır, `estop_changes` listesiyle yayınlanır.
   Test: estop → restart → robot hâlâ estop, `estop_changes` başlangıçta tekrar dolu.
3. **Dispatch duraklatma:** DB'den geri yüklemede `dispatch_enabled=False` başlar
   (`resume_dispatch_on_restore:=false` varsayılan). `POST /admin/dispatch {"on":true}` (operator+ —
   panelden operatör başlatır; `/fleet/command {"cmd":"dispatch","on":true}` da desteklenir).
   `auto` bayrağı da bu onaya bağlı (dispatch kapalıyken `_auto_production` çalışmaz). Duraklatılmışken
   siparişler kabul edilir (kuyrukta bekler), atama yapılmaz; snapshot'ta `dispatch_paused_reason="restore"`.
   Boş DB ile ilk açılış duraklatılmaz.
4. **mode parametresi `manual|auto|erp`:** `erp` modunda `_auto_production` çalışmaz (auto komutu reddedilir +
   log); `auto` modunda v2 `POST /orders` → 409 `MODE_CONFLICT`; `manual` = bugünkü davranış (auto bayrağı
   operatörle aç/kapa, ERP siparişi kabul). `mode` kalıcı (meta), `POST /admin/mode` (admin).
5. **Idempotency-Key yokken:** aynı `external_ref` + aynı gövde özeti → **200** + mevcut order,
   `Idempotent-Replayed: true`; farklı gövde → 409 `DUPLICATE_EXTERNAL_REF` (`details.existing_order_id`).
   Bu yüzden görev kaydında `request_hash` saklanır.
6. **Webhook dead bloklamaz:** sıra, retry süresince korunur; `max_attempts` dolunca olay `dead` + `alarm.raised`
   (kind `webhook_dead`) ve abone bir sonraki olaya geçer. ERP boşluğu `seq` atlamasından anlar ve
   `GET /events?after_seq=` ile doldurur (mock ERP bunu yapar). Test: dead sonrası sonraki olay gönderilir,
   alarm oluşur, mock ERP boşluğu doldurur.
7. **Payload:** `src/yektemak_description/config/profiles/{small,port_large}.yaml` dosyalarına `payload_kg`
   eklenir, `yektemak_tasks/robot_profile.py` ile okunur (mevcut `test_robot_profile.py`'ye test eklenir);
   fleet_manager robot bazlı `capacities={robot: payload_kg}` olarak core'a verir. Doğrulama: hiçbir robot
   taşıyamıyorsa (veya istenen robot taşıyamıyorsa) 409 `OVERWEIGHT`; dispatch kapasiteyi aşan robotu seçmez.
   `light_fleet` için de parametre. Test: ağır palet sadece büyük robota atanır.
8. **Zincirli siparişler** (henüz boş pick'e sipariş) Faz 6'da `PICK_EMPTY` ile reddedilir; PHASE6_ERP.md'de
   belirtilir, Faz 8 için `depends_on` notu düşülür.
9. **Panel:** Adım 7 (UI) bu daldan çıkarıldı; burada sadece snapshot'a `alarms`, `pallets`, `estop`, `mode`,
   `dispatch_enabled` alanları eklenir. Mevcut panel bozulmadan çalışmaya devam eder. Yeni panel → `dashboard-v2`
   dalı (aşağıda Ek A).

## 0. Bağlam ve koddaki doğrulama

Filo yazılımı ERP/WMS (SAP, Odoo, Logo, Mikro, Netsis…) ile konuşacak bir ürüne dönüşüyor.
Listedeki sorunların hepsi kodda doğrulandı:

| # | Sorun | Kanıt |
|---|---|---|
| 1 | Her şey RAM'de | `FleetCore.__init__`: `tasks`, `stats`, `events[-80:]`, `_ids = itertools.count(1)` (fleet_core.py:113-130) |
| 2 | v1 POST asenkron | fleet_api.py:53-65 topic'e basıyor, `202 {"accepted": true}`; görev ID'si yok, GET yok; red sadece `core.log` |
| 3 | Güvenlik yok | `ThreadingHTTPServer(("0.0.0.0", …))`, `Access-Control-Allow-Origin: *`; rosbridge 9090 tüm arayüzlerde, `/fleet/command` herkese açık |
| 4 | İnce model | `Task` dataclass'ında external_ref/priority/deadline/SKU/lot/ağırlık yok; `dispatch()` sadece `order` sırasına bakıyor |
| 5 | Kayıp palet | `on_task_result` `picked=True` durumunda `sp.pallet=None` yapıyor, palet hiçbir yerde yok; `cancel()` sadece `queued` |

Ek bulgular (plana dahil edildi):
- Ajan (`robot_agent.py`) iptal kanalı yok; hata sonrası 3 sn boşta kalınca **paletle birlikte** park alanına dönüyor.
- `on_robot_status` ajanın `loaded` alanını alıyor ama "palet alındı" anı olay olarak işlenmiyor.
- İstasyon yaml'ları üretilmiş dosya (`tools/generate_*.py`) → ERP eşlemesi ayrı dosyada tutulmalı.
- Gazebo yeniden başlarsa paletler dünya dosyasındaki ilk konumlarına döner; kalıcı DB ile çelişir (Risk R1).
- `light_fleet` (Gazebo'suz kinematik filo) ROS duman testi için kullanılabilir.

## 1. Mimari özet

```
   ERP / WMS  ──HTTPS(proxy)──►  API v2 (http.server, thread)  ◄── Bearer key + rol
   (mock_erp)                         │ çağırır
        ▲                             ▼
        │ webhook (HMAC)      FleetService  (ROS'suz cephe, RLock)
        │                       │      │
   WebhookSender ◄─ outbox ─┐   │      ├── LocationMap (istasyon <-> ERP kodu)
   (thread, retry)          │   ▼      │
   MqttPublisher(ops.)      FleetStore (sqlite3, WAL, migration)
                            ▲   ▲
                            │   │ unit-of-work (commit)
                          FleetCore (ROS'suz; store opsiyonel enjekte)
                                ▲
              fleet_manager.py (ROS kabuğu: topic <-> service.lock altında core)
                │ /<robot>/agent/task, /agent/cancel(yeni), /fleet/state, rosbridge
                ▼
           robot_agent / light_fleet                 dashboard (rosbridge, değişmeden + alarm)
   v1 fleet_api (ayrı düğüm, topic tabanlı) aynen çalışır.
```

Yeni dosyalar hepsi `src/yektemak_fleet/yektemak_fleet/` altında ve **ROS bağımsız**:
`fleet_store.py`, `fleet_service.py`, `api_v2.py`, `auth.py`, `events.py` (zarf + webhook + mqtt), `locations.py`.
`fleet_core.py`'ye ağ/DB kodu girmez; sadece `store` arayüzünü (duck-typed) çağırır.

## 2. D maddesi: senkron cevap mimarisi → **(a) HTTP sunucusu fleet_manager sürecinde, kilitle**

Gerekçe:
1. **Atomik kontrol+rezervasyon.** Doğrulama (palet var mı, istasyon boş/ayrılmış mı) ile görev oluşturma
   aynı kritik bölgede olmalı; (b)/(c)'de de sonunda core içinde kilit gerekir, araya bir ağ atlaması eklenir.
2. **Idempotency ve outbox tek yazıcı ister.** SQLite'ı yazan tek süreç fleet_manager olur; idempotency kaydı,
   görev ve olay aynı transaction'da yazılır. Ayrı süreçte API, DB'ye ya ikinci yazıcı olur ya da her şeyi
   proxy'ler.
3. **(b) özel srv** için yeni `ament_cmake` arayüz paketi, derleme, rosbridge'de tip sorunları; ERP sözleşmesi
   ROS mesaj tipine bağlanır. **(c) korelasyon topic'leri** zaman aşımı, kayıp cevap, çift teslim ve
   QoS sorunlarını elle çözmeyi gerektirir; bu şekilde senkron olmayan bir şeyi senkron gibi göstermiş oluruz.
4. HTTP katmanı `api_v2.py` + `FleetService` ROS'suzdur: pytest ile gerçek soket üzerinde test edilir, ileride
   ayrı bir sürece (ör. HA, VDA 5050 köprüsü) taşınmak istenirse aynı servis arayüzü RPC arkasına konur.

Kilit modeli: `FleetService.lock` (RLock). fleet_manager'ın tüm callback'leri (`on_status/on_result/on_zone/
on_command/on_timer`) ve HTTP handler'ları core'a sadece bu kilit altında dokunur. rclpy tek iş parçacıklı
executor'da kalır. Kritik bölgeler milisaniye mertebesinde (SQLite WAL, `synchronous=NORMAL`).
v2 portu **8091** (v1 `fleet_api` 8090'da ayrı düğüm olarak aynen kalır).

## 3. Veri modeli ve şema

### 3.1 Core modeli (geriye uyumlu genişletme)
- `Task` yeni alanlar: `external_ref`, `priority` (0–9, 9 en acil, varsayılan 5), `deadline` (epoch s | None),
  `pallet_id`, `picked: bool`, `failure_code`, `metadata` (dict ≤2 KB). Yeni durum: `cancelling`.
  API'deki "order" = `kind="transport"` görevi; order id = görev id (`T<n>`).
- Yeni `Pallet` dataclass: `id, sku, lot, weight_kg, location, since`. `location` biçimi:
  `"station:<ad>" | "robot:<ad>" | "unknown"`. **Tek doğru kaynak** `pallets[*].location`;
  `Station.pallet` (dashboard uyumu için) bundan türetilir ve `_move_pallet()` ile birlikte güncellenir.
- Yeni `Alarm`: `id, kind ("pallet_recovery" | "pallet_unknown"), robot, pallet_id, task_id, created, resolved, resolution, by`.
- `validate_transport()` metin döndürmeye devam eder (eski testler); yeni `check_transport()` → `(code, mesaj, alan)`.
- Ret kodları: `UNKNOWN_STATION, UNKNOWN_LOCATION, SAME_STATION, NOT_PALLET_STATION, UNKNOWN_ROBOT,
  INVALID_FIELD` (→422); `PICK_EMPTY, DROP_OCCUPIED, STATION_RESERVED, PALLET_MISMATCH, OVERWEIGHT,
  DUPLICATE_EXTERNAL_REF, IDEMPOTENCY_KEY_REUSED, ORDER_FINISHED` (→409).
- Hata kodları (`failure_code`): `PICK_FAILED, DROP_FAILED, NAV_FAILED, CANCELLED_BY_OPERATOR,
  CANCELLED_BY_ERP, ROBOT_LOST, FLEET_RESTART, UNKNOWN`. Ajan sonucu `code` gönderirse o, yoksa
  `picked`'e göre PICK_FAILED/DROP_FAILED türetilir.

### 3.2 SQLite şeması (v1; `PRAGMA user_version` + sıralı `MIGRATIONS` listesi)
```
meta(key TEXT PK, value TEXT JSON)            -- next_task_id, stats, auto, schema bilgisi
tasks(id PK, kind, state, pick, drop, target, robot, requested_robot, step, source,
      created, started, finished, message, external_ref UNIQUE, priority, deadline,
      pallet_id, picked, failure_code, metadata JSON, updated)   idx(state), idx(external_ref)
pallets(id PK, sku, lot, weight_kg, location, since, updated)    idx(location)
alarms(id PK AUTOINC, kind, robot, pallet_id, task_id, created, resolved, resolution, by)
idempotency(key PK, principal, request_hash, status, response JSON, created)  -- 7 gün TTL
log(seq PK AUTOINC, t, level, robot, text)    -- operatör olayları; son 20 000 satır tutulur
events(seq PK AUTOINC, id UNIQUE, type, occurred_at, payload JSON)   -- ERP olayları (silinmez*)
outbox(id PK AUTOINC, event_seq, subscriber, status pending|sent|dead, attempts,
       next_attempt_at, last_error, sent_at)  idx(subscriber, status, event_seq)
```
İstasyon tablosu yok: geometri yaml'dan, `pallet` pallets.location'dan, `reserved_by` açık görevlerden türetilir.
(*events 90 gün sonra budanabilir; parametre.)

### 3.3 Unit-of-work
`FleetCore(..., store=None)`. Durum değiştiren her public metot (`create_transport/goto`, `cancel`,
`on_robot_status`, `on_task_result`, `tick`, `relocate_pallet`, `resolve_alarm`) bir `_uow` dekoratörüyle
sarılır: değişen görev/palet/alarm, yeni log ve ERP olayları "kirli" listelerde toplanır, en dış çağrının sonunda
`store.commit(batch)` **tek transaction**'da yazar (iç içe çağrı derinlik sayacıyla). Store yoksa listeler
temizlenir → bugünkü bellek davranışı, eski testler aynen geçer.

### 3.4 Açılışta geri yükleme ve yarım kalmış görevler
1. Boş DB → yaml `initial_pallets` ile paletler oluşturulur (ilk açılış). Dolu DB → yaml paletleri yok sayılır.
2. `next_task_id`, stats, auto, açık görevler, paletler, açık alarmlar yüklenir; rezervasyonlar açık görevlerden kurulur.
   DB'deki istasyon yaml'da yoksa palet `unknown` + `pallet_unknown` alarmı.
3. `queued` → aynen sırada kalır.
4. `assigned/running/cancelling` → robota bağlı kalır, `resume_deadline = now + resume_timeout (60 s)`:
   - Ajan durumunda `task_id == t.id` görülürse (ajan değişikliği, §7) görev devam eder; sonucu normal işlenir.
   - Ajan başka/boş görevle `idle` bildirirse ya da süre dolarsa: görev `failed / FLEET_RESTART`
     (robot hiç gelmediyse `ROBOT_LOST`). Ajan `loaded=True, pallet=X` bildiriyorsa palet `robot:<ad>` +
     `pallet_recovery` alarmı; değilse palet DB'deki yerinde kalır.
   - Ajan, fleet kapalıyken görevi bitirdiyse sonucu kaybolur; bu yüzden ajan son sonucu `last_result` olarak
     durum mesajında 30 s boyunca tekrarlar → fleet aynı görev id'si için sonucu bir kez uygular (idempotent).
5. Simülasyonda (`sync_sim_pallets:=true`) istasyondaki paletler için `sim_actions move_pallet` üretilir:
   Gazebo dünyası DB'ye hizalanır (R1).

## 4. Palet takibi, kurtarma, çalışan görev iptali (C)
- **Alındı tespiti:** görevli robot `loaded` false→true bildirince: `t.picked=True`, palet `robot:<ad>`,
  `order.picked` + `pallet.moved` olayları. Sonuç geldiğinde bu kaçırılmışsa önce aynı olaylar üretilir.
- **Başarılı:** palet `station:<drop>`, `order.delivered` + `pallet.moved`.
- **Başarısız, picked:** palet robotta kalır, görev `failed/DROP_FAILED`, `pallet_recovery` alarmı (`level=error` log).
  Robot paleti tutarken **transport ataması almaz** (`robot_available` genişler); goto ve şarj alabilir.
- **Kurtarma (operator+):** `POST /pallets/{id}/relocate {"station": "ST_3"}` → operatör paleti elle bıraktığını
  bildirir; palet istasyona, alarm çözülür, `pallet.moved(reason="manual")`. Robot `loaded` hâlâ true ise
  409 `ROBOT_STILL_LOADED` (yanlış kayıt önlenir). Opsiyonel C5: `unload` görevi (ajan alma adımını atlar).
- **İptal:** `queued` → hemen `cancelled`. `assigned/running` → `cancelling`, `agent_cmds`'e
  `{"cmd":"cancel","id"}` (fleet_manager `/<robot>/agent/cancel` yayınlar). Ajan güvenli noktada durur
  (navigasyon tick'i, docking/lift adımları arası), sonucu `{"ok":false,"cancelled":true,"picked":…}` döner →
  `cancelled/CANCELLED_BY_*`; yüklüyse palet robotta + alarm. İptal geç kaldıysa (ajan zaten bıraktı) `done`.
- `DELETE` için kaynak kod `CANCELLED_BY_ERP`, panel/v1 için `CANCELLED_BY_OPERATOR`.

## 5. API v2 sözleşmesi (özet; tam taslak `docs/api/openapi_v2.yaml`)
Temel: `http://<host>:8091/api/v2`, JSON UTF-8, `Authorization: Bearer <key>`.
Hata gövdesi: `{"error": {"code": "PICK_EMPTY", "message": "IN_1 istasyonunda palet yok", "field": "pick", "details": {}}}`

| Metot / yol | Rol | Cevap |
|---|---|---|
| `POST /orders` | erp+ | 201 Order (+`Location`), 409/422 kodlu red, replay 201 + `Idempotent-Replayed: true` |
| `GET /orders/{id}` | erp+ | 200 / 404 |
| `GET /orders?external_ref=&state=&limit=&after=` | erp+ | 200 liste (sayfalı) |
| `DELETE /orders/{id}` | erp+ | 200 (cancelled) / 202 (cancelling) / 409 `ORDER_FINISHED` |
| `GET /robots`, `GET /stations`, `GET /pallets[?location=]`, `GET /pallets/{id}` | erp+ | 200 |
| `GET /events?after_seq=&limit=` | erp+ | 200 — webhook'a ek, çekme ile mutabakat |
| `GET /alarms`, `POST /alarms/{id}/resolve`, `POST /pallets/{id}/relocate` | operator+ | 200 / 409 |
| `POST /estop {"robot":"all"\|ad, "on":bool}` | operator+ | 200 |
| `POST /admin/dispatch {"on":bool}` | operator+ | 200 (rev.2 #3) |
| `POST /admin/mode {"mode":"manual\|auto\|erp"}` | admin | 200 / 422 (rev.2 #4) |
| `POST /admin/auto`, `GET /admin/outbox`, `POST /admin/outbox/{id}/retry` | admin | 200 |
| `GET /healthz` | anahtarsız | 200 `{"ok", "db", "version"}` (iç detay yok) |

`POST /orders` gövdesi:
```json
{"external_ref": "SO-2026-000123", "pick": "IN_1", "drop_location": "PRT-ST-03",
 "priority": 7, "deadline": "2026-11-21T14:30:00Z",
 "pallet": {"id": "pallet_1", "sku": "SKU-42", "lot": "L2026-11", "weight_kg": 640},
 "robot": null, "metadata": {"erp_line": 10}}
```
Konum: `pick|pick_location`, `drop|drop_location` (biri zorunlu; ikisi verilip çelişirse 422).
Order cevabı: `id, external_ref, state, picked, priority, deadline, robot, pick{station,erp_location},
drop{…}, pallet{id,sku,lot,weight_kg,location}, failure_code, message, created, started, finished`.

Idempotency kuralları:
- Aynı `Idempotency-Key` + aynı gövde özeti (SHA-256, kanonik JSON) → saklı cevap aynen döner (hata cevapları dahil).
- Aynı anahtar + farklı gövde → 409 `IDEMPOTENCY_KEY_REUSED`. Anahtar API key sahibine göre ad alanlıdır.
- Anahtar yok, `external_ref` mevcut: aynı gövde → 200 + mevcut order (`Idempotent-Replayed: true`);
  farklı gövde → 409 `DUPLICATE_EXTERNAL_REF`, `details.existing_order_id` (rev.2 #5).
- `mode=auto` iken → 409 `MODE_CONFLICT` (rev.2 #4).
- Kontrol + görev + idempotency kaydı aynı kilit ve transaction içinde.

Dispatch: kuyruktaki görevler `(-priority, deadline or ∞, created)` ile sıralanıp atanır; geçmiş deadline
öne alınır + `warn` log. `goto/system` görevleri bugünkü gibi (robota özel). Gelişmiş atama Faz 8.

## 6. Olay şeması ve bildirim (E)
Zarf (CloudEvents'ten esinli, adaptörlerden bağımsız):
```json
{"id": "evt_8f2c…", "seq": 1042, "type": "order.delivered", "spec": "1.0",
 "occurred_at": "2026-11-21T12:00:03.120Z", "site": "PORT01", "source": "yektemak-fleet",
 "data": {"order_id": "T57", "external_ref": "SO-…", "state": "done", "robot": "robot2",
          "pallet": {"id": "pallet_3", "sku": "…", "lot": "…", "weight_kg": 640},
          "from": {"station": "GATE_3", "erp_location": "PRT-GATE-03"},
          "to":   {"station": "ST_2",   "erp_location": "PRT-ST-02"},
          "failure_code": null, "message": ""}}
```
Tipler: `order.accepted, order.assigned, order.picked, order.delivered, order.failed, order.cancelled,
pallet.moved` (`data.from/to.kind = station|robot|unknown`, `reason = order|manual|auto_ship|restore`),
ayrıca `alarm.raised/alarm.resolved`. Otomatik üretim ve tır sevkiyatı da `pallet.moved` üretir (ERP stoğu her
hareketi görür). `occurred_at` duvar saati (enjekte edilir; sim zamanı ayrı alanda `sim_t`).

Teslim:
- Olay + her abone için outbox satırı, durum değişikliğiyle **aynı transaction**'da (transactional outbox).
- `WebhookSender` (thread, kendi sqlite bağlantısı; testte `run_once(now)` ile deterministik):
  abone başına **seq sırasıyla**, başarısızlıkta sıra bloklanır (ERP'de picked→delivered sırası korunur).
  Retry: `min(base·2^n, max) ± %20 jitter` (2 s → 5 dk), `max_attempts` (varsayılan 20) sonra `dead` + alarm
  ve **sıradaki olaya geçilir** (rev.2 #6); admin retry ucu. 2xx = başarılı; 4xx (408/429 hariç) kalıcı hata.
- Başlıklar: `X-Yektemak-Event`, `X-Yektemak-Delivery` (=event id), `X-Yektemak-Timestamp`,
  `X-Yektemak-Signature: sha256=<hex(HMAC_SHA256(secret, f"{ts}.{body}"))>`. Alıcı ±5 dk zaman penceresi ve
  `hmac.compare_digest` ile doğrular; teslim en-az-bir-kez, alıcı `id` ile tekilleştirir.
- MQTT: `mqtt.enabled:=false` varsayılan; açıksa outbox'ta `mqtt` abonesi, `paho-mqtt` yoksa açıklayıcı hata ile
  devre dışı. Konu `yektemak/<site>/events/<type>`, QoS 1.

## 7. Lokasyon eşleme (F), güvenlik (G), ajan değişiklikleri
**Eşleme:** ayrı dosya `config/erp_locations.yaml` (+ `port_erp_locations.yaml`): `site: PORT01`,
`locations: {GATE_1: PRT-GATE-01, …}`. Ayrı dosya, çünkü stations yaml'ları üreticiden geliyor ve ERP kodu
müşteriye özel. Eşlenmemiş istasyon `erp_location: null`; çift kod açılışta hata. API ve olaylar ikisini de taşır.

**Güvenlik:**
- Anahtarlar `YEKTEMAK_API_KEYS_FILE` (varsayılan `~/.config/yektemak/api_keys.yaml`, git dışı) ya da
  `YEKTEMAK_API_KEYS` env. Dosyada **SHA-256 özetleri** + rol + ad saklanır; `tools/gen_api_key.py` anahtar ve
  satırı üretir. Karşılaştırma `hmac.compare_digest`. Anahtar yoksa v2 başlamaz (açık hata mesajı).
- Roller hiyerarşik: `erp < operator < admin`. Anahtarsız → 401 (`WWW-Authenticate: Bearer`), düşük rol → 403.
- Webhook gizli anahtarları `~/.config/yektemak/webhooks.yaml` (url, secret, events filtresi).
- CORS: `cors_origins` listesi; eşleşmeyen origin'e başlık yok; OPTIONS preflight.
- v2 varsayılan bağlama `127.0.0.1`; dışa açmak için `api_host:=0.0.0.0` + TLS'li reverse proxy (doküman).
- v1 `fleet_api`: davranış aynı, ama `host` (varsayılan **127.0.0.1**) ve `cors_origins` parametreleri eklenir;
  dashboard v1'i kullanmadığı için kırılmaz. Dokümanda v1'in kimliksiz olduğu ve kapatılabileceği yazılır.
- rosbridge: launch'a `rosbridge_address` argümanı (varsayılan bugünkü gibi tüm arayüzler; üretimde `127.0.0.1`
  + kimlik doğrulamalı proxy). Dokümanda: rosbridge'e erişen herkes `/fleet/command` yayınlayabilir.
- İstek gövdesi ≤64 KB, alan uzunluk sınırları, `ensure_ascii=False` JSON.

**Ajan (`robot_agent.py`) ve `light_fleet.py`:** `agent/cancel` aboneliği (bekleyen görevi siler ya da çalışanı
güvenli noktada `MissionError("iptal")` ile keser); durum mesajına `task_id` ve `last_result`; sonuca `code`,
`cancelled`; yüklüyken otomatik park dönüşü yapılmaz. Eski alanlar korunur, yeni alanlar opsiyonel.

## 8. Mock ERP (H)
`tools/mock_erp.py` (stdlib): (1) kütüphane olarak `MockErp` sınıfı, (2) CLI `python3 tools/mock_erp.py
--api http://127.0.0.1:8091 --key … --webhook-port 8099 --orders 20`.
- Kendi stok defteri `{pallet_id: erp_location}`; `pallet.moved` ile günceller, olay id ile tekilleştirir,
  HMAC doğrular; boşluk şüphesinde `GET /events?after_seq=` ile tamamlar.
- Siparişi kendi defterinden üretir (dolu → boş lokasyon), her siparişte Idempotency-Key, ağ hatasında aynı
  anahtarla tekrar dener.
- `reconcile()`: defter ile `GET /pallets` karşılaştırması, fark listesi döner.
- Uçtan uca test `src/yektemak_fleet/test/test_erp_e2e.py`: FleetService + geçici sqlite + gerçek HTTP (port 0) +
  sahte saat + `FakeAgent`'lar (`test/fakes.py`, ajan protokolünü taklit eder: statüde loaded, sonuçta picked/code).
  Senaryo: ≥20 sipariş; 1 başarısız bırakma → alarm → relocate; 1 çalışan görev iptali; 1 yeniden başlatma
  (servis kapatılır, aynı DB ile yeniden kurulur, yarım görev uzlaştırılır); 1 webhook kesintisi (alıcı N tur 503,
  sonra retry ile yetişir). Son: `reconcile() == []`, ID sayacı sürekli, çift görev yok.

## 9. Uygulama sırası (dal `erp-integration`, her adım ayrı commit, her adım sonunda tüm testler)

Testler: `python3 -m pytest src/yektemak_fleet/test src/yektemak_extensions/test src/yektemak_tasks/test src/yektemak_gnss/test src/yektemak_autopilot/test -q`

| Adım | Dosyalar | Yeni testler |
|---|---|---|
| 0 | `docs/PLAN_PHASE6.md`, `docs/api/openapi_v2.yaml` | – |
| 1 Sipariş modeli + kodlu doğrulama + öncelikli dispatch | `fleet_core.py` | `test_orders.py`: alanlar, kod eşleme, priority/deadline sıralaması, PALLET_MISMATCH, OVERWEIGHT, eski metin API'si |
| 2 Palet defteri, picked tespiti, failure_code, alarm, çalışan iptal, relocate | `fleet_core.py` | `test_pallets.py`: picked olayı, drop hatası → robot:X + alarm, yüklü robota transport atanmaz, iptal akışları (queued/running/geç kalmış), relocate 409 |
| 3 Kalıcılık | `fleet_store.py`, `fleet_core.py` (`store`, `_uow`, `restore`) | `test_fleet_store.py`: migration/user_version, gidiş-dönüş, ID sayacı, tek transaction (hata → rollback), yarım görev uzlaştırma (devam / FLEET_RESTART / robotta palet), last_result tekrar uygulanmaz, store'suz mod |
| 4 Olaylar + outbox + webhook + mqtt bayrağı | `events.py`, `fleet_store.py` | `test_events.py`: zarf şeması, olay sırası, HMAC doğrulama, backoff zamanları, sıra bloklama, dead + retry, paho yokken sorunsuz |
| 5 Eşleme + auth + servis + HTTP v2 | `locations.py`, `auth.py`, `fleet_service.py`, `api_v2.py`, `config/*erp_locations.yaml`, `tools/gen_api_key.py`, `.gitignore` | `test_api_v2.py`: 201/404/409/422, idempotency replay/çakışma, external_ref, 401/403 rol matrisi, CORS, gövde sınırı, location kodlarıyla sipariş; `test_locations.py`, `test_auth.py` |
| 6 ROS bağlama | `fleet_manager.py` (servis + kilit + thread'ler + cancel topic + sim senkron + parametreler), `fleet.launch.py`, `fleet_api.py` (host/cors), `extensions/light_fleet launch`, `robot_agent.py`, `light_fleet.py` | birim testler + `colcon build` + duman testi: `light_fleet.launch.py` (Gazebo'suz) ile curl siparişi, yeniden başlatma, v1 POST hâlâ 202 |
| 7 Snapshot alanları (UI yok) | `fleet_core.py` snapshot (`alarms, pallets, estop, mode, dispatch_enabled`) | snapshot geriye uyum + yeni alan testi |
| 8 Mock ERP + E2E | `tools/mock_erp.py`, `test/fakes.py`, `test/test_erp_e2e.py` | kabul senaryosu (§8) |
| 9 Dokümantasyon + PR | `docs/PHASE6_ERP.md` (kurulum, anahtar üretimi, curl örnekleri, webhook doğrulama örnek kodu, mock ERP), `README.md` | – ; PR `erp-integration → main` (push öncesi onay istenir) |

## 10. Riskler
- **R1 Sim ↔ DB uyumsuzluğu:** Gazebo baştan açılınca paletler ilk yerlerinde. Çözüm: `sync_sim_pallets`
  (istasyon paletlerini DB'ye ışınla), robottaki paletler alarm; `fresh_db:=true` launch argümanı demo için.
- **R2 Kilit çekişmesi / tıkanma:** HTTP thread'i uzun iş yaparsa ROS timer gecikir. Kilit altında sadece core +
  SQLite; webhook ağ çağrıları kilit dışında, ayrı bağlantıyla.
- **R3 Çift kaynak (ajanın `pallet` bildirimi vs defter):** Defter otoriter; uyuşmazlık alarm üretir, sessizce düzeltilmez.
- **R4 Kaçırılan sonuç (fleet kapalıyken):** `last_result` tekrarı + `resume_timeout`; yine de kaçarsa
  FLEET_RESTART + operatör kurtarma.
- **R5 Webhook sıra bloklaması:** retry süresince sıra korunur; dead olunca atlanır + alarm, ERP `seq` boşluğunu `GET /events` ile doldurur.
- **R9 Restart sonrası beklenmeyen hareket:** dispatch duraklatılmış başlar, e-stop kalıcıdır (rev.2 #2-3).
- **R6 SQLite dosya bozulması / disk:** WAL, `synchronous=NORMAL`, açılışta `PRAGMA integrity_check` (hızlı), yedekleme dokümanı.
- **R7 Saat:** sim zamanı ile duvar saati ayrı; olaylarda ISO duvar saati, core'da enjekte saat.
- **R8 Geriye uyum:** snapshot'a sadece alan eklenir; v1 ve `/fleet/command` aynı kalır; `Station.pallet` korunur.

## 11. Kabul kriterleri
1. fleet_manager yeniden başlatılınca görevler, palet konumları, ID sayacı ve stats korunur (test_fleet_store + E2E).
2. Aynı Idempotency-Key ile iki POST tek görev; geçersiz sipariş senkron 422/409 + kod (test_api_v2).
3. Mock ERP E2E (≥20 sipariş, 1 başarısız bırakma, 1 iptal, 1 yeniden başlatma, 1 webhook kesintisi) sonunda ERP
   defteri == fleet palet konumları (test_erp_e2e).
4. Anahtarsız 401, yanlış rol 403 (test_api_v2 rol matrisi).
5. Eski testler + yeni testler geçer; `light_fleet` duman testinde v1 POST ve dashboard state akışı çalışır.

## 12. Kapsam dışı ama önü açık
ERP adaptörleri (`ErpAdapter` arayüzü: `on_event(envelope)`, `pull_orders()` — sadece arayüz + mock, gerçek
SAP/Odoo yok), VDA 5050 (order/state ayrımı ve olay zarfı buna uygun), OPC UA, trafik grafiği, akıllı atama,
HA (servis arayüzü süreç dışına taşınabilir), Prometheus (`/metrics` sonra).

Rev.2 maddelerinin adımlara dağılımı: (1) wall_clock, (4) mode, (7) payload → Adım 1; (2) e-stop,
(3) dispatch duraklatma → Adım 3; (6) dead → Adım 4; (5) idempotency → Adım 5; payload profilleri ve
e-stop/dispatch yayını → Adım 6; (8) → Adım 9 dokümanı.

## Ek A – Yeni operatör paneli (ayrı dal `dashboard-v2`)
- `erp-integration` Adım 6 bitince o daldan açılır (erken başlanırsa aynı snapshot/v2 şemasına uyan mock veri).
- Önce `docs/PLAN_DASHBOARD_V2.md` (ekranlar, wireframe, veri kaynakları, bileşen yapısı, kimlik doğrulama:
  fleet_manager'da operatör girişi → kısa ömürlü oturum token'ı, anahtar tarayıcıda/repoda yok) → **onay beklenir**.
- Ekranlar: genel bakış (harita + KPI), siparişler, alarm merkezi + palet kurtarma sihirbazı, robotlar, envanter,
  entegrasyon sağlığı (admin), analitik. Zorunlu: her ekranda onaylı GENEL ACİL STOP, e-stop bandı, dispatch
  duraklatıldı bandı + onay, rol bazlı görünüm, bayat veri uyarısı, TR/EN i18n, koyu/açık tema, dokunmatik hedefler.
- Teknik: mevcut React+Vite, çıktı `src/yektemak_fleet/web`; canlı durum rosbridge, aksiyonlar API v2;
  ağır kütüphane gerekçesiz yok, bundle boyutu raporu; Vitest bileşen testleri; eski panelin tüm yetenekleri korunur.
- Sonunda ekran görüntüleri `docs/images/`, README, PR `dashboard-v2 → erp-integration` (push öncesi onay).
- Bu ek ayrı bir oturumda/fazda uygulanır.

## Doğrulama (uygulama sırasında)
- Her adım: tüm pytest paketleri; sayı raporlanır (eski + yeni).
- Adım 6: `colcon build --packages-select yektemak_fleet yektemak_extensions yektemak_tasks`, `light_fleet`
  launch'ı log dosyasına yönlendirilmiş şekilde, curl ile: anahtarsız 401, POST 201, aynı anahtarla tekrar
  201 replay, DELETE, fleet_manager'ı öldürüp başlatınca `GET /orders/{id}` aynı. Gazebo testi gerekirse
  `gui:=false`, 1 robot.
- Adım 8: E2E testi + `tools/mock_erp.py` CLI ile canlı duman testi.

## Uygulama notları (plandan sapmalar ve netleşenler)

- **Şema:** Görev, palet ve alarm tablolarında sorgulanan alanlar (durum, external_ref, konum…)
  indeksli sütunlarda; kaydın tamamı bir `data` JSON sütununda. Dataclass'a alan eklemek migration
  gerektirmez. İstasyon tablosu yok (plandaki gibi).
- **Duvar saati:** Görev, palet ve alarmlara `*_at` duvar saati alanları eklendi. API ve olaylar ISO
  zamanı bunlardan üretir; `created/started/finished` sim zamanı olarak kaldı.
- **Idempotency:** 201 ve 422 cevapları saklanır. 409 durum çakışmaları (`PICK_EMPTY` vb.) geçici
  olduğu için saklanmaz; aynı anahtarla yeniden denenebilir. Kayıt, siparişle aynı transaction'da
  yazılır (`core.transaction()` + `core.stage()`).
- **Webhook alarmı:** Kesinti sırasında her dead olay için alarm açmak döngü yaratırdı (alarm olayı da
  dead olur). Bu yüzden abone başına tek açık `webhook_dead` alarmı tutulur (`raise_alarm_once`).
- **Outbox durumu:** Olay filtresine uymayan olaylar `skipped` olarak işaretlenir.
- **Payload:** small 500 kg, port_large 2000 kg (anma değeri; `check()` simüle palet kütlesinin altında
  olmamasını doğrular).
- **light_fleet:** Yüklüyken iptal edilen robot sonucu `picked=True` ile bildirir. Ardından palet,
  operatör tarafından elle indirilmiş kabul edilir; böylece kinematik simde de kurtarma akışı denenir.
- **Adım 7:** UI değişikliği yapılmadı; sadece snapshot alanları eklendi. Yeni panel `dashboard-v2`
  dalında yapılacak.
