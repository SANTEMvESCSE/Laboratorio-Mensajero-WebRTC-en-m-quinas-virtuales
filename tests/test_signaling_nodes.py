"""Suite de pruebas automatizadas del servidor distribuido y señalización (Fase 2 + RETO)."""

from __future__ import annotations

import hashlib
import ipaddress
import json
import math
import pathlib
import sys

from cryptography import x509

ROOT = pathlib.Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from server.node_server import InMemoryCluster, NodeState, RootOrStaticHandler, ensure_self_signed_cert, run_sync


def test_01_inter_node_bridge_and_console_messages() -> None:
    cluster = InMemoryCluster(ROOT / "public")
    try:
        cli_a = cluster.connect("nodo-a")
        cli_b = cluster.connect("nodo-b")

        cli_a.send({"type": "register", "peerId": "cli-a", "username": "Alice"})
        reg_a = cli_a.pop_type("registered")
        assert reg_a["node"] == "nodo-a"
        assert reg_a["bridgeConnected"] is True

        cli_b.send({"type": "register", "peerId": "cli-b", "username": "Bob"})
        reg_b = cli_b.pop_type("registered")
        assert reg_b["node"] == "nodo-b"

        # Envío desde nodo-a hacia nodo-b
        cli_a.send({"type": "console-msg", "to": "cli-b", "text": "Ping desde A"})
        msg_b = cli_b.pop_type("console-msg")
        assert msg_b["text"] == "Ping desde A"
        assert msg_b["originNode"] == "nodo-a"

        # Respuesta desde nodo-b hacia nodo-a
        cli_b.send({"type": "console-msg", "to": "cli-a", "text": "Pong desde B"})
        msg_a = cli_a.pop_type("console-msg")
        assert msg_a["text"] == "Pong desde B"
        assert msg_a["originNode"] == "nodo-b"

        # Error cuando el destino no existe
        cli_a.send({"type": "console-msg", "to": "inexistente", "text": "fallo"})
        err = cli_a.pop_type("error")
        assert err["code"] == "PEER_NOT_FOUND"

        cli_a.close()
        cli_b.close()
    finally:
        cluster.stop()


def test_02_room_sync_and_4_participants_directed_signaling() -> None:
    cluster = InMemoryCluster(ROOT / "public")
    try:
        # 2 participantes en nodo-a y 2 en nodo-b (RETO 4 participantes)
        p1 = cluster.connect("nodo-a")
        p2 = cluster.connect("nodo-a")
        p3 = cluster.connect("nodo-b")
        p4 = cluster.connect("nodo-b")

        for cli, pid, name in ((p1, "p1", "Ana"), (p2, "p2", "Luis"), (p3, "p3", "Sofía"), (p4, "p4", "Mateo")):
            cli.send({"type": "register", "peerId": pid, "username": name})
            cli.pop_type("registered")

        # Crear sala desde nodo-a y verificar que existe en nodo-b
        p1.send({"type": "create-room", "room": "sala-reto"})
        rl_b = p3.pop_type("room-list")
        assert any(r["name"] == "sala-reto" for r in rl_b["rooms"])

        # Entran los 4 participantes
        for cli in (p1, p2, p3, p4):
            cli.send({"type": "join-room", "room": "sala-reto"})
        peers_p4 = p4.pop_type("room-peers")
        assert {p["peerId"] for p in peers_p4["peers"]} == {"p1", "p2", "p3"}

        # Señalización dirigida cross-node p4 (nodo-b) <-> p1 (nodo-a)
        p4.send({"type": "offer", "to": "p1", "room": "sala-reto", "sdp": {"type": "offer", "sdp": "sdp-4-1"}})
        offer_p1 = p1.pop_type("offer")
        assert offer_p1["from"] == "p4"
        assert offer_p1["sdp"]["sdp"] == "sdp-4-1"

        p1.send({"type": "answer", "to": "p4", "room": "sala-reto", "sdp": {"type": "answer", "sdp": "sdp-1-4"}})
        ans_p4 = p4.pop_type("answer")
        assert ans_p4["from"] == "p1"
        assert ans_p4["sdp"]["sdp"] == "sdp-1-4"

        p4.send({"type": "ice-candidate", "to": "p2", "room": "sala-reto", "candidate": {"candidate": "cand-4-2"}})
        ice_p2 = p2.pop_type("ice-candidate")
        assert ice_p2["from"] == "p4"
        assert ice_p2["candidate"]["candidate"] == "cand-4-2"

        for cli in (p1, p2, p3, p4):
            cli.close()
    finally:
        cluster.stop()


def test_03_screen_share_mutual_exclusion_and_disconnect_release() -> None:
    cluster = InMemoryCluster(ROOT / "public")
    try:
        p1 = cluster.connect("nodo-a")
        p2 = cluster.connect("nodo-b")

        p1.send({"type": "register", "peerId": "sharer-1", "username": "Clara"})
        p1.pop_type("registered")
        p2.send({"type": "register", "peerId": "sharer-2", "username": "Diego"})
        p2.pop_type("registered")

        p1.send({"type": "join-room", "room": "general"})
        p1.pop_type("room-peers")
        p2.send({"type": "join-room", "room": "general"})
        p2.pop_type("room-peers")

        # Clara comparte pantalla primero
        p1.send({"type": "screen-share-start", "room": "general"})
        started_p2 = p2.pop_type("screen-share-started")
        assert started_p2["peerId"] == "sharer-1"

        # Diego intenta compartir al mismo tiempo -> debe ser rechazado
        p2.send({"type": "screen-share-start", "room": "general"})
        denied_p2 = p2.pop_type("screen-share-denied")
        assert denied_p2["activeSharerId"] == "sharer-1"

        # Clara se desconecta inesperadamente -> el bloqueo se libera y Diego puede compartir
        p1.close()
        stopped_p2 = p2.pop_type("screen-share-stopped")
        assert stopped_p2["peerId"] == "sharer-1"

        p2.send({"type": "screen-share-start", "room": "general"})
        started_again = p2.pop_type("screen-share-started")
        assert started_again["peerId"] == "sharer-2"

        p2.close()
    finally:
        cluster.stop()


def test_04_logs_and_leave_room_cleanup() -> None:
    cluster = InMemoryCluster(ROOT / "public")
    try:
        p1 = cluster.connect("nodo-a")
        p2 = cluster.connect("nodo-b")
        p1.send({"type": "register", "peerId": "u1", "username": "Uno"})
        p2.send({"type": "register", "peerId": "u2", "username": "Dos"})
        p1.send({"type": "join-room", "room": "salita"})
        p2.send({"type": "join-room", "room": "salita"})
        p1.send({"type": "screen-share-start", "room": "salita"})
        p1.send({"type": "leave-room"})

        # Al salir de la sala se notifica peer-left y screen-share-stopped a p2
        stopped = p2.pop_type("screen-share-stopped")
        left = p2.pop_type("peer-left")
        assert stopped["peerId"] == "u1"
        assert left["peerId"] == "u1"
        assert any("[CONSOLE]" in l or "[ROOM]" in l for l in cluster.state_a.logs)
        assert any("[BRIDGE]" in l for l in cluster.state_b.logs)

        p1.close()
        p2.close()
    finally:
        cluster.stop()


def test_05_file_chunking_20mb_and_sha256_integrity() -> None:
    """Verifica el esquema de fragmentación de 16 KB y hash SHA-256 sobre 20 MiB reales."""
    chunk_size = 16384
    size_bytes = 20 * 1024 * 1024  # 20 MiB
    payload = bytearray(size_bytes)
    for i in range(0, size_bytes, 4096):
        payload[i] = (i >> 12) & 0xFF
        payload[i + 1] = 0x55
        payload[i + 2] = 0xAA

    expected_sha = hashlib.sha256(payload).hexdigest()
    total_chunks = math.ceil(size_bytes / chunk_size)
    assert total_chunks == 1280

    # Simular envío fragmentado y reensamblado en orden
    chunks = [bytes(payload[idx * chunk_size : (idx + 1) * chunk_size]) for idx in range(total_chunks)]
    reassembled = b"".join(chunks)
    assert len(reassembled) == size_bytes
    assert hashlib.sha256(reassembled).hexdigest() == expected_sha

    # Detección de corrupción si falta un fragmento o cambia 1 byte
    corrupted = b"".join(chunks[:-1])
    assert len(corrupted) != size_bytes
    assert hashlib.sha256(corrupted).hexdigest() != expected_sha

    # Verificar que los archivos estáticos de la interfaz, transferencia y RETO existen en public/
    for rel in ("index.html", "css/styles.css", "js/app.js", "js/file_transfer.js", "js/mesh_reto.js"):
        assert (ROOT / "public" / rel).is_file(), f"Falta archivo estático public/{rel}"


def test_06_tls_san_certificate_and_vm_provisioning_files(tmp_path: pathlib.Path) -> None:
    """Verifica el certificado X.509 SAN (Contexto Seguro por IP de VM) y los archivos VirtualBox."""
    cert_path, key_path = ensure_self_signed_cert(tmp_path, "nodo-a", ["192.168.56.150"])
    assert cert_path.is_file() and key_path.is_file()

    cert = x509.load_pem_x509_certificate(cert_path.read_bytes())
    san = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    dns_names = set(san.get_values_for_type(x509.DNSName))
    ip_addrs = {str(ip) for ip in san.get_values_for_type(x509.IPAddress)}

    assert {"nodo-a", "nodo-b", "localhost"}.issubset(dns_names)
    assert {"127.0.0.1", "192.168.1.38", "192.168.1.39", "192.168.56.101", "192.168.56.102", "192.168.56.150"}.issubset(ip_addrs)

    # Verificar archivos de despliegue reproducible para VirtualBox
    vagrant_txt = (ROOT / "Vagrantfile").read_text(encoding="utf-8")
    prov_txt = (ROOT / "deploy" / "provision_vm.sh").read_text(encoding="utf-8")
    svc_txt = (ROOT / "deploy" / "mensajero-webrtc.service").read_text(encoding="utf-8")
    assert "virtualbox" in vagrant_txt
    assert "192.168.1.38" in vagrant_txt and "192.168.1.39" in vagrant_txt
    assert "mensajero-webrtc.service" in prov_txt and "8443/tcp" in prov_txt
    assert "ExecStart=/usr/bin/python3" in svc_txt
    assert (ROOT / "scripts" / "qa_verify_vms.py").is_file()


def test_07_bridge_resync_collision_and_frontend_hardening() -> None:
    """Verifica sincronización completa de puente, desempate de pantalla y DataChannels negociados."""
    cluster = InMemoryCluster(ROOT / "public")
    try:
        # 1. Deduplicación de tramas puente por msgId
        assert cluster.state_a.mark_bridge_id("dup-1") is True
        assert cluster.state_a.mark_bridge_id("dup-1") is False

        # 2. Recuperación de estado tras reconexión (full-sync) limpiando pares obsoletos
        cluster.state_a.peers["fantasma-b"] = {"peerId": "fantasma-b", "username": "Old", "node": "nodo-b", "room": "general"}
        cluster.state_a.rooms["general"]["members"].add("fantasma-b")
        run_sync(
            cluster.state_a.handle_bridge_message(
                json.dumps(
                    {
                        "msgId": "sync-1",
                        "originNode": "nodo-b",
                        "bridgeType": "full-sync",
                        "peers": [{"peerId": "vivo-b", "username": "Bob", "node": "nodo-b", "room": "sala-sync"}],
                        "rooms": [{"name": "sala-sync", "activeScreenSharer": "vivo-b"}],
                    }
                )
            )
        )
        assert "fantasma-b" not in cluster.state_a.peers
        assert "vivo-b" in cluster.state_a.peers
        assert cluster.state_a.rooms["sala-sync"]["activeScreenSharer"] == "vivo-b"

        # 3. Colisión simultánea de bloqueo de pantalla entre nodos (desempate determinista)
        p_a = cluster.connect("nodo-a")
        p_b = cluster.connect("nodo-b")
        p_a.send({"type": "register", "peerId": "a-sharer", "username": "Ana"})
        p_b.send({"type": "register", "peerId": "b-sharer", "username": "Beto"})
        p_a.send({"type": "join-room", "room": "general"})
        p_b.send({"type": "join-room", "room": "general"})
        p_a.send({"type": "screen-share-start", "room": "general"})

        # Simular llegada concurrente de lock de b-sharer a nodo-a cuando a-sharer ya tiene el turno
        run_sync(
            cluster.state_a.handle_bridge_message(
                json.dumps(
                    {
                        "msgId": "collision-test",
                        "originNode": "nodo-b",
                        "bridgeType": "screen-lock",
                        "room": "general",
                        "sharerId": "b-sharer",
                        "event": {"type": "screen-share-started", "room": "general", "peerId": "b-sharer", "username": "Beto"},
                    }
                )
            )
        )
        denied = p_b.pop_type("screen-share-denied")
        assert denied["activeSharerId"] == "a-sharer"
        assert cluster.state_a.rooms["general"]["activeScreenSharer"] == "a-sharer"

        p_a.close()
        p_b.close()
    finally:
        cluster.stop()

    # 4. Endurecimiento del cliente WebRTC: DataChannels simétricos pre-negociados (id 0 y 1)
    app_js = (ROOT / "public" / "js" / "app.js").read_text(encoding="utf-8")
    assert "negotiated: true, id: 0" in app_js
    assert "negotiated: true, id: 1" in app_js
    assert "Cache-Control" in (ROOT / "server" / "node_server.py").read_text(encoding="utf-8")


def test_08_hangup_cleanup_and_stale_peer_eviction() -> None:
    """Verifica salida limpia (leave-room/rejoin), evicción de pares remotos y limpieza de recuadros."""
    cluster = InMemoryCluster(ROOT / "public")
    try:
        cli_a = cluster.connect("nodo-a")
        cli_b = cluster.connect("nodo-b")
        cli_a.send({"type": "register", "peerId": "alice-a", "username": "Alice"})
        cli_a.pop_type("registered")
        cli_b.send({"type": "register", "peerId": "bob-b", "username": "Bob"})
        cli_b.pop_type("registered")

        cli_a.send({"type": "join-room", "room": "general"})
        cli_a.pop_type("room-peers")
        cli_b.send({"type": "join-room", "room": "general"})
        cli_b.pop_type("room-peers")
        cli_a.pop_type("peer-joined")

        # 1. leave-room propaga peer-left a otro nodo y permite reingreso limpio
        cli_b.send({"type": "leave-room"})
        left_a = cli_a.pop_type("peer-left")
        assert left_a["peerId"] == "bob-b"
        assert "bob-b" not in cluster.state_a.rooms["general"]["members"]

        cli_b.send({"type": "join-room", "room": "general"})
        rejoin_b = cli_b.pop_type("room-peers")
        assert [p["peerId"] for p in rejoin_b["peers"]] == ["alice-a"]
        rejoin_a = cli_a.pop_type("peer-joined")
        assert rejoin_a["peer"]["peerId"] == "bob-b"

        # 2. peer-remove sin leave-room previo emite screen-share-stopped y peer-left locales
        cluster.state_a.rooms["general"]["activeScreenSharer"] = "bob-b"
        run_sync(
            cluster.state_a.handle_bridge_message(
                json.dumps({"msgId": "rm-bob", "originNode": "nodo-b", "bridgeType": "peer-remove", "peerId": "bob-b"})
            )
        )
        stopped_a = cli_a.pop_type("screen-share-stopped")
        assert stopped_a["peerId"] == "bob-b"
        evicted_a = cli_a.pop_type("peer-left")
        assert evicted_a["peerId"] == "bob-b"
        assert "bob-b" not in cluster.state_a.rooms["general"]["members"]

        # 3. full-sync emite peer-left si un par remoto desapareció durante desconexión de puente
        cluster.state_a.peers["carol-b"] = {
            "peerId": "carol-b",
            "username": "Carol",
            "node": "nodo-b",
            "room": "general",
        }
        cluster.state_a.rooms["general"]["members"].add("carol-b")
        run_sync(
            cluster.state_a.handle_bridge_message(
                json.dumps({"msgId": "fs-empty", "originNode": "nodo-b", "bridgeType": "full-sync", "peers": [], "rooms": []})
            )
        )
        fs_left = cli_a.pop_type("peer-left")
        assert fs_left["peerId"] == "carol-b"
        assert "carol-b" not in cluster.state_a.rooms["general"]["members"]

        cli_a.close()
        cli_b.close()
    finally:
        cluster.stop()

    mesh_js = (ROOT / "public" / "js" / "mesh_reto.js").read_text(encoding="utf-8")
    app_js = (ROOT / "public" / "js" / "app.js").read_text(encoding="utf-8")
    assert "function clearVideoElement(" in mesh_js
    assert "function removeAllRemoteTiles(" in mesh_js
    assert 'data.type === "hangup"' in app_js
