# Calisma kurallari (token tasarrufu)
- Uretilmis dosyalari OKUMA: *.world, maps/*.pgm, src/yektemak_fleet/web/**, dashboard/node_modules/**.
  Degistirmen gerekirse ureticisini (tools/generate_*.py) duzenle.
- Loglari asla tamamen okuma: ciktiyi dosyaya yonlendir, sadece grep / tail -n 40 ile bak.
- Simulasyonu gui:=false ile calistir, gerekmedikce 1 robotla test et.
- Bir dosyanin sadece ilgili kismini oku (grep -n ile yerini bul, sonra o araligi oku).
- Her faz bitince commit at ve dur; yeni faza yeni oturumda baslayacagiz.
- git push yapma, sudo gerektiren komutlari calistirmadan once sor.