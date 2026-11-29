# Bitácora de Trabajo — Laboratorio Mensajero WebRTC en Máquinas Virtuales VirtualBox

**Estudiante:** Santiago Enriquez Martinez (Ingeniería de Sistemas y Computación — UTP)  
**Asignatura:** Sistemas Distribuidos  
**Docente:** Felipe Gutiérrez Isaza (`Fgutierrez@utp.edu.co`)  
**Repositorio:** `Mensajero_WebRTC_U`

> **Declaración de uso de herramientas de IA:**  
> Durante el desarrollo de este laboratorio se utilizó un asistente de inteligencia artificial como apoyo para estructurar búsquedas de RFCs/especificaciones W3C, validar cálculos de ancho de banda y diagramas UML en PlantUML, generar el soporte de certificados TLS X.509 SAN en Python Tornado para habilitar *Secure Context* sobre IPs de máquinas virtuales, redactar los scripts de aprovisionamiento para VirtualBox y verificar las pruebas automatizadas y documentos PDF. Toda decisión arquitectónica, código, prueba y sustentación ha sido revisada y comprendida en su totalidad por el estudiante.

---

## Fase 1: Investigación y Diseño de Arquitectura (12 – 17 de noviembre de 2026)

### Sesión 1 — 12 de noviembre de 2026 (2.5 horas)
- **Qué se hizo:** Lectura de la guía (`Laboratorio_Mensajero_WebRTC_UTP.docx`), análisis de las 6 capas, selección de **dos máquinas virtuales con Oracle VirtualBox** (ya existentes en el equipo del estudiante) y desarrollo de las preguntas comunes y específicas del Bloque A (hipervisores Tipo 1/2, modos de red NAT vs. Host-Only vs. Bridged, `/etc/hosts`, `Vagrantfile`, `systemd`, `ufw`, recursos del anfitrión).
- **Problema encontrado:** Al abrir la interfaz web por la IP de una máquina virtual (`192.168.1.38`) en lugar de `localhost`, los navegadores bloquean `getUserMedia()` y `getDisplayMedia()` por falta de *Contexto Seguro* (HTTPS).
- **Cómo se resolvió:** Se diseñó la generación automática de certificados X.509 con extensión SAN (*Subject Alternative Name*) dentro del servidor Python Tornado para servir HTTPS/WSS nativo en el puerto `8443` de cada VM.

### Sesión 2 — 14 de noviembre de 2026 (3.0 horas)
- **Qué se hizo:** Investigación de WebRTC (RFC 8825, RFC 8829 JSEP, SDP RFC 8866, ICE RFC 8445, STUN/TURN RFC 8489/8656), WebSocket (RFC 6455) frente a polling/SSE/MQTT, captura de medios en VMs vs. navegador del anfitrión, contraste de códecs (MirrorFly vs. RFC 7742 / RFC 6716 / MDN) y cálculo de ancho de banda para 480p y 720p.
- **Problema encontrado:** El blog de MirrorFly no detalla qué códecs son obligatorios (MTI) para interoperabilidad entre navegadores.
- **Cómo se resolvió:** Se contrastó con **RFC 7742** (MTI VP8 y H.264 Constrained Baseline) y **RFC 6716** (Opus).

### Sesión 3 — 16 de noviembre de 2026 (3.5 horas)
- **Qué se hizo:** Investigación de los bloques E, F y H (RETO): `RTCDataChannel` (RFC 8831), fragmentación de 16 KB, `bufferedAmountLowThreshold`, integridad SHA-256, comparación Malla vs. SFU vs. MCU para 4 participantes en dos VMs, patrón *Perfect Negotiation* y `getDisplayMedia()`.
- **Problema encontrado:** Decidir entre Malla y SFU cuando se corre sobre dos VMs de 1 GB RAM cada una, evitando desplegar una tercera VM pesada de medios.
- **Cómo se resolvió:** Para 4 participantes en malla ($6$ conexiones, $3$ subidas limitadas a $450\text{ kbps}$ por cliente), la malla + *Perfect Negotiation* (`polite = localPeerId < remotePeerId`) no consume CPU multimedia en las VMs y evita colisiones *glare*.

### Sesión 4 — 17 de noviembre de 2026 (3.0 horas — Mañana)
- **Qué se hizo:** Diseño y exportación de los 6 diagramas UML en `docs/uml/` (`componentes`, `despliegue`, `secuencia_llamada`, `secuencia_archivos`, `secuencia_reto_sala`, `estados_conexion`), compilación de `docs/Informe_Investigacion_WebRTC_UTP.pdf` (7 páginas, máximo 10) e inicialización de Git con Commits 1 y 2 previos al código.
- **Problema encontrado:** Verificar visualmente que las flechas del diagrama de componentes y despliegue no cruzaran bloques de módulos o VMs.
- **Cómo se resolvió:** Se ajustaron coordenadas SVG en `render_uml.py` y se inspeccionaron las imágenes PNG exportadas.

---

## Fase 2: Infraestructura VirtualBox, Servidor TLS y Avance sin Interfaz (17 de noviembre de 2026)

### Sesión 5 — 17 de noviembre de 2026 (3.5 horas — Tarde)
- **Qué se hizo:** Implementación de `Vagrantfile`, `deploy/provision_vm.sh` (hostname, `/etc/hosts`, `ufw` 22/8080/8443, `systemd`), `deploy/mensajero-webrtc.service`, `deploy/guia_virtualbox_paso_a_paso.md`, `server/node_server.py` (HTTP `:8080`, HTTPS/WSS `:8443` con certificado X.509 SAN, `/ws` y puente `/ws/node`), `scripts/cli_client.py`, `scripts/demo_fase2_consola.py` y `tests/test_signaling_nodes.py`.
- **Problema encontrado:**
  1. Evitar entregas duplicadas si `nodo-a` y `nodo-b` abren enlaces WebSocket mutuos en `/ws/node`.
  2. `asyncio.run()` falla en entornos Windows aislados al invocar `socket.socketpair()`.
- **Cómo se resolvió:**
  1. `send_to_peer_node()` usa un único enlace activo y `mark_bridge_id()` deduplica por `msgId`.
  2. Se incorporó `InMemoryCluster` + `run_sync()` para validar el protocolo JSON sin depender de loopback en el sandbox, manteniendo además el modo `--tcp` para las VMs reales.

---

## Fase 3 y RETO: Interfaz Web, Videollamada Grupal, Archivos 20 MB+ y Pantalla Compartida (17 de noviembre de 2026)

### Sesión 6 — 17 de noviembre de 2026 (4.0 horas — Tarde/Noche)
- **Qué se hizo:** Desarrollo de `public/index.html`, `public/css/styles.css`, `public/js/app.js`, `public/js/file_transfer.js` y `public/js/mesh_reto.js`: chat P2P por `RTCDataChannel`, videollamada 1-a-1 y grupal de 4+ participantes en malla con *Perfect Negotiation*, control dinámico de bitrate (`setParameters`), flujo sintético Canvas/WebAudio, envío fragmentado (16 KB) de archivos de 20 MB+ con `bufferedAmountLowThreshold` y SHA-256, reproductor integrado de audio/video/imagen/texto, pantalla compartida con `getDisplayMedia()` + `replaceTrack()` + `onended` + bloqueo único de sala, y alertas visibles de error.
- **Problema encontrado:** `crypto.subtle` se desactiva en navegadores si alguien abre por HTTP plano en IP de VM (`:8080`) en vez de HTTPS (`:8443`).
- **Cómo se resolvió:** Además de servir HTTPS/WSS nativo en `:8443`, se incluyó cálculo SHA-256 puro en JavaScript (`sha256FallbackBytes`) como respaldo.

---

## Documentación Final y Verificación Integral (17 de noviembre de 2026)

### Sesión 7 — 17 de noviembre de 2026 (2.0 horas — Noche)
- **Qué se hizo:** Captura de las 7 pantallas reales en `docs/screenshots/`, generación de `docs/Documento_Final_WebRTC_UTP.pdf` (Manual Técnico de VirtualBox, Manual de Usuario y Explicación del Proyecto + RETO), actualización de `README.md` y reconstrucción limpia de los 8 commits cronológicos en Git verificando que el Informe de Investigación aparezca antes que el primer código.
- **Problema encontrado:** Al cambiar la plataforma objetivo de contenedores a las dos máquinas virtuales VirtualBox del estudiante, era necesario regenerar el informe de investigación y la historia de Git para mantener coherencia estricta desde el primer commit.
- **Cómo se resolvió:** Se actualizaron el informe, los diagramas UML, los archivos de aprovisionamiento `Vagrantfile` / `deploy/` y se reconstruyó la historia cronológica de 8 commits validando las 6 pruebas `pytest` y la demostración de Fase 2.

---

### Sesión 8 — 28 de noviembre de 2026 (2.0 horas)
- **Qué se hizo:** Auditoría de calidad (QA) integral sobre las dos VMs en ejecución (`192.168.1.38` y `192.168.1.39`), implementación de canales `RTCDataChannel` simétricos pre-negociados (`negotiated: true`, `id: 0/1`), *rollback* explícito e *ICE restart* automático en *Perfect Negotiation*, cabeceras `Cache-Control: no-cache` en `server/node_server.py`, detección automática de usuario `Bob` en `nodo-b`, lanzador `abrir-mensajero` + acceso directo en el escritorio de `VM-CLIENTE`, y creación de `scripts/qa_verify_vms.py` (6 verificaciones en vivo) junto con la prueba `test_07` en `tests/test_signaling_nodes.py` (7/7).
- **Problema encontrado:** Al actualizar archivos JS entre pruebas, el navegador podía retener caché previa o sufrir desincronización de `DataChannel` cuando el participante remoto iniciaba después de una pantalla compartida; además `VM-CLIENTE` requería un comando simple para lanzar Google Chrome hacia `https://192.168.1.39:8443`.
- **Cómo se resolvió:** Se agregaron cabeceras `no-cache`, pistas activas de pantalla compartida para participantes tardíos, canales pre-negociados `id: 0/1`, `replaceTrack` con respaldo por transceivers y el lanzador `/usr/local/bin/abrir-mensajero`, verificando todo en vivo contra ambas VMs (`6/6` en `qa_verify_vms.py` y `7/7` en `pytest`).

### Sesión 9 — 28–29 de noviembre de 2026 (2.5 horas)
- **Qué se hizo:** Eliminación del flujo sintético Canvas/WebAudio en la interfaz principal para priorizar cámara y micrófono reales en todos los participantes; habilitación de audio de entrada (`--audio-in on`) y passthrough USB/cámara web en `VM-CLIENTE` junto con el ajuste en `/usr/local/bin/abrir-mensajero` para activar captura PulseAudio; implementación de limpieza completa al colgar (`clearVideoElement`, `.video-empty`, `removeAllRemoteTiles`, señal P2P `hangup` por `RTCDataChannel`, desmontaje de listeners antes de `RTCPeerConnection.close()` para evitar reaparición de recuadros y `_evict_peer_from_room_local()` en `server/node_server.py`); adición de `test_08` en `tests/test_signaling_nodes.py` (`8/8` aprobadas), prueba E2E con dos navegadores reales y actualización integral de diagramas UML, `README.md` y `docs/Documento_Final_WebRTC_UTP.pdf`.
- **Problema encontrado:**
  1. En `VM-CLIENTE`, sin habilitar audio de entrada ni cámara web en VirtualBox, Chrome no capturaba video/micrófono reales, y lanzar la VM GUI desde consola de fondo ocultaba su ventana en Preview.
  2. Al colgar la llamada, el `<video>` local podía conservar el último fotograma pintado y eventos tardíos (`onconnectionstatechange` / `ontrack`) de `RTCPeerConnection` podían recrear el recuadro remoto ya eliminado.
- **Cómo se resolvió:**
  1. Se habilitó `--audio-in on`, USB xHCI y cámara web desde el menú interactivo **Dispositivos → Cámaras web** iniciando `VM-CLIENTE` desde VirtualBox Manager.
  2. Se detuvieron todas las pistas limpiando los elementos `<video>` con `.video-empty`, se desvincularon los manejadores antes de cerrar cada `RTCPeerConnection`, se bloqueó la re-creación tardía con `recentlyLeftPeers` y se sincronizó la señal instantánea `hangup` + `leave-room` entre ambos nodos.
