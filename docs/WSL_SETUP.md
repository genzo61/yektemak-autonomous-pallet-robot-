# Windows'ta WSL2 ile kurulum

Windows bilgisayarda, WSL2 içindeki Ubuntu 24.04'te MOVERA'yı (ROS 2 Jazzy, Gazebo Harmonic,
Nav2) derleyip simülasyonu çalıştırmak için adımlar. Hedef makine: NVIDIA RTX ekran kartı ve
güncel Ryzen işlemcili bir masaüstü.

Komutların kaynağı: Microsoft WSL belgeleri (`.wslconfig`), ROS 2 Jazzy Ubuntu kurulumu ve
`ros_gz` README'si. Paket sürümleri sabit yazılmadı; betik apt'nin o günkü güncel kararlı
sürümünü kurar.

## Bilgisayarıma zarar verir mi?

Hayır. WSL2, Windows'un içinde yalıtılmış bir sanal makinedir.

* **Windows'a, sürücülere, oyunlara ve dosyalarına dokunmaz.** Ubuntu kendi sanal diskinde
  (`ext4.vhdx`) çalışır. İçeride `sudo` ile yapılan her şey o diskte kalır.
* **Ekran kartı sürücüsü Windows'ta kalır.** Ubuntu onu sadece kullanır. Tek riskli adım Ubuntu
  içine NVIDIA Linux sürücüsü kurmaktır; `tools/setup_ubuntu2404.sh` WSL'de bu adımı atlar.
  Başka bir rehberde "nvidia-driver kur" denirse WSL'de **yapma**.
* **RAM rezerve edilmez.** WSL kullanılmadığında belleğin tamamı Windows'ta kalır (aşağıda,
  "RAM'im havadan gider mi?").
* **Windows'ta açılan tek şey** "Sanal Makine Platformu" özelliğidir (`wsl --install` açar). Çok
  eski VirtualBox ya da VMware sürümleri bununla birlikte yavaşlayabilir; güncel sürümler sorunsuz
  çalışır.
* **Disk:** Sanal disk kullandıkça büyür (40 GB civarı). Ne kadar yer kapladığını Ayarlar →
  Uygulamalar → Ubuntu'da görebilirsin.

**Tamamen kaldırmak istersen** (PowerShell, yönetici):

```powershell
wsl --shutdown
wsl --unregister Ubuntu-24.04     # Ubuntu ve sanal diski silinir, yer geri gelir
```

İstersen Ayarlar → Uygulamalar'dan "Windows Subsystem for Linux" uygulamasını da kaldırabilirsin.
Bilgisayar, WSL kurulmadan önceki haline döner.

## 0. Gereksinimler

* Windows 11 (ya da WSL2 destekleyen Windows 10, derleme 19041 ve sonrası).
* BIOS'ta sanallaştırma açık. Ryzen'de bu ayarın adı **SVM**.
* Windows'ta güncel **NVIDIA sürücüsü**. WSL içine ayrıca NVIDIA sürücüsü **kurulmaz**; Linux
  tarafı Windows'taki sürücüyü kullanır.
* Boş disk: 40 GB veya daha fazlası (ROS, Gazebo, derleme, simülasyon logları).

## 1. WSL2 ve Ubuntu 24.04

PowerShell'i **yönetici olarak** aç:

```powershell
wsl --install -d Ubuntu-24.04
wsl --update
```

Bilgisayarı yeniden başlat. Ubuntu ilk açılışta bir kullanıcı adı ve şifre ister. Sonra
PowerShell'den kontrol et:

```powershell
wsl -l -v          # Ubuntu-24.04, VERSION 2 olmali
```

Sürüm 1 görünüyorsa: `wsl --set-version Ubuntu-24.04 2`.

## 2. Bellek ve işlemci ayarı (`.wslconfig`)

`C:\Users\<kullanıcı>\.wslconfig` dosyasını oluştur (Not Defteri ile; uzantı `.txt` olmasın):

```ini
[wsl2]
# WSL'in kullanabilecegi EN COK bellek. Ayrilmis bellek degil (bkz. "RAM'im havadan gider mi?").
memory=16GB
# Simulasyon cok cekirdek kullanir; bos birakilirsa tum cekirdekler kullanilabilir.
# processors=12
swap=8GB
# WSL kapandiktan sonra sanal makinenin kapanma suresi (ms). Varsayilan 60000 (1 dk).
vmIdleTimeout=60000

[experimental]
# Linux'un onbellege aldigi bellegi Windows'a geri ver. Belgedeki varsayilan dropCache;
# acikca yazmak, eski WSL surumlerinde de calismasini saglar.
autoMemoryReclaim=dropCache
# Sanal disk silinen dosyalar kadar kuculebilsin (yeni olusturulan diskler icin).
sparseVhd=true
```

Değişikliğin geçerli olması için PowerShell'de `wsl --shutdown` çalıştır, sonra Ubuntu'yu tekrar
aç.

**Ne kadar bellek verilmeli:** Tek robotlu simülasyon (Gazebo, Nav2, konumlama) için 8–12 GB
yeter. Filo modu (iki robot, filo sunucusu) için 16 GB önerilir. Bilgisayarda 32 GB varsa 16 GB
rahat; 64 GB varsa 24 GB verilebilir.

### RAM'im havadan gider mi?

Hayır. `memory=16GB` bir **üst sınırdır**, ayrılmış bellek değil:

* **WSL kapalıyken** bellek kullanmaz. Hiçbir Ubuntu penceresi ve Linux süreci yoksa sanal makine
  `vmIdleTimeout` sonra (varsayılan 1 dakika) kapanır; belleğin tamamı Windows'a döner.
* **WSL açık ama boştayken** birkaç yüz MB kullanır.
* **Simülasyon çalışırken** gerektiği kadar büyür, 16 GB'ı geçemez.
* **Simülasyon bitince:** Linux, boşalan belleğin bir kısmını dosya önbelleği olarak tutar.
  `autoMemoryReclaim` ayarı bu önbelleği Windows'a geri verir.

Dikkat edilecek tek durum: Arka planda unutulmuş bir süreç (ör. kapatılmamış `gz sim`) sanal
makineyi açık tutar ve belleği bırakmaz. Hemen boşaltmak için PowerShell'de:

```powershell
wsl --shutdown
```

Kontrol: Görev Yöneticisi → İşlemler → **VmmemWSL**. WSL ne kadar kullanıyorsa orada görünür;
WSL kapalıyken bu işlem hiç yoktur.

## 3. Repoyu Linux diskine al

Ubuntu terminalinde (`wsl` ya da Başlat → Ubuntu):

```bash
cd ~
git clone https://github.com/genzo61/yektemak-autonomous-pallet-robot-.git movera
cd movera
```

Repoyu **`~/` altında** tut, `/mnt/c/...` altında değil. Windows diskinden derleme ve simülasyon
kat kat yavaştır. Windows'tan dosyalara erişmek için Gezgin'de `\\wsl$\Ubuntu-24.04\home\<kullanıcı>\movera`
adresini kullan. VS Code'un "WSL" eklentisiyle `code .` komutu da çalışır.

## 4. ROS 2 Jazzy, Gazebo Harmonic ve bağımlılıklar

```bash
sudo bash tools/setup_ubuntu2404.sh
```

Betik şunları yapar:

* ROS 2 apt deposunu ekler.
* ROS 2 Jazzy (desktop) kurar.
* `ros-jazzy-ros-gz` ile Gazebo Harmonic kurar. Jazzy için resmi eşleşme Harmonic'tir.
* Nav2, slam_toolbox, robot_localization, ros2_control, CycloneDDS ve Python paketlerini kurar.
* rosdep'i ve filo sunucusu için `uv`'yi kurar.

WSL'de NVIDIA sürücü adımını kendisi atlar.

Proje bağımlılıklarının eksiği kalmasın diye (CI ile aynı adım):

```bash
source /opt/ros/jazzy/setup.bash
rosdep install --from-paths src --ignore-src --rosdistro jazzy -y
```

## 5. Derle

```bash
source tools/env_jazzy.sh
colcon build --symlink-install
source tools/env_jazzy.sh      # derlemeden sonra bir kez daha (install/ eklenir)
```

`tools/env_jazzy.sh` WSL'i tanır:

* OpenGL'i Windows GPU'suna (Mesa D3D12) yönlendirir.
* İşlemcide ayrıca grafik birimi varsa NVIDIA'yı seçer: `MESA_D3D12_DEFAULT_ADAPTER_NAME=NVIDIA`.
* Mesa'nın D3D12 sürücüsünü zorlar: `GALLIUM_DRIVER=d3d12`. Bu olmadan RTX 5070 Laptop'lu ilk
  kurulumda çizim yazılıma (`llvmpipe`) düşüyordu.
* Normal Linux'taki NVIDIA PRIME ayarlarını WSL'de açmaz.

Her yeni terminalde `source tools/env_jazzy.sh` gerekir. Kalıcı yapmak için:
`echo 'source ~/movera/tools/env_jazzy.sh' >> ~/.bashrc`.

## 6. Kontrol

```bash
nvidia-smi                       # RTX karti ve Windows surucu surumu gorunmeli
glxinfo -B | grep -i "renderer"  # "D3D12 (NVIDIA GeForce RTX ...)" olmali; "llvmpipe" ise yazilim
ros2 doctor --report | head -20
```

Birim testleri:

```bash
cd src/movera_tasks && python3 -m pytest -q test && cd ../..
```

## 7. Simülasyonu çalıştır

Ekransız (önerilen; testler hep böyle koşuldu):

```bash
mkdir -p ~/logs
ros2 launch movera_site_mixed site.launch.py gui:=false > ~/logs/mixed.log 2>&1 &
tail -f ~/logs/mixed.log | grep -E "nav_mission|GOREV|ERROR"
```

Gazebo penceresiyle (WSLg, pencere Windows masaüstünde açılır):

```bash
ros2 launch movera_site_mixed site.launch.py
```

Filo modu ve panel: `ros2 launch movera_site_mixed site.launch.py mode:=fleet`. WSL'de dinlenen
portlar Windows'tan `localhost:<port>` ile açılır (`localhostForwarding`, varsayılan açık).
Paneli Windows'taki tarayıcıda açabilirsin.

**Kapatmak için her zaman** `bash tools/stop_sim.sh` kullan. Sadece `ros2 launch`'u ya da Gazebo
penceresini kapatmak yetmez: Python düğümleri arkada kalıyor. Bir sonraki simülasyonda aynı isimli
ikinci düğümler oluyor, harita gelmiyor ve robot yerinde dönüp duruyor. Kontrol:
`ros2 node list | sort | uniq -d` boş olmalı.

Hata enjeksiyonu ve tekrarlı deneme araçları: [CART_RESILIENCE.md](CART_RESILIENCE.md).

## Sorun giderme

| Belirti | Çözüm |
|---|---|
| `glxinfo` "llvmpipe" diyor (yazılım çizimi) | `echo $GALLIUM_DRIVER` çıktısı `d3d12` olmalı (`tools/env_jazzy.sh` ayarlar). Hâlâ öyleyse Windows'ta NVIDIA sürücüsünü ve WSL'i (`wsl --update`) güncelle, sonra `wsl --shutdown`. Ekransız simülasyon yine çalışır, sadece kamera ve GUI yavaş olur. |
| Gazebo penceresi siyah ya da çöküyor | Önce `gui:=false` ile çalıştır. Pencere şartsa geçici olarak `LIBGL_ALWAYS_SOFTWARE=1 ros2 launch ...`. |
| `ros-dev-tools` kurulurken bağımlılık çakışması | `/etc/apt/sources.list.d/ubuntu.sources` içindeki `Suites:` satırı `noble noble-updates noble-backports` olmalı; sonra `sudo apt update && sudo apt full-upgrade`. (ROS 2 Jazzy kurulum belgesindeki uyarı.) |
| "Control loop missed its desired rate" uyarıları çok | Bellek ya da çekirdek az: `.wslconfig` içinde `memory` / `processors` değerlerini artır. Aynı anda başka bir simülasyon açık mı bak: `pgrep -af "gz sim"`. |
| Derleme çok yavaş | Repo `/mnt/c` altında mı? `~/` altına taşı. |
| Robot yerinde dönüyor, logda "two or more unconnected trees" / "jump back in time" | Önceki koşudan kalan düğümler: `bash tools/stop_sim.sh`, sonra yeniden başlat. |
| Nav2 düğümleri etkinleşmiyor | `echo $RMW_IMPLEMENTATION` çıktısı `rmw_cyclonedds_cpp` olmalı (`tools/env_jazzy.sh` ayarlar). |
| Konular saniyelerce susuyor, SLAM haritası bozuk, `planar_drive: Komut zaman asimi`, Nav2 "Transform data too old" | Sistem saati sıçrıyor olabilir: Hyper-V saati Windows'a, `systemd-timesyncd` NTP'ye çekiyor; ikisi uyuşmazsa saat birkaç saniyede bir ileri geri atlar ve CycloneDDS yayınları durdurur. Kontrol: `timedatectl timesync-status` çıktısındaki `Offset` birkaç saniyeyse ya da `journalctl -k` "Time jumped backwards" diyorsa sorun bu. Çözüm: yönetici PowerShell'de `w32tm /resync /force`, WSL'de `sudo systemctl disable --now systemd-timesyncd` (WSL saati zaten Windows'tan alır). |
| WSL kapatılınca simülasyon yarıda kaldı | Normal. Uzun denemelerde Ubuntu penceresini kapatma ya da `tmux` kullan. |
