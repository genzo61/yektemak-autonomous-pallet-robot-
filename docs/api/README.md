# API sozlesmesi

| Dosya | Icerik |
|---|---|
| `openapi.yaml` | REST API v2 (OpenAPI 3). Web, mobil ve ROS koprusu istemcileri buradan uretilir. |
| `asyncapi.yaml` | Itilen olaylar: canli filo verisi (WebSocket) ve ERP olaylari (MQTT). |
| `events.schema.json` | Canli olay yuklerinin JSON Schema tanimi (asyncapi.yaml buna basvurur). |

Webhook teslimati (HMAC imza, tekrar deneme) `openapi.yaml` icindeki `x-webhooks` bolumundedir.

## Panel ve mobil için yeni alanlar

Hepsi **eklemedir**; eski istemciler çalışmaya devam eder. REST (`GET /robots`) ve canlı kanal
(`fleet.state.robots[]`) aynı değerleri taşır.

| Alan | Anlamı |
|---|---|
| `robots[].dims` | O robotun ölçüleri (m): `robot_length`, `robot_width` (gövde), `load_length`, `load_width` (taşınan yük) |
| `robots[].profile` | Model adı: `small`, `port_large`, `movera_cart` |
| `state.profiles` | Profil adı → ölçüler (yalnız canlı kanal) |
| `state.dims`, `state.profile` | Eski alanlar. Karma filoda en büyük ölçüler ve `"mixed"` |
| `robots[].restart_required`, `state.restart_required` | Acil durdurma kalktı, yeniden başlatma izni bekleniyor |
| `robots[].charge_lock` | Kritik pil: robot şarj olana kadar taşıma almaz |
| `robots[].charge` | `{docked, contact, charging, source, fault}`; `source: simulated` ölçüm değil tahmindir |

Ölçü önceliği: `robots[].dims` > `state.profiles[robot.profile]` > `state.dims`.

**Panelde yapılması gereken iş:** `POST /estop {"on": false}` artık hareketi başlatmaz. Panelde
`restart_required` olan robot için ayrı, onaylı bir "Yeniden başlat" düğmesi gerekir
(`POST /restart {"robot": "<ad>" | "all"}`; `409 ESTOP_ACTIVE`, `409 ROBOT_OFFLINE`). Düğme gelene
kadar izin API'den verilir. Cevapta `restart_required` hâlâ `true` görünür: kilit, robot izni onaylayınca
(genelde 1 s içinde) kalkar; 5 s içinde onay gelmezse izin düşer ve yeniden verilmelidir. Paneldeki "robotlar kaldıkları yerden devam eder" metni de güncellenmelidir.

Yeni hata kodları (`failure_code`): `BATTERY_CRITICAL`, `ENERGY_INSUFFICIENT`,
`CHARGE_TARGET_UNAUTHORIZED`, `DOCK_FAILED`, `CHARGE_NOT_CONFIRMED`. Yeni alarm türleri:
`charge_failed`, `charger_blocked`, `battery_loaded`.
