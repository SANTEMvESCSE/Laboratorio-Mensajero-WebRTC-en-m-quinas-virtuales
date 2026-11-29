#!/usr/bin/env python3
"""Servidor distribuido de señalización WebSocket, puente inter-nodo y archivos estáticos.

Ejecuta un nodo independiente (ej. nodo-a o nodo-b) usando Python + Tornado.
Mantiene:
  - Servidor HTTP estático (/) y endpoint de monitoreo (/api/status, /api/logs).
  - Endpoint WebSocket de clientes (/ws) para señalización WebRTC, salas, consola y pantalla.
  - Puente WebSocket inter-nodo (/ws/node) resuelto por nombre DNS (ej. ws://nodo-b:8080/ws/node).
"""

from __future__ import annotations

import argparse
import asyncio
import collections
import datetime as dt
import ipaddress
import json
import os
import pathlib
import uuid
from typing import Any

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID
import tornado.ioloop
import tornado.web
import tornado.websocket


BASE_DIR = pathlib.Path(__file__).resolve().parent.parent
DEFAULT_PUBLIC_DIR = BASE_DIR / "public"


def utc_timestamp() -> str:
    return dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]


class NodeState:
    """Mantiene el estado distribuido y sincronizado de clientes, salas y puente inter-nodo."""

    def __init__(self, node_name: str, port: int, peer_node_url: str | None, public_dir: pathlib.Path):
        self.node_name = node_name
        self.port = port
        self.peer_node_url = peer_node_url.strip() if peer_node_url else ""
        self.public_dir = public_dir

        self.local_clients: dict[str, ClientSocketHandler] = {}
        self.peers: dict[str, dict[str, Any]] = {}
        self.rooms: dict[str, dict[str, Any]] = {
            "general": {"name": "general", "members": set(), "activeScreenSharer": None}
        }

        self.outbound_bridge: tornado.websocket.WebSocketClientConnection | None = None
        self.inbound_bridges: set[NodeBridgeHandler] = set()
        self.seen_bridge_ids: collections.deque[str] = collections.deque(maxlen=2000)
        self.seen_bridge_set: set[str] = set()

        self.logs: collections.deque[str] = collections.deque(maxlen=300)
        self.running = True
        self.started_at = dt.datetime.now(dt.timezone.utc)
        self.ssl_port: int = 0
        self._bridge_task: asyncio.Task[None] | None = None

    def log(self, category: str, source: str, target: str, detail: str) -> str:
        line = f"[{utc_timestamp()}] [{self.node_name}] [{category}] {source} -> {target} : {detail}"
        self.logs.append(line)
        print(line, flush=True)
        return line

    @property
    def bridge_connected(self) -> bool:
        return (self.outbound_bridge is not None) or (len(self.inbound_bridges) > 0)

    def mark_bridge_id(self, msg_id: str) -> bool:
        """Devuelve True si el msg_id es nuevo; False si ya fue procesado."""
        if not msg_id:
            return True
        if msg_id in self.seen_bridge_set:
            return False
        if len(self.seen_bridge_ids) == self.seen_bridge_ids.maxlen:
            oldest = self.seen_bridge_ids.popleft()
            self.seen_bridge_set.discard(oldest)
        self.seen_bridge_ids.append(msg_id)
        self.seen_bridge_set.add(msg_id)
        return True

    def serialize_rooms(self) -> list[dict[str, Any]]:
        result = []
        for rname in sorted(self.rooms.keys()):
            room = self.rooms[rname]
            members_info = []
            for pid in sorted(room["members"]):
                pinfo = self.peers.get(pid)
                if pinfo:
                    members_info.append(
                        {
                            "peerId": pinfo["peerId"],
                            "username": pinfo["username"],
                            "node": pinfo["node"],
                        }
                    )
            sharer_id = room["activeScreenSharer"]
            sharer_name = self.peers[sharer_id]["username"] if sharer_id and sharer_id in self.peers else None
            result.append(
                {
                    "name": rname,
                    "members": members_info,
                    "count": len(members_info),
                    "activeScreenSharer": sharer_id,
                    "activeScreenSharerName": sharer_name,
                }
            )
        return result

    def serialize_peers(self) -> list[dict[str, Any]]:
        return [
            {
                "peerId": p["peerId"],
                "username": p["username"],
                "node": p["node"],
                "room": p.get("room"),
                "isLocal": p["node"] == self.node_name,
            }
            for p in sorted(self.peers.values(), key=lambda x: x["peerId"])
        ]

    def get_room_peers_for(self, room_name: str, exclude_peer_id: str | None = None) -> list[dict[str, Any]]:
        room = self.rooms.get(room_name)
        if not room:
            return []
        out = []
        for pid in sorted(room["members"]):
            if pid == exclude_peer_id:
                continue
            pinfo = self.peers.get(pid)
            if pinfo:
                out.append(
                    {
                        "peerId": pinfo["peerId"],
                        "username": pinfo["username"],
                        "node": pinfo["node"],
                    }
                )
        return out

    async def send_local(self, peer_id: str, payload: dict[str, Any]) -> bool:
        handler = self.local_clients.get(peer_id)
        if handler is None:
            return False
        try:
            await handler.write_message(json.dumps(payload))
            return True
        except Exception as exc:
            self.log("WARN", self.node_name, peer_id, f"Fallo al enviar por WS local: {exc}")
            return False

    async def broadcast_local_all(self, payload: dict[str, Any]) -> None:
        for pid in list(self.local_clients.keys()):
            await self.send_local(pid, payload)

    async def broadcast_room_local(self, room_name: str, payload: dict[str, Any], exclude_peer_id: str | None = None) -> None:
        room = self.rooms.get(room_name)
        if not room:
            return
        for pid in list(room["members"]):
            if pid == exclude_peer_id:
                continue
            if pid in self.local_clients:
                await self.send_local(pid, payload)

    async def send_to_peer_node(self, bridge_msg: dict[str, Any]) -> bool:
        """Envía una trama al nodo homólogo usando un único enlace activo para evitar duplicados."""
        envelope = dict(bridge_msg)
        envelope.setdefault("msgId", uuid.uuid4().hex)
        envelope.setdefault("originNode", self.node_name)
        raw = json.dumps(envelope)

        if self.outbound_bridge is not None:
            try:
                await self.outbound_bridge.write_message(raw)
                return True
            except Exception as exc:
                self.log("BRIDGE", self.node_name, "peer-node", f"Error en enlace saliente: {exc}")
                self.outbound_bridge = None

        for conn in list(self.inbound_bridges):
            try:
                await conn.write_message(raw)
                return True
            except Exception as exc:
                self.log("BRIDGE", self.node_name, "peer-node", f"Error en enlace entrante: {exc}")
                self.inbound_bridges.discard(conn)

        return False

    async def send_full_sync_to_bridge(self, target_conn: Any | None = None) -> None:
        """Envía el estado local de pares, salas y bloqueos de pantalla al nodo par."""
        local_peers_list = [
            {
                "peerId": p["peerId"],
                "username": p["username"],
                "node": p["node"],
                "room": p.get("room"),
            }
            for p in self.peers.values()
            if p["node"] == self.node_name
        ]
        rooms_snapshot = [
            {
                "name": rname,
                "activeScreenSharer": r["activeScreenSharer"]
                if r["activeScreenSharer"] in self.local_clients
                else None,
            }
            for rname, r in self.rooms.items()
        ]
        msg = {
            "msgId": uuid.uuid4().hex,
            "originNode": self.node_name,
            "bridgeType": "full-sync",
            "peers": local_peers_list,
            "rooms": rooms_snapshot,
        }
        if target_conn is not None:
            try:
                await target_conn.write_message(json.dumps(msg))
            except Exception:
                pass
        else:
            await self.send_to_peer_node(msg)

    async def handle_client_message(self, client: ClientSocketHandler, raw_text: str) -> None:
        try:
            msg = json.loads(raw_text)
        except json.JSONDecodeError:
            await client.send_error("INVALID_JSON", "El mensaje no es un JSON válido.")
            return

        mtype = msg.get("type")
        if not mtype:
            await client.send_error("MISSING_TYPE", "El mensaje requiere el campo 'type'.")
            return

        if mtype == "register":
            peer_id = str(msg.get("peerId") or f"{self.node_name}-{uuid.uuid4().hex[:6]}")
            username = str(msg.get("username") or peer_id).strip()[:40]
            if peer_id in self.local_clients and self.local_clients[peer_id] is not client:
                peer_id = f"{peer_id}-{uuid.uuid4().hex[:4]}"

            client.peer_id = peer_id
            client.username = username
            self.local_clients[peer_id] = client
            self.peers[peer_id] = {
                "peerId": peer_id,
                "username": username,
                "node": self.node_name,
                "room": None,
            }
            self.log("REGISTER", peer_id, self.node_name, f"Usuario '{username}' conectado")
            await self.send_to_peer_node(
                {"bridgeType": "peer-upsert", "peer": self.peers[peer_id]}
            )
            await client.write_message(
                json.dumps(
                    {
                        "type": "registered",
                        "peerId": peer_id,
                        "username": username,
                        "node": self.node_name,
                        "bridgeConnected": self.bridge_connected,
                        "rooms": self.serialize_rooms(),
                        "peers": self.serialize_peers(),
                    }
                )
            )
            return

        # Auto-registro implícito si un cliente CLI (como wscat) envía mensajes sin register previo
        if not client.peer_id:
            auto_id = f"{self.node_name}-cli-{uuid.uuid4().hex[:4]}"
            client.peer_id = auto_id
            client.username = str(msg.get("username") or auto_id)
            self.local_clients[auto_id] = client
            self.peers[auto_id] = {
                "peerId": auto_id,
                "username": client.username,
                "node": self.node_name,
                "room": None,
            }
            self.log("REGISTER", auto_id, self.node_name, f"Auto-registro CLI '{client.username}'")
            await self.send_to_peer_node({"bridgeType": "peer-upsert", "peer": self.peers[auto_id]})

        sender_id = client.peer_id
        sender_name = client.username or sender_id

        if mtype == "list-rooms":
            await self.send_local(
                sender_id,
                {"type": "room-list", "rooms": self.serialize_rooms(), "peers": self.serialize_peers()},
            )
            return

        if mtype == "create-room":
            room_name = str(msg.get("room") or "").strip()[:40]
            if not room_name:
                await client.send_error("INVALID_ROOM", "Nombre de sala inválido.")
                return
            if room_name not in self.rooms:
                self.rooms[room_name] = {"name": room_name, "members": set(), "activeScreenSharer": None}
                self.log("ROOM", sender_id, room_name, "Sala creada")
                await self.send_to_peer_node({"bridgeType": "room-create", "room": room_name})
            await self.broadcast_room_list_everywhere()
            return

        if mtype == "join-room":
            room_name = str(msg.get("room") or "general").strip()[:40]
            await self.leave_current_room(sender_id, notify=True)
            if room_name not in self.rooms:
                self.rooms[room_name] = {"name": room_name, "members": set(), "activeScreenSharer": None}
                await self.send_to_peer_node({"bridgeType": "room-create", "room": room_name})

            self.rooms[room_name]["members"].add(sender_id)
            self.peers[sender_id]["room"] = room_name
            self.log("ROOM", sender_id, room_name, f"'{sender_name}' se unió a la sala")

            existing = self.get_room_peers_for(room_name, exclude_peer_id=sender_id)
            room_obj = self.rooms[room_name]
            sharer_id = room_obj["activeScreenSharer"]
            sharer_name = self.peers[sharer_id]["username"] if sharer_id and sharer_id in self.peers else None

            await self.send_local(
                sender_id,
                {
                    "type": "room-peers",
                    "room": room_name,
                    "peers": existing,
                    "activeScreenSharer": sharer_id,
                    "activeScreenSharerName": sharer_name,
                },
            )

            joined_event = {
                "type": "peer-joined",
                "room": room_name,
                "peer": {
                    "peerId": sender_id,
                    "username": sender_name,
                    "node": self.node_name,
                },
            }
            await self.broadcast_room_local(room_name, joined_event, exclude_peer_id=sender_id)
            await self.send_to_peer_node(
                {
                    "bridgeType": "room-join",
                    "room": room_name,
                    "peer": self.peers[sender_id],
                    "event": joined_event,
                }
            )
            await self.broadcast_room_list_everywhere()
            return

        if mtype == "leave-room":
            await self.leave_current_room(sender_id, notify=True)
            await self.broadcast_room_list_everywhere()
            return

        if mtype == "console-msg":
            text = str(msg.get("text") or "")
            target_id = msg.get("to")
            room_name = msg.get("room")
            out_msg = {
                "type": "console-msg",
                "from": sender_id,
                "fromUsername": sender_name,
                "originNode": self.node_name,
                "to": target_id,
                "room": room_name,
                "text": text,
                "timestamp": utc_timestamp(),
            }
            if target_id:
                await self.route_directed_message(sender_id, target_id, out_msg, log_cat="CONSOLE")
            else:
                target_label = f"room:{room_name}" if room_name else "ALL"
                self.log("CONSOLE", sender_id, target_label, text)
                if room_name and room_name in self.rooms:
                    await self.broadcast_room_local(room_name, out_msg, exclude_peer_id=sender_id)
                    await self.send_to_peer_node(
                        {"bridgeType": "room-broadcast", "room": room_name, "excludePeerId": sender_id, "payload": out_msg}
                    )
                else:
                    for pid in list(self.local_clients.keys()):
                        if pid != sender_id:
                            await self.send_local(pid, out_msg)
                    await self.send_to_peer_node(
                        {"bridgeType": "global-broadcast", "excludePeerId": sender_id, "payload": out_msg}
                    )
            return

        if mtype in ("offer", "answer", "ice-candidate", "renegotiate", "chat-ws"):
            target_id = msg.get("to")
            if not target_id:
                await client.send_error("MISSING_TARGET", f"El mensaje '{mtype}' requiere campo 'to'.")
                return
            forwarded = dict(msg)
            forwarded["from"] = sender_id
            forwarded["fromUsername"] = sender_name
            forwarded["originNode"] = self.node_name
            await self.route_directed_message(sender_id, str(target_id), forwarded, log_cat=mtype.upper())
            return

        if mtype == "screen-share-start":
            room_name = str(msg.get("room") or self.peers[sender_id].get("room") or "general")
            room = self.rooms.get(room_name)
            if not room:
                await client.send_error("ROOM_NOT_FOUND", f"Sala '{room_name}' no existe.")
                return
            current = room["activeScreenSharer"]
            if current is not None and current != sender_id and current in self.peers:
                sharer_name = self.peers[current]["username"]
                self.log("SCREEN", sender_id, room_name, f"Bloqueado: '{sharer_name}' ya está compartiendo")
                await self.send_local(
                    sender_id,
                    {
                        "type": "screen-share-denied",
                        "room": room_name,
                        "activeSharerId": current,
                        "activeSharerName": sharer_name,
                        "message": f"{sharer_name} ya está compartiendo su pantalla en '{room_name}'.",
                    },
                )
                return

            room["activeScreenSharer"] = sender_id
            self.log("SCREEN", sender_id, room_name, f"'{sender_name}' inició pantalla compartida")
            evt = {
                "type": "screen-share-started",
                "room": room_name,
                "peerId": sender_id,
                "username": sender_name,
            }
            await self.broadcast_room_local(room_name, evt)
            await self.send_to_peer_node(
                {
                    "bridgeType": "screen-lock",
                    "room": room_name,
                    "sharerId": sender_id,
                    "event": evt,
                }
            )
            await self.broadcast_room_list_everywhere()
            return

        if mtype == "screen-share-stop":
            room_name = str(msg.get("room") or self.peers[sender_id].get("room") or "general")
            room = self.rooms.get(room_name)
            if room and room["activeScreenSharer"] == sender_id:
                room["activeScreenSharer"] = None
                self.log("SCREEN", sender_id, room_name, f"'{sender_name}' detuvo pantalla compartida")
                evt = {
                    "type": "screen-share-stopped",
                    "room": room_name,
                    "peerId": sender_id,
                    "username": sender_name,
                }
                await self.broadcast_room_local(room_name, evt)
                await self.send_to_peer_node(
                    {"bridgeType": "screen-unlock", "room": room_name, "sharerId": sender_id, "event": evt}
                )
                await self.broadcast_room_list_everywhere()
            return

        await client.send_error("UNKNOWN_TYPE", f"Tipo de mensaje no soportado: {mtype}")

    async def route_directed_message(
        self, sender_id: str, target_id: str, payload: dict[str, Any], log_cat: str
    ) -> None:
        detail = payload.get("text") if log_cat == "CONSOLE" else f"room={payload.get('room', '-')}"
        if target_id in self.local_clients:
            self.log(log_cat, sender_id, f"{target_id} ({self.node_name})", str(detail))
            await self.send_local(target_id, payload)
            return

        target_info = self.peers.get(target_id)
        if target_info is not None:
            target_node = target_info.get("node", "remote")
            self.log(log_cat, sender_id, f"{target_id} ({target_node} vía puente)", str(detail))
            ok = await self.send_to_peer_node(
                {"bridgeType": "forward", "targetPeerId": target_id, "payload": payload}
            )
            if not ok:
                await self.send_local(
                    sender_id,
                    {
                        "type": "error",
                        "code": "BRIDGE_DOWN",
                        "message": f"No hay enlace activo con {target_node} para entregar a {target_id}.",
                    },
                )
            return

        self.log("ERROR", sender_id, target_id, "Par destino no encontrado")
        await self.send_local(
            sender_id,
            {
                "type": "error",
                "code": "PEER_NOT_FOUND",
                "message": f"El par destino '{target_id}' no está conectado.",
            },
        )

    async def leave_current_room(self, peer_id: str, notify: bool = True) -> None:
        pinfo = self.peers.get(peer_id)
        if not pinfo:
            return
        room_name = pinfo.get("room")
        if not room_name:
            return
        pinfo["room"] = None
        room = self.rooms.get(room_name)
        if not room:
            return
        room["members"].discard(peer_id)

        unlocked_evt = None
        if room["activeScreenSharer"] == peer_id:
            room["activeScreenSharer"] = None
            unlocked_evt = {
                "type": "screen-share-stopped",
                "room": room_name,
                "peerId": peer_id,
                "username": pinfo["username"],
            }

        left_evt = {
            "type": "peer-left",
            "room": room_name,
            "peerId": peer_id,
            "username": pinfo["username"],
            "node": pinfo["node"],
        }
        self.log("ROOM", peer_id, room_name, f"'{pinfo['username']}' salió de la sala")

        if notify:
            if unlocked_evt:
                await self.broadcast_room_local(room_name, unlocked_evt)
            await self.broadcast_room_local(room_name, left_evt)
            await self.send_to_peer_node(
                {
                    "bridgeType": "room-leave",
                    "room": room_name,
                    "peerId": peer_id,
                    "leftEvent": left_evt,
                    "unlockedEvent": unlocked_evt,
                }
            )

    async def unregister_local_client(self, client: ClientSocketHandler) -> None:
        peer_id = client.peer_id
        if not peer_id:
            return
        if self.local_clients.get(peer_id) is client:
            del self.local_clients[peer_id]
        else:
            return

        await self.leave_current_room(peer_id, notify=True)
        self.peers.pop(peer_id, None)
        self.log("DISCONNECT", peer_id, self.node_name, "Cliente desconectado")
        await self.send_to_peer_node({"bridgeType": "peer-remove", "peerId": peer_id})
        await self.broadcast_room_list_everywhere()

    async def broadcast_room_list_everywhere(self) -> None:
        msg = {"type": "room-list", "rooms": self.serialize_rooms(), "peers": self.serialize_peers()}
        await self.broadcast_local_all(msg)

    async def _evict_peer_from_room_local(
        self, pid: str, old_peer: dict[str, Any] | None, fallback_node: str, rname: str, room: dict[str, Any]
    ) -> None:
        """Retira un par remoto de una sala y notifica localmente su salida y liberación de pantalla."""
        room["members"].discard(pid)
        uname = old_peer.get("username", pid) if old_peer else pid
        unode = old_peer.get("node", fallback_node) if old_peer else fallback_node
        if room["activeScreenSharer"] == pid:
            room["activeScreenSharer"] = None
            await self.broadcast_room_local(
                rname,
                {"type": "screen-share-stopped", "room": rname, "peerId": pid, "username": uname},
            )
        await self.broadcast_room_local(
            rname,
            {"type": "peer-left", "room": rname, "peerId": pid, "username": uname, "node": unode},
        )

    async def handle_bridge_message(self, raw_text: str) -> None:
        try:
            msg = json.loads(raw_text)
        except json.JSONDecodeError:
            return

        msg_id = msg.get("msgId", "")
        if not self.mark_bridge_id(msg_id):
            return

        btype = msg.get("bridgeType")
        origin = msg.get("originNode", "remote")

        if btype == "full-sync":
            remote_peers = msg.get("peers", [])
            remote_peer_rooms = {rp["peerId"]: rp.get("room") for rp in remote_peers}
            # Limpiar pares antiguos de ese nodo origen
            stale = [pid for pid, p in self.peers.items() if p["node"] == origin]
            for pid in stale:
                old_peer = self.peers.pop(pid, None)
                for rname, r in self.rooms.items():
                    if pid in r["members"]:
                        if remote_peer_rooms.get(pid) != rname:
                            await self._evict_peer_from_room_local(pid, old_peer, origin, rname, r)
                        else:
                            r["members"].discard(pid)
            for rp in remote_peers:
                pid = rp["peerId"]
                self.peers[pid] = rp
                rname = rp.get("room")
                if rname:
                    if rname not in self.rooms:
                        self.rooms[rname] = {"name": rname, "members": set(), "activeScreenSharer": None}
                    self.rooms[rname]["members"].add(pid)
            for rsnap in msg.get("rooms", []):
                rname = rsnap["name"]
                if rname not in self.rooms:
                    self.rooms[rname] = {"name": rname, "members": set(), "activeScreenSharer": None}
                if rsnap.get("activeScreenSharer"):
                    self.rooms[rname]["activeScreenSharer"] = rsnap["activeScreenSharer"]
            self.log("BRIDGE", origin, self.node_name, f"Sincronizados {len(remote_peers)} pares remotos")
            await self.broadcast_room_list_everywhere()
            return

        if btype == "peer-upsert":
            peer = msg["peer"]
            self.peers[peer["peerId"]] = peer
            self.log("BRIDGE", origin, self.node_name, f"Registro remoto de {peer['peerId']} ({peer['username']})")
            await self.broadcast_room_list_everywhere()
            return

        if btype == "peer-remove":
            pid = msg["peerId"]
            old_peer = self.peers.pop(pid, None)
            for rname, r in self.rooms.items():
                if pid in r["members"]:
                    await self._evict_peer_from_room_local(pid, old_peer, origin, rname, r)
            self.log("BRIDGE", origin, self.node_name, f"Desconexión remota de {pid}")
            await self.broadcast_room_list_everywhere()
            return

        if btype == "room-create":
            rname = msg["room"]
            if rname not in self.rooms:
                self.rooms[rname] = {"name": rname, "members": set(), "activeScreenSharer": None}
            await self.broadcast_room_list_everywhere()
            return

        if btype == "room-join":
            rname = msg["room"]
            peer = msg["peer"]
            pid = peer["peerId"]
            # Retirar de sala previa si existía
            for r in self.rooms.values():
                r["members"].discard(pid)
            if rname not in self.rooms:
                self.rooms[rname] = {"name": rname, "members": set(), "activeScreenSharer": None}
            self.rooms[rname]["members"].add(pid)
            self.peers[pid] = peer
            evt = msg.get("event")
            if evt:
                await self.broadcast_room_local(rname, evt, exclude_peer_id=pid)
            await self.broadcast_room_list_everywhere()
            return

        if btype == "room-leave":
            rname = msg["room"]
            pid = msg["peerId"]
            if pid in self.peers:
                self.peers[pid]["room"] = None
            room = self.rooms.get(rname)
            if room:
                room["members"].discard(pid)
                if room["activeScreenSharer"] == pid:
                    room["activeScreenSharer"] = None
            if msg.get("unlockedEvent"):
                await self.broadcast_room_local(rname, msg["unlockedEvent"])
            if msg.get("leftEvent"):
                await self.broadcast_room_local(rname, msg["leftEvent"])
            await self.broadcast_room_list_everywhere()
            return

        if btype == "forward":
            target_id = msg["targetPeerId"]
            payload = msg["payload"]
            ptype = str(payload.get("type", "MSG")).upper()
            sender_id = payload.get("from", origin)
            detail = payload.get("text") if ptype == "CONSOLE-MSG" else f"room={payload.get('room', '-')}"
            self.log(f"BRIDGE-{ptype}", f"{sender_id} ({origin})", target_id, str(detail))
            await self.send_local(target_id, payload)
            return

        if btype == "room-broadcast":
            rname = msg["room"]
            excl = msg.get("excludePeerId")
            payload = msg["payload"]
            self.log("BRIDGE-BCAST", origin, f"room:{rname}", str(payload.get("text", payload.get("type"))))
            await self.broadcast_room_local(rname, payload, exclude_peer_id=excl)
            return

        if btype == "global-broadcast":
            excl = msg.get("excludePeerId")
            payload = msg["payload"]
            self.log("BRIDGE-BCAST", origin, "ALL", str(payload.get("text", payload.get("type"))))
            for pid in list(self.local_clients.keys()):
                if pid != excl:
                    await self.send_local(pid, payload)
            return

        if btype == "screen-lock":
            rname = msg["room"]
            sharer_id = msg["sharerId"]
            room = self.rooms.get(rname)
            if not room:
                room = {"name": rname, "members": set(), "activeScreenSharer": None}
                self.rooms[rname] = room
            current = room["activeScreenSharer"]
            # Desempate determinista si hubo colisión en el mismo instante en ambos nodos
            if current is not None and current != sharer_id and current < sharer_id:
                loser_name = self.peers.get(sharer_id, {}).get("username", sharer_id)
                winner_name = self.peers.get(current, {}).get("username", current)
                await self.send_to_peer_node(
                    {
                        "bridgeType": "forward",
                        "targetPeerId": sharer_id,
                        "payload": {
                            "type": "screen-share-denied",
                            "room": rname,
                            "activeSharerId": current,
                            "activeSharerName": winner_name,
                            "message": f"{winner_name} obtuvo el turno de pantalla en '{rname}'.",
                        },
                    }
                )
                self.log("SCREEN", origin, self.node_name, f"Colisión resuelta: gana {winner_name} sobre {loser_name}")
                return
            room["activeScreenSharer"] = sharer_id
            await self.broadcast_room_local(rname, msg["event"])
            await self.broadcast_room_list_everywhere()
            return

        if btype == "screen-unlock":
            rname = msg["room"]
            sharer_id = msg["sharerId"]
            room = self.rooms.get(rname)
            if room and room["activeScreenSharer"] == sharer_id:
                room["activeScreenSharer"] = None
                await self.broadcast_room_local(rname, msg["event"])
                await self.broadcast_room_list_everywhere()

    async def outbound_bridge_loop(self) -> None:
        if not self.peer_node_url:
            return
        delay = 0.4
        while self.running:
            try:
                conn = await tornado.websocket.websocket_connect(self.peer_node_url, ping_interval=15)
                self.outbound_bridge = conn
                delay = 0.4
                self.log("BRIDGE", self.node_name, self.peer_node_url, "Conexión inter-nodo establecida")
                await self.send_full_sync_to_bridge(conn)
                while self.running:
                    raw = await conn.read_message()
                    if raw is None:
                        break
                    await self.handle_bridge_message(raw)
            except asyncio.CancelledError:
                break
            except Exception as exc:
                self.log("BRIDGE", self.node_name, self.peer_node_url, f"Esperando par ({exc}); reintento en {delay:.1f}s")
            finally:
                if self.outbound_bridge is not None:
                    try:
                        self.outbound_bridge.close()
                    except Exception:
                        pass
                    self.outbound_bridge = None
            if not self.running:
                break
            await asyncio.sleep(delay)
            delay = min(delay * 1.5, 4.0)


class StatusHandler(tornado.web.RequestHandler):
    def initialize(self, state: NodeState) -> None:
        self.state = state

    def get(self) -> None:
        self.set_header("Content-Type", "application/json; charset=utf-8")
        self.write(
            json.dumps(
                {
                    "node": self.state.node_name,
                    "port": self.state.port,
                    "sslPort": self.state.ssl_port,
                    "uptimeSeconds": round((dt.datetime.now(dt.timezone.utc) - self.state.started_at).total_seconds(), 1),
                    "peerNodeUrl": self.state.peer_node_url,
                    "bridgeConnected": self.state.bridge_connected,
                    "localPeersCount": len(self.state.local_clients),
                    "totalPeersCount": len(self.state.peers),
                    "peers": self.state.serialize_peers(),
                    "rooms": self.state.serialize_rooms(),
                    "logs": list(self.state.logs)[-50:],
                },
                ensure_ascii=False,
            )
        )


class LogsHandler(tornado.web.RequestHandler):
    def initialize(self, state: NodeState) -> None:
        self.state = state

    def get(self) -> None:
        self.set_header("Content-Type", "application/json; charset=utf-8")
        self.write(json.dumps({"node": self.state.node_name, "logs": list(self.state.logs)}, ensure_ascii=False))


class ClientSocketHandler(tornado.websocket.WebSocketHandler):
    def initialize(self, state: NodeState) -> None:
        self.state = state
        self.peer_id: str | None = None
        self.username: str | None = None

    def check_origin(self, origin: str) -> bool:
        return True

    def open(self) -> None:
        pass

    async def on_message(self, message: str | bytes) -> None:
        if isinstance(message, bytes):
            message = message.decode("utf-8", errors="replace")
        await self.state.handle_client_message(self, message)

    def on_close(self) -> None:
        asyncio.create_task(self.state.unregister_local_client(self))

    async def send_error(self, code: str, message: str) -> None:
        try:
            await self.write_message(json.dumps({"type": "error", "code": code, "message": message}))
        except Exception:
            pass


class NodeBridgeHandler(tornado.websocket.WebSocketHandler):
    def initialize(self, state: NodeState) -> None:
        self.state = state

    def check_origin(self, origin: str) -> bool:
        return True

    def open(self) -> None:
        self.state.inbound_bridges.add(self)
        self.state.log("BRIDGE", "peer-node", self.state.node_name, "Enlace inter-nodo entrante aceptado")
        asyncio.create_task(self.state.send_full_sync_to_bridge(self))

    async def on_message(self, message: str | bytes) -> None:
        if isinstance(message, bytes):
            message = message.decode("utf-8", errors="replace")
        await self.state.handle_bridge_message(message)

    def on_close(self) -> None:
        self.state.inbound_bridges.discard(self)
        self.state.log("BRIDGE", "peer-node", self.state.node_name, "Enlace inter-nodo entrante cerrado")


class RootOrStaticHandler(tornado.web.RequestHandler):
    def initialize(self, state: NodeState) -> None:
        self.state = state

    def get(self, path: str = "") -> None:
        rel = path.lstrip("/") or "index.html"
        target = (self.state.public_dir / rel).resolve()
        try:
            target.relative_to(self.state.public_dir.resolve())
        except ValueError:
            raise tornado.web.HTTPError(403)

        if target.is_file():
            ext = target.suffix.lower()
            ctype = {
                ".html": "text/html; charset=utf-8",
                ".css": "text/css; charset=utf-8",
                ".js": "application/javascript; charset=utf-8",
                ".svg": "image/svg+xml",
                ".png": "image/png",
                ".json": "application/json; charset=utf-8",
            }.get(ext, "application/octet-stream")
            self.set_header("Content-Type", ctype)
            if ext in (".html", ".js", ".css"):
                self.set_header("Cache-Control", "no-cache")
            self.write(target.read_bytes())
            return

        if rel == "index.html":
            self.set_header("Content-Type", "application/json; charset=utf-8")
            self.set_header("Cache-Control", "no-cache")
            self.write(
                json.dumps(
                    {
                        "service": "Mensajero WebRTC Distribuido (Modo Señalización)",
                        "node": self.state.node_name,
                        "bridgeConnected": self.state.bridge_connected,
                        "statusEndpoint": "/api/status",
                        "wsEndpoint": "/ws",
                    },
                    ensure_ascii=False,
                )
            )
            return

        raise tornado.web.HTTPError(404)


def make_app(state: NodeState) -> tornado.web.Application:
    return tornado.web.Application(
        [
            (r"/api/status", StatusHandler, {"state": state}),
            (r"/api/logs", LogsHandler, {"state": state}),
            (r"/ws", ClientSocketHandler, {"state": state}),
            (r"/ws/node", NodeBridgeHandler, {"state": state}),
            (r"/(.*)", RootOrStaticHandler, {"state": state}),
        ]
    )


def run_sync(coro: Any) -> Any:
    """Ejecuta corrutinas puras sin abrir sockets loopback (compatible con sandboxes aislados)."""
    try:
        coro.send(None)
    except StopIteration as exc:
        return exc.value
    raise RuntimeError("La corrutina suspendió sobre un Future externo en modo síncrono")


class VirtualBridgeConnection:
    """Enlace WebSocket /ws/node en memoria que transporta tramas JSON entre dos NodeState."""

    def __init__(self, target_state: NodeState) -> None:
        self.target_state = target_state
        self.closed = False

    async def write_message(self, raw: str) -> None:
        if not self.closed:
            await self.target_state.handle_bridge_message(raw)

    def close(self) -> None:
        self.closed = True


class VirtualWebSocketClient:
    """Cliente WebSocket /ws en memoria que ejercita el protocolo exacto de ClientSocketHandler."""

    def __init__(self, state: NodeState) -> None:
        self.state = state
        self.peer_id: str | None = None
        self.username: str | None = None
        self.inbox: collections.deque[dict[str, Any]] = collections.deque()

    async def write_message(self, raw: str) -> None:
        self.inbox.append(json.loads(raw))

    async def send_error(self, code: str, message: str) -> None:
        self.inbox.append({"type": "error", "code": code, "message": message})

    def send(self, payload: dict[str, Any]) -> None:
        run_sync(self.state.handle_client_message(self, json.dumps(payload)))

    def pop_type(self, expected_type: str) -> dict[str, Any]:
        for idx, msg in enumerate(self.inbox):
            if msg.get("type") == expected_type:
                del self.inbox[idx]
                return msg
        raise AssertionError(f"No se recibió mensaje '{expected_type}'. Cola actual: {list(self.inbox)}")

    def close(self) -> None:
        run_sync(self.state.unregister_local_client(self))


class InMemoryCluster:
    """Clúster de dos nodos (nodo-a y nodo-b) conectados por el protocolo de puente /ws/node."""

    def __init__(self, public_dir: pathlib.Path | None = None) -> None:
        pdir = public_dir or DEFAULT_PUBLIC_DIR
        self.state_a = NodeState("nodo-a", 8081, "ws://nodo-b:8080/ws/node", pdir)
        self.state_b = NodeState("nodo-b", 8082, "ws://nodo-a:8080/ws/node", pdir)
        self.state_a.outbound_bridge = VirtualBridgeConnection(self.state_b)  # type: ignore[assignment]
        self.state_b.outbound_bridge = VirtualBridgeConnection(self.state_a)  # type: ignore[assignment]
        self.state_a.log("BRIDGE", "nodo-a", "ws://nodo-b:8080/ws/node", "Conexión inter-nodo establecida")
        self.state_b.log("BRIDGE", "nodo-b", "ws://nodo-a:8080/ws/node", "Conexión inter-nodo establecida")
        run_sync(self.state_a.send_full_sync_to_bridge())
        run_sync(self.state_b.send_full_sync_to_bridge())

    def connect(self, node: str = "nodo-a") -> VirtualWebSocketClient:
        target = self.state_a if node == "nodo-a" else self.state_b
        return VirtualWebSocketClient(target)

    def stop(self) -> None:
        if self.state_a.outbound_bridge:
            self.state_a.outbound_bridge.close()
        if self.state_b.outbound_bridge:
            self.state_b.outbound_bridge.close()


def ensure_self_signed_cert(
    cert_dir: pathlib.Path,
    node_name: str,
    extra_ips: list[str] | None = None,
) -> tuple[pathlib.Path, pathlib.Path]:
    """Genera (si no existen) certificado X.509 y llave privada con SAN para IPs de VirtualBox."""
    cert_dir.mkdir(parents=True, exist_ok=True)
    cert_path = cert_dir / f"{node_name}-cert.pem"
    key_path = cert_dir / f"{node_name}-key.pem"
    if cert_path.is_file() and key_path.is_file():
        return cert_path, key_path

    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    subject = issuer = x509.Name(
        [
            x509.NameAttribute(NameOID.COUNTRY_NAME, "CO"),
            x509.NameAttribute(NameOID.ORGANIZATION_NAME, "UTP Sistemas Distribuidos"),
            x509.NameAttribute(NameOID.COMMON_NAME, node_name),
        ]
    )

    san_entries: list[x509.GeneralName] = [
        x509.DNSName(node_name),
        x509.DNSName("nodo-a"),
        x509.DNSName("nodo-b"),
        x509.DNSName("localhost"),
        x509.IPAddress(ipaddress.ip_address("127.0.0.1")),
        x509.IPAddress(ipaddress.ip_address("192.168.1.38")),
        x509.IPAddress(ipaddress.ip_address("192.168.1.39")),
        x509.IPAddress(ipaddress.ip_address("192.168.56.101")),
        x509.IPAddress(ipaddress.ip_address("192.168.56.102")),
    ]
    seen_ips = {"127.0.0.1", "192.168.1.38", "192.168.1.39", "192.168.56.101", "192.168.56.102"}
    for ip_str in extra_ips or []:
        ip_clean = ip_str.strip()
        if not ip_clean or ip_clean in seen_ips:
            continue
        try:
            san_entries.append(x509.IPAddress(ipaddress.ip_address(ip_clean)))
            seen_ips.add(ip_clean)
        except ValueError:
            pass

    now = dt.datetime.now(dt.timezone.utc)
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(issuer)
        .public_key(private_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(minutes=5))
        .not_valid_after(now + dt.timedelta(days=365))
        .add_extension(x509.SubjectAlternativeName(san_entries), critical=False)
        .sign(private_key, hashes.SHA256())
    )

    key_path.write_bytes(
        private_key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.TraditionalOpenSSL,
            encryption_algorithm=serialization.NoEncryption(),
        )
    )
    cert_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    return cert_path, key_path


async def run_node(
    node_name: str,
    port: int,
    peer_node_url: str | None,
    public_dir: pathlib.Path | None = None,
    ssl_port: int = 8443,
    cert_dir: pathlib.Path | None = None,
) -> None:
    pdir = public_dir or DEFAULT_PUBLIC_DIR
    state = NodeState(node_name=node_name, port=port, peer_node_url=peer_node_url, public_dir=pdir)
    state.ssl_port = ssl_port if ssl_port > 0 else 0
    app = make_app(state)
    app.listen(port)
    state.log("BOOT", node_name, f":{port}", f"Servidor HTTP/WS iniciado (PEER={state.peer_node_url or 'standalone'})")

    if ssl_port > 0:
        cdir = cert_dir or (BASE_DIR / "certs")
        extra = [ip for ip in os.environ.get("EXTRA_SAN_IPS", "").split(",") if ip.strip()]
        cert_path, key_path = ensure_self_signed_cert(cdir, node_name, extra)
        app.listen(ssl_port, ssl_options={"certfile": str(cert_path), "keyfile": str(key_path)})
        state.log("TLS", node_name, f":{ssl_port}", f"Servidor HTTPS/WSS iniciado ({cert_path.name})")

    state._bridge_task = asyncio.create_task(state.outbound_bridge_loop())
    try:
        await asyncio.Event().wait()
    finally:
        state.running = False
        if state._bridge_task:
            state._bridge_task.cancel()


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Nodo servidor de señalización WebRTC distribuido")
    parser.add_argument("--node-name", default=os.environ.get("NODE_NAME", "nodo-a"))
    parser.add_argument("--port", type=int, default=int(os.environ.get("PORT", "8080")))
    parser.add_argument("--ssl-port", type=int, default=int(os.environ.get("SSL_PORT", "8443")))
    parser.add_argument("--peer-url", default=os.environ.get("PEER_NODE_URL", ""))
    return parser.parse_args()


if __name__ == "__main__":
    args = parse_args()
    try:
        asyncio.run(run_node(args.node_name, args.port, args.peer_url, ssl_port=args.ssl_port))
    except KeyboardInterrupt:
        pass
