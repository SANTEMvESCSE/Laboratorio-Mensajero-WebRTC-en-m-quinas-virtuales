/* Transferencia confiable de archivos (incluidos archivos de 20 MB+) sobre RTCDataChannel.
 * - Fragmentos de 16 KB (16.384 bytes)
 * - Control de flujo con bufferedAmountLowThreshold (64 KB) y marca alta (256 KB)
 * - Verificación de integridad SHA-256 (WebCrypto con respaldo JS puro)
 * - Reproducción/previsualización en línea de audio, video, imágenes y texto
 */

(function () {
  "use strict";

  const CHUNK_SIZE = 16384; // 16 KB
  const HIGH_WATER_MARK = 262144; // 256 KB
  const LOW_WATER_THRESHOLD = 65536; // 64 KB

  let streamSeq = 1;
  let activeAbortController = null;

  const ui = {
    get box() { return document.getElementById("transfer-progress-box"); },
    get label() { return document.getElementById("transfer-label"); },
    get pct() { return document.getElementById("transfer-pct"); },
    get bar() { return document.getElementById("transfer-bar"); },
    get detail() { return document.getElementById("transfer-detail"); },
    get abortBtn() { return document.getElementById("btn-abort-file"); },
    get list() { return document.getElementById("received-files"); }
  };

  // Respaldo SHA-256 puro en JS por si crypto.subtle no está disponible en contextos HTTP LAN
  function sha256FallbackBytes(bytes) {
    const K = new Uint32Array([
      0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5,
      0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174,
      0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
      0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967,
      0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85,
      0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
      0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3,
      0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2
    ]);
    const H = new Uint32Array([
      0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a,
      0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19
    ]);
    const len = bytes.length;
    const bitLenHi = Math.floor((len * 8) / 0x100000000);
    const bitLenLo = (len * 8) >>> 0;
    const paddedLen = Math.ceil((len + 9) / 64) * 64;
    const padded = new Uint8Array(paddedLen);
    padded.set(bytes);
    padded[len] = 0x80;
    const dv = new DataView(padded.buffer);
    dv.setUint32(paddedLen - 8, bitLenHi, false);
    dv.setUint32(paddedLen - 4, bitLenLo, false);

    const W = new Uint32Array(64);
    const rotr = (x, n) => (x >>> n) | (x << (32 - n));

    for (let off = 0; off < paddedLen; off += 64) {
      for (let i = 0; i < 16; i++) W[i] = dv.getUint32(off + i * 4, false);
      for (let i = 16; i < 64; i++) {
        const s0 = rotr(W[i - 15], 7) ^ rotr(W[i - 15], 18) ^ (W[i - 15] >>> 3);
        const s1 = rotr(W[i - 2], 17) ^ rotr(W[i - 2], 19) ^ (W[i - 2] >>> 10);
        W[i] = (W[i - 16] + s0 + W[i - 7] + s1) >>> 0;
      }
      let [a, b, c, d, e, f, g, h] = H;
      for (let i = 0; i < 64; i++) {
        const S1 = rotr(e, 6) ^ rotr(e, 11) ^ rotr(e, 25);
        const ch = (e & f) ^ (~e & g);
        const temp1 = (h + S1 + ch + K[i] + W[i]) >>> 0;
        const S0 = rotr(a, 2) ^ rotr(a, 13) ^ rotr(a, 22);
        const maj = (a & b) ^ (a & c) ^ (b & c);
        const temp2 = (S0 + maj) >>> 0;
        h = g; g = f; f = e; e = (d + temp1) >>> 0;
        d = c; c = b; b = a; a = (temp1 + temp2) >>> 0;
      }
      H[0] = (H[0] + a) >>> 0; H[1] = (H[1] + b) >>> 0;
      H[2] = (H[2] + c) >>> 0; H[3] = (H[3] + d) >>> 0;
      H[4] = (H[4] + e) >>> 0; H[5] = (H[5] + f) >>> 0;
      H[6] = (H[6] + g) >>> 0; H[7] = (H[7] + h) >>> 0;
    }
    return Array.from(H).map((v) => v.toString(16).padStart(8, "0")).join("");
  }

  async function computeSha256Hex(arrayBuffer) {
    if (window.crypto && window.crypto.subtle && typeof window.crypto.subtle.digest === "function") {
      try {
        const hashBuf = await window.crypto.subtle.digest("SHA-256", arrayBuffer);
        return Array.from(new Uint8Array(hashBuf))
          .map((b) => b.toString(16).padStart(2, "0"))
          .join("");
      } catch (_err) {}
    }
    return sha256FallbackBytes(new Uint8Array(arrayBuffer));
  }

  function updateProgressUI(visible, label, bytesDone, bytesTotal, extraText, canAbort) {
    if (!ui.box) return;
    if (!visible) {
      ui.box.classList.add("hidden");
      if (ui.abortBtn) ui.abortBtn.classList.add("hidden");
      return;
    }
    ui.box.classList.remove("hidden");
    if (ui.abortBtn) {
      ui.abortBtn.classList.toggle("hidden", !canAbort);
    }
    const pct = bytesTotal > 0 ? Math.min(100, Math.round((bytesDone / bytesTotal) * 100)) : 0;
    const mbDone = (bytesDone / (1024 * 1024)).toFixed(2);
    const mbTotal = (bytesTotal / (1024 * 1024)).toFixed(2);
    ui.label.textContent = label;
    ui.pct.textContent = `${pct}%`;
    ui.bar.style.width = `${pct}%`;
    ui.detail.textContent = `${mbDone} MB / ${mbTotal} MB · ${extraText}`;
  }

  function clearPlaceholderIfNeeded() {
    if (!ui.list) return;
    const first = ui.list.firstElementChild;
    if (first && first.classList.contains("muted")) {
      ui.list.innerHTML = "";
    }
  }

  function renderReceivedFile(meta, blob, verified, senderLabel) {
    if (!ui.list) return;
    clearPlaceholderIfNeeded();
    const url = URL.createObjectURL(blob);
    const actualSize = meta.size || blob.size;
    const sizeMB = (actualSize / (1024 * 1024)).toFixed(2);
    const mime = (meta.mime || "").toLowerCase();
    const nameLower = (meta.name || "").toLowerCase();

    const card = document.createElement("div");
    card.className = "received-item";

    const head = document.createElement("div");
    head.className = "received-head";
    const title = document.createElement("strong");
    title.textContent = `${meta.name} (${sizeMB} MB)`;
    const badge = document.createElement("span");
    badge.className = verified ? "badge badge-ok" : "badge";
    badge.textContent = verified ? "SHA-256 ✓" : "Sin verificar";
    head.appendChild(title);
    head.appendChild(badge);
    card.appendChild(head);

    const originNote = document.createElement("div");
    originNote.className = "muted";
    originNote.textContent = `De: ${senderLabel} · Hash: ${meta.sha256.slice(0, 14)}...`;
    card.appendChild(originNote);

    if (mime.startsWith("audio/")) {
      const audio = document.createElement("audio");
      audio.controls = true;
      audio.src = url;
      card.appendChild(audio);
    } else if (mime.startsWith("video/")) {
      const video = document.createElement("video");
      video.controls = true;
      video.src = url;
      card.appendChild(video);
    } else if (mime.startsWith("image/")) {
      const img = document.createElement("img");
      img.src = url;
      img.alt = meta.name;
      card.appendChild(img);
    } else if (
      mime.startsWith("text/") ||
      nameLower.endsWith(".txt") ||
      nameLower.endsWith(".json") ||
      nameLower.endsWith(".md") ||
      nameLower.endsWith(".log")
    ) {
      const pre = document.createElement("pre");
      pre.className = "text-preview";
      pre.textContent = "Cargando vista previa...";
      blob.slice(0, 2048).text().then((txt) => {
        pre.textContent = txt;
      });
      card.appendChild(pre);
    }

    const link = document.createElement("a");
    link.href = url;
    link.download = meta.name;
    link.className = "btn btn-primary";
    link.style.textAlign = "center";
    link.style.textDecoration = "none";
    link.textContent = `⬇ Descargar (${sizeMB} MB)`;
    card.appendChild(link);

    ui.list.prepend(card);
  }

  function waitForBufferedAmountLow(dc) {
    return new Promise((resolve, reject) => {
      if (dc.readyState !== "open") {
        reject(new Error("El DataChannel se cerró durante la transferencia."));
        return;
      }
      const onLow = () => {
        cleanup();
        resolve();
      };
      const onClose = () => {
        cleanup();
        reject(new Error("El otro extremo cerró la conexión antes de terminar el archivo."));
      };
      const cleanup = () => {
        dc.removeEventListener("bufferedamountlow", onLow);
        dc.removeEventListener("close", onClose);
      };
      dc.addEventListener("bufferedamountlow", onLow);
      dc.addEventListener("close", onClose);
    });
  }

  function attachChannel(dc, peerInfo, callbacks) {
    dc.binaryType = "arraybuffer";
    dc.bufferedAmountLowThreshold = LOW_WATER_THRESHOLD;

    const incomingByStream = new Map();
    const incomingByFileId = new Map();

    dc.onopen = () => {
      if (callbacks && callbacks.onStatusChange) callbacks.onStatusChange();
    };

    dc.onclose = () => {
      if (incomingByFileId.size > 0 && callbacks && callbacks.onError) {
        callbacks.onError(`Transferencia interrumpida: ${peerInfo.username} cerró el canal antes de completar el envío.`);
      }
      incomingByFileId.clear();
      incomingByStream.clear();
      if (callbacks && callbacks.onStatusChange) callbacks.onStatusChange();
    };

    dc.onmessage = async (ev) => {
      if (typeof ev.data === "string") {
        const msg = JSON.parse(ev.data);
        if (msg.type === "file-meta") {
          const rec = {
            meta: msg,
            chunks: new Array(msg.totalChunks),
            receivedCount: 0,
            receivedBytes: 0,
            startedAt: performance.now()
          };
          incomingByStream.set(msg.streamId, rec);
          incomingByFileId.set(msg.fileId, rec);
          updateProgressUI(true, `Recibiendo: ${msg.name}`, 0, msg.size, "Verificando fragmentos...", false);
        } else if (msg.type === "file-eof") {
          const rec = incomingByFileId.get(msg.fileId);
          if (!rec) return;
          incomingByFileId.delete(msg.fileId);
          incomingByStream.delete(rec.meta.streamId);

          if (rec.receivedCount !== rec.meta.totalChunks || rec.receivedBytes !== rec.meta.size) {
            updateProgressUI(true, `Archivo incompleto: ${rec.meta.name}`, rec.receivedBytes, rec.meta.size, "Faltan fragmentos", false);
            if (callbacks && callbacks.onError) {
              callbacks.onError(`Archivo interrumpido (${rec.meta.name}): recibidos ${rec.receivedCount}/${rec.meta.totalChunks} fragmentos.`);
            }
            return;
          }

          const blob = new Blob(rec.chunks, { type: rec.meta.mime || "application/octet-stream" });
          const fullBuf = await blob.arrayBuffer();
          const hash = await computeSha256Hex(fullBuf);
          const ok = hash === rec.meta.sha256;

          if (dc.readyState === "open") {
            dc.send(JSON.stringify({ type: "file-ack", fileId: rec.meta.fileId, status: ok ? "verified" : "corrupted" }));
          }

          if (ok) {
            updateProgressUI(true, `Recibido: ${rec.meta.name}`, rec.meta.size, rec.meta.size, "SHA-256 Verificado ✓", false);
            renderReceivedFile(rec.meta, blob, true, `${peerInfo.username} (${peerInfo.node})`);
            if (callbacks && callbacks.onSystemNote) {
              callbacks.onSystemNote(`Archivo '${rec.meta.name}' recibido íntegro (SHA-256 verificado).`);
            }
          } else if (callbacks && callbacks.onError) {
            callbacks.onError(`Error de integridad SHA-256 en '${rec.meta.name}'.`);
          }
        } else if (msg.type === "file-abort") {
          const rec = incomingByFileId.get(msg.fileId);
          if (rec) {
            incomingByFileId.delete(msg.fileId);
            incomingByStream.delete(rec.meta.streamId);
            updateProgressUI(true, `Interrumpido: ${rec.meta.name}`, rec.receivedBytes, rec.meta.size, "Cancelado por emisor", false);
          }
          if (callbacks && callbacks.onError) {
            callbacks.onError(`Transferencia interrumpida por ${peerInfo.username}: ${msg.reason || "cancelado"}`);
          }
        } else if (msg.type === "file-ack") {
          if (callbacks && callbacks.onSystemNote) {
            callbacks.onSystemNote(
              msg.status === "verified"
                ? `Receptor ${peerInfo.username} confirmó SHA-256 ✓`
                : `Receptor ${peerInfo.username} reportó archivo corrupto.`
            );
          }
        }
        return;
      }

      // Fragmento binario [streamId uint32][chunkIndex uint32][payload]
      const buf = ev.data instanceof ArrayBuffer ? ev.data : await ev.data.arrayBuffer();
      const dv = new DataView(buf);
      const streamId = dv.getUint32(0, false);
      const chunkIdx = dv.getUint32(4, false);
      const payload = buf.slice(8);
      const rec = incomingByStream.get(streamId);
      if (!rec) return;

      if (!rec.chunks[chunkIdx]) {
        rec.chunks[chunkIdx] = payload;
        rec.receivedCount += 1;
        rec.receivedBytes += payload.byteLength;
      }

      if (rec.receivedCount % 16 === 0 || rec.receivedCount === rec.meta.totalChunks) {
        const secs = Math.max(0.05, (performance.now() - rec.startedAt) / 1000);
        const speed = (rec.receivedBytes / (1024 * 1024) / secs).toFixed(2);
        updateProgressUI(
          true,
          `Recibiendo: ${rec.meta.name}`,
          rec.receivedBytes,
          rec.meta.size,
          `${speed} MB/s · Fragmento ${rec.receivedCount}/${rec.meta.totalChunks}`,
          false
        );
      }
    };
  }

  async function sendFileOverChannel(file, dc, peerInfo, callbacks) {
    const fileId = `${Date.now()}-${Math.random().toString(16).slice(2, 8)}`;
    const streamId = streamSeq++;
    const buffer = await file.arrayBuffer();
    const totalBytes = buffer.byteLength;
    const totalChunks = Math.max(1, Math.ceil(totalBytes / CHUNK_SIZE));

    updateProgressUI(true, `Calculando SHA-256: ${file.name}`, 0, totalBytes, "Preparando hash...", false);
    const sha256 = await computeSha256Hex(buffer);

    const abortState = { aborted: false };
    activeAbortController = abortState;

    dc.send(
      JSON.stringify({
        type: "file-meta",
        fileId,
        streamId,
        name: file.name,
        size: totalBytes,
        mime: file.type || "application/octet-stream",
        sha256,
        totalChunks
      })
    );

    const t0 = performance.now();
    let offset = 0;
    for (let idx = 0; idx < totalChunks; idx += 1) {
      if (abortState.aborted) {
        if (dc.readyState === "open") {
          dc.send(JSON.stringify({ type: "file-abort", fileId, reason: "Cancelado manualmente" }));
        }
        updateProgressUI(true, `Interrumpido: ${file.name}`, offset, totalBytes, "Transferencia cancelada", false);
        if (callbacks && callbacks.onError) {
          callbacks.onError(`Transferencia de '${file.name}' interrumpida manualmente en ${(offset / (1024 * 1024)).toFixed(2)} MB.`);
        }
        activeAbortController = null;
        return;
      }

      if (dc.bufferedAmount > HIGH_WATER_MARK) {
        await waitForBufferedAmountLow(dc);
      }

      const end = Math.min(offset + CHUNK_SIZE, totalBytes);
      const slice = new Uint8Array(buffer, offset, end - offset);
      const packet = new Uint8Array(8 + slice.byteLength);
      const dv = new DataView(packet.buffer);
      dv.setUint32(0, streamId, false);
      dv.setUint32(4, idx, false);
      packet.set(slice, 8);
      dc.send(packet.buffer);

      offset = end;
      if (idx % 16 === 0 || idx === totalChunks - 1) {
        const secs = Math.max(0.05, (performance.now() - t0) / 1000);
        const speed = (offset / (1024 * 1024) / secs).toFixed(2);
        updateProgressUI(
          true,
          `Enviando a ${peerInfo.username}: ${file.name}`,
          offset,
          totalBytes,
          `${speed} MB/s · Fragmento ${idx + 1}/${totalChunks}`,
          true
        );
      }
    }

    dc.send(JSON.stringify({ type: "file-eof", fileId }));
    activeAbortController = null;
    updateProgressUI(true, `Enviado: ${file.name}`, totalBytes, totalBytes, `SHA-256: ${sha256.slice(0, 12)}... ✓`, false);
    if (callbacks && callbacks.onSystemNote) {
      callbacks.onSystemNote(`Enviado '${file.name}' (${(totalBytes / (1024 * 1024)).toFixed(2)} MB) a ${peerInfo.username}.`);
    }
  }

  async function sendFileToPeers(file, peersMap, callbacks) {
    const readyPeers = [];
    peersMap.forEach((entry) => {
      if (entry.fileChannel && entry.fileChannel.readyState === "open") {
        readyPeers.push(entry);
      }
    });
    if (readyPeers.length === 0) {
      if (callbacks && callbacks.onError) {
        callbacks.onError("No hay ningún DataChannel de archivos abierto con otro participante.");
      }
      return;
    }
    for (const entry of readyPeers) {
      try {
        await sendFileOverChannel(file, entry.fileChannel, entry.peerInfo, callbacks);
      } catch (err) {
        if (callbacks && callbacks.onError) {
          callbacks.onError(err.message || "Error inesperado durante la transferencia.");
        }
      }
    }
  }

  async function sendSynthetic20MB(peersMap, callbacks) {
    const sizeBytes = 20 * 1024 * 1024; // 20 MiB exactos (20,971,520 B)
    const data = new Uint8Array(sizeBytes);
    // Patrón determinista rápido para validar integridad SHA-256 en el receptor
    for (let i = 0; i < sizeBytes; i += 4096) {
      data[i] = (i >> 12) & 0xff;
      data[i + 1] = 0x55;
      data[i + 2] = 0xaa;
    }
    const blob = new Blob([data], { type: "application/octet-stream" });
    const file = new File([blob], "prueba_webrtc_20MB.bin", { type: "application/octet-stream" });
    await sendFileToPeers(file, peersMap, callbacks);
  }

  function abortActiveTransfer() {
    if (activeAbortController) {
      activeAbortController.aborted = true;
    }
  }

  window.FileTransferManager = {
    CHUNK_SIZE,
    HIGH_WATER_MARK,
    LOW_WATER_THRESHOLD,
    computeSha256Hex,
    updateProgressUI,
    renderReceivedFile,
    attachChannel,
    sendFileToPeers,
    sendSynthetic20MB,
    abortActiveTransfer
  };
})();
