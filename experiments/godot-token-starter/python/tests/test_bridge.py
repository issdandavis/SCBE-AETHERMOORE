import json
import socket
import threading

from tongue_blocks.bridge import GodotBridge, settled
from tongue_blocks.schema import Block


def _fake_godot(server):
    conn, _ = server.accept()
    buf = b""
    with conn:
        while True:
            while b"\n" not in buf:
                d = conn.recv(4096)
                if not d:
                    return
                buf += d
            line, buf = buf.split(b"\n", 1)
            msg = json.loads(line)
            if msg["cmd"] == "ping":
                out = {"ok": True, "engine": "fake", "version": "0"}
            elif msg["cmd"] == "settle":
                n = len(msg["blocks"])
                out = {"ok": True, "max_disp": 0.001, "max_tilt_deg": 0.1,
                       "disp": [0.001] * n, "tilt_deg": [0.1] * n, "ticks": msg["ticks"]}
            elif msg["cmd"] == "quit":
                conn.sendall(b'{"ok": true}\n')
                return
            else:
                out = {"ok": False, "error": "unknown cmd"}
            conn.sendall((json.dumps(out) + "\n").encode())


def test_client_protocol_against_fake_server():
    srv = socket.socket(); srv.bind(("127.0.0.1", 0)); srv.listen(1)
    port = srv.getsockname()[1]
    th = threading.Thread(target=_fake_godot, args=(srv,), daemon=True); th.start()
    g = GodotBridge(port=port, timeout=5)
    assert g.ping()["engine"] == "fake"
    r = g.settle([Block(0, 0, 0, 0), Block(0, 0, 1, 0)], ticks=60)
    assert r["ticks"] == 60 and len(r["disp"]) == 2 and settled(r)
    g.quit()
    th.join(2); srv.close()
