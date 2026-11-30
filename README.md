# Mensajero WebRTC Distribuido — Laboratorio UTP (VirtualBox + RETO)

Aplicación distribuida de comunicación en tiempo real sobre **dos máquinas virtuales en Oracle VirtualBox (`nodo-a` y `nodo-b`)** conectadas en red Adaptador Puente / LAN (`192.168.1.0/24`: `192.168.1.38` y `192.168.1.39`), con señalización WebSocket inter-nodo por nombre (`/etc/hosts`), comunicación directa P2P WebRTC (audio, video, chat por `RTCDataChannel`, transferencia fragmentada de archivos de 20 MB+ con verificación SHA-256) y **RETO completo** (videollamada grupal en malla de 4+ participantes, *Perfect Negotiation*, control dinámico de bitrate y compartir pantalla con `getDisplayMedia()`).

> **Regla de historial Git:** El informe de investigación ([docs/Informe_Investigacion_WebRTC_UTP.pdf](docs/Informe_Investigacion_WebRTC_UTP.pdf)) y los diagramas UML ([docs/uml/](docs/uml/)) se registraron en los primeros commits antes de cualquier archivo de código fuente.

---

## Documentación Entregada

| Documento | Ubicación | Descripción |
| :--- | :--- | :--- |
| **Informe de Investigación (Fase 1)** | [docs/Informe_Investigacion_WebRTC_UTP.pdf](docs/Informe_Investigacion_WebRTC_UTP.pdf) | Respuestas con fuentes RFC/W3C/VirtualBox a las 6 capas y Bloques A–H (7 páginas, máximo 10). |
| **Documento Final (Entrega)** | [docs/Documento_Final_WebRTC_UTP.pdf](docs/Documento_Final_WebRTC_UTP.pdf) | Manual Técnico de VirtualBox con capturas reales, Manual de Usuario y Explicación del Proyecto + RETO. |
| **Diagramas UML** | [docs/uml/](docs/uml/) | Fuentes `.puml` y exportaciones `.png` (componentes, despliegue VirtualBox, secuencias y estados). |
| **Bitácora de Trabajo** | [BITACORA.md](BITACORA.md) | Registro por sesión con problemas resueltos y declaración de uso de IA. |

---

## Requisitos

- **Virtualización (entorno objetivo):** Oracle VirtualBox con dos máquinas virtuales Ubuntu/Debian 64-bit (2 vCPU y 1 GB RAM para `nodo-a` Ubuntu Server; 2 vCPU y 2 GB RAM para `nodo-b` Ubuntu Desktop; opcionalmente Vagrant para crearlas automáticamente con [Vagrantfile](Vagrantfile)).
- **En el anfitrión / pruebas locales:** Python 3.11+ y dependencias de [requirements.txt](requirements.txt) (`pip install -r requirements.txt`).
- **Navegador web en el anfitrión:** Chrome, Edge o Firefox moderno con soporte WebRTC.

---

## Puertos Utilizados (en cada Máquina Virtual)

| Servicio | Puerto | Protocolo / Uso | Firewall (`ufw`) |
| :--- | :--- | :--- | :--- |
| SSH | `22` | Administración remota de cada VM | `22/tcp ALLOW` |
| `node_server.py` (Interno / CLI) | `8080` | HTTP estático, `/api/status`, `/api/logs`, puente inter-nodo `/ws/node` | `8080/tcp ALLOW` |
| `node_server.py` (Navegador HTTPS) | `8443` | **HTTPS y WSS con TLS SAN** (Contexto Seguro para cámara/mic/pantalla por IP) | `8443/tcp ALLOW` |
| WebRTC P2P (ICE / SRTP / SCTP) | `1024:65535` | Flujos directos de audio, video, chat y archivos entre navegadores | `1024:65535/udp ALLOW` y `from 192.168.1.0/24` |

---

## Instrucciones de Ejecución

### Opción 1: Despliegue en tus 2 Máquinas Virtuales de VirtualBox (Recomendada)
Con las IPs configuradas (`192.168.1.38` para `nodo-a` y `192.168.1.39` para `nodo-b`):
1. Copia el repositorio a ambas VMs y ejecuta el script de aprovisionamiento en cada una:
   ```bash
   # En VM 1 (192.168.1.38 - nodo-a):
   sudo bash deploy/provision_vm.sh nodo-a

   # En VM 2 (192.168.1.39 - nodo-b):
   sudo bash deploy/provision_vm.sh nodo-b
   ```
2. Verifica en cada VM que el servicio `systemd` quedó activo:
   ```bash
   sudo systemctl status mensajero-webrtc
   sudo journalctl -u mensajero-webrtc -f
   ```

### Opción 2: Creación Automática de las 2 VMs con Vagrant
```bash
vagrant up
```

---

## Pruebas de Fase 2 (Sin Interfaz / Consola)

1. **Demostración automatizada (consola + logs de ambos nodos):**
   ```bash
   python scripts/demo_fase2_consola.py
   # O usando sockets TCP reales en localhost:
   python scripts/demo_fase2_consola.py --tcp
   ```
2. **Suite de pruebas automatizadas (`pytest`):**
   ```bash
   pytest -v tests/test_signaling_nodes.py
   ```
3. **Pruebas de calidad en vivo contra las dos VMs (`192.168.1.38` y `192.168.1.39`):**
   ```bash
   python scripts/qa_verify_vms.py
   ```
4. **Prueba interactiva manual contra las dos VMs encendidas:**
   ```bash
   python scripts/cli_client.py --url ws://192.168.1.38:8080/ws --user Alice --room general
   python scripts/cli_client.py --url ws://192.168.1.39:8080/ws --user Bob --room general
   ```

---

## Cómo Probar Fase 3 y el RETO (4+ Participantes y Pantalla Compartida)

1. En VirtualBox, inicia **`VM-SERVER`** (`192.168.1.38`) y **`VM-CLIENTE`** (`192.168.1.39`) directamente desde el Administrador de VirtualBox; en la ventana de `VM-CLIENTE`, activa la cámara web en **Dispositivos → Cámaras web → ASUS FHD webcam**.
2. Abre los navegadores repartidos entre ambas VMs usando **HTTPS (`:8443`)** (aceptando el certificado local la primera vez):
   - En tu **PC Windows** (Cliente A → VM 1): abre `https://192.168.1.38:8443` (`nodo-a`, usuario por defecto `Alice`).
   - En el **escritorio de VM 2 (`192.168.1.39`)**: haz doble clic en **Mensajero WebRTC (nodo-b)** o ejecuta `abrir-mensajero` en su terminal (habilita el micrófono en PulseAudio y abre Google Chrome en `https://192.168.1.39:8443`, usuario automático `Bob`).
   - Para el **RETO (4 participantes)**: abre 2 pestañas más en tu PC Windows apuntando a `:8443` de `192.168.1.38` y `192.168.1.39`.
3. Si algún navegador tiene cámara/micrófono ocupado o ausente, la interfaz te permite seguir recibiendo audio/video remoto e iniciar videollamada con los dispositivos disponibles en cada equipo.
4. Conecta los 4 participantes a la misma sala (`sala-reto` o `general`), verifica la cuadrícula 2×2 y el ajuste automático a `450 kbps/par`. Al pulsar **📴 Colgar**, el recuadro propio queda vacío (`Media inactivo`) y desaparece por completo para los demás participantes.
5. Presiona **🖥️ Compartir Pantalla** en uno de los participantes para verlo en la **Vista destacada (Spotlight)** superior y comprobar el bloqueo si otro usuario intenta compartir al mismo tiempo.
6. Envía mensajes por el chat P2P y prueba **⚡ Enviar 20 MB** o archivos de audio, video, imagen y texto para comprobar la barra de progreso, el sello `SHA-256 ✓` y la reproducción integrada.

---

## Video de Demostración (Máximo 5 Minutos)

- **Enlace al video de demostración:** [Ver demostración en YouTube](https://www.youtube.com/watch?v=uTd9lRv49qY) (`https://www.youtube.com/watch?v=uTd9lRv49qY`) — demostración del encendido y estado de las dos VMs VirtualBox, chat P2P, videollamada 1-a-1 y grupal de 4 participantes + pantalla compartida, limpieza al colgar y envío de archivos de audio, video, texto y 20 MB+.

---

## Problemas Conocidos y Consideraciones

- **Advertencia de certificado en navegador:** Al abrir `https://192.168.1.38:8443` y `https://192.168.1.39:8443`, el navegador muestra una advertencia porque el certificado TLS SAN es autofirmado localmente; basta con aceptar la excepción una vez para habilitar `getUserMedia()`, `getDisplayMedia()` y `WSS` en Contexto Seguro.
- **Uso en otra subred LAN:** Ambas VMs operan con **Adaptador Puente (Bridged)** en la LAN `192.168.1.0/24` (`192.168.1.38` y `192.168.1.39`). Si las trasladas a otra subred, pasa tus IPs explícitas con `sudo bash deploy/provision_vm.sh <nodo-a|nodo-b> <mi_ip> <ip_par>`.

---

## Estructura del Repositorio

```text
Mensajero_WebRTC_U/
├── Vagrantfile                 # Creación reproducible de las 2 VMs en VirtualBox
├── requirements.txt
├── README.md
├── BITACORA.md
├── deploy/
│   ├── provision_vm.sh         # Aprovisionamiento (/etc/hosts, Python, ufw, systemd)
│   └── mensajero-webrtc.service # Unidad systemd para arranque automático
├── server/
│   ├── __init__.py
│   └── node_server.py          # HTTP :8080, HTTPS/WSS :8443 (TLS SAN), /ws, puente /ws/node
├── public/
│   ├── index.html
│   ├── css/styles.css
│   └── js/
│       ├── app.js              # Señalización, Perfect Negotiation, medios y chat DataChannel
│       ├── file_transfer.js    # Fragmentación 16 KB, buffer control, SHA-256 y reproductor
│       └── mesh_reto.js        # Malla 4+ participantes, bitrate dinámico, pantalla compartida y demo
├── scripts/
│   ├── cli_client.py           # Cliente de consola interactivo (Fase 2)
│   ├── demo_fase2_consola.py   # Demostración automatizada Fase 2 + logs
│   └── qa_verify_vms.py        # Verificación QA en vivo sobre las 2 VMs (HTTPS, WSS, RETO)
├── tests/
│   └── test_signaling_nodes.py # Suite pytest (8 pruebas: puente, consola, sala 4 pares, pantalla, 20 MB, TLS SAN, resync y colgado)
└── docs/
    ├── Informe_Investigacion_WebRTC_UTP.pdf
    ├── Documento_Final_WebRTC_UTP.pdf
    └── uml/                    # Fuentes .puml y exportaciones .png
```
