# Kaldığım yer (26 Aralık 2026)

Dal `fix/autonomy-safety-and-fleet-reliability`. Commit'ler konu konu atıldı; **push ve PR yapılmadı**.

* Ne bulundu, ne değişti, hangi dosyalar: [`AUTONOMY_SAFETY_REPORT.md`](AUTONOMY_SAFETY_REPORT.md)
* Önce / sonra test sonuçları: [`REGRESSION_TEST_RESULTS.md`](REGRESSION_TEST_RESULTS.md)
* Prototip öncesi ölçümler: [`PROTOTYPE_READINESS.md`](PROTOTYPE_READINESS.md)

## Yatırımcı demosu hazır mı?

**Simülasyon demosu olarak evet, iki koşulla.** Dört saha üçer turda bütün teslimatları bitirdi.

1. Demoda acil durdurma gösterilecekse yeniden başlatma komutunu hazır tutun: kaldırmak robotu artık
   hareket ettirmez, web panelinde bunun düğmesi yok (komut aşağıda).
2. Turlar penceresiz koştu. `gui:=true` ile sunum bilgisayarında en az bir prova yapın; ağır programları kapatın.

En kısa ve en sorunsuz sahne Akış V2 (yaklaşık 7 dakika, üç turda takılma yok). V3 daha gösterişli ama
12–14 dakika sürüyor ve ayarı yeni değişti.

**Söylenmemesi gerekenler:** 3000 kg taşıma kanıtlanmadı (simülasyonda 620 kg). Çarpışma güvenliği ve
fiziksel acil durdurma doğrulanmadı.

## Kalan sorunlar

| Öncelik | Sorun |
|---|---|
| Yüksek | Web panelinde "yeniden başlat" düğmesi yok (`POST /api/v2/restart`). Panel ayrı repoda, dokunulmadı |
| Yüksek | Pil simüle; BMS girişi yok. Donanımsal acil durdurma devresi yok |
| Yüksek | %15 kritik eşik V3 için düşük olabilir: simülasyon varsayımıyla boş robotu yaklaşık 40 m taşır, uzak rampalar 50 m kadar ötede. Robot orada durup operatör çağırır. Tüketim ölçülünce eşik yeniden seçilmeli |
| Orta | Pili taşımaya ve dönüşe yetmeyen robota düşen sipariş beklemez, `ENERGY_INSUFFICIENT` ile başarısız olur ve yeniden verilmelidir. Filonun siparişi şarj bitene kadar bekletmesi daha iyi olur |
| Orta | Filo 3000 kg'a kadar siparişi kabul ediyor; `payload_kg` onaylı çalışma yüküne inmeli |
| Orta | Palet robotunun (`small`) zincirinde `command_mux` yok |
| Orta | Ara sıra takılma: karma saha, kapalı depo ve V3'te görüldü, hepsinden kendiliğinden çıktı. Nedeni incelenmedi |
| Orta | V3 ayarında genel harita engelleri yalnız 5 m'den görür; robot uzaktaki tıkanıklığı geç fark edip geri dönebilir |
| Düşük | Simülasyonda temas (çarpışma) kaydı yok |
| Düşük | Eski proje adı üç dosyada duruyor: `docs/WSL_SETUP.md` (repo adresi), `fleet/scripts/gen_license.py`, `fleet/src/movera_fleet/license.py`. Bu çalışmadan önce de vardı |

## Elle çalıştırma

```bash
source tools/env_jazzy.sh
colcon build --symlink-install && source install/setup.bash

# Demo sahneleri (örnek siparişler kendiliğinden verilir)
ros2 launch movera_site_akis   site.launch.py mode:=fleet surum:=v3 gui:=false out_dir:=/tmp/demo
ros2 launch movera_site_akis   site.launch.py mode:=fleet surum:=v2 gui:=false out_dir:=/tmp/demo
ros2 launch movera_site_mixed  site.launch.py mode:=fleet gui:=false out_dir:=/tmp/demo
ros2 launch movera_site_indoor site.launch.py mode:=fleet map:=<slam_map_nav.yaml> gui:=false out_dir:=/tmp/demo

# Acil durdurma kaldırıldıktan sonra harekete izin
curl -X POST http://127.0.0.1:8091/api/v2/restart -H "Authorization: Bearer $(cat /tmp/demo/api_key)" \
  -H "Content-Type: application/json" -d '{"robot": "all"}'
```

Testler:

```bash
(cd fleet && env -u PYTHONPATH .venv/bin/python -m pytest -q && .venv/bin/ruff check . \
  && .venv/bin/ruff format --check . && .venv/bin/mypy && .venv/bin/python -m movera_fleet.api.export --check)
colcon test && colcon test-result --verbose
python3 src/movera_site_akis/tools/check_akis.py

# Tekrarlı saha turu
python3 tools/run_trials.py --name v3 --n 3 --out /tmp/turlar --done FLEET_DEMO_DONE --timeout 1800 -- \
  movera_site_akis site.launch.py mode:=fleet orders:=true surum:=v3
```

Güvenlik senaryolarının launch ayarları `tools/fleet_safety_check.py` ve `tools/safety_chain_check.py`
dosyalarının başındadır.

## Yapılacaklar

Önce:

- [ ] Commit'leri gözden geçir, push et ve `main`e PR aç.
- [ ] **Web panelinde "yeniden başlat" düğmesi** (panel reposu). `npm run sync:api`, sonra `POST /api/v2/restart`.
      Bitti sayılması için: düğme yalnız `restart_required` iken görünür, onay ister; robot onaylayana kadar
      "bekleniyor" gösterir; `409 ESTOP_ACTIVE` ve `409 ROBOT_OFFLINE` anlaşılır mesaj verir; "kaldıkları yerden
      devam eder" metni düzeltilir.
- [ ] **Pili yetmeyen robota düşen sipariş beklesin** (`fleet_core.py`). Bugün `ENERGY_INSUFFICIENT` ile başarısız
      oluyor. Bitti sayılması için: filo atamadan önce alma + teslim + dönüş enerjisine bakar; yetmiyorsa sipariş
      sırada kalır, robot şarja gider, şarj yetince sipariş atanır; dolu pille bile yetmeyecek sipariş ise
      sonsuza kadar beklemez, açık bir hata verir.
- [ ] Sunum bilgisayarında `gui:=true` ile demo provası.

Doğrulanacaklar (Gazebo):

- [ ] İzin yoldayken köprüyü kopar ve filo sunucusunu yeniden başlat: kilit kalmalı (bugün yalnız birim testli).
- [ ] Yüklüyken enerji yetmez hale gelsin (ör. uzun dolaşma): yükle durmalı (yeni kural yalnız birim testli).
- [ ] Dört sahanın teslimat turları son düzeltmelerle bir kez daha.

Sonra:

- [ ] Takılmaların nedenini araştır (karma saha 1. tur, kapalı depo 3. tur, V3 2. tur).
- [ ] Gerçek pil tüketimi ölçülünce %15 kritik eşiği yeniden seç.
- [ ] Palet robotunun (`small`) zincirine `command_mux` ekle.
- [ ] Simülasyona temas (çarpışma) kaydı ekle.
- [ ] `payload_kg` değerini onaylı çalışma yüküne indir.
- [ ] `PROTOTYPE_READINESS.md` 5. bölümdeki ölçümleri planla: önce kütle, lift ve pil tüketimi; donanımsal acil
      durdurma devresi ve BMS girişi.
