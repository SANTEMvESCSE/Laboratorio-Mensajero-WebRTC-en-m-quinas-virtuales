/* Núcleo de señalización WebSocket, captura de medios (real/sintético),
 * llamada WebRTC 1-a-1 y chat P2P por RTCDataChannel.
 */

(function () {
  "use strict";

  const RTC_CONFIG = {
    iceServers: [{ urls: "stun:stun.l.google.com:19302" }]
  };

  const state = {
    ws: null,
    connected: false,
    nodeName: "nodo-a",
    bridgeConnected: false,
    peerId: null,
    username: "Alice",
    currentRoom: null,
    localStream: null,
    screenStream: null,
    micEnabled: true,
    camEnabled: true,
    isSharingScreen: false,
    activeScreenSharerId: null,
    activeScreenSharerName: null,
    peers: new Map(), // peerId -> { pc, peerInfo, chatChannel, fileChannel, polite, makingOffer, ignoreOffer, isSettingRemoteAnswerPending, pendingCandidates, remoteStream }
    roomPeersMeta: new Map(), // peerId -> { peerId, username, node }
    syntheticTimer: null,
    acquiringMediaPromise: null
  };

  const el = {
    pillNode: document.getElementById("pill-node"),
    pillBridge: document.getElementById("pill-bridge"),
    pillWs: document.getElementById("pill-ws"),
    pillP2p: document.getElementById("pill-p2p"),
    pillBitrate: document.getElementById("pill-bitrate"),
    errorBanner: document.getElementById("error-banner"),
    errorTitle: document.getElementById("error-title"),
    errorMessage: document.getElementById("error-message"),
    btnCloseError: document.getElementById("btn-close-error"),
    inputUsername: document.getElementById("input-username"),
    inputRoom: document.getElementById("input-room"),
    inputNewRoom: document.getElementById("input-new-room"),
    btnConnect: document.getElementById("btn-connect"),
    btnCreateRoom: document.getElementById("btn-create-room"),
    btnRefreshRooms: document.getElementById("btn-refresh-rooms"),
    chkSynthetic: document.getElementById("chk-synthetic-media"),
    roomList: document.getElementById("room-list"),
    peerList: document.getElementById("peer-list"),
    peerCount: document.getElementById("peer-count"),
    currentRoomBadge: document.getElementById("current-room-badge"),
    spotlightArea: document.getElementById("spotlight-area"),
    spotlightLabel: document.getElementById("spotlight-label"),
    spotlightVideo: document.getElementById("spotlight-video"),
    videoGrid: document.getElementById("video-grid"),
    localVideo: document.getElementById("local-video"),
    localTileName: document.getElementById("local-tile-name"),
    localNodeTag: document.getElementById("local-node-tag"),
    localMediaTag: document.getElementById("local-media-tag"),
    btnStartCall: document.getElementById("btn-start-call"),
    btnToggleMic: document.getElementById("btn-toggle-mic"),
    btnToggleCam: document.getElementById("btn-toggle-cam"),
    btnShareScreen: document.getElementById("btn-share-screen"),
    btnHangup: document.getElementById("btn-hangup"),
    btnTestCamError: document.getElementById("btn-test-cam-error"),
    chatBadge: document.getElementById("chat-channel-badge"),
    chatMessages: document.getElementById("chat-messages"),
    chatForm: document.getElementById("chat-form"),
    inputChat: document.getElementById("input-chat"),
    btnSendChat: document.getElementById("btn-send-chat"),
    fileChannelBadge: document.getElementById("file-channel-badge"),
    inputFile: document.getElementById("input-file"),
    btnSendFile: document.getElementById("btn-send-file"),
    btnSend20Mb: document.getElementById("btn-send-20mb"),
    btnAbortFile: document.getElementById("btn-abort-file")
  };

  let usernameEdited = false;
  el.inputUsername.addEventListener("input", () => {
    usernameEdited = true;
  });

  function showError(title, message, isWarning) {
    el.errorTitle.textContent = title;
    el.errorMessage.textContent = message;
    el.errorBanner.classList.remove("hidden", "warning");
    if (isWarning) el.errorBanner.classList.add("warning");
  }

  function hideError() {
    el.errorBanner.classList.add("hidden");
  }

  function appendChatSystem(text) {
    const div = document.createElement("div");
    div.className = "chat-system";
    div.textContent = text;
    el.chatMessages.appendChild(div);
    el.chatMessages.scrollTop = el.chatMessages.scrollHeight;
  }

  function appendChatBubble(sender, nodeName, text, isSelf) {
    const wrap = document.createElement("div");
    wrap.className = "chat-bubble" + (isSelf ? " self" : "");
    const meta = document.createElement("div");
    meta.className = "chat-meta";
    const now = new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });
    meta.textContent = `${sender} (${nodeName}) · ${now}`;
    const body = document.createElement("div");
    body.textContent = text;
    wrap.appendChild(meta);
    wrap.appendChild(body);
    el.chatMessages.appendChild(wrap);
    el.chatMessages.scrollTop = el.chatMessages.scrollHeight;
  }

  function createSyntheticMediaStream(label, nodeName) {
    const canvas = document.createElement("canvas");
    canvas.width = 640;
    canvas.height = 360;
    const ctx = canvas.getContext("2d");

    if (state.syntheticTimer) {
      clearInterval(state.syntheticTimer);
    }

    let tick = 0;
    const drawFrame = () => {
      tick += 1;
      const grad = ctx.createLinearGradient(0, 0, canvas.width, canvas.height);
      const hue = (nodeName === "nodo-b" ? 205 : 22) + (tick % 40);
      grad.addColorStop(0, `hsl(${hue}, 65%, 22%)`);
      grad.addColorStop(1, "#0f172a");
      ctx.fillStyle = grad;
      ctx.fillRect(0, 0, canvas.width, canvas.height);

      // Rejilla decorativa
      ctx.strokeStyle = "rgba(255,255,255,0.08)";
      for (let x = 0; x < canvas.width; x += 40) {
        ctx.beginPath();
        ctx.moveTo(x, 0);
        ctx.lineTo(x, canvas.height);
        ctx.stroke();
      }

      // Círculo animado simulando actividad de cámara
      const cx = 320 + Math.cos(tick * 0.08) * 140;
      const cy = 175 + Math.sin(tick * 0.06) * 55;
      ctx.fillStyle = "rgba(56, 189, 248, 0.35)";
      ctx.beginPath();
      ctx.arc(cx, cy, 42, 0, Math.PI * 2);
      ctx.fill();
      ctx.strokeStyle = "#7dd3fc";
      ctx.lineWidth = 2;
      ctx.stroke();

      // Texto identificador
      ctx.fillStyle = "#f8fafc";
      ctx.font = "bold 26px Segoe UI, sans-serif";
      ctx.fillText(label, 28, 52);
      ctx.fillStyle = "#fdba74";
      ctx.font = "600 16px Segoe UI, sans-serif";
      ctx.fillText(`Nodo: ${nodeName} · Stream Sintético WebRTC`, 28, 82);
      ctx.fillStyle = "#94a3b8";
      ctx.font = "15px Consolas, monospace";
      ctx.fillText(new Date().toLocaleTimeString(), 28, 330);
    };

    drawFrame();
    state.syntheticTimer = setInterval(drawFrame, 100);
    const stream = canvas.captureStream(15);

    // Añadir pista de audio silenciosa/tono suave por WebAudio
    try {
      const AudioCtx = window.AudioContext || window.webkitAudioContext;
      if (AudioCtx) {
        const audioCtx = new AudioCtx();
        if (audioCtx.state === "suspended") {
          audioCtx.resume().catch(() => {});
        }
        const osc = audioCtx.createOscillator();
        const gain = audioCtx.createGain();
        gain.gain.value = 0.001; // tono casi inaudible para transportar track de audio válido
        osc.connect(gain);
        const dest = audioCtx.createMediaStreamDestination();
        gain.connect(dest);
        osc.start();
        dest.stream.getAudioTracks().forEach((t) => stream.addTrack(t));
      }
    } catch (_err) {
      // Sin soporte de AudioContext en entorno restringido
    }
    return stream;
  }

  async function acquireLocalMedia() {
    if (state.localStream) {
      return state.localStream;
    }
    if (state.acquiringMediaPromise) {
      return state.acquiringMediaPromise;
    }
    state.acquiringMediaPromise = (async () => {
      if (el.chkSynthetic.checked) {
        state.localStream = createSyntheticMediaStream(state.username, state.nodeName);
      } else {
        try {
          if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
            throw new Error("Contexto no seguro o API getUserMedia no disponible.");
          }
          const mediaPromise = navigator.mediaDevices.getUserMedia({
            video: { width: { ideal: 640 }, height: { ideal: 480 } },
            audio: true
          });
          const timeoutPromise = new Promise((_, reject) =>
            setTimeout(() => reject(new Error("Tiempo de espera agotado (2.5s) buscando cámara/micrófono.")), 2500)
          );
          state.localStream = await Promise.race([mediaPromise, timeoutPromise]);
        } catch (err) {
          showError(
            "Sin cámara/micrófono físico o permiso pendiente",
            `${err.name || "MediaError"}: ${err.message}. Se activó flujo sintético Canvas+Audio automático.`,
            true
          );
          el.chkSynthetic.checked = true;
          state.localStream = createSyntheticMediaStream(state.username, state.nodeName);
        }
      }

      el.localVideo.srcObject = state.localStream;
      el.localVideo.play().catch(() => {});
      state.micEnabled = true;
      state.camEnabled = true;
      updateMediaButtons();
      return state.localStream;
    })();
    try {
      return await state.acquiringMediaPromise;
    } finally {
      state.acquiringMediaPromise = null;
    }
  }

  function updateMediaButtons() {
    const hasMedia = Boolean(state.localStream);
    el.btnToggleMic.disabled = !hasMedia;
    el.btnToggleCam.disabled = !hasMedia;
    el.btnShareScreen.disabled = !hasMedia || !state.currentRoom;
    el.btnHangup.disabled = !hasMedia && state.peers.size === 0;
    el.btnToggleMic.textContent = state.micEnabled ? "🎤 Silenciar Mic" : "🔇 Activar Mic";
    el.btnToggleCam.textContent = state.camEnabled ? "📷 Apagar Cámara" : "📷 Encender Cámara";
    el.localMediaTag.textContent = hasMedia
      ? `${state.camEnabled ? "Cam ON" : "Cam OFF"} · ${state.micEnabled ? "Mic ON" : "Mic OFF"}`
      : "Media inactivo";
  }

  function isPeerConnected(pc) {
    const cs = pc.connectionState;
    const ics = pc.iceConnectionState;
    return cs === "connected" || ics === "connected" || ics === "completed";
  }

  function updateP2PStatusUI() {
    let openData = 0;
    let connectedPeers = 0;
    state.peers.forEach((entry) => {
      if (isPeerConnected(entry.pc)) {
        connectedPeers += 1;
      }
      if (entry.chatChannel && entry.chatChannel.readyState === "open") {
        openData += 1;
      }
    });

    if (state.peers.size === 0) {
      el.pillP2p.className = "pill pill-neutral";
      el.pillP2p.textContent = "P2P: sin pares";
    } else if (connectedPeers === state.peers.size) {
      el.pillP2p.className = "pill pill-ok";
      el.pillP2p.textContent = `P2P: conectado (${connectedPeers}/${state.peers.size})`;
    } else {
      el.pillP2p.className = "pill pill-warn";
      el.pillP2p.textContent = `P2P: negociando (${connectedPeers}/${state.peers.size})`;
    }

    const dataReady = openData > 0;
    el.chatBadge.textContent = dataReady ? `DataChannel P2P (${openData})` : "Canal cerrado";
    el.chatBadge.className = dataReady ? "badge badge-ok" : "badge";
    el.inputChat.disabled = !dataReady;
    el.btnSendChat.disabled = !dataReady;

    let fileReady = 0;
    state.peers.forEach((entry) => {
      if (entry.fileChannel && entry.fileChannel.readyState === "open") {
        fileReady += 1;
      }
    });
    el.fileChannelBadge.textContent = fileReady > 0 ? `Listo (${fileReady})` : "Inactivo";
    el.fileChannelBadge.className = fileReady > 0 ? "badge badge-ok" : "badge";
    el.inputFile.disabled = fileReady === 0;
    el.btnSendFile.disabled = fileReady === 0;
    el.btnSend20Mb.disabled = fileReady === 0;
  }

  function sendSignaling(payload) {
    if (state.ws && state.ws.readyState === WebSocket.OPEN) {
      state.ws.send(JSON.stringify(payload));
    }
  }

  function wireDataChannel(peerEntry, channel) {
    if (channel.label === "chat") {
      peerEntry.chatChannel = channel;
      channel.onopen = () => {
        appendChatSystem(`Canal de chat P2P abierto con ${peerEntry.peerInfo.username}.`);
        updateP2PStatusUI();
      };
      channel.onclose = () => updateP2PStatusUI();
      channel.onmessage = (ev) => {
        try {
          const data = JSON.parse(ev.data);
          if (data.type === "chat") {
            appendChatBubble(data.username, data.node, data.text, false);
          }
        } catch (_err) {
          appendChatBubble(peerEntry.peerInfo.username, peerEntry.peerInfo.node, String(ev.data), false);
        }
      };
    } else if (channel.label === "files" && window.FileTransferManager) {
      peerEntry.fileChannel = channel;
      window.FileTransferManager.attachChannel(channel, peerEntry.peerInfo, {
        onStatusChange: updateP2PStatusUI,
        onError: (msg) => showError("Error en transferencia de archivo", msg, false),
        onSystemNote: appendChatSystem
      });
    }
  }

  function getActiveOutgoingTracks() {
    const tracks = [];
    if (state.localStream) {
      state.localStream.getAudioTracks().forEach((t) => tracks.push({ track: t, stream: state.localStream }));
    }
    const screenTrack =
      state.isSharingScreen && state.screenStream ? state.screenStream.getVideoTracks()[0] : null;
    if (screenTrack) {
      tracks.push({ track: screenTrack, stream: state.localStream || state.screenStream });
    } else if (state.localStream) {
      const camTrack = state.localStream.getVideoTracks()[0];
      if (camTrack) {
        tracks.push({ track: camTrack, stream: state.localStream });
      }
    }
    return tracks;
  }

  function ensurePeerConnection(peerInfo) {
    if (state.peers.has(peerInfo.peerId)) {
      return state.peers.get(peerInfo.peerId);
    }

    const pc = new RTCPeerConnection(RTC_CONFIG);
    const polite = state.peerId < peerInfo.peerId;
    const entry = {
      pc,
      peerInfo,
      polite,
      makingOffer: false,
      ignoreOffer: false,
      isSettingRemoteAnswerPending: false,
      retriedIce: false,
      pendingCandidates: [],
      chatChannel: null,
      fileChannel: null,
      remoteStream: new MediaStream()
    };
    state.peers.set(peerInfo.peerId, entry);

    // Adjuntar pistas activas (audio + cámara o pantalla compartida si un par entra tarde)
    getActiveOutgoingTracks().forEach(({ track, stream }) => {
      pc.addTrack(track, stream);
    });

    // Canales simétricos pre-negociados en ambos pares (evita dependencias de rol polite/impolite)
    const chatCh = pc.createDataChannel("chat", { ordered: true, negotiated: true, id: 0 });
    wireDataChannel(entry, chatCh);
    const fileCh = pc.createDataChannel("files", { ordered: true, negotiated: true, id: 1 });
    wireDataChannel(entry, fileCh);

    pc.ondatachannel = (ev) => {
      wireDataChannel(entry, ev.channel);
    };

    pc.onicecandidate = ({ candidate }) => {
      if (candidate) {
        sendSignaling({
          type: "ice-candidate",
          to: peerInfo.peerId,
          room: state.currentRoom,
          candidate: candidate.toJSON ? candidate.toJSON() : candidate
        });
      }
    };

    pc.ontrack = ({ track, streams }) => {
      if (streams && streams[0]) {
        entry.remoteStream = streams[0];
      } else {
        const exists = entry.remoteStream.getTracks().some((t) => t.id === track.id);
        if (!exists) {
          entry.remoteStream.addTrack(track);
        }
      }
      if (window.MeshRetoController) {
        window.MeshRetoController.attachRemoteStream(
          peerInfo,
          entry.remoteStream,
          isPeerConnected(pc) ? "connected" : pc.connectionState || pc.iceConnectionState
        );
        if (state.activeScreenSharerId === peerInfo.peerId) {
          window.MeshRetoController.showSpotlightForPeer(
            peerInfo.peerId,
            state.activeScreenSharerName || peerInfo.username,
            state.peers
          );
        }
      }
    };

    const syncConnState = () => {
      const effectiveState = isPeerConnected(pc)
        ? "connected"
        : pc.connectionState || pc.iceConnectionState || "checking";
      if (pc.iceConnectionState === "failed" && !entry.polite && !entry.retriedIce) {
        entry.retriedIce = true;
        if (typeof pc.restartIce === "function") {
          pc.restartIce();
        }
      }
      if (window.MeshRetoController) {
        window.MeshRetoController.ensureRemoteTile(peerInfo, entry.remoteStream);
        window.MeshRetoController.updateTileStatus(peerInfo.peerId, effectiveState);
      }
      if (effectiveState === "failed" || effectiveState === "disconnected") {
        showError(
          "Conexión P2P inestable o caída",
          `El enlace WebRTC con ${peerInfo.username} pasó a estado '${effectiveState}'.`,
          effectiveState === "disconnected"
        );
      }
      updateP2PStatusUI();
    };

    pc.onconnectionstatechange = syncConnState;
    pc.oniceconnectionstatechange = syncConnState;

    pc.onnegotiationneeded = async () => {
      try {
        entry.makingOffer = true;
        const offer = await pc.createOffer();
        if (pc.signalingState !== "stable") return;
        await pc.setLocalDescription(offer);
        sendSignaling({
          type: "offer",
          to: peerInfo.peerId,
          room: state.currentRoom,
          sdp: { type: pc.localDescription.type, sdp: pc.localDescription.sdp }
        });
      } catch (err) {
        console.error("Error en onnegotiationneeded:", err);
      } finally {
        entry.makingOffer = false;
      }
    };

    if (window.MeshRetoController) {
      window.MeshRetoController.ensureRemoteTile(peerInfo, entry.remoteStream);
      window.MeshRetoController.applyBandwidthLimits(state.peers, el.pillBitrate);
    }
    updateP2PStatusUI();
    return entry;
  }

  function attachLocalTracksToPeer(entry, _stream) {
    if (!entry || !entry.pc) return;
    const existingKinds = new Set(
      entry.pc.getSenders().map((s) => s.track && s.track.kind).filter(Boolean)
    );
    getActiveOutgoingTracks().forEach(({ track, stream }) => {
      if (!existingKinds.has(track.kind)) {
        entry.pc.addTrack(track, stream);
      }
    });
  }

  async function flushPendingCandidates(entry) {
    if (!entry.pendingCandidates || entry.pendingCandidates.length === 0) return;
    const list = entry.pendingCandidates.splice(0, entry.pendingCandidates.length);
    for (const cand of list) {
      try {
        await entry.pc.addIceCandidate(cand);
      } catch (err) {
        console.warn("Error aplicando candidato ICE en cola:", err);
      }
    }
  }

  async function handlePerfectNegotiationSignal(msg) {
    try {
      const senderId = msg.from;
      const meta = state.roomPeersMeta.get(senderId) || {
        peerId: senderId,
        username: msg.fromUsername || senderId,
        node: msg.originNode || "remoto"
      };
      state.roomPeersMeta.set(senderId, meta);
      const entry = ensurePeerConnection(meta);
      const pc = entry.pc;

      if (window.MeshRetoController) {
        window.MeshRetoController.ensureRemoteTile(meta, entry.remoteStream);
      }

      if (msg.type === "offer" || msg.type === "answer") {
        const description = msg.sdp;
        const readyForOffer =
          !entry.makingOffer && (pc.signalingState === "stable" || entry.isSettingRemoteAnswerPending);
        const offerCollision = description.type === "offer" && !readyForOffer;
        entry.ignoreOffer = !entry.polite && offerCollision;
        if (entry.ignoreOffer) {
          return;
        }

        if (description.type === "offer" && !state.localStream) {
          const stream = await acquireLocalMedia();
          attachLocalTracksToPeer(entry, stream);
        }

        if (offerCollision && pc.signalingState !== "stable") {
          try {
            await pc.setLocalDescription({ type: "rollback" });
          } catch (_e) {}
        }

        entry.isSettingRemoteAnswerPending = description.type === "answer";
        await pc.setRemoteDescription(description);
        entry.isSettingRemoteAnswerPending = false;
        await flushPendingCandidates(entry);

        if (description.type === "offer") {
          const answer = await pc.createAnswer();
          await pc.setLocalDescription(answer);
          sendSignaling({
            type: "answer",
            to: senderId,
            room: state.currentRoom,
            sdp: { type: pc.localDescription.type, sdp: pc.localDescription.sdp }
          });
        }
      } else if (msg.type === "ice-candidate" && msg.candidate) {
        if (!pc.remoteDescription || !pc.remoteDescription.type) {
          entry.pendingCandidates.push(msg.candidate);
          return;
        }
        try {
          await pc.addIceCandidate(msg.candidate);
        } catch (err) {
          if (!entry.ignoreOffer) {
            console.warn("Error agregando candidato ICE:", err);
          }
        }
      }
    } catch (err) {
      console.warn("Error en señalización WebRTC:", err);
    }
  }

  function removePeer(peerId, reason) {
    const entry = state.peers.get(peerId);
    const meta = state.roomPeersMeta.get(peerId);
    state.roomPeersMeta.delete(peerId);
    if (entry) {
      try {
        entry.pc.close();
      } catch (_err) {}
      state.peers.delete(peerId);
    }
    if (window.MeshRetoController) {
      window.MeshRetoController.removeRemoteTile(peerId);
      window.MeshRetoController.applyBandwidthLimits(state.peers, el.pillBitrate);
    }
    if (reason && meta) {
      appendChatSystem(`${meta.username} (${meta.node}) se desconectó.`);
      showError("Participante desconectado", `${meta.username} salió de la llamada o perdió conexión.`, true);
    }
    renderPeerList();
    updateP2PStatusUI();
  }

  function renderRoomList(rooms) {
    el.roomList.innerHTML = "";
    if (!rooms || rooms.length === 0) {
      el.roomList.innerHTML = '<li class="muted">Sin salas</li>';
      return;
    }
    rooms.forEach((r) => {
      const li = document.createElement("li");
      const left = document.createElement("span");
      left.textContent = `${r.name} (${r.count})`;
      const btn = document.createElement("button");
      btn.className = "btn-mini";
      btn.textContent = state.currentRoom === r.name ? "Activa" : "Entrar";
      btn.disabled = state.currentRoom === r.name;
      btn.onclick = () => {
        el.inputRoom.value = r.name;
        sendSignaling({ type: "join-room", room: r.name });
      };
      li.appendChild(left);
      li.appendChild(btn);
      el.roomList.appendChild(li);
    });
  }

  function renderPeerList() {
    el.peerList.innerHTML = "";
    const list = [];
    if (state.peerId && state.currentRoom) {
      list.push({ peerId: state.peerId, username: `${state.username} (Tú)`, node: state.nodeName, self: true });
    }
    state.roomPeersMeta.forEach((p) => list.push(p));
    el.peerCount.textContent = String(list.length);

    if (list.length === 0) {
      el.peerList.innerHTML = '<li class="muted">Sin participantes en la sala</li>';
      return;
    }
    list.forEach((p) => {
      const li = document.createElement("li");
      const nameSpan = document.createElement("span");
      nameSpan.textContent = p.username;
      const nodeSpan = document.createElement("span");
      nodeSpan.className = "node-tag" + (p.node === "nodo-b" ? " node-b" : "");
      nodeSpan.textContent = p.node;
      li.appendChild(nameSpan);
      li.appendChild(nodeSpan);
      el.peerList.appendChild(li);
    });
  }

  async function detectNodeMetadata() {
    if (location.protocol === "file:") return;
    if (
      location.protocol === "http:" &&
      location.hostname !== "localhost" &&
      location.hostname !== "127.0.0.1"
    ) {
      showError(
        "Contexto HTTP sin cifrar (:8080)",
        `Para usar cámara, micrófono y compartir pantalla en la VM abre https://${location.hostname}:8443`,
        true
      );
    }
    try {
      const res = await fetch("/api/status");
      if (!res.ok) return;
      const info = await res.json();
      state.nodeName = info.node || "nodo-a";
      state.bridgeConnected = Boolean(info.bridgeConnected);
      el.pillNode.textContent = `Nodo: ${state.nodeName}`;
      el.localNodeTag.textContent = state.nodeName;
      el.pillBridge.textContent = state.bridgeConnected ? "Puente inter-nodo: activo" : "Puente inter-nodo: esperando";
      el.pillBridge.className = state.bridgeConnected ? "pill pill-ok" : "pill pill-warn";
      if (!usernameEdited && el.inputUsername.value === "Alice" && state.nodeName === "nodo-b") {
        el.inputUsername.value = "Bob";
        el.localTileName.textContent = "Bob (Tú)";
      }
    } catch (_err) {}
  }

  function connectWebSocket() {
    const username = el.inputUsername.value.trim() || "Usuario";
    const targetRoom = el.inputRoom.value.trim() || "general";
    state.username = username;
    el.localTileName.textContent = `${username} (Tú)`;

    if (state.ws) {
      if (state.ws.readyState === WebSocket.OPEN && state.peerId && state.username === username) {
        sendSignaling({ type: "join-room", room: targetRoom });
        return;
      }
      state.ws.onclose = null;
      state.ws.onmessage = null;
      try {
        state.ws.close();
      } catch (_e) {}
      state.ws = null;
    }
    Array.from(state.peers.keys()).forEach((pid) => removePeer(pid, false));

    const wsProto = location.protocol === "https:" ? "wss:" : "ws:";
    const wsUrl = `${wsProto}//${location.host}/ws`;
    const ws = new WebSocket(wsUrl);
    state.ws = ws;

    ws.onopen = () => {
      el.pillWs.textContent = "WS: conectado";
      el.pillWs.className = "pill pill-ok";
      sendSignaling({ type: "register", username });
    };

    ws.onmessage = async (ev) => {
      const msg = JSON.parse(ev.data);
      switch (msg.type) {
        case "registered":
          state.peerId = msg.peerId;
          state.nodeName = msg.node;
          state.bridgeConnected = Boolean(msg.bridgeConnected);
          el.pillNode.textContent = `Nodo: ${state.nodeName}`;
          el.localNodeTag.textContent = state.nodeName;
          el.pillBridge.textContent = state.bridgeConnected ? "Puente inter-nodo: activo" : "Puente inter-nodo: esperando";
          el.pillBridge.className = state.bridgeConnected ? "pill pill-ok" : "pill pill-warn";
          el.btnCreateRoom.disabled = false;
          el.btnStartCall.disabled = false;
          renderRoomList(msg.rooms);
          sendSignaling({ type: "join-room", room: targetRoom });
          break;

        case "room-list":
          renderRoomList(msg.rooms);
          break;

        case "room-peers":
          state.currentRoom = msg.room;
          el.currentRoomBadge.textContent = msg.room;
          state.roomPeersMeta.clear();
          Array.from(state.peers.keys()).forEach((pid) => removePeer(pid, false));
          (msg.peers || []).forEach((p) => {
            state.roomPeersMeta.set(p.peerId, p);
          });
          state.activeScreenSharerId = msg.activeScreenSharer || null;
          state.activeScreenSharerName = msg.activeScreenSharerName || null;
          renderPeerList();
          updateMediaButtons();
          appendChatSystem(`Te uniste a la sala '${msg.room}' (${msg.peers.length} par(es) conectado(s)).`);
          // Pre-adquirir medios locales para evitar bloqueo mDNS y garantizar visibilidad bidireccional
          await acquireLocalMedia();
          for (const p of msg.peers || []) {
            ensurePeerConnection(p);
          }
          if (state.activeScreenSharerId && window.MeshRetoController) {
            window.MeshRetoController.showSpotlightForPeer(
              state.activeScreenSharerId,
              state.activeScreenSharerName || state.activeScreenSharerId,
              state.peers
            );
          }
          break;

        case "peer-joined":
          if (msg.peer && msg.peer.peerId !== state.peerId) {
            state.roomPeersMeta.set(msg.peer.peerId, msg.peer);
            renderPeerList();
            appendChatSystem(`${msg.peer.username} (${msg.peer.node}) entró a la sala.`);
            await acquireLocalMedia();
            ensurePeerConnection(msg.peer);
          }
          break;

        case "peer-left":
          removePeer(msg.peerId, true);
          break;

        case "offer":
        case "answer":
        case "ice-candidate":
          await handlePerfectNegotiationSignal(msg);
          break;

        case "screen-share-started":
          state.activeScreenSharerId = msg.peerId;
          state.activeScreenSharerName = msg.username;
          if (window.MeshRetoController) {
            window.MeshRetoController.onRemoteScreenStarted(msg, state.peerId, state.peers);
          }
          appendChatSystem(`🖥️ ${msg.username} está compartiendo su pantalla.`);
          break;

        case "screen-share-stopped":
          state.activeScreenSharerId = null;
          state.activeScreenSharerName = null;
          if (window.MeshRetoController) {
            window.MeshRetoController.hideSpotlight();
          }
          appendChatSystem(`🖥️ ${msg.username} dejó de compartir pantalla.`);
          break;

        case "screen-share-denied":
          showError("Pantalla compartida ocupada", msg.message, true);
          if (state.isSharingScreen && window.MeshRetoController) {
            await window.MeshRetoController.stopScreenShare(state, updateMediaButtons, sendSignaling);
          }
          break;

        case "error":
          showError(`Error (${msg.code || "WS"})`, msg.message, false);
          break;
      }
    };

    ws.onclose = () => {
      el.pillWs.textContent = "WS: desconectado";
      el.pillWs.className = "pill pill-err";
      showError("Señalización desconectada", "Se cerró el canal WebSocket con el servidor.", true);
    };
  }

  async function startCall() {
    hideError();
    const stream = await acquireLocalMedia();
    state.peers.forEach((entry) => {
      attachLocalTracksToPeer(entry, stream);
    });
    if (window.MeshRetoController) {
      window.MeshRetoController.applyBandwidthLimits(state.peers, el.pillBitrate);
    }
    updateMediaButtons();
  }

  function hangupCall() {
    if (state.isSharingScreen && window.MeshRetoController) {
      window.MeshRetoController.stopScreenShare(state, updateMediaButtons, sendSignaling);
    }
    if (state.syntheticTimer) {
      clearInterval(state.syntheticTimer);
      state.syntheticTimer = null;
    }
    if (state.localStream) {
      state.localStream.getTracks().forEach((t) => t.stop());
      state.localStream = null;
      el.localVideo.srcObject = null;
    }
    Array.from(state.peers.keys()).forEach((pid) => removePeer(pid, false));
    if (state.currentRoom) {
      sendSignaling({ type: "leave-room" });
      state.currentRoom = null;
      el.currentRoomBadge.textContent = "Sin sala";
    }
    updateMediaButtons();
    updateP2PStatusUI();
  }

  // Event listeners UI
  el.btnCloseError.addEventListener("click", hideError);
  el.btnConnect.addEventListener("click", connectWebSocket);
  el.btnRefreshRooms.addEventListener("click", () => sendSignaling({ type: "list-rooms" }));
  el.btnCreateRoom.addEventListener("click", () => {
    const r = el.inputNewRoom.value.trim();
    if (r) {
      sendSignaling({ type: "create-room", room: r });
      el.inputNewRoom.value = "";
    }
  });

  el.btnStartCall.addEventListener("click", startCall);
  el.btnHangup.addEventListener("click", hangupCall);

  el.btnToggleMic.addEventListener("click", () => {
    if (!state.localStream) return;
    state.micEnabled = !state.micEnabled;
    state.localStream.getAudioTracks().forEach((t) => {
      t.enabled = state.micEnabled;
    });
    updateMediaButtons();
  });

  el.btnToggleCam.addEventListener("click", () => {
    if (!state.localStream) return;
    state.camEnabled = !state.camEnabled;
    state.localStream.getVideoTracks().forEach((t) => {
      t.enabled = state.camEnabled;
    });
    updateMediaButtons();
  });

  el.btnShareScreen.addEventListener("click", async () => {
    if (!window.MeshRetoController) return;
    if (state.isSharingScreen) {
      await window.MeshRetoController.stopScreenShare(state, updateMediaButtons, sendSignaling);
    } else {
      await window.MeshRetoController.startScreenShare(
        state,
        updateMediaButtons,
        sendSignaling,
        (title, msg, warn) => showError(title, msg, warn)
      );
    }
  });

  el.btnTestCamError.addEventListener("click", () => {
    showError(
      "Error de medios: NotAllowedError",
      "El usuario denegó el acceso a cámara/micrófono o el dispositivo está ocupado. Puedes usar flujo sintético de respaldo.",
      false
    );
  });

  el.chatForm.addEventListener("submit", (ev) => {
    ev.preventDefault();
    const text = el.inputChat.value.trim();
    if (!text) return;
    let sent = 0;
    const payload = JSON.stringify({
      type: "chat",
      username: state.username,
      node: state.nodeName,
      text
    });
    state.peers.forEach((entry) => {
      if (entry.chatChannel && entry.chatChannel.readyState === "open") {
        entry.chatChannel.send(payload);
        sent += 1;
      }
    });
    if (sent > 0) {
      appendChatBubble(`${state.username} (Tú)`, state.nodeName, text, true);
      el.inputChat.value = "";
    } else {
      showError("Chat P2P no disponible", "Aún no hay ningún DataChannel abierto en la sala.", true);
    }
  });

  el.btnSendFile.addEventListener("click", () => {
    const file = el.inputFile.files && el.inputFile.files[0];
    if (!file) {
      showError("Sin archivo seleccionado", "Elige un archivo primero o usa 'Enviar 20 MB'.", true);
      return;
    }
    if (window.FileTransferManager) {
      window.FileTransferManager.sendFileToPeers(file, state.peers, {
        onError: (msg) => showError("Error enviando archivo", msg, false),
        onSystemNote: appendChatSystem
      });
    }
  });

  el.btnSend20Mb.addEventListener("click", () => {
    if (window.FileTransferManager) {
      window.FileTransferManager.sendSynthetic20MB(state.peers, {
        onError: (msg) => showError("Error enviando archivo de 20 MB", msg, false),
        onSystemNote: appendChatSystem
      });
    }
  });

  el.btnAbortFile.addEventListener("click", () => {
    if (window.FileTransferManager) {
      window.FileTransferManager.abortActiveTransfer();
    }
  });

  // Exportar utilidades internas para módulos RETO y modo demostración
  window.MensajeroApp = {
    state,
    el,
    showError,
    hideError,
    appendChatSystem,
    appendChatBubble,
    createSyntheticMediaStream,
    renderRoomList,
    renderPeerList,
    updateP2PStatusUI,
    updateMediaButtons
  };

  detectNodeMetadata();
})();
