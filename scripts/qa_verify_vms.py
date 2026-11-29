#!/usr/bin/env python3
"""Pruebas automáticas de calidad (QA) en vivo contra las dos VMs VirtualBox.

Ejecuta 6 verificaciones integrales sobre nodo-a (192.168.1.38) y nodo-b (192.168.1.39):
  1. Disponibilidad HTTP :8080 (/api/status) y estado del puente inter-nodo.
  2. Handshake HTTPS :8443 y validación del certificado X.509 SAN para ambas IPs/nombres.
  3. Paridad SHA-256 de archivos web estáticos y cabecera Cache-Control: no-cache.
  4. Señalización WSS (/ws) cruzada entre nodo-a y nodo-b (console-msg, offer, answer, ice).
  5. Sala grupal RETO con 4 participantes simultáneos y exclusión mutua de pantalla compartida.
  6. Trazabilidad distribuida en /api/logs de ambos nodos y limpieza sin pares residuales.

Uso:
  python scripts/qa_verify_vms.py
  python scripts/qa_verify_vms.py --ip-a 192.168.1.38 --ip-b 192.168.1.39
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import pathlib
import socket
import ssl
import sys
import urllib.request
from typing import Any

from cryptography import x509
import tornado.httpclient
import tornado.websocket

ROOT = pathlib.Path(__file__).resolve().parent.parent


def http_get_json(url: str) -> dict[str, Any]:
    ctx = ssl._create_unverified_context() if url.startswith("https://") else None
    req = urllib.request.Request(url, method="GET")
    with urllib.request.urlopen(req, timeout=8, context=ctx) as resp:
        assert resp.status == 200, f"HTTP {resp.status} en {url}"
        return json.loads(resp.read().decode("utf-8"))


async def wss_connect(url: str) -> tornado.websocket.WebSocketClientConnection:
    req = tornado.httpclient.HTTPRequest(url, validate_cert=False, connect_timeout=8, request_timeout=8)
    return await tornado.websocket.websocket_connect(req)


async def recv_type(ws: tornado.websocket.WebSocketClientConnection, expected_type: str, timeout: float = 6.0) -> dict[str, Any]:
    deadline = asyncio.get_running_loop().time() + timeout
    seen: list[str] = []
    while True:
        remaining = deadline - asyncio.get_running_loop().time()
        if remaining <= 0:
            raise AssertionError(f"Timeout esperando '{expected_type}'. Recibidos: {seen}")
        raw = await asyncio.wait_for(ws.read_message(), timeout=remaining)
        if raw is None:
            raise AssertionError(f"WebSocket cerrado antes de recibir '{expected_type}'. Recibidos: {seen}")
        msg = json.loads(raw)
        mtype = msg.get("type", "?")
        seen.append(str(mtype))
        if mtype == expected_type:
            return msg


def check_1_http_status(ip_a: str, ip_b: str) -> None:
    st_a = http_get_json(f"http://{ip_a}:8080/api/status")
    st_b = http_get_json(f"http://{ip_b}:8080/api/status")
    assert st_a["node"] == "nodo-a", f"Se esperaba nodo-a, llegó {st_a['node']}"
    assert st_b["node"] == "nodo-b", f"Se esperaba nodo-b, llegó {st_b['node']}"
    assert st_a["bridgeConnected"] is True, "nodo-a reporta bridgeConnected=False"
    assert st_b["bridgeConnected"] is True, "nodo-b reporta bridgeConnected=False"
    assert st_a.get("sslPort") == 8443 and st_b.get("sslPort") == 8443, "sslPort != 8443 en /api/status"
    print(f"[PASS 1/6] HTTP :8080 /api/status -> nodo-a ({ip_a}) & nodo-b ({ip_b}) | bridgeConnected=True")


def check_2_https_and_san(ip_a: str, ip_b: str) -> None:
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE

    for expected_node, ip in (("nodo-a", ip_a), ("nodo-b", ip_b)):
        with socket.create_connection((ip, 8443), timeout=6) as sock:
            with ctx.wrap_socket(sock, server_hostname=ip) as ssock:
                der = ssock.getpeercert(binary_form=True)
        assert der, f"No se obtuvo certificado TLS en {ip}:8443"
        cert = x509.load_der_x509_certificate(der)
        san = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
        dns_names = set(san.get_values_for_type(x509.DNSName))
        ip_addrs = {str(x) for x in san.get_values_for_type(x509.IPAddress)}
        assert {"nodo-a", "nodo-b", "localhost"}.issubset(dns_names), f"Faltan DNS en SAN de {ip}: {dns_names}"
        assert {ip_a, ip_b, "127.0.0.1"}.issubset(ip_addrs), f"Faltan IPs en SAN de {ip}: {ip_addrs}"
        st_https = http_get_json(f"https://{ip}:8443/api/status")
        assert st_https["node"] == expected_node
    print("[PASS 2/6] HTTPS :8443 + Certificado X.509 SAN verificado en ambas VMs")


def check_3_static_assets_parity(ip_a: str, ip_b: str) -> None:
    ctx = ssl._create_unverified_context()
    files = [
        ("/", "index.html"),
        ("/css/styles.css", "css/styles.css"),
        ("/js/app.js", "js/app.js"),
        ("/js/file_transfer.js", "js/file_transfer.js"),
        ("/js/mesh_reto.js", "js/mesh_reto.js"),
    ]
    for url_path, rel in files:
        expected_bytes = (ROOT / "public" / rel).read_bytes().replace(b"\r\n", b"\n")
        expected_hash = hashlib.sha256(expected_bytes).hexdigest()
        for ip in (ip_a, ip_b):
            req = urllib.request.Request(f"https://{ip}:8443{url_path}", method="GET")
            with urllib.request.urlopen(req, timeout=8, context=ctx) as resp:
                assert resp.status == 200
                cc = (resp.headers.get("Cache-Control") or "").lower()
                assert "no-cache" in cc, f"Falta Cache-Control: no-cache en {ip}:8443{url_path} ({cc!r})"
                remote_hash = hashlib.sha256(resp.read().replace(b"\r\n", b"\n")).hexdigest()
                assert remote_hash == expected_hash, f"Desfase SHA-256 en {ip}:8443{url_path}"
    print("[PASS 3/6] Archivos estáticos HTML/CSS/JS coinciden bit a bit (LF) con Cache-Control: no-cache")


async def check_4_wss_cross_node_signaling(ip_a: str, ip_b: str) -> None:
    ws_a = await wss_connect(f"wss://{ip_a}:8443/ws")
    ws_b = await wss_connect(f"wss://{ip_b}:8443/ws")
    try:
        await ws_a.write_message(json.dumps({"type": "register", "peerId": "qa-alice", "username": "QA-Alice"}))
        reg_a = await recv_type(ws_a, "registered")
        assert reg_a["bridgeConnected"] is True

        await ws_b.write_message(json.dumps({"type": "register", "peerId": "qa-bob", "username": "QA-Bob"}))
        reg_b = await recv_type(ws_b, "registered")
        assert reg_b["bridgeConnected"] is True

        await ws_a.write_message(json.dumps({"type": "join-room", "room": "qa-sala-1"}))
        await recv_type(ws_a, "room-peers")
        await ws_b.write_message(json.dumps({"type": "join-room", "room": "qa-sala-1"}))
        peers_b = await recv_type(ws_b, "room-peers")
        assert any(p["peerId"] == "qa-alice" for p in peers_b["peers"]), "QA-Bob no vio a QA-Alice entre VMs"
        await recv_type(ws_a, "peer-joined")

        # Mensaje de consola + señalización WebRTC dirigida entre VMs
        await ws_a.write_message(json.dumps({"type": "console-msg", "to": "qa-bob", "text": "QA ping A->B"}))
        cmsg = await recv_type(ws_b, "console-msg")
        assert cmsg["text"] == "QA ping A->B" and cmsg["originNode"] == "nodo-a"

        await ws_a.write_message(json.dumps({"type": "offer", "to": "qa-bob", "room": "qa-sala-1", "sdp": {"type": "offer", "sdp": "v=0-qa"}}))
        off = await recv_type(ws_b, "offer")
        assert off["from"] == "qa-alice"

        await ws_b.write_message(json.dumps({"type": "answer", "to": "qa-alice", "room": "qa-sala-1", "sdp": {"type": "answer", "sdp": "v=0-qa-ans"}}))
        ans = await recv_type(ws_a, "answer")
        assert ans["from"] == "qa-bob"

        await ws_a.write_message(json.dumps({"type": "ice-candidate", "to": "qa-bob", "room": "qa-sala-1", "candidate": {"candidate": "candidate:1 1 UDP 1 192.168.1.38 50000 typ host"}}))
        ice = await recv_type(ws_b, "ice-candidate")
        assert ice["from"] == "qa-alice"
        print("[PASS 4/6] Señalización WSS (/ws) cruzada entre VMs OK (console-msg, offer, answer, ice)")
    finally:
        ws_a.close()
        ws_b.close()
        await asyncio.sleep(0.3)


async def check_5_reto_4_peers_and_screen_lock(ip_a: str, ip_b: str) -> None:
    clients = [
        ("qa-p1", "QA-P1", ip_a),
        ("qa-p2", "QA-P2", ip_a),
        ("qa-p3", "QA-P3", ip_b),
        ("qa-p4", "QA-P4", ip_b),
    ]
    conns: dict[str, tornado.websocket.WebSocketClientConnection] = {}
    try:
        for pid, name, ip in clients:
            ws = await wss_connect(f"wss://{ip}:8443/ws")
            conns[pid] = ws
            await ws.write_message(json.dumps({"type": "register", "peerId": pid, "username": name}))
            await recv_type(ws, "registered")
            await ws.write_message(json.dumps({"type": "join-room", "room": "qa-reto"}))
            rp = await recv_type(ws, "room-peers")
            if pid == "qa-p4":
                seen_ids = {p["peerId"] for p in rp["peers"]}
                assert seen_ids == {"qa-p1", "qa-p2", "qa-p3"}, f"qa-p4 esperaba 3 pares, vio: {seen_ids}"

        # Bloqueo mutuo de pantalla compartida entre nodos
        await conns["qa-p1"].write_message(json.dumps({"type": "screen-share-start", "room": "qa-reto"}))
        started = await recv_type(conns["qa-p3"], "screen-share-started")
        assert started["peerId"] == "qa-p1"

        await conns["qa-p3"].write_message(json.dumps({"type": "screen-share-start", "room": "qa-reto"}))
        denied = await recv_type(conns["qa-p3"], "screen-share-denied")
        assert denied["activeSharerId"] == "qa-p1"

        # Al desconectarse qa-p1 se libera automáticamente el turno de pantalla
        conns.pop("qa-p1").close()
        stopped = await recv_type(conns["qa-p3"], "screen-share-stopped")
        left = await recv_type(conns["qa-p3"], "peer-left")
        assert stopped["peerId"] == "qa-p1" and left["peerId"] == "qa-p1"
        print("[PASS 5/6] Sala grupal RETO (4 pares en ambas VMs) y bloqueo de pantalla compartida OK")
    finally:
        for ws in conns.values():
            ws.close()
        await asyncio.sleep(0.5)

    for ip in (ip_a, ip_b):
        st = http_get_json(f"https://{ip}:8443/api/status")
        qa_left = [p for p in st.get("peers", []) if str(p.get("peerId", "")).startswith("qa-")]
        assert not qa_left, f"Quedaron pares QA residuales en {ip}: {qa_left}"


def check_6_distributed_logs(ip_a: str, ip_b: str) -> None:
    logs_a = "\n".join(http_get_json(f"https://{ip_a}:8443/api/logs")["logs"])
    logs_b = "\n".join(http_get_json(f"https://{ip_b}:8443/api/logs")["logs"])
    for token in ("[REGISTER]", "[ROOM]", "[OFFER]", "[SCREEN]", "[DISCONNECT]"):
        assert token in logs_a, f"Falta {token} en logs de nodo-a"
    for token in ("[REGISTER]", "[ROOM]", "[BRIDGE-OFFER]", "[DISCONNECT]"):
        assert token in logs_b, f"Falta {token} en logs de nodo-b"
    print("[PASS 6/6] Trazabilidad distribuida en /api/logs de ambos nodos OK")


async def run_all(ip_a: str, ip_b: str) -> None:
    check_1_http_status(ip_a, ip_b)
    check_2_https_and_san(ip_a, ip_b)
    check_3_static_assets_parity(ip_a, ip_b)
    await check_4_wss_cross_node_signaling(ip_a, ip_b)
    await check_5_reto_4_peers_and_screen_lock(ip_a, ip_b)
    check_6_distributed_logs(ip_a, ip_b)


def main() -> None:
    parser = argparse.ArgumentParser(description="QA integral en vivo contra las dos VMs VirtualBox")
    parser.add_argument("--ip-a", default="192.168.1.38", help="IP de VM nodo-a")
    parser.add_argument("--ip-b", default="192.168.1.39", help="IP de VM nodo-b")
    args = parser.parse_args()
    asyncio.run(run_all(args.ip_a, args.ip_b))
    print("\n[EXITO QA] Las 6 verificaciones en vivo sobre nodo-a y nodo-b pasaron al 100%.")


if __name__ == "__main__":
    main()
