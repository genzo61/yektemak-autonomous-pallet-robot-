# Movera mobil

Operatörler için Expo uygulaması (`com.movera.app`). Filo backend'ine (`fleet/`) yalnızca REST API v2 ve
canlı WebSocket (`/api/v2/ws`) üzerinden bağlanır; ROS'a ya da `web/`'e bağımlılığı yoktur.

**Ekranlar:** giriş, robot listesi (canlı durum), yeni taşıma siparişi, açık alarmlar (çözme), ayarlar
(backend adresi, isteğe bağlı API anahtarı, çıkış).

**Yığın:** Expo SDK 58 (React Native 0.88, React 19.3), Expo Router (dosya tabanlı, `Stack.Protected` ile
oturum koruması), TanStack Query 5, Zustand 5 (ayarlar AsyncStorage'da kalıcı, API anahtarı
expo-secure-store'da), NativeWind 4 (Tailwind CSS 3.4, NativeWind 4'ün desteklediği sürüm), Zod 4.
API istemcisi web ile aynı sözleşmeden (`../docs/api/openapi.yaml`) orval ile üretilir.

## Geliştirme

```bash
npm ci
npm start            # Expo geliştirme sunucusu (Expo Go ya da development build)
npm run typecheck
npm run lint
npm test             # Jest (jest-expo) + React Native Testing Library
npm run gen:api      # src/api/generated yeniden üretilir (elle düzenlemeyin)
```

Backend adresi uygulamada **Ayarlar**'dan (girişte "Backend: …" düğmesi) değiştirilir. Varsayılan:
`EXPO_PUBLIC_API_URL`, yoksa `http://127.0.0.1:8091`. Android emülatöründen ana makine `10.0.2.2`'dir.
Telefonla denemek için backend'i ağdan erişilebilir başlatın (`--host 0.0.0.0`).

### Kimlik

* **Kullanıcı adı/parola:** `/api/v2/auth/login`; oturum çerezi React Native'in yerel çerez deposunda tutulur
  (fetch ve WebSocket aynı depoyu kullanır).
* **API anahtarı (isteğe bağlı):** Ayarlar'da girilirse istekler `Authorization: Bearer` ile, canlı akış
  `?access_token=` ile yapılır ve oturum açmaya gerek kalmaz. Web derlemesinde (geliştirme/demo) farklı kökenden
  çerez CORS ile taşınmadığı için API anahtarı gerekir.

## Uçtan uca testler (Maestro)

`.maestro/` altındaki akışlar giriş, robot listesi, sipariş, alarm ve ayarlar/çıkış senaryolarını dener.
Emülatörde uygulama kurulu ve backend çalışıyorken:

```bash
(cd ../web && npm run build && uv run --project ../fleet movera-fleet --config e2e/fixtures/fleet.yaml --host 0.0.0.0)
maestro test .maestro                    # varsayılan backend: http://10.0.2.2:18091
maestro test -e BACKEND_URL=http://192.168.1.10:18091 .maestro
```

## Derleme (EAS)

`eas.json` profilleri: `development` (development client), `preview` (dahili dağıtım, Android APK),
`e2e` (Maestro için; iOS simülatör derlemesi), `production` (otomatik sürüm artırma).

```bash
npx eas-cli build --profile preview --platform android
```

EAS hesabı ve proje kimliği (`eas init`) bu depoda tanımlı değildir; ilk derlemede oluşturulur.
