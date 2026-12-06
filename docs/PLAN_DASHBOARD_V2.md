# Operatör paneli v2 — PLAN

> Dal: `dashboard-v2` (`erp-integration` üzerinden). Durum: **uygulandı** (onay: 2026-11-21; 3 soru önerilen yönde cevaplandı).
> Hedef: endüstriyel kontrol odası ekranı ve saha tableti için profesyonel, hızlı, okunaklı panel.
> Faz 6'nın verilerini (siparişler, alarmlar, palet defteri, e-stop, atama durumu) kullanır.

## 1. Bugünkü panel ve sorunları

`dashboard/src` içinde 5 dosya var: `App.jsx` (255 satır), `FactoryMap.jsx`, `ros.js`, `labels.js`, `styles.css`. Derlenmiş paket 221 KB JS + 10 KB CSS.

| Sorun | Sonucu |
|---|---|
| Tek ekran, her şey yan yana | 10 robot, alarmlar ve sipariş tablosu bu ekrana sığmıyor |
| Bütün komutlar kimliksiz rosbridge `/fleet/command` üzerinden | Ağdaki herkes e-stop verebilir veya görev açabilir; rol yok |
| Faz 6 verileri görünmüyor | Alarm, robottaki palet, dispatch duraklatma, ERP siparişi, webhook sağlığı panelde yok |
| Bayat veri uyarısı yok | Bağlantı kopunca ekran son durumu "canlı" gibi göstermeye devam ediyor |
| Renk tek başına anlam taşıyor, dokunmatik hedefler küçük | Kontrol odasında okunması zor, tablette kullanılamıyor |
| Sadece Türkçe, sabit metinler | İngilizce seçeneği yok |

**Korunacak yetenekler** (eski panelde olan her şey):
- Fabrika ve liman haritası; bölge kilitleri, trafik beklemesi (sarı halka), Nav2 rotaları
- Robot kartları: batarya, durum, adım, RTK rozeti, Pixhawk modu/arm/EKF, kamera etiketi
- Haritadan istasyon seçerek görev oluşturma, robot seçimi
- Otomatik üretim anahtarı, genel ve robot bazlı acil durdurma, şarja gönderme
- RTK baz istasyonu anahtarı, hava/test engeli/aktör kontrolleri (liman)
- Operasyon metrikleri ve 10 robot politikası özeti, olay akışı

## 2. Kimlik doğrulama yaklaşımı (gerekçeli)

**Seçim: oturum çerezi.**
- **Giriş:** Operatör, filo yöneticisinde kullanıcı adı ve parolayla giriş yapar.
- **Oturum:** Sunucu kısa ömürlü bir oturum açar ve HttpOnly, SameSite=Strict bir çerez döner.
- **Aynı köken:** Panel ile API aynı kökenden sunulur. `dashboard_server` (:8080) statik dosyaları sunar ve `/api/` isteklerini 127.0.0.1:8091'e (API v2) proxy'ler.

| Seçenek | Değerlendirme |
|---|---|
| API anahtarını tarayıcıya yazdırmak (localStorage) | **Reddedildi.** Anahtar uzun ömürlüdür. Herhangi bir XSS ile çalınır, tarayıcı geçmişinde ve ekranda kalır. |
| Kısa ömürlü token, JS bellekte + sessionStorage | Kabul edilebilir, ama token yine JS'den okunabilir |
| **HttpOnly çerezde kısa ömürlü oturum, aynı köken (seçilen)** | JS çereze erişemez, böylece XSS ile çalınamaz. SameSite=Strict + mutasyonlarda zorunlu `X-Requested-With` başlığı CSRF'yi kapatır. Aynı köken olduğu için CORS gerekmez. Kullanıcı adresi değişmez: http://localhost:8080 |

**Ayrıntılar:**
- **Kullanıcılar:** `~/.config/movera/users.yaml` dosyasında tutulur (git dışı). Parolalar PBKDF2-SHA256 ile saklanır (stdlib `hashlib.pbkdf2_hmac`, 200 000 tur, kullanıcı başına salt). Kullanıcı eklemek için `tools/add_user.py <ad> <rol>` kullanılır.
- **Roller:** Mevcut `erp < operator < admin` hiyerarşisi kullanılır. Panel kullanıcısı çoğunlukla `operator` ya da `admin` olur; `erp` rolü panelde siparişleri görür ve oluşturabilir, ama operasyon butonları görünmez.
- **Oturum ömrü:** Oturum sqlite'ta tutulur (yeni migration v2, `sessions` tablosu). Sunucu token'ın kendisini değil SHA-256 özetini saklar. Mutlak süre 12 saat, hareketsizlik süresi 30 dk. `POST /api/v2/auth/logout` oturumu siler. Filo yeniden başlarsa oturumlar korunur.
- **Kaba kuvvet koruması:** Aynı IP'den dakikada 5 başarısız denemeden sonra 60 sn bekleme.
- **API anahtarları:** ERP için Bearer API anahtarı aynen çalışmaya devam eder. Sunucu her isteği iki yoldan doğrulayabilir: API anahtarı ya da oturum çerezi.
- **rosbridge** kimliksizdir. Panel ondan **sadece okur** (canlı `/fleet/state` ve Nav2 rotaları). Bütün komutlar API v2 üzerinden, oturum ve rol kontrolüyle gider. Üretimde `rosbridge_address:=127.0.0.1` önerilir (bkz. Risk R1).

## 3. Veri kaynakları

| Veri | Kaynak | Sıklık |
|---|---|---|
| Robotlar, istasyonlar, kilitler, beklemeler, olaylar, alarmlar, paletler, mod, dispatch, e-stop | rosbridge `/fleet/state` (Faz 6'da alanlar eklendi) | 2 Hz |
| Nav2 rotaları | rosbridge `/<robot>/plan` | 1 Hz |
| Metrikler, kamera etiketleri, 10 robot politikası | rosbridge `/fleet/metrics`, `/fleet/perception`, `/fleet/light_status` | 1–2 Hz |
| Sipariş listesi (filtre, sayfalama), sipariş detayı | `GET /api/v2/orders`, `GET /api/v2/orders/{id}` | İstek üzerine + 5 sn yenileme |
| Sipariş zaman çizelgesi | **yeni** `GET /api/v2/orders/{id}/timeline` (o siparişin olayları) | İstek üzerine |
| Alarm geçmişi | `GET /api/v2/alarms?state=all` | İstek üzerine |
| Webhook outbox, dead olaylar | `GET /api/v2/admin/outbox` | 10 sn (admin) |
| Analitik | **yeni** `GET /api/v2/analytics?hours=24` (saatlik verim, kullanım, ortalama süre, hata kodları) | 30 sn |
| Bütün aksiyonlar | API v2 (aşağıda) | — |

**Eksik API uçları** (bu dalda eklenecek; hepsi rol kontrollü ve testli):

| Uç | Rol | Neden |
|---|---|---|
| `POST /api/v2/auth/login`, `POST /auth/logout`, `GET /auth/me` | — / oturum | Panel girişi |
| `POST /api/v2/operator/orders` | operator+ | Elle sipariş. `external_ref` otomatik `OP-<tarih>-<n>`, kaynak `operator` olarak işaretlenir |
| `POST /api/v2/robots/{name}/goto` | operator+ | "Şarja gönder" ve istasyona gönder |
| `POST /api/v2/sim/base_station`, `POST /api/v2/sim/environment` | operator+ | RTK baz istasyonu ve hava/engel/aktör (sadece simülasyon senaryosunda açık) |
| `GET /api/v2/orders/{id}/timeline` | erp+ | Kabul → atandı → alındı → teslim zaman çizelgesi |
| `GET /api/v2/analytics` | erp+ | Analitik ekranı |
| `POST /api/v2/admin/auto` rolü | **karar gerekli** | Bugün admin. Eski panelde herkes açıp kapatabiliyordu. Önerim: operator+ (operasyonel bir anahtar). |

## 4. Ekranlar ve wireframe açıklamaları

Ortak kabuk:

```
┌──────┬────────────────────────────────────────────────────────────────────┐
│ LOGO │ FAC01 · Fabrika   ● Canlı (0.4 sn)   Mod: ERP   [ op-test ▾ ]  [■ ACİL DURDUR] │
├──────┼────────────────────────────────────────────────────────────────────┤
│ ◉ Genel │ ▓▓ ACİL DURDURMA AKTİF: robot1 · [Kaldır]                (kırmızı bant)  │
│ ☰ Sipariş│ ▒▒ Görev atama duraklatıldı (yeniden başlatma) · [Atamayı başlat] (amber)│
│ ⚠ Alarm 2│                                                                     │
│ ⛟ Robot  │                     EKRAN İÇERİĞİ                                   │
│ ▦ Envanter│                                                                    │
│ ⇄ Entegr.│                                                                     │
│ 📈 Analitik│                                                                    │
└──────┴────────────────────────────────────────────────────────────────────┘
Tablet (< 1024 px): sol menü alt sekme çubuğuna dönüşür; ACİL DURDUR her zaman sağ üstte.
```

**Üst çubuk ve bantlar:**
- **Bağlantı durumu:** Son güncelleme zamanı ve renkli nokta + ikon + metin: "Canlı", "Gecikmeli 4 sn", "Bağlantı yok, veri bayat (son: 14:02:11)". Veri 3 sn'den eskiyse bütün ekranda gri bir "bayat veri" katmanı gösterilir ve aksiyon butonları pasifleşir.
- **E-stop bandı:** Bir e-stop aktifken her ekranın üstünde görünür.
- **Dispatch bandı:** Atama duraklatıldıysa (sebebiyle: yeniden başlatma ya da operatör) amber bant ve "Atamayı başlat" butonu görünür. Buton operator+ rolüne gösterilir.

**GENEL ACİL STOP butonu:**
- Her ekranda görünür, en az 56 px yüksekliğinde ve kırmızıdır.
- **Durdurma:** Tıklayınca onay penceresi açılır ("Bütün filo duracak"), varsayılan odak "Vazgeç" butonundadır. Tablette yanlışlıkla basmaya karşı "basılı tut 1 sn" de seçilebilir.
- **Kaldırma:** E-stop'u kaldırmak her zaman açık bir onay ister.

### 4.1 Genel bakış
- **KPI şeridi:** Aktif sipariş, saatlik palet (son 60 dk), filo kullanım oranı (görevdeki robot / çevrimiçi robot), açık alarm sayısı (seviyeye göre ikonlu).
- **Canlı harita (fabrika ve liman):**
  - Robot ikonu yön oku taşır. Durum hem renkle hem simgeyle gösterilir: görevde ▶, boşta ●, şarjda ⚡, e-stop ■, hata/çevrimdışı ✕. Yüklü robotun etrafında palet kutusu çizilir.
  - Bölge kilitleri "Robot 2 çalışıyor" etiketiyle, trafik beklemeleri sarı kesikli halka ve "yol veriyor" etiketiyle görünür.
  - Nav2 rotası, istasyonlar (palet / boş / rezerve) ve robottaki paletler de haritada gösterilir.
  - Yakınlaştırma/kaydırma (tekerlek, sıkıştırma) ve "sığdır" butonu vardır.
- **Robot detayı:** Robot seçilince sağ panelde (tablette alttan açılan çekmecede) gösterilir: batarya, adım, görev, yük, RTK, Pixhawk, e-stop ve şarja gönder butonları.
- **Altta:** Son 10 olay ve otomatik üretim anahtarı (rol izin veriyorsa).

### 4.2 Siparişler
- **Tablo:** ID, external_ref, durum (rozet: ikon + metin), öncelik, kaynak (ERP/operatör/otomatik), robot, alma → bırakma (istasyon + ERP kodu), teslim saati (geçmişse uyarı ikonu), oluşturma zamanı.
- **Filtreler:** Durum (çoklu), kaynak, robot, external_ref arama. Sayfalama (`after`), 5 sn otomatik yenileme.
- **Sipariş detayı:** Sağ panelde açılır. Zaman çizelgesi "kabul edildi → atandı → alındı → teslim edildi" adımlarını zaman damgası ve süreyle gösterir; başarısız ya da iptal ise `failure_code` açıklamasıyla. Palet bilgisi (SKU, lot, ağırlık) ve metadata da burada.
- **İptal:** Sıradaki ya da çalışan siparişte "İptal et" butonu onay penceresi açar. Çalışan siparişte uyarı verilir: "Robot güvenli noktada duracak; palet robottaysa kurtarma gerekecek."
- **Elle sipariş:** Formda alma ve bırakma istasyonu (listeden ya da haritadan), öncelik, teslim saati ve robot seçilir. Dolu/boş/rezerve istasyonlar listede ayırt edilir. API'den gelen kodlu ret, ilgili alanın altında gösterilir.

### 4.3 Alarm merkezi
- **Liste:** Açık alarmlar seviyeye göre sıralanır (hata/uyarı; ikon + renk + metin). Her alarmda tür, robot, palet, sipariş ve süre ("12 dk önce") görünür.
- **Aksiyonlar:** "Onayla/çöz" (açıklama alanıyla). `pallet_recovery` için **palet kurtarma sihirbazı** açılır:
  1. **Durum:** Palet şu robotta, robot şu an yüklü mü bildiriyor? Yüklüyse "önce paleti indirin" uyarısı gösterilir.
  2. **Hedef seçimi:** Paleti koyduğun istasyonu seçersin; sadece boş ve rezerve olmayanlar gösterilir, haritada vurgulanır.
  3. **Onay:** Özet + not alanı ile `relocate` çağrılır. Alarm kendiliğinden çözülür.
- **Geçmiş:** Çözülmüş alarmlar sekmesinde kim, ne zaman ve hangi açıklamayla çözdüğü görünür.

### 4.4 Robotlar
- **Kart ızgarası:** 10 robota uygun, kompakt/geniş görünüm seçilebilir.
- **Kart içeriği:** Batarya (yüzde + çubuk + düşük batarya ikonu), durum, adım, görev, yük, tamamlanan görev sayısı. Ayrıca GNSS/RTK (mod, ±hata, uydu, bölge), Pixhawk (mod, arm, EKF, konum hatası), profil ve `payload_kg`, son görülme zamanı.
- **Robot bazlı aksiyonlar:** E-stop (onaylı), şarja gönder, istasyona gönder. 10 robot politikası etiketleri de kartta görünür (aktif/yedek/şarj sırası).

### 4.5 Envanter
- **İstasyon tablosu:** Ad, ERP kodu, bölge, palet, rezerve eden sipariş.
- **Palet tablosu:** ID, SKU, lot, ağırlık, konum (istasyon + ERP kodu / robot / bilinmiyor), son hareket zamanı.
- **Robottaki paletler:** Ayrı bir bölümde, kurtarma kısayoluyla gösterilir.
- **Arama ve CSV indirme** (tarayıcıda üretilir).

### 4.6 Entegrasyon sağlığı (admin)
- **API sağlığı:** `/healthz`, sürüm ve DB durumu.
- **Webhook aboneleri:** Bekleyen, dead, son gönderilen seq ve son hata.
- **Dead olay listesi:** Tek tıkla yeniden gönderme (retry).
- **Son olaylar:** Tip filtresiyle `GET /events` akışı.
- **Çalışma modu:** manual/auto/erp. Değiştirmek admin rolü ister, onay penceresi açılır.

### 4.7 Analitik
- **Grafikler:** Saatlik verim (son 24 saat, sütun), robot başına kullanım oranı (yatay çubuk), ortalama görev süresi ve dağılımı, hata kodu dağılımı (çubuk). Hepsi kütüphanesiz, elle yazılmış SVG ile çizilir.
- **Veri tablosu:** Her grafiğin yanında görünür (erişilebilirlik ve kopyalama için).

## 5. Bileşen yapısı

```
dashboard/src/
├── main.jsx, App.jsx            kabuk + yönlendirme
├── app/
│   ├── router.js                hash router (~40 satır, kütüphanesiz)
│   ├── auth.jsx                 AuthProvider, useAuth(), <Can role="operator">
│   ├── api.js                   fetch sarmalayıcı (çerez, X-Requested-With, hata kodları)
│   ├── live.js                  useLive(): rosbridge okuma + bayatlık ölçümü
│   ├── i18n.js                  t(), dil seçimi (tr varsayılan, en)
│   └── theme.js                 koyu/açık tema (localStorage tercih)
├── i18n/tr.js, i18n/en.js       bütün metinler (labels.js buraya taşınır)
├── components/                  Button, ConfirmDialog, HoldButton, Badge(StatusBadge),
│                                Drawer, Table, Tabs, KpiTile, Icon (inline SVG set),
│                                StaleOverlay, Banner, EmptyState, Toast
├── shell/                       TopBar, NavRail, EstopButton, EstopBanner, DispatchBanner
├── map/                         FleetMap (zoom/pan), RobotGlyph, StationGlyph, ZoneLayer
├── screens/
│   ├── Overview.jsx  Orders.jsx  OrderDetail.jsx  NewOrder.jsx
│   ├── Alarms.jsx  RecoveryWizard.jsx  Robots.jsx  Inventory.jsx
│   ├── Integration.jsx  Analytics.jsx  Login.jsx
├── charts/                      Bars.jsx, HBars.jsx (SVG)
└── styles/                      tokens.css (renk/boşluk/tipografi değişkenleri),
                                 base.css, components.css, screens.css
```

**Tasarım dili:**
- **Renk ve tema:** Renkler CSS değişkenleriyle tanımlanır. Koyu tema varsayılandır (kontrol odası, düşük göz yorgunluğu), açık tema seçilebilir.
- **Durum renkleri:** Durumlar sabit renklere bağlıdır (görevde mavi, boşta gri, şarj cyan, uyarı amber, hata kırmızı) ve hep ikon + metinle birlikte kullanılır.
- **Yazı tipi:** Sistem yazı tipi yığını kullanılır; fabrikada internet olmayabileceği için harici font yüklenmez. Rakamlar `tabular-nums`.
- **Dokunmatik:** Hedefler en az 44 × 44 px; tablet kırılımı 1024 px.
- **Erişilebilirlik:** Klavye ile tam gezinme ve görünür odak halkası. Diyaloglarda odak tuzağı ve Esc. Kontrast en az AA (4.5:1).

## 6. Kütüphaneler ve paket boyutu

- **Yeni çalışma zamanı bağımlılığı yok.** React 18 ve roslib 1.4 yeterli.
  - Yönlendirme, i18n, grafik ve ikon için react-router, i18next, recharts veya bir ikon kütüphanesi eklenmez; ihtiyaçlar küçük olduğu için bunlar birkaç yüz satırlık yerel modüllerle karşılanır.
  - Bu kütüphaneler pakete toplam 150–400 KB ekleyebilirdi; yerel modüller tahminen 10–20 KB tutar.
- **Geliştirme bağımlılıkları** sadece testler için eklenir: `vitest`, `@testing-library/react`, `@testing-library/user-event`, `jsdom` (sabit sürümler).
- **Hedef:** Derlenmiş JS ≤ 300 KB (bugün 221 KB), CSS ≤ 30 KB. Her adımın sonunda `npm run build` çıktısındaki boyutlar raporlanır.

## 7. Uygulama sırası (dal `dashboard-v2`, her adım ayrı commit)

| Adım | İş | Testler |
|---|---|---|
| 0 | Bu plan | — |
| 1 | Backend: `users.yaml` + PBKDF2, `sessions` (migration v2), login/logout/me, API'de çerez ile kimlik + CSRF başlığı, kaba kuvvet sınırı, `tools/add_user.py` | pytest: giriş, yanlış parola, süre dolması, hareketsizlik, çıkış, CSRF, rol, kaba kuvvet |
| 2 | Backend: operator/orders, robots/goto, sim uçları, orders/timeline, analytics; `/fleet/state`'e gerekenler | pytest: her uç + rol matrisi |
| 3 | `dashboard_server`: `/api/` proxy, güvenlik başlıkları (CSP, X-Frame-Options, nosniff), SPA dosyaları | pytest (ROS'suz işleyici) |
| 4 | Panel temeli: tokenlar/temalar, i18n, router, api/auth/live, kabuk, bantlar, ACİL DURDUR, giriş ekranı; Vitest kurulumu | vitest: e-stop onayı, rol gizleme, bayat veri |
| 5 | Genel bakış (harita yeniden yazımı, KPI) + Robotlar | vitest: KPI hesapları, robot kartı |
| 6 | Siparişler + detay/zaman çizelgesi + elle sipariş + iptal akışı | vitest: iptal akışı, kodlu hata gösterimi |
| 7 | Alarm merkezi + kurtarma sihirbazı + Envanter | vitest: sihirbaz adımları |
| 8 | Entegrasyon sağlığı + Analitik | vitest: grafik veri dönüşümü |
| 9 | Erişilebilirlik ve son rötuş; paket boyutu raporu; ekran görüntüleri (başsız Chrome, `docs/images/panel_v2_*.png`); README; PR `dashboard-v2 → erp-integration` (**push öncesi onay**) | tümü + `light_fleet` ile canlı kontrol |

Her adım sonunda: pytest (bütün paketler) + vitest + `npm run build` + `colcon build --packages-select movera_fleet_bridge`.

## 8. Riskler

- **R1 rosbridge kimliksiz:**
  - Panel artık komut göndermiyor, ama rosbridge açık kaldıkça başkaları gönderebilir.
  - Öneri: üretimde `rosbridge_address:=127.0.0.1`. Ancak bu durumda tarayıcı da rosbridge'e uzaktan bağlanamaz.
  - Kalıcı çözüm (sonraki adım): canlı durumu API v2 üzerinden Server-Sent Events (`GET /api/v2/stream`) ile oturum kontrollü yayınlamak ve rosbridge'i panelden tamamen çıkarmak. Bu planda opsiyonel adım 10 olarak duruyor.
- **R2 Aynı kökenin bozulması:** Panel 5173 portunda (`npm run dev`) geliştirilirken Vite proxy'si `/api` isteklerini 8091'e yönlendirir; ayar `vite.config.js`'e eklenecek.
- **R3 Harita performansı (10 robot, 2 Hz):** SVG katmanları `React.memo` ile ayrılır; robotlar tek bir `<g>` içinde, transform ile güncellenir.
- **R4 Oturum ve tarayıcı yenileme:** HttpOnly çerez yenilemede korunur. Filo yeniden başlarsa oturum sqlite'ta durduğu için kullanıcı çıkış yapmak zorunda kalmaz.
- **R5 Eski panel:** Yeni panel aynı adreste eskisinin yerini alır. Geri dönüş gerekirse eski derleme `git` geçmişinden alınabilir; ayrıca bir "klasik görünüm" tutulmaz.

## 9. Kabul kriterleri

1. Yedi ekranın hepsi çalışıyor ve eski panelin bütün yetenekleri yeni panelde mevcut.
2. GENEL ACİL STOP her ekranda görünür ve onay ister. E-stop aktifken bant bütün ekranlarda görünür.
3. Atama duraklatıldığında bant görünür ve operatör onay butonu çalışır (yeniden başlatma testiyle doğrulanır).
4. Rol bazlı görünüm: erp kullanıcısı operasyon butonlarını görmez; operator yönetim ekranlarını görmez; yetkisiz API çağrısı 403 alır.
5. Bağlantı kesilince en geç 3 sn içinde "bayat veri" uyarısı çıkar, son güncelleme zamanı görünür ve aksiyonlar pasifleşir.
6. Türkçe varsayılan, İngilizce seçilebilir; arayüzde çevrilmemiş metin kalmaz.
7. Koyu tema varsayılan, açık tema seçilebilir; durumlar ikon + metin + renkle anlatılır. Dokunmatik hedefler ≥ 44 px.
8. Tarayıcıda API anahtarı ya da token saklanmaz (localStorage/sessionStorage boş, oturum HttpOnly çerezde).
9. Vitest: e-stop onayı, rol gizleme, bayat veri uyarısı ve iptal akışı testleri geçiyor. pytest'teki bütün testler geçiyor.
10. Derlenmiş paket ≤ 300 KB JS, ≤ 30 KB CSS. Boyut raporu ve ekran görüntüleri `docs/images/` altında.

## 10. Onay için sorular

1. `POST /admin/auto` (otomatik üretim anahtarı) panelde **operator** rolüne açılsın mı? Önerim: evet.
2. Panel kullanıcıları `~/.config/movera/users.yaml` + `tools/add_user.py` ile yönetilsin mi? Panelden kullanıcı yönetimi bu fazda yok.
3. Canlı veri için SSE (R1, adım 10) bu fazda yapılsın mı, yoksa sonraya mı kalsın? Önerim: sonraya; önce ekranlar.

## Uygulama notları

- **Onaylanan kararlar:** `/admin/auto` operator+; kullanıcılar `users.yaml` + `tools/add_user.py`; SSE sonraya bırakıldı.
- **Paket boyutu** (`npm run build`):
  - İlk açılış: ana parça 210 KB (gzip 68 KB) + girişten sonra yüklenen roslib 62 KB (gzip 19 KB).
  - Ekranlar ayrı parçalar halinde 1–9 KB arası.
  - Bütün JS toplamı 306 KB (hedef 300 KB, 6 KB aşıldı). Aşım, giriş öncesinde yüklenmeyen roslib'den geliyor.
  - CSS 21 KB.
- **Testler:**
  - Vitest 35 test: e-stop onayı, rol gizleme, bayat veri, iptal akışı, kurtarma sihirbazı, KPI, i18n anahtar eşitliği, grafik dönüşümleri.
  - pytest'e 30 test eklendi: giriş/oturum 11, panel uçları 6, dashboard_server 3 + diğerleri. Toplam 171.
- **Canlı kontrol** `light_fleet` ile yapıldı. Proxy üzerinden giriş, sipariş, iptal ve kurtarma alarmı çalıştı. Ekran görüntüleri başsız Chrome ile alındı: `docs/images/panel_v2_*.png`.
- **Hafif filo:** `light_fleet.launch` artık port_large ölçülerini ve kapasitesini filo yöneticisine veriyor (harita ölçeği ve `payload_kg`).
- **Bilinen sınırlamalar:**
  - Filonun olay metinleri (`/fleet/state` events) sunucudan Türkçe gelir; İngilizce arayüzde de Türkçe görünür.
  - Liman bölge etiketleri üretilmiş istasyon dosyasından gelir.
