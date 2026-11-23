#!/usr/bin/env python3
"""Demostración automatizada de Fase 2 (sin interfaz):
1. Inicia nodo-a y nodo-b conectados por el puente /ws/node.
2. Conecta un cliente de consola a nodo-a (Alice) y otro a nodo-b (Bob).
3. Intercambia mensajes de texto de consola y tramas SDP/ICE en ambos sentidos.
4. Verifica los logs de ambos nodos y muestra la evidencia en consola.

Soporta:
  - Modo por defecto (puente directo entre dos NodeState, apto para cualquier entorno/CI).
  - Modo --tcp (levanta servidores TCP reales en puertos locales para pruebas de red).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import pathlib
import socket
import sys
import urllib.request

import tornado.websocket

ROOT = pathlib.Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from server.node_server import InMemoryCluster, NodeState, make_app


def find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def run_demo_inmemory() -> None:
    print("=== DEMO FASE 2: COMUNICACIÓN ENTRE NODO-A Y NODO-B SIN INTERFAZ ===")
    cluster = InMemoryCluster(ROOT / "public")
    try:
        alice = cluster.connect("nodo-a")
        bob = cluster.connect("nodo-b")

        alice.send({"type": "register", "peerId": "alice-a", "username": "Alice"})
        reg_a = alice.pop_type("registered")
        bob.send({"type": "register", "peerId": "bob-b", "username": "Bob"})
        reg_b = bob.pop_type("registered")
        print(f"[CLI Alice] Registrado en {reg_a['node']} (bridge={reg_a['bridgeConnected']})")
        print(f"[CLI Bob]   Registrado en {reg_b['node']} (bridge={reg_b['bridgeConnected']})")

        alice.send({"type": "join-room", "room": "fase2-demo"})
        alice.pop_type("room-peers")
        bob.send({"type": "join-room", "room": "fase2-demo"})
        peers_bob = bob.pop_type("room-peers")
        print(f"[CLI Bob @ nodo-b] Pares detectados en sala: {peers_bob['peers']}")

        # 1. Mensajes de consola bidireccionales entre nodos
        alice.send({"type": "console-msg", "to": "bob-b", "text": "Hola Bob desde nodo-a (consola)"})
        msg_at_bob = bob.pop_type("console-msg")
        print(f"[CLI Bob @ nodo-b recibió] {msg_at_bob['from']} ({msg_at_bob['originNode']}): {msg_at_bob['text']}")

        bob.send({"type": "console-msg", "to": "alice-a", "text": "Confirmado Alice desde nodo-b (consola)"})
        msg_at_alice = alice.pop_type("console-msg")
        print(f"[CLI Alice @ nodo-a recibió] {msg_at_alice['from']} ({msg_at_alice['originNode']}): {msg_at_alice['text']}")

        # 2. Tramas de señalización SDP Offer / Answer / ICE entre nodos
        alice.send({"type": "offer", "to": "bob-b", "room": "fase2-demo", "sdp": {"type": "offer", "sdp": "v=0-demo"}})
        offer_bob = bob.pop_type("offer")
        assert offer_bob["sdp"]["sdp"] == "v=0-demo"

        bob.send({"type": "answer", "to": "alice-a", "room": "fase2-demo", "sdp": {"type": "answer", "sdp": "v=0-ans"}})
        ans_alice = alice.pop_type("answer")
        assert ans_alice["sdp"]["sdp"] == "v=0-ans"

        alice.send(
            {
                "type": "ice-candidate",
                "to": "bob-b",
                "room": "fase2-demo",
                "candidate": {"candidate": "candidate:1 1 UDP 2122260223 172.18.0.2 51234 typ host"},
            }
        )
        ice_bob = bob.pop_type("ice-candidate")
        assert "candidate:1" in ice_bob["candidate"]["candidate"]

        logs_a = list(cluster.state_a.logs)
        logs_b = list(cluster.state_b.logs)
        print(f"\n--- LOGS NODO-A ({len(logs_a)} entradas) ---")
        for line in logs_a:
            print(" ", line)
        print(f"\n--- LOGS NODO-B ({len(logs_b)} entradas) ---")
        for line in logs_b:
            print(" ", line)

        alice.close()
        bob.close()
        print("\n[EXITO] Fase 2 verificada: ambos nodos se comunican, enrutan señalización y registran logs.")
    finally:
        cluster.stop()


async def recv_until(ws: tornado.websocket.WebSocketClientConnection, expected_type: str, timeout: float = 4.0) -> dict:
    async def _inner() -> dict:
        while True:
            raw = await ws.read_message()
            assert raw is not None, "WebSocket cerrado inesperadamente"
            msg = json.loads(raw)
            if msg.get("type") == expected_type:
                return msg
    return await asyncio.wait_for(_inner(), timeout=timeout)


async def run_demo_tcp() -> None:
    port_a = find_free_port()
    port_b = find_free_port()

    state_a = NodeState("nodo-a", port_a, f"ws://127.0.0.1:{port_b}/ws/node", ROOT / "public")
    state_b = NodeState("nodo-b", port_b, f"ws://127.0.0.1:{port_a}/ws/node", ROOT / "public")

    srv_a = make_app(state_a).listen(port_a, address="127.0.0.1")
    srv_b = make_app(state_b).listen(port_b, address="127.0.0.1")

    task_a = asyncio.create_task(state_a.outbound_bridge_loop())
    task_b = asyncio.create_task(state_b.outbound_bridge_loop())

    print("=== DEMO FASE 2 (TCP REAL): NODO-A Y NODO-B SIN INTERFAZ ===")
    try:
        for _ in range(40):
            if state_a.bridge_connected and state_b.bridge_connected:
                break
            await asyncio.sleep(0.1)
        assert state_a.bridge_connected and state_b.bridge_connected, "El puente inter-nodo no conectó"

        ws_alice = await tornado.websocket.websocket_connect(f"ws://127.0.0.1:{port_a}/ws")
        ws_bob = await tornado.websocket.websocket_connect(f"ws://127.0.0.1:{port_b}/ws")

        await ws_alice.write_message(json.dumps({"type": "register", "peerId": "alice-a", "username": "Alice"}))
        await recv_until(ws_alice, "registered")
        await ws_bob.write_message(json.dumps({"type": "register", "peerId": "bob-b", "username": "Bob"}))
        await recv_until(ws_bob, "registered")
        await asyncio.sleep(0.15)

        await ws_alice.write_message(json.dumps({"type": "join-room", "room": "fase2-demo"}))
        await recv_until(ws_alice, "room-peers")
        await ws_bob.write_message(json.dumps({"type": "join-room", "room": "fase2-demo"}))
        peers_bob = await recv_until(ws_bob, "room-peers")
        print(f"[CLI Bob @ nodo-b] Pares detectados en sala: {peers_bob['peers']}")

        await ws_alice.write_message(json.dumps({"type": "console-msg", "to": "bob-b", "text": "Hola Bob desde nodo-a"}))
        msg_at_bob = await recv_until(ws_bob, "console-msg")
        print(f"[CLI Bob @ nodo-b recibió] {msg_at_bob['from']}: {msg_at_bob['text']}")

        await ws_bob.write_message(json.dumps({"type": "console-msg", "to": "alice-a", "text": "Hola Alice desde nodo-b"}))
        msg_at_alice = await recv_until(ws_alice, "console-msg")
        print(f"[CLI Alice @ nodo-a recibió] {msg_at_alice['from']}: {msg_at_alice['text']}")

        loop = asyncio.get_running_loop()
        logs_a = await loop.run_in_executor(
            None, lambda: json.loads(urllib.request.urlopen(f"http://127.0.0.1:{port_a}/api/logs").read().decode())["logs"]
        )
        logs_b = await loop.run_in_executor(
            None, lambda: json.loads(urllib.request.urlopen(f"http://127.0.0.1:{port_b}/api/logs").read().decode())["logs"]
        )
        print(f"\n--- LOGS NODO-A ({len(logs_a)}) ---\n" + "\n".join(logs_a))
        print(f"\n--- LOGS NODO-B ({len(logs_b)}) ---\n" + "\n".join(logs_b))

        ws_alice.close()
        ws_bob.close()
    finally:
        state_a.running = False
        state_b.running = False
        task_a.cancel()
        task_b.cancel()
        srv_a.stop()
        srv_b.stop()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Demostración automatizada de Fase 2 sin interfaz")
    parser.add_argument("--tcp", action="store_true", help="Ejecuta usando sockets TCP reales en localhost")
    args = parser.parse_args()
    if args.tcp:
        asyncio.run(run_demo_tcp())
    else:
        run_demo_inmemory()
