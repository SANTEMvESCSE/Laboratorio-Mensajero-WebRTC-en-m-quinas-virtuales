# Mensajero WebRTC Distribuido — Laboratorio UTP (Primera Entrega: Fases 1 y 2)

Primer avance del sistema distribuido sobre **dos máquinas virtuales en Oracle VirtualBox (`nodo-a` y `nodo-b`)** conectadas en red **Adaptador Puente / LAN (`192.168.1.0/24`: `192.168.1.38` y `192.168.1.39`)**, con señalización WebSocket inter-nodo por nombre (`/etc/hosts`), arranque reproducible mediante `Vagrantfile` / `deploy/provision_vm.sh`, servicio `systemd`, cliente de consola interactivo y logs verificables en ambos nodos **sin interfaz gráfica**.

> **Regla de historial Git:** El informe de investigación ([docs/Informe_Investigacion_WebRTC_UTP.pdf](docs/Informe_Investigacion_WebRTC_UTP.pdf)), los diagramas UML ([docs/uml/](docs/uml/)) y la bitácora inicial ([BITACORA.md](BITACORA.md)) quedaron registrados en el primer commit antes de cualquier archivo de código fuente.

---

## Documentación Entregada (Primera Entrega)

| Documento | Ubicación | Descripción |
| :--- | :--- | :--- |
| **Informe de Investigación (Fase 1)** | [docs/Informe_Investigacion_WebRTC_UTP.pdf](docs/Informe_Investigacion_WebRTC_UTP.pdf) | Respuestas con fuentes RFC/W3C/VirtualBox a las 6 capas y Bloques A–H (7 páginas, máximo 10). |
| **Diagramas UML** | [docs/uml/](docs/uml/) | Fuentes `.puml` y exportaciones `.png` (componentes, despliegue VirtualBox, secuencias y estados). |
| **Bitácora de Trabajo** | [BITACORA.md](BITACORA.md) | Sesiones de Fase 1 y Fase 2 con problemas resueltos y declaración de uso de IA. |

---

## Requisitos

- **Virtualización (entorno objetivo):** Oracle VirtualBox con dos máquinas virtuales Ubuntu/Debian 64-bit en red **Adaptador Puente (Bridged)** en `192.168.1.0/24` (`nodo-a` en `192.168.1.38` y `nodo-b` en `192.168.1.39`), o creación automática con [Vagrantfile](Vagrantfile).
- **Anfitrión / pruebas locales:** Python 3.11+ y dependencias de [requirements.txt](requirements.txt) (`pip install -r requirements.txt`).

---

## Puertos Utilizados (en cada Máquina Virtual)

| Servicio | Puerto | Protocolo / Uso | Firewall (`ufw`) |
| :--- | :--- | :--- | :--- |
| SSH | `22` | Administración remota de cada VM | `22/tcp ALLOW` |
| `node_server.py` (Interno / CLI) | `8080` | HTTP (`/api/status`, `/api/logs`), WebSocket `/ws` y puente inter-nodo `/ws/node` | `8080/tcp ALLOW` |
| `node_server.py` (HTTPS / WSS) | `8443` | **HTTPS y WSS con TLS SAN** (Contexto Seguro por IP de VM) | `8443/tcp ALLOW` |
| WebRTC P2P (ICE / SRTP / SCTP) | `1024:65535` | Tráfico P2P directo entre pares y subred LAN | `1024:65535/udp ALLOW` y `from 192.168.1.0/24` |

---

## Despliegue Reproducible en las 2 Máquinas Virtuales (VirtualBox)

1. Copia el repositorio en ambas VMs (`192.168.1.38` para `nodo-a` y `192.168.1.39` para `nodo-b`) y ejecuta el aprovisionamiento idempotente (configura `hostname`, `/etc/hosts`, `ufw` y servicio `systemd`):
   ```bash
   # En VM 1 (192.168.1.38 - nodo-a):
   sudo bash deploy/provision_vm.sh nodo-a

   # En VM 2 (192.168.1.39 - nodo-b):
   sudo bash deploy/provision_vm.sh nodo-b
   ```
2. Verifica en cada VM que el servicio `systemd` arrancó correctamente y revisa sus logs en vivo:
   ```bash
   sudo systemctl status mensajero-webrtc
   sudo journalctl -u mensajero-webrtc -f
   ```
3. También puedes levantar y aprovisionar ambas VMs automáticamente desde cero con Vagrant:
   ```bash
   vagrant up
   ```

---

## Comandos para Ejecutar y Probar el Avance de Fase 2 (Sin Interfaz / Consola)

1. **Demostración automatizada (consola + logs en ambos nodos):**
   ```bash
   python scripts/demo_fase2_consola.py
   # Con sockets TCP reales en localhost:
   python scripts/demo_fase2_consola.py --tcp
   ```
2. **Suite de pruebas automatizadas (`pytest`):**
   ```bash
   pytest -v tests/test_signaling_nodes.py
   ```
3. **Prueba interactiva manual en consola contra las dos VMs encendidas:**
   ```bash
   # Terminal 1 (conectado a nodo-a):
   python scripts/cli_client.py --url ws://192.168.1.38:8080/ws --user Alice --room general

   # Terminal 2 (conectado a nodo-b):
   python scripts/cli_client.py --url ws://192.168.1.39:8080/ws --user Bob --room general
   ```
4. **Consultar estado y logs HTTP de ambos nodos:**
   ```bash
   curl http://192.168.1.38:8080/api/status
   curl http://192.168.1.39:8080/api/logs
   ```

---

## Estructura del Repositorio (Primera Entrega)

```text
Laboratorio-Mensajero-WebRTC-en-m-quinas-virtuales/
├── Vagrantfile                  # Creación reproducible de las 2 VMs en VirtualBox
├── requirements.txt
├── README.md
├── BITACORA.md
├── deploy/
│   ├── provision_vm.sh          # Aprovisionamiento (/etc/hosts, Python, ufw, systemd)
│   └── mensajero-webrtc.service # Unidad systemd para arranque automático
├── server/
│   ├── __init__.py
│   └── node_server.py           # HTTP :8080, HTTPS/WSS :8443 (TLS SAN), /ws y puente /ws/node
├── scripts/
│   ├── cli_client.py            # Cliente de consola interactivo (Fase 2)
│   └── demo_fase2_consola.py    # Demostración automatizada Fase 2 + logs de ambos nodos
├── tests/
│   └── test_signaling_nodes.py  # Suite pytest (puente, consola, señalización 4 pares, TLS SAN)
└── docs/
    ├── Informe_Investigacion_WebRTC_UTP.pdf
    └── uml/                     # Fuentes .puml y exportaciones .png
```
