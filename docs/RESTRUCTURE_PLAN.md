# MOVERA yeniden yapilandirma plani (Faz 1 analizi)

> Not: `<eski>` / `<Eski>` / `<ESKI>` projenin eski adini, `<eski-kisa>` eski kisaltmasini gosterir
> (Faz 4'te kod ve belgelerden kaldirildi; bu plan tarihsel kayittir).

Durum: **taslak, onay bekliyor.** Bu belge kod degistirmez; Faz 2-7'nin neyi, hangi sirayla ve
hangi risklerle yapacagini tanimlar. Sonda **onay bekleyen kararlar** listesi var.

Dal: `movera` (main'e dokunulmaz). Taban: `389ccc1`.

---

## 1. Mevcut durum ozeti

| Bilesen | Yer | Teknoloji | Not |
|---|---|---|---|
| Otonom yazilim | `src/<eski>_*` (10 paket) | ROS 2 Jazzy, Gazebo Harmonic | Faz 4'te sadece yeniden adlandirma |
| Filo yoneticisi | `src/<eski>_fleet/<eski>_fleet/` | rclpy dugumu + stdlib `http.server` | Cekirdek ROS'tan bagimsiz, ama **ayni sureçte** ROS dugumuyle calisiyor |
| Panel sunucusu | `dashboard_server.py` | stdlib `http.server`, rclpy sadece `main()` icin | Statik dosya + `/api/` vekili |
| Web paneli | `dashboard/` | React 18 + Vite 5, JS (TS yok), roslib | Build ciktisi `src/<eski>_fleet/web/` icine **commit'li** |
| API belgesi | `docs/api/openapi_v2.yaml` | OpenAPI 3.0.3, `2.0.0-draft`, elle yazilmis | 25 yol |
| Hafif filo / v1 API | `src/<eski>_extensions/` | rclpy + `http.server` (v1, 8090, kimliksiz) | TOS/WMS benzetimi |

Temel olcumler (bu oturumda, degisiklik oncesi):

* `src/<eski>_fleet/test` -> **141 passed** (`uv run --with pytest --with pyyaml pytest`, ROS gerekmiyor).
* `dashboard` vitest -> **6 dosya / 35 test passed**.
* Bu konteynerde **ROS 2, colcon, Gazebo yok; Docker istemcisi var ama daemon yok.**
  Ubuntu 24.04, root, ~60 GB bos disk. (Bkz. Risk R1.)

### 1.1 Filo backend'inin modul yapisi

| Modul | Satir | ROS bagimliligi | Gorev |
|---|---|---|---|
| `fleet_core.py` | 1142 | yok | gorev atama, bolge kilitleri, sarj, palet, alarm, durum makinesi |
| `fleet_service.py` | 548 | yok | API v2 is mantigi (dogrulama, idempotency, gorunumler) |
| `fleet_store.py` | 285 | yok | sqlite (WAL), sema surumu, oturumlar, idempotency, olay tablosu |
| `events.py` | 361 | yok | olay zarfi, HMAC imza, webhook/MQTT outbox gondericisi |
| `auth.py` | 227 | yok | API anahtarlari (sha256), panel kullanicilari (PBKDF2), oturumlar, kilitleme |
| `locations.py` | 51 | yok | istasyon <-> ERP konum kodu eslemesi |
| `api_v2.py` | 298 | yok | stdlib HTTP sunucusu, yonlendirme, kimlik, CSRF, CORS |
| `fleet_manager.py` | 438 | **rclpy** | ROS dugumu: konular, zamanlayici (tick), Gazebo kontrolu, API'yi baslatir |
| `gz_entities.py` | 53 | **ros_gz_interfaces** | Gazebo varlik servisleri (palet konumu) |
| `dashboard_server.py` | 131 | rclpy (sadece main) | panel statik + API vekili |

**Kritik gozlem:** cekirdek (`fleet_core`) saati ROS saatinden alir
(`clock = self.get_clock().now()` -> `use_sim_time` ile simulasyon saati). Cekirdegin ciktilari
(`outbox`, `agent_cmds`, `estop_changes`, `hold_changes`, `sim_actions`, `locks`) her
`on_timer` turunda ROS konularina basilir; girdiler (`robot_status`, `task_result`,
`zone_request`, `command`) ROS konularindan gelir. Yani "fleet/ ROS'a bagli degil" kurali icin
bu kuyruklarin bir **kopru protokolune** donusmesi gerekir (Bolum 5).

---

## 2. Hedef yapi ve dosya tasima plani

```
movera/ (repo koku)
├── src/                      ROS 2 paketleri (movera_*), colcon workspace'i
│   ├── movera_autopilot/ movera_bringup/ movera_description/ movera_extensions/
│   ├── movera_gazebo/ movera_gazebo_plugins/ movera_gnss/ movera_navigation/ movera_tasks/
│   └── movera_fleet_bridge/  (YENI ad, eski <eski>_fleet'in ROS kismi; bkz. Karar K3)
├── fleet/                    ROS'suz filo backend'i (FastAPI), kendi pyproject.toml + uv.lock
│   ├── src/movera_fleet/     core, service, store, events, auth, locations, api/, ws/
│   ├── tests/                mevcut 11 test dosyasi + yeni API/WS testleri
│   ├── config/               ornek yapilandirma (asil istasyon dosyalari ROS tarafinda, K6)
│   ├── alembic/ alembic.ini  PostgreSQL gecis altyapisi
│   └── Dockerfile
├── web/                      (eski dashboard/) React+TS+Vite, kendi package.json
├── mobile/                   Expo uygulamasi
├── docs/api/                 openapi.yaml (koddan uretilen), events.schema.json / asyncapi.yaml
├── docker/                   ros/Dockerfile, compose ek dosyalari
├── docker-compose.yml
├── .devcontainer/ .github/workflows/ .github/dependabot.yml .pre-commit-config.yaml
└── tools/                    ureticiler (generate_*.py), add_user.py, gen_api_key.py, mock_erp.py
```

### 2.1 `git mv` listesi (gecmis korunur)

| Faz | Kaynak | Hedef | Not |
|---|---|---|---|
| 3 | `dashboard/` | `web/` | `package-lock.json` dahil |
| 3 | `src/<eski>_fleet/<eski>_fleet/{fleet_core,fleet_service,fleet_store,events,auth,locations}.py` | `fleet/src/movera_fleet/` | ROS'suz modul; `api_v2.py` FastAPI ile yeniden yazilir (`fleet/src/movera_fleet/api/`) |
| 3 | `src/<eski>_fleet/test/*.py` (ROS'suz olanlar) | `fleet/tests/` | `test_dashboard_server.py` K4'e gore |
| 3 | `src/<eski>_fleet/config/*.yaml` | ROS kopru paketinde kalir (K6) | ROS launch'lari da okuyor; fleet/ yol ile okur |
| 3 | `src/<eski>_fleet/` (kalan: `fleet_manager.py` -> kopru, `gz_entities.py`, launch) | `src/<eski>_fleet_bridge/` (Faz 4'te `movera_fleet_bridge`) | |
| 3 | `src/<eski>_fleet/web/` (build ciktisi) | **git'ten silinir** (K4) | uretilmis dosya |
| 3 | `docs/api/openapi_v2.yaml` | `docs/api/openapi.yaml` | Faz 2'de olusturulur, eskisi tasinir |
| 4 | `src/<eski>_*` | `src/movera_*` | 10 paket, ic modul klasorleri dahil |

`git filter-repo` ile ayrilabilirlik icin kurallar: `web/`, `mobile/`, `fleet/` kendi
paket/kilit dosyasina, kendi Dockerfile'ina, kendi README'sine ve kendi CI workflow dosyasina
sahip olur; birbirlerinin dosyalarina goreli yolla (`../`) **erismez**. Ortak tek sey
`docs/api/openapi.yaml`'dir; web/ ve mobile/ bunu build sirasinda kopyalanmis/indirilmis bir
girdi olarak kullanir (repo ayrildiginda URL'den ya da paket olarak gelecek).
Simdiki `vite.config.js` build ciktisini `../src/<eski>_fleet/web` icine yaziyor; bu kaldirilir.

---

## 3. Yeniden adlandirma listesi (Faz 4)

`git grep -il <eski>` (uretilmis `web/` haric): **138 dosya**; yolunda `<eski>` gecen
**187 dosya**. Hedef: Faz 4 sonunda `grep -ri <eski>` (git gecmisi haric) bos.

### 3.1 ROS paketleri (package.xml, setup.py/cfg, CMakeLists, resource/, ic Python modulu)

| Eski | Yeni | Tur |
|---|---|---|
| <eski>_autopilot | movera_autopilot | ament_python |
| <eski>_bringup | movera_bringup | ament_cmake |
| <eski>_description | movera_description | ament_cmake |
| <eski>_extensions | movera_extensions | ament_python |
| <eski>_fleet | movera_fleet_bridge (ROS) + `fleet/` movera_fleet (Python) | K3 |
| <eski>_gazebo | movera_gazebo | ament_cmake |
| <eski>_gazebo_plugins | movera_gazebo_plugins | ament_cmake (C++) |
| <eski>_gnss | movera_gnss | ament_python |
| <eski>_navigation | movera_navigation | ament_cmake |
| <eski>_tasks | movera_tasks | ament_python |

Etkilenen referans turleri: `FindPackageShare("<eski>_*")` (11), `get_package_share_directory`
(19), `package://<eski>_description` (1), `from <eski>_x import` (cok sayida),
`setup.cfg` script_dir/install_scripts, `console_scripts` girisleri, `<exec_depend>`.

### 3.2 Dosya/kaynak adlari

* `urdf/<eski>_{base,corner_lidars,gazebo,lift,markers,materials,robot.urdf,ros2_control,sensors,wheels}.xacro` -> `movera_*.xacro`; xacro makrosu `xacro:<eski>_wheel` -> `xacro:movera_wheel`.
* `rviz/<eski>_{fleet,nav,robot}.rviz` -> `movera_*.rviz`.
* `env-hooks/<eski>_gazebo_plugins.dsv.in` -> `movera_gazebo_plugins.dsv.in`.
* Gazebo modelleri `models/<eski>_{pallet,skid,warehouse_rack}` -> `movera_*` (**uretici:** `tools/generate_world.py`, `generate_factory.py`, `generate_port.py`; `model://<eski>_*` referanslari).
* `*.world` dosyalari (uretilmis) ureticiler yeniden calistirilarak guncellenir; elle duzenlenmez.

### 3.3 Gazebo eklentileri (C++)

* Kutuphaneler: `<eski>_pallet_attacher`, `<eski>_planar_drive`, `<eski>_lift_controller` -> `movera_*`.
* Namespace + eklenti takma adi: `<eski>::{PalletAttacher,PlanarDrive,LiftController}` -> `movera::*` (xacro'daki `<plugin name=... filename=...>` ile birlikte).
* `tools/env_jazzy.sh`: `GZ_SIM_SYSTEM_PLUGIN_PATH`, `GZ_SIM_RESOURCE_PATH` yollari; `_YK_ROOT` -> `_MV_ROOT`.

### 3.4 SDF/URDF varlik adlari (davranisa dokunabilecekler)

* Malzemeler: `<eski>_{blue,dark,gray,red,yellow}` -> `movera_*`.
* Linkler/modeller: `<eski>_robot`, `<eski>_body`, `<eski>_wheel`, `<eski>_skid`, `<eski>_pallet`.
* Dunya modelleri: `<eski>_factory`, `<eski>_warehouse`, `<eski>_port`, `<eski>_warehouse_rack` ->
  `movera_*`. **Dikkat:** `fleet_manager` `expected_world_model` parametresiyle `gz model --list`
  ciktisinda bu adi ariyor (`robot_profile.port_world_name` vb.). Uretici, launch parametresi ve
  kontrol ayni committe degismeli.

### 3.5 Ortam degiskenleri ve dosya yollari

| Eski | Yeni |
|---|---|
| `<ESKI>_API_KEYS`, `<ESKI>_API_KEYS_FILE` | `MOVERA_API_KEYS`, `MOVERA_API_KEYS_FILE` |
| `<ESKI>_USERS_FILE`, `<ESKI>_NEW_PASSWORD` | `MOVERA_USERS_FILE`, `MOVERA_NEW_PASSWORD` |
| `<ESKI>_WEBHOOK_SECRET_*` (ornek) | `MOVERA_WEBHOOK_SECRET_*` |
| `~/.config/<eski>/{api_keys,users,webhooks}.yaml` | `~/.config/movera/...` |
| `~/.local/share/<eski>/fleet.db` | `~/.local/share/movera/fleet.db` |
| `/tmp/<eski>_metrics.json`, `/tmp/<eski>_bag` | `/tmp/movera_*` |

Gecis kolayligi icin eski degiskenleri bir surum boyunca uyari ile okumak mumkun, **ama** bu
`grep -ri <eski>` bos olsun hedefiyle celisir (K7).

### 3.6 Dis sozlesmeye giren adlar (ERP/entegrasyonu kirar - K8)

| Yer | Eski | Onerilen |
|---|---|---|
| Webhook basliklari | `X-<Eski>-{Event,Delivery,Timestamp,Signature}` | `X-Movera-*` |
| Olay zarfi `source` | `<eski>-fleet` | `movera-fleet` |
| Webhook User-Agent | `<eski>-fleet-webhook/1.0` | `movera-fleet-webhook/1.0` |
| MQTT `client_id` / `topic_prefix` varsayilani | `<eski>-fleet` / `<eski>` | `movera-fleet` / `movera` |
| HTTP `Server` basligi | `<eski>-fleet/2` | `movera-fleet/2` |
| `WWW-Authenticate` realm | `<eski>-fleet` | `movera-fleet` |
| Panel CSRF basligi degeri | `X-Requested-With: <eski>-panel` | `movera-panel` (sunucu sadece varligini kontrol ediyor) |
| Oturum cerezi | `<eski-kisa>_session` | `mv_session` ya da `movera_session` (oturumlar duser, yeniden giris) |
| OpenAPI `info.title` | `<Eski> Filo API v2` | `Movera Filo API v2` |

### 3.7 Metinler ve belgeler

* Panel: `index.html` `<title>`, `i18n/tr.js` + `i18n/en.js` (`app.title`, webhook yolu ipucu), `package.json` `name`.
* `README.md` (51 gecis), `docs/*.md` (AUDIT_JAZZY 38, PHASE6_ERP 20, PLAN_PIXHAWK 17, PLAN_PHASE6 14, ...).
* `setup.py` `description` alanlari, kod yorumlari, log mesajlari.
* `README`/`docs` icindeki GitHub URL'si `<repo-url>` (K9).

---

## 4. Mevcut iletisim (degismeden belgelenecek - Faz 2 girdisi)

### 4.1 REST API v2 (`fleet_manager` icinde, varsayilan `127.0.0.1:8091`, onek `/api/v2`)

Kimlik: `Authorization: Bearer <anahtar>` (ERP) **ya da** `<eski-kisa>_session` cerezi (panel, HttpOnly,
SameSite=Strict, `cookie_secure` ile Secure). Roller `erp < operator < admin`. Cerezli
degistirici isteklerde `X-Requested-With` zorunlu (yoksa `403 CSRF`). Govde siniri 64 KiB (413).
Hata bicimi: `{"error": {"code", "message", "field?", "details?"}}`. Her yanit `Cache-Control: no-store`.
CORS sadece `cors_origins` listesindeki origin'lere; expose: `Location, Idempotent-Replayed`.

| Metot | Yol | Rol |
|---|---|---|
| POST | /orders (`Idempotency-Key` destekli, 201 + `Location`) | erp |
| GET | /orders?external_ref&state&limit&after | erp |
| GET / DELETE | /orders/{id} | erp |
| GET | /orders/{id}/timeline | erp |
| GET | /robots, /stations, /pallets?location, /pallets/{id} | erp |
| POST | /pallets/{id}/relocate | operator |
| GET | /events?after_seq&limit&type | erp |
| GET | /alarms?state (varsayilan open) | operator |
| POST | /alarms/{id}/resolve | operator |
| POST | /estop | operator |
| POST | /admin/dispatch, /admin/auto | operator |
| POST | /admin/mode | admin |
| GET | /admin/outbox?status&limit | admin |
| POST | /admin/outbox/{id}/retry | admin |
| POST | /operator/orders | operator |
| GET | /analytics?hours (varsayilan 24) | erp |
| POST | /robots/{name}/goto | operator |
| POST | /sim/{kind} (`base_station` \| `environment`) | operator |
| POST | /auth/login (429 + `Retry-After: 60` kilit), /auth/logout | - (X-Requested-With zorunlu) |
| GET | /auth/me -> `{user, role, via: key\|session}` | oturum/anahtar |
| GET | /healthz (ayrica `/healthz`) | yok |

Ozel davranislar (FastAPI'de birebir korunmali): sondaki `/` kirpilir; eslesen yol + yanlis
metot -> `405` + `Allow`; bilinmeyen yol -> `404 NOT_FOUND`; gecersiz JSON -> `422 INVALID_JSON`;
isleyicide `ValueError/TypeError` -> `422 INVALID_FIELD`; diger hata -> `500 INTERNAL`;
bos POST govdesi `{}` sayilir; `X-Forwarded-For` sadece loopback'ten gelirse dikkate alinir.

`docs/api/openapi_v2.yaml` bu 25 yolu iceriyor; Faz 2'de kodla satir satir karsilastirilip
eksik/yanlis yerler (yanit semalari, hata kodlari, basliklar) duzeltilecek.

### 4.2 Panel sunucusu (`dashboard_server`, `:8080`)

Statik dosyalar + `/api/*` ve `/healthz` istekleri API v2'ye vekil (secili istek/yanit
basliklari aktarilir, ulasilamazsa `502 API_UNAVAILABLE`). Guvenlik basliklari: CSP
(`connect-src 'self' ws: wss:`), `X-Frame-Options: DENY`, `nosniff`, `no-referrer`.

### 4.3 Canli veri: rosbridge (`ws://<host>:9090`, kimliksiz, panel sadece okur)

| Konu | Tip | Hiz | Icerik |
|---|---|---|---|
| `/fleet/state` | std_msgs/String (JSON) | 2 Hz (panel 400 ms throttle) | `t, auto, stats, robots[], tasks[], stations[], locks, holds, lock_queue, events[-40:], mode, dispatch_enabled, dispatch_paused_reason, estop{}, alarms[], pallets[]` + meta (`scenario, map, zones, base_down, has_gnss, environment, dims, profile`) + `control` |
| `/<robot>/plan` | nav_msgs/Path | 1 Hz throttle | Nav2 plani (panel her 4. noktayi alir) |
| `/fleet/metrics` | String (JSON) | | movera_extensions/metrics |
| `/fleet/perception` | String (JSON) | | movera_extensions/perception |
| `/fleet/light_status` | String (JSON) | | hafif filo durum ozeti |

**Bu, "web/ ve mobile/ sadece API uzerinden konusur" kuraliyla celisiyor**: panel bugun ROS'a
dogrudan (rosbridge) baglaniyor. Cozum (K2): fleet/ bir WebSocket ucu sunar
(`/api/v2/ws`, ayni oturum/anahtar ile kimlikli) ve ayni yukleri olay olarak yayinlar.

### 4.4 Filo <-> robot ROS konulari (kopruye kalacaklar)

`/fleet/command` (abone; `create_task, cancel_task, goto, estop, dispatch, relocate,
resolve_alarm, base_station, auto, environment`), `/fleet/robot_status`, `/fleet/task_result`,
`/fleet/zone_request` (abone), `/fleet/locks` (latched), `/<robot>/agent/{task,cancel}` (String),
`/<robot>/agent/{estop,hold}` (Bool, latched), `/gnss/base_station_down` (Bool, latched),
`/environment/weather` (String, latched), Gazebo servisleri `/gz/{set_pose,create,remove}`.
`/fleet/state`'i panel disinda `autopilot_node`, `extensions/{metrics,perception,environment,fleet_api}`
de dinliyor; kopru bu konuyu ROS tarafinda **yayinlamaya devam etmeli**.

### 4.5 Olaylar (ERP)

Zarf: `{id, seq, type, spec: "1.0", occurred_at (ISO, ms), sim_t, site, source, data}`.
Turler: `order.{accepted,assigned,picked,delivered,failed,cancelled}`, `pallet.moved`,
`alarm.{raised,resolved}`. Teslim: sqlite outbox, en az bir kez, ussel geri cekilme, webhook
(HMAC-SHA256 imza, `X-<Eski>-*` basliklari) veya MQTT (`paho`, opsiyonel). Bosluk doldurma:
`GET /events?after_seq`. Dead letter -> `webhook_dead` alarmi.

### 4.6 Diger

* v1 API (`extensions/fleet_api.py`, `:8090`, kimliksiz, ROS dugumu): kapsam disi, ROS tarafinda kalir (K10).
* `tools/mock_erp.py`, `tools/gen_api_key.py`, `tools/add_user.py`: API v2 / auth dosyalarini kullanir; fleet/ ile birlikte guncellenir.

---

## 5. Backend'i FastAPI'ye tasima kapsami

### 5.1 Yapilacaklar

1. **fleet/ paketi** (`uv`, Python 3.12, `pyproject.toml`, `ruff`, `mypy`, `pytest`, `pytest-asyncio`, `coverage`).
   `fleet_core/service/store/events/auth/locations` aynen tasinir (git mv), sadece import yollari degisir.
2. **FastAPI uygulamasi** (`movera_fleet.api`): mevcut 25 yol + `/auth/*` icin router'lar.
   * Pydantic v2 modelleri giris/cikis icin; **ancak yanit govdeleri byte duzeyinde ayni kalmali**:
     su anki `fleet_service` dict donduruyor. Modeller once yanit sekline birebir uyacak sekilde
     yazilir, `response_model_exclude_none` vb. ayarlar mevcut ciktiyla testlerle karsilastirilir.
   * FastAPI'nin varsayilan hatalari (`{"detail": ...}`, 422 dogrulama ciktisi, 404/405) mevcut
     `{"error": {...}}` bicimine ceviren exception handler'lar; 405'te `Allow` basligi.
   * Kimlik: Bearer + cerez bagimliliklari (`Depends`), rol kontrolu, CSRF, login kilidi, `X-Forwarded-For` kurali.
   * CORS: Starlette CORSMiddleware mevcut davranisi birebir vermiyor olabilir (preflight cevabi,
     `Max-Age: 600`, expose listesi) -> test ile dogrulanir, gerekirse kucuk ozel middleware.
   * 64 KiB govde siniri, bos govde = `{}`, sondaki `/` kirpma, `Cache-Control: no-store`.
   * OpenAPI semasi koddan uretilir (`app.openapi()` -> `docs/api/openapi.yaml`); CI'da
     "uretilen sema ile repodaki ayni mi" kontrolu.
3. **WebSocket** (`/api/v2/ws`): `fleet.state` (2 Hz), `robot.plan`, `fleet.metrics`,
   `fleet.perception`, `fleet.light_status` ve ERP olaylari; sema `docs/api/` altinda
   (JSON Schema; istenirse AsyncAPI 3).
4. **Kopru API'si** (fleet <-> `movera_fleet_bridge`): Bolum 5.2.
5. **Depolama:** sqlite (`fleet_store`) yerinde kalir. Yanina SQLAlchemy 2 modelleri + Alembic
   (baslangic migrasyonu = mevcut sqlite sema v<N>), `DATABASE_URL` ile secim; varsayilan yine
   mevcut sqlite yolu. Bu fazda veri erisimi SQLAlchemy'ye **tasinmaz** (sadece altyapi) - K5.
6. **Sunucu:** uvicorn; `fleet` icin tek komut (`uv run movera-fleet --config ...`).
7. Panel servisi: K4.

### 5.2 ROS koprusu (`src/movera_fleet_bridge`)

`fleet_manager.py`'nin ROS yarisi bir kopru dugumune donusur:

* ROS -> fleet: `robot_status`, `task_result`, `zone_request`, `/fleet/command`, `/<robot>/plan`,
  `/fleet/metrics|perception|light_status`, **simulasyon saati**.
* fleet -> ROS: `agent/task`, `agent/cancel`, `agent/estop`, `agent/hold`, `/fleet/locks`,
  `/fleet/state` (yeniden yayin), `base_station_down`, `environment/weather`, `sim_actions`
  (Gazebo `set_pose`), dunya kontrolu (`gz model --list`).
* Tasima: kalici WebSocket (cift yonlu, dusuk gecikme) + kopru icin ayri bir API anahtari
  (`bridge` rolu ya da `operator`). Kopma durumunda: kopru yeniden baglanir, fleet tarafinda
  "robot verisi bayat" alarmi.
* `fleet_core.tick()` simdilik fleet surecinde, saat kaynagi kopruden gelen `sim_t` (K1).

### 5.3 Kapsam disi (bu projede)

* `fleet_core` algoritmalarinda degisiklik yok. Otonom koda (robot_agent, navigation, gazebo,
  tasks, gnss, autopilot) isim disinda dokunulmaz.
* v1 API (`extensions/fleet_api.py`) FastAPI'ye tasinmaz.
* Veri erisiminin SQLAlchemy'ye fiilen tasinmasi ve PostgreSQL'e gecis (sadece altyapi kurulur).

---

## 6. Riskler

| # | Risk | Etki | Onlem |
|---|---|---|---|
| R1 | Konteynerde ROS 2 / colcon / Gazebo yok, Docker daemon yok | Faz 3-4'teki `colcon build/test` ve `gui:=false` simulasyon dogrulamasi burada yapilamaz | (a) `tools/setup_ubuntu2404.sh` ile apt'den ROS Jazzy + Gazebo Harmonic kurmak (root var, ag politikasi `packages.ros.org`/`packages.osrfoundation.org`'a izin vermeli; birkac GB); (b) dogrulamayi sizin makinenizde yapmak; (c) Docker daemon olan bir ortam. **K11** |
| R2 | fleet'in ROS'tan ayrilmasi zamanlama davranisini degistirir (core saati ROS sim saati; RTF<1'de `auto_process_time`, `resume_timeout`, bayatlik esikleri) | gorev/sarj zamanlamasi kayar, sim_mission sonucu degisebilir | kopru `sim_t` gonderir, core bu saati kullanir; birim testlerde sahte saat zaten var |
| R3 | Bolge kilidi istegi (zone_request -> locks) artik ROS ici degil, ROS -> WS -> fleet -> WS -> ROS | gecikme/kopma = robotlar kilitte bekler ya da carpisma riski | WS uzerinden aninda islem (`publish_locks(force=True)` esdegeri), kopma = tum robotlara hold; 3 robotlu demoda olculecek |
| R4 | Kilit tutarliligi: bugun ROS callback'leri + HTTP thread'leri tek `threading.Lock` altinda; FastAPI async + tick dongusu | yaris kosullari | core erisimi tek bir executor thread'i / mevcut kilitle seri; async isleyiciler `run_in_threadpool` |
| R5 | Yanit formatinin birebir korunmasi (FastAPI/Pydantic varsayilanlari farkli: hata govdesi, 422, None alanlari, float/datetime serilestirme, `ensure_ascii=False`) | ERP ve panel kirilir | mevcut 141 test + kayitli (golden) yanit karsilastirma testleri, Faz 2 OpenAPI ile sozlesme testi |
| R6 | Dis sozlesme adlari (webhook basliklari, cerez adi, MQTT konusu) degisirse mevcut ERP entegrasyonlari kirilir | entegrasyon kesintisi | K8: ya bilincli kirici degisiklik (spec 2.0) ya gecis donemi |
| R7 | Panelin canli verisi rosbridge'den WS'ye geciyor | panel Faz 3'te degismeli (Faz 5'ten once) | Faz 3'te `live.js` sadece kaynak degistirir, ekranlar ayni |
| R8 | Commit'li build ciktisi (`src/<eski>_fleet/web`) | kaldirilirsa `colcon build` + launch ile panel gelmez | K4 |
| R9 | `expected_world_model`, model adlari, eklenti kutuphane adlari Faz 4'te birlikte degismezse Gazebo eklentileri yuklenmez/robot hareket etmez | simulasyon sessizce bozulur | ureticiler + xacro + CMake + env_jazzy.sh ayni committe; `gz model --list` ile dogrulama |
| R10 | Sistemde kurulu eski `install/<eski>_*` ve `~/.config/<eski>` dosyalari | eski paketler karisir, anahtarlar okunmaz | README'ye gecis notu: `rm -rf build install log`, `mv ~/.config/<eski> ~/.config/movera` |
| R11 | `grep -ri <eski>` bos hedefi: repo/klasor adi, GitHub URL'si, `docs/migration` gibi tarihsel raporlar | hedef tutmaz | K9 |
| R12 | Surumler: kutuphane surumleri ezberden yazilmayacak; Expo SDK, React, Vite, Tailwind (v4 yapilandirmasi v3'ten farkli), shadcn/ui CLI hizli degisiyor | uyumsuzluk | her fazda npm/PyPI/GitHub'dan guncel kararli surum kontrol edilir |
| R13 | `light_fleet.launch.py` (10 kinematik robot, Gazebo'suz) da fleet_manager kullaniyor | kopru bu yolu da desteklemeli | Faz 3 dogrulamasina eklenebilir |
| R14 | Mobil uygulamanin Maestro / EAS dogrulamasi bu konteynerde (emulator yok) yapilamaz | Faz 6-7'de sadece Jest + yapilandirma | Maestro senaryolari yazilir, calistirma CI/yerel |

---

## 7. Faz sirasi (ozet)

1. **Faz 1** (bu belge) - onay.
2. **Faz 2** - `docs/api/openapi.yaml` (mevcut 25 yol, birebir) + WebSocket/olay semasi (mevcut
   webhook zarfi + bugunku rosbridge yukleri). Davranis degismez.
3. **Faz 3** - `git mv` (dashboard -> web, cekirdek -> fleet), FastAPI + WS + kopru, testler,
   `fleet_demo.launch.py gui:=false` kisa kosu (R1'e bagli).
4. **Faz 4** - movera_* yeniden adlandirma, metinler, `grep -ri <eski>` bos, `sim_mission.launch.py gui:=false` basarili.
5. **Faz 5** - web/ TS + Tailwind + shadcn/ui + TanStack Query + Router + Zod, uretilmis API istemcisi.
6. **Faz 6** - mobile/ Expo (Movera, `com.movera.app`).
7. **Faz 7** - Docker, compose, devcontainer, Actions (paths filtreli), Dependabot, pre-commit, coverage >= %80, Playwright + Maestro, PR (merge yok).

---

## 8. Onay bekleyen kararlar

* **K1 - Saat kaynagi:** fleet core'un saati kopruden gelen simulasyon saati (`sim_t`) olsun,
  kopru yokken duvar saati. (Oneri: evet.)
* **K2 - Canli veri:** panelin rosbridge baglantisi kaldirilip fleet'in `/api/v2/ws` ucuna
  gecilsin (kural geregi). `rosbridge_server` ROS tarafinda (RViz/arac icin) opsiyonel kalsin mi?
  (Oneri: panel WS'ye gecer; rosbridge launch'ta varsayilan kapali argumanla kalir.)
* **K3 - ROS kopru paketi adi:** `movera_fleet_bridge` mi, yoksa `movera_fleet` adi ROS paketinde
  kalip Python backend'i `movera_fleet_server` gibi mi adlandirilsin? (Oneri: ROS paketi
  `movera_fleet_bridge`, backend Python paketi `movera_fleet`.)
* **K4 - Panelin servis edilmesi ve build ciktisi:** commit'li `src/<eski>_fleet/web/` silinsin;
  docker'da web nginx ile servis edilsin (`/api` -> fleet vekil); yerel `ros2 launch` icin
  fleet FastAPI'nin opsiyonel `--static-dir web/dist` ile paneli sunmasi. `dashboard_server.py`
  kaldirilsin mi? (Oneri: evet, kaldirilsin; guvenlik basliklari nginx/FastAPI'ye tasinsin.)
* **K5 - SQLAlchemy kapsami:** Faz 3/7'de sadece altyapi (modeller + Alembic baslangic
  migrasyonu + `DATABASE_URL`), mevcut sqlite kodu calismaya devam etsin. Uygun mu?
* **K6 - Istasyon/filo yapilandirmalari:** `stations*.yaml` ROS tarafinda da okunuyor
  (`autopilot.launch.py`, `robot_navigation.launch.py`, `port_demo.launch.py`,
  `light_fleet.launch.py`, `gnss/rtk_simulator` hepsi `<eski>_fleet` share/config'ten aliyor).
  Oneri: `stations*.yaml`, `*fleet.yaml`, `*erp_locations.yaml`, `*agent.yaml` ROS kopru paketinde
  (`movera_fleet_bridge/config`) kalir; fleet/ bunlari `--stations/--erp-locations` yoluyla okur
  (docker'da salt-okunur volume). fleet/ icine sadece ornek/test kopyasi konur. Uygun mu?
* **K7 - Eski ortam degiskenleri:** `<ESKI>_*` icin gecis donemi destegi olmasin (grep hedefi
  geregi), README'ye gecis notu yeterli mi? (Oneri: evet.)
* **K8 - Dis sozlesme adlari:** webhook basliklari `X-Movera-*`, `source: movera-fleet`, cerez
  `movera_session`, MQTT `movera` - kirici degisiklik olarak kabul edilip olay `spec` surumu
  `2.0`'a mi cekilsin? Faz 2'deki openapi.yaml bugunku (`X-<Eski>-*`) adlarla yazilip Faz 4'te mi
  guncellensin? (Oneri: evet, Faz 2 mevcut hali, Faz 4 yeni adlar.)
* **K9 - Grep hedefinin istisnalari:** GitHub repo adi `<repo-adi>`
  (yeniden adlandirmayi siz GitHub'da mi yapacaksiniz, yeni ad ne?), yerel klasor adi, ve
  `docs/migration/` gibi tarihsel raporlar (silinsin mi, metinleri mi degistirilsin?).
* **K10 - v1 API (`extensions/fleet_api.py`, :8090):** ROS tarafinda oldugu gibi kalsin mi?
  (Oneri: evet, sadece yeniden adlandirma.)
* **K11 - ROS dogrulama ortami:** bu konteynere apt ile ROS Jazzy + Gazebo Harmonic kurmayi
  deneyeyim mi (ag izni ve birkac GB disk gerekiyor), yoksa colcon/sim dogrulamasini siz mi
  yapacaksiniz?
* **K12 - Dal:** calisma `movera` dalinda (yerel). Push ederken hedef `origin/movera` mi?

---

## 9. Kararlar (2026-12-05)

Kullanici tum onerileri onayladi. K9 icin uygulanan: repo URL'si belgelerde genel ifade ile
(`git clone <repo-url> movera`) yazilir; GitHub'da repo adinin degistirilmesi repo sahibine
kalir. Tarihsel raporlar (`docs/migration/`) silinmez, metinleri Movera adiyla guncellenir.
K11: Bu konteynerde ROS deposu ag politikasi nedeniyle erisilemez; colcon/sim dogrulamasi CI
(`ros:jazzy` imaji) ve yerel makinede yapilir. K12: hedef dal `origin/movera`.

## 10. Durum

- **Faz 3 (tamam):** `dashboard/` -> `web/`; filo cekirdegi `fleet/src/movera_fleet` (FastAPI + uvicorn,
  ayni uc noktalar/govdeler, OpenAPI koddan uretilir: `uv run python -m movera_fleet.api.export`);
  `fleet_manager` -> ROS koprusu `fleet_bridge` (WebSocket `/api/v2/bridge`); panel canli veriyi
  `/api/v2/ws`'den alir, rosbridge varsayilan kapali; `dashboard_server` ve derlenmis `web/` kaldirildi;
  SQLAlchemy 2 + Alembic altyapisi (sema v2, rev 0001). Dogrulama: fleet pytest 150/150 (kapsam %87),
  ruff + mypy temiz, web vitest 35/35, panel + filo + sahte kopru ile Playwright duman testi.
  colcon build/test ve `fleet_demo gui:=false` bu ortamda yapilamadi (ROS apt depolari ag politikasi
  ile kapali); CI'daki ros isine birakildi.
- **Faz 4 (tamam):** butun `<eski>_*` ROS paketleri `movera_*` oldu (`<eski>_fleet` -> `movera_fleet_bridge`);
  ortam degiskenleri `MOVERA_*`, basliklar `X-Movera-*`, cerez `movera_session`, sunucu `movera-fleet/2`,
  MQTT oneki `movera`, API anahtar oneki `mv_`, yapilandirma `~/.config/movera`, veri `~/.local/share/movera`.
  Dunyalar/modeller/haritalar ureticilerle yeniden uretildi (ciktilar ad degisikligi disinda birebir ayni).
  `git grep -i` eski ad icin bos (bu plan `<eski>` yer tutucusu kullanir). Dogrulama: fleet pytest 150/150,
  web vitest 35/35, ROS'suz src testleri (autopilot 4, extensions 8, gnss 5, tasks 13) gecti, paket adlari ve
  launch/xacro paket referanslari tutarli. colcon build/test ve `sim_mission.launch.py gui:=false` CI'ya kaldi.
  Not: docs/images altindaki ekran goruntuleri eski adi gorsel olarak icerir; simulasyonla yeniden cekilmeli.
- **Faz 5 (tamam):** `web/` TypeScript (strict) + Vite 8 + Tailwind CSS 4 + shadcn/ui tarzi bilesenler (Radix
  Dialog/Slot, cva) + TanStack Query 5 + TanStack Router (hash) + Zod 4. API istemcisi orval ile
  `docs/api/openapi.yaml`'dan uretilir (`npm run gen:api`, `src/api/generated/`; TanStack Query hook'lari +
  Zod semalari, ortak `apiFetch` mutator'u). Backend'e kararli `operationId`'ler eklendi (OpenAPI yeniden
  uretildi). Canli WS mesajlari `zod/mini` ile dogrulanir. Butun ekranlar korundu (genel bakis, siparisler +
  detay, alarmlar + kurtarma sihirbazi, robotlar, envanter, entegrasyon, analitik). TS 7 yerine TS 6.0
  secildi (typescript-eslint ve kod uretecleri TS 7'yi henuz desteklemiyor). Dogrulama: tsc + eslint temiz,
  vitest 41/41, Playwright e2e 4/4 (gercek filo backend'i, `e2e/fixtures/fleet.yaml`).
- **Faz 6 (tamam):** `mobile/` Expo SDK 58 uygulamasi (ad Movera, `com.movera.app`): Expo Router (sekmeler +
  `Stack.Protected` oturum korumasi), TanStack Query, Zustand (ayarlar AsyncStorage, API anahtari
  expo-secure-store), NativeWind 4 (Tailwind 3.4; NativeWind 5 henuz RC), web ile ayni OpenAPI'den orval
  istemcisi. Ekranlar: giris, robot listesi (canli WS), siparis olusturma, alarmlar, ayarlar (backend adresi).
  Jest (jest-expo) + RNTL 22/22 (kapsam satir %85), Maestro akislari (`.maestro/`), `eas.json`.
  Surumler `expo install` (cevrimdisi, SDK'nin bundledNativeModules tablosu) ile SDK'ya uyumlu secildi
  (api.expo.dev ag politikasi ile kapali). Dogrulama: tsc + eslint temiz, `expo export` Android (Hermes) ve
  web paketleri derlendi, web paketi gercek filo backend'ine karsi Playwright ile uctan uca denendi (giris
  ekrani, backend ayari, canli robotlar, siparis, alarmlar, ayarlar, kalicilik). Maestro emulator gerektirdigi
  icin bu ortamda calistirilamadi.
- **Faz 7 (tamam, CI'da dogrulanacak kisimlar var):** cok asamali Dockerfile'lar (fleet: uv + python slim,
  root olmayan, healthcheck; web: node derleme + nginx-unprivileged, /api ve WS vekili; ros: ros:jazzy-ros-base,
  rosdep + colcon, root olmayan, healthcheck, `external_fleet:=true` ile ayri filo konteynerine baglanir),
  `compose.yaml` (tek komut, basliksiz), `.devcontainer/`, GitHub Actions (yol filtreli fleet/web/mobile/ros
  isleri, GHCR, elle `sim-smoke`), Dependabot, pre-commit. Kapsam: fleet %86.8 (esik %80), mobil satir %85.
  Test senaryolari: web Playwright (4), mobil Maestro (5 akis). Bu ortamda dogrulanamayanlar: Docker
  derlemeleri ve compose (Docker daemon yok; fleet imaj adimlari ve entrypoint elle taklit edilerek denendi),
  colcon/ROS testleri ve simulasyon (ROS apt depolari kapali), Maestro (emulator yok). docs/images ekran
  goruntuleri eski adi icerir; simulasyonla yeniden cekilmeli.
