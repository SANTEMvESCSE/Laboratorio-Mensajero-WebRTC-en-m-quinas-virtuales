#!/usr/bin/env python3
"""Cliente de consola (sin interfaz gráfica) para probar señalización y mensajería entre nodos.

Uso interactivo:
  python scripts/cli_client.py --url ws://localhost:8081/ws --user Alice --room general

Comandos dentro del modo interactivo:
  /peers                Lista los pares conectados en ambos nodos
  /rooms                Lista las salas disponibles
  /join <sala>          Cambia a la sala indicada
  /to <peerId> <texto>  Envía mensaje de consola dirigido a un par específico
  /offer <peerId>       Envía una oferta SDP de prueba dirigida al par indicado
  /quit                 Sale del cliente
  <texto>               Envía mensaje de consola a la sala actual (o global)
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import tornado.websocket


async def listen_loop(ws: tornado.websocket.WebSocketClientConnection) -> None:
    while True:
        raw = await ws.read_message()
        if raw is None:
            print("\n[WS] Conexión cerrada por el servidor.")
            break
        try:
            msg = json.loads(raw)
        except json.JSONDecodeError:
            print(f"\n[RAW] {raw}")
            continue

        mtype = msg.get("type")
        if mtype == "registered":
            print(
                f"\n[OK] Registrado como {msg['username']} (peerId={msg['peerId']}) "
                f"en {msg['node']} | Puente inter-nodo: {'ACTIVO' if msg.get('bridgeConnected') else 'ESPERANDO'}"
            )
        elif mtype == "console-msg":
            print(
                f"\n[MSG <- {msg.get('originNode')}] {msg.get('fromUsername')} ({msg.get('from')}): {msg.get('text')}"
            )
        elif mtype in ("offer", "answer", "ice-candidate"):
            print(
                f"\n[SEÑAL {mtype.upper()} <- {msg.get('originNode')}] de {msg.get('from')} hacia {msg.get('to')}"
            )
        elif mtype == "room-peers":
            peers = ", ".join(f"{p['username']}({p['peerId']}@{p['node']})" for p in msg.get("peers", []))
            print(f"\n[SALA {msg.get('room')}] Pares existentes: {peers or 'ninguno'}")
        elif mtype == "peer-joined":
            p = msg["peer"]
            print(f"\n[EVENTO] {p['username']} ({p['peerId']}@{p['node']}) entró a {msg.get('room')}")
        elif mtype == "peer-left":
            print(f"\n[EVENTO] {msg.get('username')} ({msg.get('peerId')}) salió de {msg.get('room')}")
        elif mtype == "room-list":
            summary = " | ".join(f"{r['name']}({r['count']})" for r in msg.get("rooms", []))
            print(f"\n[SALAS] {summary}")
        elif mtype == "error":
            print(f"\n[ERROR {msg.get('code')}] {msg.get('message')}")
        else:
            print(f"\n[{mtype}] {json.dumps(msg, ensure_ascii=False)}")
        print("> ", end="", flush=True)


async def interactive_client(url: str, username: str, room: str | None, one_shot: str | None, target: str | None) -> None:
    ws = await tornado.websocket.websocket_connect(url)
    await ws.write_message(json.dumps({"type": "register", "username": username}))
    reg_raw = await ws.read_message()
    reg = json.loads(reg_raw)
    print(
        f"[CONECTADO] node={reg['node']} peerId={reg['peerId']} username={reg['username']} "
        f"bridge={reg.get('bridgeConnected')}"
    )

    if room:
        await ws.write_message(json.dumps({"type": "join-room", "room": room}))

    if one_shot is not None:
        payload: dict[str, str | None] = {"type": "console-msg", "text": one_shot}
        if target:
            payload["to"] = target
        elif room:
            payload["room"] = room
        await ws.write_message(json.dumps(payload))
        await asyncio.sleep(0.3)
        ws.close()
        return

    listener = asyncio.create_task(listen_loop(ws))
    loop = asyncio.get_running_loop()
    print("Escribe un mensaje o comando (/peers, /rooms, /join <sala>, /to <peerId> <txt>, /offer <peerId>, /quit):")

    try:
        while True:
            print("> ", end="", flush=True)
            line = await loop.run_in_executor(None, sys.stdin.readline)
            if not line:
                break
            line = line.strip()
            if not line:
                continue
            if line == "/quit":
                break
            if line == "/rooms":
                await ws.write_message(json.dumps({"type": "list-rooms"}))
            elif line == "/peers":
                await ws.write_message(json.dumps({"type": "list-rooms"}))
            elif line.startswith("/join "):
                new_room = line[6:].strip()
                room = new_room
                await ws.write_message(json.dumps({"type": "join-room", "room": new_room}))
            elif line.startswith("/to "):
                parts = line[4:].strip().split(" ", 1)
                if len(parts) < 2:
                    print("Uso: /to <peerId> <mensaje>")
                else:
                    await ws.write_message(json.dumps({"type": "console-msg", "to": parts[0], "text": parts[1]}))
            elif line.startswith("/offer "):
                pid = line[7:].strip()
                await ws.write_message(
                    json.dumps(
                        {
                            "type": "offer",
                            "to": pid,
                            "room": room or "general",
                            "sdp": {"type": "offer", "sdp": "v=0\r\ns=CLI-Test\r\n"},
                        }
                    )
                )
            else:
                msg = {"type": "console-msg", "text": line}
                if room:
                    msg["room"] = room
                await ws.write_message(json.dumps(msg))
    finally:
        listener.cancel()
        ws.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Cliente de consola WebSocket para Mensajero WebRTC UTP")
    parser.add_argument("--url", default="ws://localhost:8081/ws", help="URL WebSocket del nodo (ej. ws://localhost:8081/ws)")
    parser.add_argument("--user", default="CLI-User", help="Nombre de usuario")
    parser.add_argument("--room", default="general", help="Sala inicial")
    parser.add_argument("--send", default=None, help="Envía un único mensaje y termina")
    parser.add_argument("--to", default=None, help="peerId destino cuando se usa --send")
    args = parser.parse_args()
    try:
        asyncio.run(interactive_client(args.url, args.user, args.room, args.send, args.to))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
