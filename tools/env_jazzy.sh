# ROS 2 Jazzy + Gazebo Harmonic calisma ortami. Kullanim:  source tools/env_jazzy.sh
# Hibrit (Intel + NVIDIA, PRIME on-demand) dizustunde Gazebo ve RViz'i NVIDIA'da calistirir.
source /opt/ros/jazzy/setup.bash
_MOVERA_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
[[ -f "$_MOVERA_ROOT/install/setup.bash" ]] && source "$_MOVERA_ROOT/install/setup.bash"

if command -v nvidia-smi >/dev/null 2>&1 && nvidia-smi >/dev/null 2>&1; then
  export __NV_PRIME_RENDER_OFFLOAD=1
  export __GLX_VENDOR_LIBRARY_NAME=nvidia
  export __VK_LAYER_NV_optimus=NVIDIA_only
  # Basliksiz gz (--headless-rendering) EGL kullanir; onu da NVIDIA'ya sabitle
  _nv_egl=/usr/share/glvnd/egl_vendor.d/10_nvidia.json
  [[ -f "$_nv_egl" ]] && export __EGL_VENDOR_LIBRARY_FILENAMES="$_nv_egl"
  unset _nv_egl
fi
# uv (filo backend'i) resmi kurulumla ~/.local/bin'de; etkilesimsiz kabuklar .profile okumaz
[[ -x "$HOME/.local/bin/uv" && ":$PATH:" != *":$HOME/.local/bin:"* ]] && export PATH="$HOME/.local/bin:$PATH"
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
