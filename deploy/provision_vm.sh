#!/usr/bin/env bash
# Script idempotente de aprovisionamiento para las dos máquinas virtuales VirtualBox (Ubuntu/Debian).
#
# Uso en VM Servidor (nodo-a, 192.168.1.38):
#   sudo bash deploy/provision_vm.sh nodo-a
#
# Uso en VM Cliente (nodo-b, 192.168.1.39):
#   sudo bash deploy/provision_vm.sh nodo-b
#
# También acepta IPs explícitas:
#   sudo bash deploy/provision_vm.sh <nodo-a|nodo-b> <mi_ip> <ip_par>

set -euo pipefail

NODE_NAME="${1:-nodo-a}"

if [[ "$NODE_NAME" == "nodo-a" ]]; then
  MY_IP="${2:-192.168.1.38}"
  PEER_IP="${3:-192.168.1.39}"
  IP_A="$MY_IP"
  IP_B="$PEER_IP"
  PEER_URL="ws://nodo-b:8080/ws/node"
else
  MY_IP="${2:-192.168.1.39}"
  PEER_IP="${3:-192.168.1.38}"
  IP_A="$PEER_IP"
  IP_B="$MY_IP"
  PEER_URL="ws://nodo-a:8080/ws/node"
fi

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
APP_DIR="/opt/mensajero_webrtc"

echo "=== Aprovisionando VM '$NODE_NAME' (IP=$MY_IP, PEER=$PEER_URL) ==="

# 1. Configurar hostname y /etc/hosts para resolución por nombre sin IPs en código
hostnamectl set-hostname "$NODE_NAME" || echo "$NODE_NAME" > /etc/hostname
sed -i '/[[:space:]]nodo-a$/d;/[[:space:]]nodo-b$/d' /etc/hosts
printf "%s\tnodo-a\n%s\tnodo-b\n" "$IP_A" "$IP_B" >> /etc/hosts

# 2. Instalar Python 3, Tornado, Cryptography y UFW
export DEBIAN_FRONTEND=noninteractive
apt-get update -y
apt-get install -y python3 python3-pip python3-tornado python3-cryptography ufw || {
  apt-get install -y python3 python3-pip ufw
  pip3 install --break-system-packages tornado cryptography || pip3 install tornado cryptography
}

# 3. Sincronizar código en /opt/mensajero_webrtc si se ejecutó desde otra ruta
if [[ "$REPO_DIR" != "$APP_DIR" ]]; then
  mkdir -p "$APP_DIR"
  cp -r "$REPO_DIR"/* "$APP_DIR"/
fi
mkdir -p "$APP_DIR/certs"
rm -f "$APP_DIR"/certs/*.pem

# 4. Configurar firewall UFW (incluyendo puertos UDP para WebRTC P2P y red LAN)
ufw allow 22/tcp
ufw allow 8080/tcp
ufw allow 8443/tcp
ufw allow 1024:65535/udp
ufw allow from 192.168.1.0/24
ufw --force enable || true

# 5. Instalar y habilitar servicio systemd para arranque automático al encender la VM
cat <<EOF > /etc/systemd/system/mensajero-webrtc.service
[Unit]
Description=Mensajero WebRTC Distribuido (${NODE_NAME})
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
WorkingDirectory=${APP_DIR}
Environment=NODE_NAME=${NODE_NAME}
Environment=PORT=8080
Environment=SSL_PORT=8443
Environment=PEER_NODE_URL=${PEER_URL}
Environment=EXTRA_SAN_IPS=${MY_IP}
ExecStart=/usr/bin/python3 -u ${APP_DIR}/server/node_server.py
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
EOF

systemctl daemon-reload
systemctl enable mensajero-webrtc.service
systemctl restart mensajero-webrtc.service

echo "=== Listo: $NODE_NAME corriendo en http://${MY_IP}:8080 y https://${MY_IP}:8443 ==="
systemctl --no-pager status mensajero-webrtc.service || true
