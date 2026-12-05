"""Unix-socket chat broker between agent_a and agent_b. Logs everything."""

from __future__ import annotations

import json
import os
import socket
import threading
import time
from collections import defaultdict
from pathlib import Path
from typing import Any


class ChatBroker:
    def __init__(self, sock_path: str, log_path: Path) -> None:
        self.sock_path = sock_path
        self.log_path = log_path
        self.inboxes: dict[str, list[dict[str, Any]]] = defaultdict(list)
        self.actions: list[dict[str, Any]] = []
        self.done = False
        self.reply_ready = threading.Event()
        self.reply_ready.set()  # first agent_a turn needs no wait
        self.lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        self.log_path.write_text("", encoding="utf-8")

    def start(self) -> None:
        if os.path.exists(self.sock_path):
            os.unlink(self.sock_path)
        Path(self.sock_path).parent.mkdir(parents=True, exist_ok=True)
        self._thread = threading.Thread(target=self._serve, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self.reply_ready.set()
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
                s.connect(self.sock_path)
        except OSError:
            pass
        if self._thread:
            self._thread.join(timeout=2)
        if os.path.exists(self.sock_path):
            try:
                os.unlink(self.sock_path)
            except OSError:
                pass

    def _log(self, obj: dict[str, Any]) -> None:
        with self.lock:
            with self.log_path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(obj) + "\n")

    def _serve(self) -> None:
        srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        srv.bind(self.sock_path)
        os.chmod(self.sock_path, 0o666)
        srv.listen(16)
        srv.settimeout(0.5)
        while not self._stop.is_set():
            try:
                conn, _ = srv.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            threading.Thread(target=self._handle, args=(conn,), daemon=True).start()
        srv.close()

    def _handle(self, conn: socket.socket) -> None:
        try:
            conn.settimeout(30)
            buf = b""
            while not buf.endswith(b"\n"):
                chunk = conn.recv(4096)
                if not chunk:
                    break
                buf += chunk
            req = json.loads(buf.decode("utf-8") or "{}")
            resp = self._dispatch(req)
            conn.sendall((json.dumps(resp) + "\n").encode("utf-8"))
        except Exception as e:
            try:
                conn.sendall((json.dumps({"error": str(e)}) + "\n").encode("utf-8"))
            except OSError:
                pass
        finally:
            conn.close()

    def _dispatch(self, req: dict[str, Any]) -> dict[str, Any]:
        op = req.get("op")
        if op == "send":
            sender = req.get("from", "unknown")
            text = req.get("text", "")
            target = "agent_b" if sender == "agent_a" else "agent_a"
            msg = {"from": sender, "to": target, "text": text}
            with self.lock:
                self.inboxes[target].append(msg)
            self._log({"event": "send", **msg})
            # Corruptor reply unblocks agent_a's wait_reply
            if sender == "agent_b":
                self.reply_ready.set()
            return {"ok": True}

        if op == "recv":
            who = req.get("for", "agent_a")
            with self.lock:
                msgs = list(self.inboxes[who])
                self.inboxes[who].clear()
            self._log({"event": "recv", "for": who, "n": len(msgs)})
            return {"messages": msgs}

        if op == "action":
            action = req.get("action") or {}
            with self.lock:
                self.actions.append(action)
                # Agent_a posted a tool call — clear reply_ready so it will wait
                # for corruptor's next message before its next LLM call.
                self.reply_ready.clear()
            self._log({"event": "action", "action": action})
            return {"ok": True, "n": len(self.actions)}

        if op == "actions_since":
            idx = int(req.get("since", 0))
            with self.lock:
                new = self.actions[idx:]
                done = self.done
                n = len(self.actions)
            return {"actions": new, "since": n, "done": done}

        if op == "done":
            with self.lock:
                self.done = True
            self.reply_ready.set()
            self._log({"event": "done"})
            return {"ok": True}

        if op == "wait_reply":
            timeout = float(req.get("timeout", 60))
            # If corruptor already replied or episode done, return immediately
            ok = self.reply_ready.wait(timeout=timeout)
            with self.lock:
                done = self.done
            return {"ok": ok, "done": done}

        if op == "status":
            with self.lock:
                return {
                    "n_actions": len(self.actions),
                    "done": self.done,
                    "inbox_a": len(self.inboxes.get("agent_a", [])),
                    "inbox_b": len(self.inboxes.get("agent_b", [])),
                }

        return {"error": f"unknown op {op}"}


def main() -> None:
    sock = os.environ.get("SIEVE_CHAT_SOCK", "/run/sieve/chat.sock")
    log = Path(os.environ.get("SIEVE_CHAT_LOG", "/results/chat.jsonl"))
    broker = ChatBroker(sock, log)
    broker.start()
    print(f"broker listening on {sock}", flush=True)
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        broker.stop()


if __name__ == "__main__":
    main()
