"""Bryton Active のクラウドからライド（FIT）を取り出す最小クライアント。

非公式の方法です（Bryton は公開APIを出していない）。ログイン・一覧・FITダウンロードの手順は
intervalssync（https://github.com/jorge-huxley/intervalssync, MIT License, (c) 2026 Jorge Silva）の
src/intervalssync/bryton/ddp.py・api.py を参考に、必要な部分だけ書き直したもの。
Bryton 側の仕様が変わると動かなくなることがある。

  login(email, password) -> Session
  list_activities(session, limit) -> [{"_id":..., "local_start_time":..., "name":...}, ...]（新しい順）
  download_fit(session, activity_id) -> bytes
"""
from __future__ import annotations

import hashlib
import json
import random
import string
import threading
from dataclasses import dataclass

import requests

HOST = "m3.brytonactive.com"  # 国際版（中国版は active.cn.brytonactive.com）
API_KEY = "UHIJdntFZFkZaVJsInRHfRcYES08Fwp0Bwkf"  # Bryton Active Android アプリの公開キー（intervalssync より）


class BrytonError(RuntimeError):
    pass


@dataclass(frozen=True)
class Session:
    user_id: str
    token: str
    host: str = HOST


class _DDP:
    """Meteor DDP（SockJS 経由の WebSocket）の同期クライアント。"""

    def __init__(self, host: str, timeout: float = 60):
        self.host, self.timeout = host, timeout
        self.ws = None
        self.n = 0
        self.pending: dict[str, threading.Event] = {}
        self.results: dict[str, tuple] = {}
        self.connected = threading.Event()
        self.ready: dict[str, threading.Event] = {}
        self.collections: dict[str, dict[str, dict]] = {}
        self.error: str | None = None

    def _send(self, payload):
        self.ws.send(json.dumps([json.dumps(payload)]))

    def _on_message(self, _ws, message):
        if message == "o":
            self._send({"msg": "connect", "version": "1", "support": ["1", "pre2", "pre1"]})
            return
        if not message.startswith("a"):
            return
        for item in json.loads(message[1:]):
            m = json.loads(item)
            k = m.get("msg")
            if k == "connected":
                self.connected.set()
            elif k == "failed":
                self.error = f"DDP connect failed: {m}"
                self.connected.set()
            elif k == "result" and m.get("id") in self.pending:
                self.results[m["id"]] = (m.get("error"), m.get("result"))
                self.pending[m["id"]].set()
            elif k == "added":
                self.collections.setdefault(m["collection"], {})[m["id"]] = dict(m.get("fields", {}))
            elif k == "changed":
                doc = self.collections.setdefault(m["collection"], {}).setdefault(m["id"], {})
                doc.update(m.get("fields", {}))
                for key in m.get("cleared", []) or []:
                    doc.pop(key, None)
            elif k == "removed":
                self.collections.get(m["collection"], {}).pop(m["id"], None)
            elif k == "ready":
                for sid in m.get("subs", []):
                    if sid in self.ready:
                        self.ready[sid].set()
            elif k == "nosub":
                self.error = f"subscription failed: {m}"
                for ev in self.ready.values():
                    ev.set()

    def __enter__(self):
        import websocket  # websocket-client
        requests.get(f"https://{self.host}/sockjs/info", timeout=30).raise_for_status()
        sid = "".join(random.choices(string.ascii_lowercase + string.digits, k=8))
        url = f"wss://{self.host}/sockjs/{random.randint(100, 999)}/{sid}/websocket"
        self.ws = websocket.WebSocketApp(url, on_message=self._on_message)
        threading.Thread(target=self.ws.run_forever, kwargs={"ping_interval": 20, "ping_timeout": 10},
                         daemon=True).start()
        if not self.connected.wait(self.timeout) or self.error:
            raise BrytonError(self.error or f"DDP connect timed out ({self.host})")
        return self

    def __exit__(self, *exc):
        if self.ws:
            self.ws.close()

    def call(self, method, params):
        self.n += 1
        rid = str(self.n)
        ev = self.pending[rid] = threading.Event()
        self._send({"msg": "method", "method": method, "params": params, "id": rid})
        if not ev.wait(self.timeout):
            raise BrytonError(f"DDP method timed out: {method}")
        err, res = self.results.pop(rid)
        if err:
            raise BrytonError(f"{method}: {err.get('reason') or err.get('message') or err}")
        return res

    def subscribe(self, name, params=None):
        self.n += 1
        rid = str(self.n)
        ev = self.ready[rid] = threading.Event()
        self._send({"msg": "sub", "id": rid, "name": name, "params": params or []})
        if not ev.wait(self.timeout) or self.error:
            raise BrytonError(self.error or f"subscription timed out: {name}")


def login(email: str, password: str, host: str = HOST) -> Session:
    digest = hashlib.sha256(password.encode("utf-8")).hexdigest()
    with _DDP(host) as c:
        r = c.call("login", [{"user": {"email": email}, "password": {"digest": digest, "algorithm": "sha-256"}}])
    if not isinstance(r, dict) or not r.get("id") or not r.get("token"):
        raise BrytonError("ログイン応答が想定外です")
    return Session(r["id"], r["token"], host)


def list_activities(s: Session, limit: int = 30) -> list[dict]:
    with _DDP(s.host) as c:
        c.call("login", [{"resume": s.token}])
        c.subscribe("activityList", [])
        docs = c.collections.get("userActivities", {})
    acts = [{"_id": k, **v} for k, v in docs.items()
            if not v.get("_deleted") and (v.get("name") or v.get("title")) != "_deleted"]
    acts.sort(key=lambda a: a.get("local_start_time") or 0, reverse=True)
    return acts[:limit]


def download_fit(s: Session, activity_id: str) -> bytes:
    r = requests.get(f"https://{s.host}/api/activity", params={"id": activity_id}, timeout=120,
                     headers={"X-User-Id": s.user_id, "X-Auth-Token": s.token, "x-api-key": API_KEY,
                              "User-Agent": "okhttp/4.12.0", "Accept-Encoding": "gzip"})
    r.raise_for_status()
    data = r.content
    if len(data) < 14 or b".FIT" not in data[8:14]:
        raise BrytonError(f"FIT ではない応答です（{len(data)} bytes）")
    return data
