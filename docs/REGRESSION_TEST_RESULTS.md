# Regresyon ve doğrulama sonuçları (26 Aralık 2026)

Dal: `fix/autonomy-safety-and-fleet-reliability`. Kök nedenler:
[`AUTONOMY_SAFETY_REPORT.md`](AUTONOMY_SAFETY_REPORT.md).

| Kategori | Durum |
|---|---|
| Birim ve sahte (mock) testler | Yapıldı, hepsi geçti |
| Gazebo simülasyonu | Yapıldı; dört sahada üçer tur ve güvenlik senaryoları. Başarısız ve geçersiz koşular aşağıda |
| **Fiziksel doğrulama** | **Yapılmadı.** Gerçek donanıma hiç komut gönderilmedi |

## 1. Birim, sahte ve derleme testleri

| Test | Düzeltmeden önce | Sonra |
|---|---|---|
| Filo backend (`fleet/`, pytest) | 202 geçti, 1 atlandı | 236 geçti, 1 atlandı (Postgres) |
| Postgres testi (tek kullanımlık `postgres:17-alpine`) | kaydedilmedi | geçti |
| Ruff, biçim, mypy | temiz | temiz |
| OpenAPI güncellik denetimi (`export --check`) | kaydedilmedi | geçti |
| `movera_tasks` pytest | 66 geçti | 172 geçti |
| `movera_mapping` pytest | 29 geçti | 39 geçti |
| `colcon build` | kaydedilmedi | 16 paket, uyarı yok |
| `colcon test` + `colcon test-result --verbose` | kaydedilmedi | 284 test, 0 hata, 0 başarısız, 0 atlanan (C++ dahil) |
| Akış saha denetimi (`check_akis.py`, V2 ve V3) | geçti | geçti (V3'e kapı ve engel menzili denetimi eklendi) |

Yeni testler eski kodda da koşuldu: `command_mux` testlerinin 45'i, `test_safety_policy.py`'nin 25'i (hepsi)
düştü. Bir kısmı yanlış davranıştan değil, yeni arayüz eski kodda olmadığı için düştü.

## 2. Gazebo: güvenlik senaryoları

Hepsi Akış V3, trafik kapalı, `gui:=false`.

| Senaryo | Sonuç | Ne görüldü |
|---|---|---|
| Hareket zinciri (`safety_chain_check.py`) | 20/20 | Acil durdurma, izin, NaN, ±Inf, bayat komut, duraklatma, sıfırlama |
| Acil durdurma (`estop`) | 12/12 | Durdu; kaldırınca 8 s hareketsiz; robot izni 0,8 s'de onayladı, sonra siparişi tamamladı |
| Şarj ölçümü (`charger`) | 9/9 | Ölçüm yokken ve `charging: true` ama 0 A iken "şarj oluyor" denmedi, alarm açıldı; ölçüm gelince kapandı |
| Kritik pil, yük teslim edilebilir (`battery`) | 9/9 | Yüklüyken kritiğe düştü; teslim etti, istasyona dönüp şarja başladı |
| Enerji taşımaya yetmez (`energy`) | 9/9 | Yük alınmadı, `ENERGY_INSUFFICIENT`, robot şarja kendisi döndü |

Geçene kadar yaşananlar:

* **Hareket zinciri** ilk koşuda 11/20 verdi: acil durdurma sırasında izin gelince `command_mux` çöküyordu.
  Robot yine de durdu (`planar_drive`). Hata düzeltildi, düğüm düzeyinde test eklendi.
* **Şarj** önce 5/8 (hiç kurulmamış temas "koptu" sayılıyordu; hata düzeltildi), sonra 7/8 (denetim aracı
  robot durumunu bir periyot erken okuyordu; araç düzeltildi) verdi.
* **Pil senaryoları** birkaç kez geçersiz kuruldu: pil yüklüyken kritiğe düşmüyordu ya da robotun hesabına
  göre teslime yetiyordu. Robotun kararı bu koşularda kurala uygundu. Senaryolar değişti, eşikler değişmedi.
* **27 Aralık incelemesi** dört açık buldu (izin onayı, sözleşmede eksik `RestartRequest`, 0 A ile şarj, enerji
  denetiminin yalnız kritik pilde yapılması). Hepsi önce düşen testle düzeltildi; yukarıdaki dört filo senaryosu bu
  kodla yeniden koştu. İlk pil koşusu enerji hesabında şarja dönüş yolunun eksik olduğunu gösterdi, eklendi.
* Yüklüyken enerjinin yetmez hale gelmesi (yükle güvenli duruş) düzeltmeden önceki kodda Gazebo'da görüldü (12/12);
  şimdiki kural birim testlidir, Gazebo'da yeniden koşulmadı çünkü yük artık baştan alınmıyor.
* Köprü kopması ve sunucu yeniden başlaması sırasında kilidin korunması birim testiyle doğrulandı, Gazebo'da değil.

## 3. Gazebo: saha turları

`gui:=false`, filo modu, örnek siparişler. Süre: ilk siparişten son teslimata, duvar saati.

| Saha | Tur | Teslimat | Beklenen ret | Süre (s) | Not |
|---|---|---|---|---|---|
| Karma saha (2 robot) | 3/3 | 9/9 | 6/6 | 783, 686, 617 | 1. turda bir takılma, kendiliğinden kurtuldu |
| Kapalı depo | 3/3 | 6/6 | 6/6 | 375, 369, 429 | 3. turda iki takılma, kendiliğinden kurtuldu |
| Akış V2 | 3/3 | 6/6 | 6/6 | 399, 399, 402 | Trafik açık, takılma yok |
| Akış V3, **kapı ayarından önce** | 3/3 | 6/6 | 6/6 | 964, 1325, 1114 | Planlama hatası 2, 16, 9; kapı önünde gidip gelme; 2. ve 3. turda dönüş enerjisi yetmedi, operatör alarmı |
| Akış V3, **ilk düzeltme** | 0/1 | 1/2 | 2/2 | durduruldu | Kapı düzeldi, ama robot sehpanın önünde 22 dakika döndü. **Başarısız** |
| Akış V3, **son hali** | 3/3 | 6/6 | 6/6 | 685, 682, 853 | Planlama hatası 0, 0, 0; 2. turda bir takılma, kendiliğinden kurtuldu; alarm yok |

Her turda bakılanlar:

| Denetim | Sonuç |
|---|---|
| Robotların doğması, Nav2 etkinleşmesi, filo bağlantısı, sipariş kabulü | Geçerli 15 turun hepsinde tamam |
| Hatalı sipariş reddi | Beklenen hata koduyla 30/30 |
| Sehpa / palet alma, yüklü sürüş, bırakma | 33/33 |
| Stok kaydı teslimatla uyuşuyor mu | 15/15 |
| Yasak bölge (karma saha, `zone_check.py`) | İhlal yok: araba 7884 örnek (5086'sı yüklü), palet robotu 7785 örnek |
| Konumlama (karma saha) | Açılışta kısa süreli `LOST`, sonra `LIDAR`. 1. turda en büyük hata 0,42 m, RMS 0,127 m |
| Kapalı depo haritası | Haritalama turunda sıfırdan çıkarıldı; hizalı ortalama hata 3,5 cm |
| Operatör müdahalesi | Teslimatlar için gerekmedi. Eski V3 ayarının iki turunda, iş bittikten sonra gerekti |

### Ölçülmeyenler

* **Çarpışma doğrudan ölçülmedi.** Simülasyonda temas kaydı yok. Turlar bitti ve yükler yerine bırakıldı;
  bu, hiç temas olmadığını kanıtlamaz.
* Yasak bölge denetimi yalnız karma sahada anlamlıdır; Akış V3'te tanımlı yasak bölge yok.
* Üç tur istatistik için azdır. Bilgisayar turların bir kısmında başka programlarla paylaşıldı; süreler
  yaklaşık karşılaştırma içindir.
* Karma saha, kapalı depo ve Akış V2 turları son V3 ayarından önce koştu. Değişen dosyayı yalnız V3 yükler.
* Saha turları 27 Aralık düzeltmelerinden önce koştu ve tekrarlanmadı.
* Kütle, fren, tutunma ve yük kayması bu sonuçlardan çıkarılamaz: [`PROTOTYPE_READINESS.md`](PROTOTYPE_READINESS.md).
