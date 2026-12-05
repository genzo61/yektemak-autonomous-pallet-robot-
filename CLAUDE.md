# KESIN KURALLAR
- Commit mesajlarina ve PR aciklamalarina "Co-Authored-By", "Generated with Claude", oturum linki
  ya da herhangi bir imza/atif satiri EKLEME. Commit mesajlari sade, Conventional Commits
  formatinda (feat:, fix:, refactor:, chore:, test:, docs:).
- Atiflar .claude/settings.json ile kapali ("includeCoAuthoredBy": false, "attribution": {"commit": "", "pr": ""}).
- Push ve merge oncesi kullaniciya sor. Her fazin sonunda commit at, kisa ozet yaz, dur.
- Butun is `movera` dalinda; main'e dokunma.
- Simulasyonu her zaman gui:=false ile calistir. Loglari dosyaya yaz, sadece tail/grep ile bak.
- Kutuphane surumlerini ezberden yazma; her birinin guncel kararli surumunu kontrol et.
- Emin olmadigin seyi tahmin etme, sor.
- Otonom kodda (src/ altindaki robot yazilimi) sadece isim degisikligi (eski proje adi -> movera,
  paket/repo adi vb.) yapilir; davranis/mantik degisikligi su an YOK.
- Proje adi MOVERA. Eski ad ("yekte" + "mak") tamamen kaldirildi; `git grep -i` ile bos kalmali.
- Klasorler bagimsiz kalir (ileride git filter-repo ile ayrilabilsin): web/ ve mobile/ sadece API
  uzerinden konusur, fleet/ ROS'a bagli degildir, ROS koprusu src/ altinda kalir.

# Calisma kurallari (token tasarrufu)
- Uretilmis dosyalari OKUMA: *.world, maps/*.pgm, web/dist/**, web/node_modules/**, mobile/node_modules/**.
  Degistirmen gerekirse ureticisini (tools/generate_*.py) duzenle.
- Loglari asla tamamen okuma: ciktiyi dosyaya yonlendir, sadece grep / tail -n 40 ile bak.
- Simulasyonu gui:=false ile calistir, gerekmedikce 1 robotla test et.
- Bir dosyanin sadece ilgili kismini oku (grep -n ile yerini bul, sonra o araligi oku).
- Her faz bitince commit at ve dur; yeni faza yeni oturumda baslayacagiz.
- git push yapma, sudo gerektiren komutlari calistirmadan once sor.
