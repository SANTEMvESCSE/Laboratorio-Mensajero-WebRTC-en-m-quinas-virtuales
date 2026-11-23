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
