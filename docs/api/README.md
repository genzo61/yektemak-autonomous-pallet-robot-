# API sozlesmesi

| Dosya | Icerik |
|---|---|
| `openapi.yaml` | REST API v2 (OpenAPI 3). Web, mobil ve ROS koprusu istemcileri buradan uretilir. |
| `asyncapi.yaml` | Itilen olaylar: canli filo verisi (WebSocket) ve ERP olaylari (MQTT). |
| `events.schema.json` | Canli olay yuklerinin JSON Schema tanimi (asyncapi.yaml buna basvurur). |

Webhook teslimati (HMAC imza, tekrar deneme) `openapi.yaml` icindeki `x-webhooks` bolumundedir.
