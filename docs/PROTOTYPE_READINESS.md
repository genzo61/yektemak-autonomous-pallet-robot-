# İlk fiziksel prototipe hazırlık

Bu belge, MOVERA Cart modelindeki sayıların ne olduğunu ve ilk fiziksel prototipten önce neyin
ölçülmesi gerektiğini listeler. **Buradaki hiçbir sayı kanıtlanmış taşıma kapasitesi değildir.**
Depoda gerçek donanım ölçümü yok; kütle, kapasite ve PID değerlerine bu çalışmada dokunulmadı.

## 1. Üç farklı yük değeri

| Değer | Kaynak | Ne anlama geliyor | Ne anlama gelmiyor |
|---|---|---|---|
| **3000 kg** | `movera_cart.yaml: payload_kg` | Piyasadaki ~3 t sınıfına bakılarak konmuş mühendislik **hedefi** | Test edilmiş kapasite |
| **1000 kg** | `movera_cart.yaml: lift.design_load` | Simülasyondaki lift PID kazançlarının hesaplandığı yük | Mekanik lift tasarım yükü |
| **620 kg** | `models/movera_cart_stand/model.sdf` | Simülasyonda gerçekten kaldırılıp taşınan sehpa + yük | Üst sınır |

Yani uçtan uca davranış yalnız **620 kg** ile, o da simülasyonda görüldü.

### Nerede kullanılıyorlar

* `payload_kg = 3000`: filo backend'i siparişteki `weight_kg` bu değeri aşarsa siparişi reddeder. Aynı
  değer lift kuvvet sınırının (`effort`) hesabında da var. Sonuç: **filo bugün 3000 kg'lık siparişi
  kabul eder.** Prototipte bu alan, ölçülmüş ve onaylanmış çalışma yüküne indirilmelidir.
* `design_load = 1000`: yalnız `movera_cart.urdf.xacro` içindeki `kp`, `kd`.
* `620`: yalnız simülasyon modeli. Palet robotunun (`small`, 500 kg hedef) simüle yükü 55 kg'dır.

### Tutarlılık hesabı (kapalı form, simülasyon sonucu değil)

Lift: `kp = 1080 × 20² = 432 000 N/m`, `kd = 30 240 N·s/m`, kuvvet sınırı 45 000 N, tabla 80 kg.

| Yük | Statik kuvvet | Sınıra oranı | Doğal frekans | Sönüm oranı |
|---|---|---|---|---|
| 620 kg | 6,9 kN | %15 | 24,8 rad/s | 0,87 |
| 1000 kg | 10,6 kN | %24 | 20,0 rad/s | 0,70 |
| 3000 kg | 30,2 kN | %67 | 11,8 rad/s | **0,41** |

* Kuvvet sınırı 3000 kg'ı statik olarak taşır, ama kazançlar 1000 kg içindir. 3000 kg'da sönüm düşer
  ve aşım beklenir. Bu yük simülasyonda da denenmedi.
* Şasi kütlesi tutarlı: 900 (gövde) + 80 (tabla) + 4 × 12 (teker) + 2 kg = 1030 kg; Gazebo da
  1030,0 kg raporluyor. Eylemsizlikler dolu kutu varsayımıdır.
* `planar_drive` kazançlarını yalnız **boş arabanın** kütlesinden hesaplar. Bağlanan yük hesaba
  katılmaz: 3000 kg'da hız tepkisi yaklaşık 4 kat yavaşlar, ivme tavanı 3 m/s²'den yaklaşık 0,77 m/s²'ye iner (komut rampası 0,5 m/s²).

## 2. Simülasyonda sanal olan mekanizmalar

| Mekanizma | Simülasyon | Gerçekte |
|---|---|---|
| Sürüş | `planar_drive` gövdeye **doğrudan kuvvet ve tork** uygular (`AddWorldWrench`) | Mecanum teker torku, tutunma, kayma, zemin eğimi |
| Teker–zemin sürtünmesi | 0,02 (neredeyse sürtünmesiz); tekerler yük taşır, çekiş üretmez | Frenleme ve yokuş tutunması buna bağlı |
| Yük bağlantısı | `pallet_attacher` sehpayı tablaya **sabit sanal eklemle** kilitler | Sürtünme ya da mekanik kilit; yük kayabilir, devrilebilir |
| Lift | Tek eksenli ideal kuvvet (PID) | Kriko, eşitleme, esneme, kilit, ısınma |
| Pil | Metre ve süre başına sabit tüketim; yüklüyken ×1,4; yük kütlesinden bağımsız | BMS ölçümü |
| Şarj | Hizalama tutuyorsa temas ve akım **varsayılır** (`source: simulated`) | Şarj cihazı / BMS ölçümü |
| Acil durdurma | Yazılım komutu (ROS konusu) | Sürücü gücünü kesen güvenlik devresi |

Sonuç: simülasyondaki fren mesafesi, ivme, rampa ve yük stabilitesi sonuçları gerçek robota
**taşınamaz**. Rota, görev akışı, konumlama mantığı ve yazılım kilitleri için anlamlıdır.

## 3. Donanımsal acil durdurma (zorunlu)

Yazılımdaki acil durdurma ağ, ROS, işletim sistemi ve sürücü yazılımı çalıştığı sürece etkilidir.
Güvenlik işlevi sayılmaz. İlk hareketten önce:

* Robot üzerinde erişilebilir mantar butonlar; sürücü gücünü (STO ya da kontaktör) **yazılımdan
  bağımsız** kesen, çift kanallı ve izlenen güvenlik devresi.
* Enerji kesilince kapanan fren; lift için yük tutma (valf ya da kendinden kilitli kriko).
* Güvenlik sınıfı lazer tarayıcı ya da çarpma algılayıcısı aynı devreye bağlı. Navigasyon LiDAR'ı ve
  `collision_monitor` güvenlik bileşeni değildir.
* Butonu serbest bırakmak hareket başlatmaz; ayrı bir reset gerekir. Yazılımdaki `restart_required`
  bu davranışın eşidir, yerine geçmez.
* Güvenlik devresinin durumu ROS'a **okuma** olarak verilir (`estop` konusu).

Risk değerlendirmesi ve gereken performans seviyesi, geçerli standartlara (ör. ISO 3691-4, ISO 13849-1)
göre yetkili bir uzmanla belirlenmelidir. Bu depo böyle bir uygunluk iddia etmez.

## 4. Fiziksel ölçüm arayüzleri

* **Şarj:** `charge_feedback:=hardware`. Sürücü `charger/feedback` (`std_msgs/String`, JSON) yayınlar:
  `{"contact": true, "charging": true, "current_a": 20.0, "voltage_v": 52.1}`; en az 1 Hz. 2 s'den eski
  ölçüm yok sayılır, tahmine dönülmez. **`current_a` zorunludur** (pile giren akım artı işaretli):
  `charging: true` gelse bile akım yoksa ya da `charge_min_current` (0,5 A) altındaysa şarj sayılmaz.
* **Pil:** robot_agent pili simüle eder. BMS ölçümü için bir abone eklenmelidir (**henüz yok**).
* **Yük:** yük sensörü arayüzü yok; `loaded` bilgisi görev adımından gelir.

## 5. İlk prototipten önce ölçülecekler

1. Gövde ve sehpa ölçüleri, LiDAR konumları → `movera_cart.yaml` (footprint, bölge payları, panel
   ölçüleri buradan türer).
2. Boş ve yüklü kütle, ağırlık merkezi; yükün izin verilen merkez kaçıklığı.
3. Lift: 0, 250, 500 ve 1000 kg'da kaldırma, tutma, enerji kesilince davranış.
4. Teker tutunması ve fren mesafesi: boş ve yüklü; gerçek zemin, ıslak zemin, rampa.
5. Hız ve ivme sınırlarının (`drive`) ölçülen fren mesafesine göre yeniden belirlenmesi.
6. Mecanum teker, rulman, sürücü ve şasi için dayanım hesabı ile statik aşırı yük testi.
7. Pil tüketimi (%/m; boş ve yüklü) → `battery_per_meter`, yüklü çarpanı, `battery_reserve`.
8. Şarj istasyonu temas toleransı → `charge_contact_tolerance` (şu an 5 cm varsayım).
9. LiDAR gürültüsü, yansıtıcı ve cam yüzeyler, yer seviyesindeki engeller. 2D LiDAR düzlemi 24 cm'dir;
   altındaki ve üstündeki cisimleri görmez.
10. Acil durdurma tepki süresi ve durma mesafesi, en ağır yükle.
11. Wi-Fi kopması, filo sunucusunun kapanması, robot bilgisayarının kilitlenmesi.
12. Çalışma yükünün onaylanması ve `payload_kg`'nin bu değere indirilmesi.
