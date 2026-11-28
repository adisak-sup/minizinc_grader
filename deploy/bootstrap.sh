#!/usr/bin/env bash
# เตรียมเครื่อง Ubuntu ใหม่ให้พร้อมรัน grader (รันซ้ำได้ ไม่เสียหาย)
#   ssh grader 'sudo bash -s' < deploy/bootstrap.sh
# ทำ: อัปเดตแพ็กเกจ, timezone, swap 2 GB, Docker Engine + compose plugin (repo ทางการ), ตรวจ unattended-upgrades
set -euo pipefail

[ "$(id -u)" -eq 0 ] || { echo "run as root (sudo)"; exit 1; }
export DEBIAN_FRONTEND=noninteractive
TARGET_USER=${TARGET_USER:-ubuntu}
SWAP_SIZE=${SWAP_SIZE:-2G}

echo "== packages"
apt-get update -q
apt-get -y -q upgrade
apt-get -y -q install ca-certificates curl unattended-upgrades

echo "== timezone"
timedatectl set-timezone Asia/Bangkok

echo "== swap"
if ! swapon --show=NAME --noheadings | grep -qx /swapfile; then
  [ -f /swapfile ] || fallocate -l "$SWAP_SIZE" /swapfile
  chmod 600 /swapfile
  mkswap /swapfile
  swapon /swapfile
fi
grep -q '^/swapfile ' /etc/fstab || echo '/swapfile none swap sw 0 0' >> /etc/fstab
# ใช้ swap เมื่อจำเป็นจริง ๆ เท่านั้น (RAM 2 GB, กัน PostgreSQL/worker ถูก OOM kill)
echo 'vm.swappiness=10' > /etc/sysctl.d/90-grader.conf
sysctl -q --system

echo "== docker"
if ! command -v docker >/dev/null; then
  . /etc/os-release
  install -m 0755 -d /etc/apt/keyrings
  curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
  chmod a+r /etc/apt/keyrings/docker.asc
  cat > /etc/apt/sources.list.d/docker.sources <<EOF
Types: deb
URIs: https://download.docker.com/linux/ubuntu
Suites: ${UBUNTU_CODENAME:-$VERSION_CODENAME}
Components: stable
Architectures: $(dpkg --print-architecture)
Signed-By: /etc/apt/keyrings/docker.asc
EOF
  apt-get update -q
  apt-get -y -q install docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
fi
# จำกัดขนาด log ของ container ไม่ให้ดิสก์ 20 GB เต็ม
if [ ! -f /etc/docker/daemon.json ]; then
  cat > /etc/docker/daemon.json <<'EOF'
{
  "log-driver": "json-file",
  "log-opts": { "max-size": "10m", "max-file": "3" }
}
EOF
  systemctl restart docker
fi
systemctl enable --now docker
# สมาชิกกลุ่ม docker มีสิทธิ์เทียบเท่า root
usermod -aG docker "$TARGET_USER"

echo "== unattended-upgrades"
# Ubuntu เปิดไว้แล้วโดยปริยาย — ตรวจให้แน่ใจ; ไม่ reboot อัตโนมัติ (กันเครื่องดับช่วงใกล้ deadline)
cat > /etc/apt/apt.conf.d/20auto-upgrades <<'EOF'
APT::Periodic::Update-Package-Lists "1";
APT::Periodic::Unattended-Upgrade "1";
EOF

echo "== done"
docker --version
docker compose version
swapon --show
timedatectl | grep 'Time zone'
[ -f /var/run/reboot-required ] && echo "NOTE: reboot required (kernel update)" || true
