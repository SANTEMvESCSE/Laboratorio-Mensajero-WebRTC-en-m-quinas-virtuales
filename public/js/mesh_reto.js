/* Módulo del RETO: Malla WebRTC de 4+ participantes, control dinámico de bitrate,
 * cuadrícula adaptable y compartir pantalla con getDisplayMedia() + Spotlight + bloqueo de sala.
 */

(function () {
  "use strict";

  function getGridElement() {
    return document.getElementById("video-grid");
  }

  function updateGridCount() {
    const grid = getGridElement();
    if (!grid) return;
    const totalTiles = grid.querySelectorAll(".video-tile").length;
    if (totalTiles <= 1) grid.dataset.count = "1";
    else if (totalTiles === 2) grid.dataset.count = "2";
    else if (totalTiles === 3) grid.dataset.count = "3";
    else if (totalTiles === 4) grid.dataset.count = "4";
    else grid.dataset.count = "many";
  }

  function clearVideoElement(videoEl) {
    if (!videoEl) return;
    try {
      videoEl.pause();
    } catch (_e) {}
    videoEl.srcObject = null;
    videoEl.removeAttribute("src");
    videoEl.removeAttribute("poster");
    videoEl.classList.add("video-empty");
    try {
      videoEl.load();
    } catch (_e) {}
  }

  function safePlayRemoteVideo(vid) {
    if (!vid || !vid.srcObject) return;
    const p = vid.play();
    if (p && typeof p.catch === "function") {
      p.catch(() => {
        vid.muted = true;
        vid.play().catch(() => {});
        if (!vid._unlockAudioAttached) {
          vid._unlockAudioAttached = true;
          const unlock = () => {
            vid.muted = false;
            vid.play().catch(() => {});
          };
          document.addEventListener("click", unlock, { once: true });
        }
      });
    }
  }

  function ensureRemoteTile(peerInfo, stream) {
    const grid = getGridElement();
    if (!grid) return null;
    const tileId = `remote-tile-${peerInfo.peerId}`;
    let tile = document.getElementById(tileId);
    if (!tile) {
      tile = document.createElement("div");
      tile.id = tileId;
      tile.className = "video-tile";

      const video = document.createElement("video");
      video.id = `remote-video-${peerInfo.peerId}`;
      video.autoplay = true;
      video.playsInline = true;
      tile.appendChild(video);

      const overlay = document.createElement("div");
      overlay.className = "tile-overlay";

      const nameSpan = document.createElement("span");
      nameSpan.className = "tile-name";
      nameSpan.textContent = peerInfo.username;

      const tags = document.createElement("span");
      tags.className = "tile-tags";

      const nodeTag = document.createElement("span");
      nodeTag.className = "node-tag" + (peerInfo.node === "nodo-b" ? " node-b" : "");
      nodeTag.textContent = peerInfo.node;

      const statusTag = document.createElement("span");
      statusTag.id = `tile-status-${peerInfo.peerId}`;
      statusTag.className = "media-tag";
      statusTag.textContent = "Conectando...";

      tags.appendChild(nodeTag);
      tags.appendChild(statusTag);
      overlay.appendChild(nameSpan);
      overlay.appendChild(tags);
      tile.appendChild(overlay);
      grid.appendChild(tile);
      updateGridCount();
    }
    if (stream && stream.getTracks().length > 0) {
      const vid = document.getElementById(`remote-video-${peerInfo.peerId}`);
      if (vid) {
        vid.classList.remove("video-empty");
        if (vid.srcObject !== stream) {
          if (stream._posterUrl) {
            vid.muted = true;
            vid.poster = stream._posterUrl;
          }
          vid.srcObject = stream;
        }
        safePlayRemoteVideo(vid);
      }
    }
    return tile;
  }

  function attachRemoteStream(peerInfo, stream, connState) {
    ensureRemoteTile(peerInfo, stream);
    updateTileStatus(peerInfo.peerId, connState || "connected");
  }

  function updateTileStatus(peerId, connState) {
    const tag = document.getElementById(`tile-status-${peerId}`);
    if (!tag) return;
    tag.textContent = (connState === "connected" || connState === "completed") ? "P2P Activo" : connState;
  }

  function removeRemoteTile(peerId) {
    const vid = document.getElementById(`remote-video-${peerId}`);
    if (vid) {
      clearVideoElement(vid);
    }
    const tile = document.getElementById(`remote-tile-${peerId}`);
    if (tile && tile.parentNode) {
      tile.parentNode.removeChild(tile);
    }
    updateGridCount();
  }

  function removeAllRemoteTiles() {
    const grid = getGridElement();
    if (!grid) return;
    grid.querySelectorAll(".video-tile").forEach((tile) => {
      if (tile.id === "local-tile") return;
      const vid = tile.querySelector("video");
      if (vid) clearVideoElement(vid);
      if (tile.parentNode) tile.parentNode.removeChild(tile);
    });
    updateGridCount();
  }

  async function applyBandwidthLimits(peersMap, pillBitrateEl) {
    const participantCount = 1 + peersMap.size;
    let maxBitrate = 1500000;
    let scaleDown = 1.0;
    let label = "Bitrate máx: 1500 kbps (1-a-1)";

    if (participantCount === 3) {
      maxBitrate = 800000;
      scaleDown = 1.25;
      label = "Bitrate máx: 800 kbps/par (3 en sala)";
    } else if (participantCount >= 4) {
      maxBitrate = 450000;
      scaleDown = 1.5;
      label = `Bitrate máx: 450 kbps/par (${participantCount} en sala)`;
    }

    if (pillBitrateEl) {
      pillBitrateEl.textContent = label;
    }

    const tasks = [];
    peersMap.forEach((entry) => {
      if (!entry.pc) return;
      entry.pc.getSenders().forEach((sender) => {
        if (!sender.track || sender.track.kind !== "video") return;
        try {
          const params = sender.getParameters();
          if (!params.encodings || params.encodings.length === 0) {
            params.encodings = [{}];
          }
          params.encodings[0].maxBitrate = maxBitrate;
          params.encodings[0].scaleResolutionDownBy = scaleDown;
          tasks.push(sender.setParameters(params).catch(() => {}));
        } catch (_err) {}
      });
    });
    await Promise.all(tasks);
  }

  function showSpotlight(stream, labelText) {
    const area = document.getElementById("spotlight-area");
    const label = document.getElementById("spotlight-label");
    const video = document.getElementById("spotlight-video");
    if (!area || !label || !video) return;
    label.textContent = labelText;
    video.classList.remove("video-empty");
    if (video.srcObject !== stream) {
      if (stream && stream._posterUrl) {
        video.muted = true;
        video.poster = stream._posterUrl;
      }
      video.srcObject = stream;
    }
    area.classList.remove("hidden");
  }

  function hideSpotlight() {
    const area = document.getElementById("spotlight-area");
    const video = document.getElementById("spotlight-video");
    clearVideoElement(video);
    if (area) area.classList.add("hidden");
  }

  function showSpotlightForPeer(peerId, username, peersMap) {
    const entry = peersMap.get(peerId);
    if (entry && entry.remoteStream) {
      showSpotlight(entry.remoteStream, `🖥️ ${username} está compartiendo su pantalla`);
    }
  }

  function onRemoteScreenStarted(msg, localPeerId, peersMap) {
    if (msg.peerId === localPeerId) return;
    showSpotlightForPeer(msg.peerId, msg.username, peersMap);
  }

  async function replaceVideoTrackAcrossPeers(peersMap, newTrack) {
    const ops = [];
    peersMap.forEach((entry) => {
      if (!entry.pc) return;
      let videoTransceiver = null;
      if (typeof entry.pc.getTransceivers === "function") {
        videoTransceiver = entry.pc
          .getTransceivers()
          .find(
            (t) =>
              (t.sender && t.sender.track && t.sender.track.kind === "video") ||
              (t.receiver && t.receiver.track && t.receiver.track.kind === "video")
          );
      }
      const videoSender =
        (videoTransceiver && videoTransceiver.sender) ||
        entry.pc.getSenders().find((s) => s.track && s.track.kind === "video");
      if (videoSender) {
        if (
          newTrack &&
          videoTransceiver &&
          (videoTransceiver.direction === "recvonly" || videoTransceiver.direction === "inactive")
        ) {
          videoTransceiver.direction = "sendrecv";
        }
        ops.push(videoSender.replaceTrack(newTrack).catch(() => {}));
      }
    });
    await Promise.all(ops);
  }

  async function startScreenShare(state, updateMediaButtons, sendSignaling, showError) {
    if (state.activeScreenSharerId && state.activeScreenSharerId !== state.peerId) {
      showError(
        "Pantalla compartida ocupada",
        `${state.activeScreenSharerName || "Otro participante"} ya está compartiendo pantalla en esta sala.`,
        true
      );
      return;
    }

    if (!navigator.mediaDevices || !navigator.mediaDevices.getDisplayMedia) {
      showError(
        "Compartir pantalla no disponible",
        "Tu navegador requiere un contexto seguro (HTTPS o localhost) para usar getDisplayMedia().",
        false
      );
      return;
    }

    let screenStream;
    try {
      screenStream = await navigator.mediaDevices.getDisplayMedia({
        video: { frameRate: { ideal: 15 } },
        audio: false
      });
    } catch (err) {
      showError("Captura de pantalla cancelada", `${err.name || "DisplayError"}: ${err.message}`, true);
      return;
    }

    const screenTrack = screenStream.getVideoTracks()[0];
    if (!screenTrack) return;

    state.screenStream = screenStream;
    state.isSharingScreen = true;
    state.activeScreenSharerId = state.peerId;
    state.activeScreenSharerName = state.username;

    screenTrack.onended = () => {
      stopScreenShare(state, updateMediaButtons, sendSignaling);
    };

    await replaceVideoTrackAcrossPeers(state.peers, screenTrack);
    showSpotlight(screenStream, `🖥️ Tú (${state.username}) estás compartiendo tu pantalla`);

    const btn = document.getElementById("btn-share-screen");
    if (btn) btn.textContent = "🛑 Dejar de Compartir";

    sendSignaling({ type: "screen-share-start", room: state.currentRoom });
    updateMediaButtons();
  }

  async function stopScreenShare(state, updateMediaButtons, sendSignaling) {
    if (!state.isSharingScreen) return;
    state.isSharingScreen = false;
    if (state.activeScreenSharerId === state.peerId) {
      state.activeScreenSharerId = null;
      state.activeScreenSharerName = null;
    }

    if (state.screenStream) {
      state.screenStream.getTracks().forEach((t) => t.stop());
      state.screenStream = null;
    }

    const camTrack = state.localStream ? state.localStream.getVideoTracks()[0] || null : null;
    await replaceVideoTrackAcrossPeers(state.peers, camTrack);
    hideSpotlight();

    const btn = document.getElementById("btn-share-screen");
    if (btn) btn.textContent = "🖥️ Compartir Pantalla";

    if (state.currentRoom) {
      sendSignaling({ type: "screen-share-stop", room: state.currentRoom });
    }
    updateMediaButtons();
  }

  // Modo de demostración interactiva (?demo=connected|call1v1|file20mb|reto4|errors)
  function createDemoCanvasStream(name, nodeName, mode) {
    const canvas = document.createElement("canvas");
    canvas.width = mode === "screen" ? 960 : 640;
    canvas.height = mode === "screen" ? 540 : 360;
    const ctx = canvas.getContext("2d");

    if (mode === "screen") {
      ctx.fillStyle = "#0f172a";
      ctx.fillRect(0, 0, canvas.width, canvas.height);
      ctx.fillStyle = "#1e293b";
      ctx.fillRect(24, 24, 912, 46);
      ctx.fillStyle = "#38bdf8";
      ctx.font = "bold 20px Segoe UI, sans-serif";
      ctx.fillText("Presentación compartida por Mateo (nodo-b) · getDisplayMedia()", 42, 54);
      ctx.fillStyle = "#111827";
      ctx.fillRect(24, 86, 560, 420);
      ctx.fillStyle = "#e2e8f0";
      ctx.font = "16px Consolas, monospace";
      const codeLines = [
        "// Perfect Negotiation + Malla 4 Participantes",
        "const polite = localPeerId < remotePeerId;",
        "await sender.replaceTrack(screenTrack);",
        "await sender.setParameters({",
        "  encodings: [{ maxBitrate: 450000, scaleResolutionDownBy: 1.5 }]",
        "});",
        "// 4 participantes => N*(N-1)/2 = 6 conexiones P2P",
        "// Bitrate optimizado: ~450 kbps por par"
      ];
      codeLines.forEach((ln, i) => ctx.fillText(ln, 44, 132 + i * 32));
      ctx.fillStyle = "#064e3b";
      ctx.fillRect(606, 86, 330, 420);
      ctx.fillStyle = "#6ee7b7";
      ctx.font = "bold 18px Segoe UI, sans-serif";
      ctx.fillText("Estado de las VMs VirtualBox", 626, 126);
      ctx.font = "15px Consolas, monospace";
      ctx.fillStyle = "#ecfdf5";
      ctx.fillText("nodo-a (:8443) <-> nodo-b (:8443)", 626, 170);
      ctx.fillText("Red VirtualBox: 192.168.1.38/.39", 626, 204);
      ctx.fillText("Salas activas: sala-reto (4)", 626, 238);
      ctx.fillText("Bloqueo pantalla: Mateo (nodo-b)", 626, 272);
    } else {
      const grad = ctx.createLinearGradient(0, 0, canvas.width, canvas.height);
      grad.addColorStop(0, nodeName === "nodo-b" ? "#0c4a6e" : "#7c2d12");
      grad.addColorStop(1, "#090f1d");
      ctx.fillStyle = grad;
      ctx.fillRect(0, 0, canvas.width, canvas.height);

      // Silueta estilizada de usuario en videollamada
      ctx.fillStyle = "rgba(255,255,255,0.14)";
      ctx.beginPath();
      ctx.arc(320, 145, 52, 0, Math.PI * 2);
      ctx.fill();
      ctx.beginPath();
      ctx.ellipse(320, 275, 95, 65, 0, Math.PI, 0);
      ctx.fill();

      ctx.fillStyle = "#f8fafc";
      ctx.font = "bold 28px Segoe UI, sans-serif";
      ctx.fillText(name, 28, 52);
      ctx.fillStyle = nodeName === "nodo-b" ? "#7dd3fc" : "#fdba74";
      ctx.font = "600 17px Segoe UI, sans-serif";
      ctx.fillText(`Conectado vía ${nodeName} · WebRTC SRTP`, 28, 82);
    }
    const stream = canvas.captureStream(10);
    stream._posterUrl = canvas.toDataURL("image/png");
    return stream;
  }

  function applyDemoStreamToVideo(videoEl, stream) {
    if (!videoEl || !stream) return;
    videoEl.classList.remove("video-empty");
    videoEl.muted = true;
    if (stream._posterUrl) {
      videoEl.poster = stream._posterUrl;
    }
    videoEl.srcObject = stream;
    videoEl.play().catch(() => {});
  }

  function makeSilentWavBlob() {
    // WAV PCM válido de 1 segundo (8000 Hz, 8-bit mono)
    const sampleRate = 8000;
    const dataLen = sampleRate;
    const buf = new ArrayBuffer(44 + dataLen);
    const dv = new DataView(buf);
    const writeStr = (off, s) => { for (let i = 0; i < s.length; i++) dv.setUint8(off + i, s.charCodeAt(i)); };
    writeStr(0, "RIFF");
    dv.setUint32(4, 36 + dataLen, true);
    writeStr(8, "WAVE");
    writeStr(12, "fmt ");
    dv.setUint32(16, 16, true);
    dv.setUint16(20, 1, true);
    dv.setUint16(22, 1, true);
    dv.setUint32(24, sampleRate, true);
    dv.setUint32(28, sampleRate, true);
    dv.setUint16(32, 1, true);
    dv.setUint16(34, 8, true);
    writeStr(36, "data");
    dv.setUint32(40, dataLen, true);
    for (let i = 0; i < dataLen; i++) {
      dv.setUint8(44 + i, 128 + Math.round(40 * Math.sin((2 * Math.PI * 440 * i) / sampleRate)));
    }
    return new Blob([buf], { type: "audio/wav" });
  }

  function initDemoModeIfRequested() {
    const params = new URLSearchParams(location.search);
    const mode = params.get("demo");
    if (!mode || !window.MensajeroApp) return;

    const app = window.MensajeroApp;
    const { state, el } = app;

    state.nodeName = "nodo-a";
    state.username = "Alice";
    state.peerId = "alice-a";
    state.currentRoom = mode === "reto4" ? "sala-reto" : "general";
    el.inputUsername.value = "Alice";
    el.inputRoom.value = state.currentRoom;
    el.localTileName.textContent = "Alice (Tú)";
    el.localNodeTag.textContent = "nodo-a";
    el.pillNode.textContent = "Nodo: nodo-a";
    el.pillBridge.textContent = "Puente inter-nodo: activo";
    el.pillBridge.className = "pill pill-ok";
    el.pillWs.textContent = "WS: conectado";
    el.pillWs.className = "pill pill-ok";
    el.currentRoomBadge.textContent = state.currentRoom;

    applyDemoStreamToVideo(el.localVideo, createDemoCanvasStream("Alice (Tú)", "nodo-a", "cam"));
    el.localMediaTag.textContent = "Cam ON · Mic ON";
    el.btnStartCall.disabled = false;
    el.btnToggleMic.disabled = false;
    el.btnToggleCam.disabled = false;
    el.btnShareScreen.disabled = false;
    el.btnHangup.disabled = false;
    el.inputChat.disabled = false;
    el.btnSendChat.disabled = false;
    el.chatBadge.textContent = "DataChannel P2P";
    el.chatBadge.className = "badge badge-ok";
    el.fileChannelBadge.textContent = "Listo";
    el.fileChannelBadge.className = "badge badge-ok";
    el.btnSendFile.disabled = false;
    el.btnSend20Mb.disabled = false;
    el.inputFile.disabled = false;

    const basePeers = [
      { peerId: "bob-b", username: "Bob", node: "nodo-b" }
    ];
    if (mode === "reto4") {
      basePeers.push(
        { peerId: "carol-a", username: "Carol", node: "nodo-a" },
        { peerId: "mateo-b", username: "Mateo", node: "nodo-b" }
      );
    }

    basePeers.forEach((p) => {
      state.roomPeersMeta.set(p.peerId, p);
      if (mode !== "connected") {
        ensureRemoteTile(p, createDemoCanvasStream(p.username, p.node, "cam"));
        updateTileStatus(p.peerId, "connected");
      }
    });

    app.renderRoomList([
      { name: "general", count: mode === "reto4" ? 0 : 2 },
      { name: "sala-reto", count: mode === "reto4" ? 4 : 0 }
    ]);
    app.renderPeerList();

    if (mode === "connected") {
      el.pillP2p.textContent = "P2P: DataChannel activo (1/1)";
      el.pillP2p.className = "pill pill-ok";
      app.appendChatSystem("Canal de chat P2P abierto con Bob (nodo-b).");
      app.appendChatBubble("Alice (Tú)", "nodo-a", "Hola Bob! Conectados entre nodo-a y nodo-b.", true);
      app.appendChatBubble("Bob", "nodo-b", "Confirmado Alice, este mensaje viajó directo por RTCDataChannel.", false);
    } else if (mode === "call1v1") {
      el.pillP2p.textContent = "P2P: conectado (1/1)";
      el.pillP2p.className = "pill pill-ok";
      el.pillBitrate.textContent = "Bitrate máx: 1500 kbps (1-a-1)";
      app.appendChatSystem("Videollamada 1-a-1 establecida (SRTP Opus + VP8).");
      app.appendChatBubble("Bob", "nodo-b", "Te veo y te escucho con claridad!", false);
    } else if (mode === "file20mb" && window.FileTransferManager) {
      el.pillP2p.textContent = "P2P: conectado (1/1)";
      el.pillP2p.className = "pill pill-ok";
      const total20 = 20 * 1024 * 1024;
      window.FileTransferManager.updateProgressUI(
        true,
        "Enviado a Bob: prueba_webrtc_20MB.bin",
        total20,
        total20,
        "14.82 MB/s · SHA-256: 9c8e12a4f701... ✓",
        false
      );
      window.FileTransferManager.renderReceivedFile(
        { name: "nota_texto.txt", mime: "text/plain", sha256: "b10a8db164e0754105b7a99be72e3fe5" },
        new Blob(["[UTP Sistemas Distribuidos]\nArchivo de texto verificado por SHA-256 sobre RTCDataChannel."], { type: "text/plain" }),
        true,
        "Bob (nodo-b)"
      );
      const svgImg = '<svg xmlns="http://www.w3.org/2000/svg" width="320" height="100"><rect width="320" height="100" fill="#0c4a6e"/><text x="160" y="55" text-anchor="middle" fill="#fff" font-size="18" font-family="Arial">Imagen recibida por WebRTC P2P</text></svg>';
      window.FileTransferManager.renderReceivedFile(
        { name: "captura_diagrama.svg", mime: "image/svg+xml", sha256: "e3b0c44298fc1c149afbf4c8996fb924" },
        new Blob([svgImg], { type: "image/svg+xml" }),
        true,
        "Bob (nodo-b)"
      );
      window.FileTransferManager.renderReceivedFile(
        { name: "audio_prueba.wav", mime: "audio/wav", sha256: "4f23a91c82b1d2e3a4b5c6d7e8f90123" },
        makeSilentWavBlob(),
        true,
        "Bob (nodo-b)"
      );
      window.FileTransferManager.renderReceivedFile(
        { name: "prueba_webrtc_20MB.bin", size: total20, mime: "application/octet-stream", sha256: "9c8e12a4f70182b34c5d6e7f89012345" },
        new Blob([new Uint8Array(1024)], { type: "application/octet-stream" }),
        true,
        "Bob (nodo-b)"
      );
      app.appendChatSystem("Archivo de 20.00 MB transferido en 1280 fragmentos de 16 KB (SHA-256 ✓).");
    } else if (mode === "reto4") {
      el.pillP2p.textContent = "P2P: conectado (3/3)";
      el.pillP2p.className = "pill pill-ok";
      el.pillBitrate.textContent = "Bitrate máx: 450 kbps/par (4 en sala)";
      showSpotlight(
        createDemoCanvasStream("Mateo", "nodo-b", "screen"),
        "🖥️ Mateo (nodo-b) está compartiendo su pantalla"
      );
      app.appendChatSystem("RETO activo: Malla P2P con 4 participantes (6 conexiones totales) entre nodo-a y nodo-b.");
      app.appendChatBubble("Mateo", "nodo-b", "Compartiendo pantalla con toda la sala!", false);
      app.appendChatBubble("Carol", "nodo-a", "Se ve nítido en el spotlight superior.", false);
    } else if (mode === "errors") {
      el.pillP2p.textContent = "P2P: par desconectado";
      el.pillP2p.className = "pill pill-err";
      updateTileStatus("bob-b", "disconnected");
      app.showError(
        "Permiso de cámara denegado (NotAllowedError)",
        "No se pudo acceder a la cámara del dispositivo; el archivo 'video_clase.mp4' también fue interrumpido al desconectarse Bob (nodo-b).",
        false
      );
      if (window.FileTransferManager) {
        window.FileTransferManager.updateProgressUI(
          true,
          "Archivo interrumpido: video_clase.mp4",
          9437184,
          24117248,
          "Error: par desconectado en fragmento 576/1472",
          false
        );
      }
      app.appendChatSystem("ERROR: El par Bob (nodo-b) se desconectó abruptamente.");
    }
  }

  window.MeshRetoController = {
    clearVideoElement,
    ensureRemoteTile,
    attachRemoteStream,
    updateTileStatus,
    removeRemoteTile,
    removeAllRemoteTiles,
    applyBandwidthLimits,
    showSpotlight,
    hideSpotlight,
    showSpotlightForPeer,
    onRemoteScreenStarted,
    startScreenShare,
    stopScreenShare
  };

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", initDemoModeIfRequested);
  } else {
    initDemoModeIfRequested();
  }
})();
