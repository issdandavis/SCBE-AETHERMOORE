"""JSON-lines TCP client for godot/validator_server.gd.

Protocol: one JSON object per line, each way.
  -> {"cmd": "ping"}                                   <- {"ok": true, "engine": "...", "version": "..."}
  -> {"cmd": "settle", "blocks": [{type,x,y,z,rot,mat}...], "ticks": 240}
  <- {"ok": true, "max_disp": float, "max_tilt_deg": float,
      "disp": [float...], "tilt_deg": [float...], "ticks": int}
  -> {"cmd": "quit"}                                   <- {"ok": true}

The settle test is a sanity check on the exact checker, not the training
signal: Godot Physics and Jolt are not guaranteed to give identical results
across machines or thread counts. Run Godot with --headless and keep
physics on one thread for repeatable runs on one machine.
"""
from __future__ import annotations

import json
import socket
from typing import Any, Dict, Sequence

from .schema import Block


class GodotBridge:
    def __init__(self, host: str = "127.0.0.1", port: int = 5055, timeout: float = 30.0):
        self.addr = (host, port)
        self.timeout = timeout
        self._sock: socket.socket | None = None
        self._buf = b""

    def __enter__(self):
        self.connect()
        return self

    def __exit__(self, *exc):
        self.close()

    def connect(self) -> None:
        self._sock = socket.create_connection(self.addr, timeout=self.timeout)

    def close(self) -> None:
        if self._sock:
            self._sock.close()
            self._sock = None

    def request(self, msg: Dict[str, Any]) -> Dict[str, Any]:
        if self._sock is None:
            self.connect()
        assert self._sock is not None
        self._sock.sendall((json.dumps(msg) + "\n").encode())
        while b"\n" not in self._buf:
            chunk = self._sock.recv(65536)
            if not chunk:
                raise ConnectionError("Godot closed the connection")
            self._buf += chunk
        line, self._buf = self._buf.split(b"\n", 1)
        reply = json.loads(line)
        if not reply.get("ok", False):
            raise RuntimeError(f"Godot error: {reply.get('error', reply)}")
        return reply

    def ping(self) -> Dict[str, Any]:
        return self.request({"cmd": "ping"})

    def settle(self, blocks: Sequence[Block], ticks: int = 240) -> Dict[str, Any]:
        return self.request({"cmd": "settle", "blocks": [b.to_dict() for b in blocks], "ticks": ticks})

    def quit(self) -> None:
        try:
            self.request({"cmd": "quit"})
        finally:
            self.close()


def settled(reply: Dict[str, Any], disp_tol: float = 0.05, tilt_tol_deg: float = 2.0) -> bool:
    """Treat a settle reply as 'stood still' if nothing moved or tilted beyond tolerance."""
    return reply["max_disp"] <= disp_tol and reply["max_tilt_deg"] <= tilt_tol_deg
