# KESIN KURALLAR
- Commit mesajlarina ve PR aciklamalarina "Co-Authored-By", "Generated with Claude", oturum linki
  ya da herhangi bir imza/atif satiri EKLEME. Commit mesajlari sade, Conventional Commits
  formatinda (feat:, fix:, refactor:, chore:, test:, docs:).
- Atiflar .claude/settings.json ile kapali ("includeCoAuthoredBy": false, "attribution": {"commit": "", "pr": ""}).
- Push ve merge oncesi kullaniciya sor. Her fazin sonunda commit at, kisa ozet yaz, dur.
- Ana dal `main`. Her is icin `main`den kisa omurlu bir dal acilir ve PR ile `main`e girer;
  `main`e dogrudan push yapilmaz, PR'lari kullanici birlestirir (merge commit, squash yok).
- Simulasyonu her zaman gui:=false ile calistir. Loglari dosyaya yaz, sadece tail/grep ile bak.
- Kutuphane surumlerini ezberden yazma; her birinin guncel kararli surumunu kontrol et.
- Emin olmadigin seyi tahmin etme, sor.
- Otonom kod (src/) gelistirmeye acik. Kural: mevcut modlar (localization:=amcl | gnss | ardupilot,
  fabrika/liman/depo demolari) bozulmaz; yeni davranis yeni bir mod/launch argumani ile eklenir
  (ornek: localization:=hybrid, mixed_demo). Yeni mantik once ROS'tan bagimsiz, birim testli
  bir cekirdek olarak yazilir, dugum sadece onu sarar.
- Konumlama yonu: kapali alanda 2D LiDAR + harita (AMCL), acik alanda RTK-GNSS, gecislerde ikisi
  birlikte (robot_localization EKF + movera_localization hakemi). Gercek robot yok; 2D LiDAR varsay.
- Gelistirme ve hiz testleri tek robotla, kucuk karma dunyada (mixed: kapali depo + acik avlu).
- Saha paketleri: her saha (src/movera_site_indoor, movera_site_mixed, movera_site_outdoor)
  kendi dunyasini, ureticisini (tools/), haritasini, rota/gorev/GNSS ayarlarini ve
  launch/site.launch.py'sini tasir. Mixed/outdoor'da 'map' = dunya = GNSS datumu (route.yaml
  map_origin). Robot, sensor zinciri, SLAM/Nav2 ayarlari ortak paketlerde kalir.
  Yeni sahalarin robotu MOVERA mecanum arabasi. Eski demolar (fabrika/depo, liman, eski mixed) ve
  haritalari oldugu yerde, eski robotla korunur.
- Proje adi MOVERA. Eski ad ("yekte" + "mak") tamamen kaldirildi; `git grep -i` ile bos kalmali.
- Web paneli (genzo61/Fleet_Manegment_Web) ve mobil uygulama (genzo61/Fleet_Manegment_Mobile) ayri
  repolarda; backend'le sadece API uzerinden konusurlar. fleet/ ROS'a bagli degildir, ROS koprusu src/
  altinda kalir. API degisince docs/api/openapi.yaml guncellenir, o repolar `npm run sync:api` ile ceker.

# Calisma kurallari (token tasarrufu)
- Uretilmis dosyalari OKUMA: *.world, maps/*.pgm, web/ ve mobile/ (yerel kopyalar, git disi).
  Degistirmen gerekirse ureticisini (tools/generate_*.py) duzenle.
- Loglari asla tamamen okuma: ciktiyi dosyaya yonlendir, sadece grep / tail -n 40 ile bak.
- Simulasyonu gui:=false ile calistir, gerekmedikce 1 robotla test et.
- Bir dosyanin sadece ilgili kismini oku (grep -n ile yerini bul, sonra o araligi oku).
- Her faz bitince commit at ve dur; yeni faza yeni oturumda baslayacagiz.
- git push yapma, sudo gerektiren komutlari calistirmadan once sor.
