# ROS 2 Jazzy + Gazebo Harmonic calisma ortami. Kullanim:  source tools/env_jazzy.sh
# Hibrit (Intel + NVIDIA, PRIME on-demand) dizustunde Gazebo ve RViz'i NVIDIA'da calistirir.
source /opt/ros/jazzy/setup.bash
_MOVERA_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
[[ -f "$_MOVERA_ROOT/install/setup.bash" ]] && source "$_MOVERA_ROOT/install/setup.bash"

if grep -qi microsoft /proc/version 2>/dev/null; then
  # WSL2: OpenGL, Mesa'nin D3D12 suruculeri uzerinden Windows GPU'suna gider (NVIDIA GLX yok,
  # PRIME degiskenleri burada OpenGL'i bozar). Islemcide ayrica grafik birimi varsa NVIDIA'yi sec.
  export MESA_D3D12_DEFAULT_ADAPTER_NAME="${MESA_D3D12_DEFAULT_ADAPTER_NAME:-NVIDIA}"
  # Mesa bazi kurulumlarda D3D12'yi kendiliginden secmeyip yazilim cizimine (llvmpipe) dusuyor.
  export GALLIUM_DRIVER="${GALLIUM_DRIVER:-d3d12}"
elif command -v nvidia-smi >/dev/null 2>&1 && nvidia-smi >/dev/null 2>&1; then
  export __NV_PRIME_RENDER_OFFLOAD=1
  export __GLX_VENDOR_LIBRARY_NAME=nvidia
  export __VK_LAYER_NV_optimus=NVIDIA_only
fi
# Proje varsayilani CycloneDDS (Fast DDS yuk altinda servis/abonelik mesaji kaybediyor;
# Jazzy'de tek robotta bile Nav2 lifecycle aktivasyonu takildi). Disaridan verilirse dokunma.
export RMW_IMPLEMENTATION="${RMW_IMPLEMENTATION:-rmw_cyclonedds_cpp}"
# Cyclone DDS (tek makine simulasyonu): yalniz loopback + unicast.
#  - LAN multicast ile ~90 katilimci her paketle uyaniyordu (3 robotluk port demosunda
#    28 recvMC is parcacigi kosuyor, RTF 0.1-0.2); ayrica sim trafigi yerel aga sizmaz.
#  - Unicast kesif katilimci indeksiyle yapilir; varsayilan ust sinir dar oldugu icin
#    120'ye cikarildi ("Failed to find a free participant index").
# Gercek robot / cok makine icin CYCLONEDDS_URI'yi kendiniz ayarlayin (bu deger kullanilmaz).
export CYCLONEDDS_URI="${CYCLONEDDS_URI:-<CycloneDDS><Domain><General><Interfaces><NetworkInterface address=\"127.0.0.1\"/></Interfaces><AllowMulticast>false</AllowMulticast></General><Discovery><ParticipantIndex>auto</ParticipantIndex><MaxAutoParticipantIndex>120</MaxAutoParticipantIndex><Peers><Peer address=\"localhost\"/></Peers></Discovery></Domain></CycloneDDS>}"
# Gazebo GUI (Qt) Wayland'de sorun cikarir; X11 uzerinden ac.
export QT_QPA_PLATFORM=xcb
export GZ_VERSION=harmonic
# Kendi modellerimiz ve eklentilerimiz
if [[ -d "$_MOVERA_ROOT/install" ]]; then
  export GZ_SIM_RESOURCE_PATH="$_MOVERA_ROOT/install/movera_gazebo/share/movera_gazebo/models:$_MOVERA_ROOT/install/movera_description/share:${GZ_SIM_RESOURCE_PATH:-}"
  export GZ_SIM_SYSTEM_PLUGIN_PATH="$_MOVERA_ROOT/install/movera_gazebo_plugins/lib:${GZ_SIM_SYSTEM_PLUGIN_PATH:-}"
fi
unset _MOVERA_ROOT
