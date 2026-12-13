"""Serve Nayana and coordinate browser-to-browser calls."""

import argparse
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import secrets
from threading import Lock
from time import monotonic
from urllib.parse import urlsplit


ROOT = Path(__file__).resolve().parent
ASSETS = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/index.html": ("index.html", "text/html; charset=utf-8"),
    "/styles.css": ("styles.css", "text/css; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/sw.js": ("sw.js", "text/javascript; charset=utf-8"),
    "/manifest.webmanifest": ("manifest.webmanifest", "application/manifest+json"),
    "/icon-192.png": ("icon-192.png", "image/png"),
    "/icon-512.png": ("icon-512.png", "image/png"),
    "/icon-maskable-512.png": ("icon-maskable-512.png", "image/png"),
    "/volunteer.png": ("volunteer.png", "image/png"),
}
TOPICS = {"Visual assistance", "Read text", "Identify an item", "Describe surroundings", "Something else"}
ICE_SERVERS = json.loads(os.environ.get("NAYANA_ICE_SERVERS", '[{"urls":"stun:stun.l.google.com:19302"}]'))
CLIENT_TIMEOUT = 35
REQUEST_TIMEOUT = 180
END_TTL = 90


class APIError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


class Calls:
    def __init__(self):
        self.clients = {}
        self.calls = {}
        self.lock = Lock()

    def end(self, call, reason, now):
        call.update(status="ended", reason=reason, ended_at=now)

    def expire(self, now):
        for token, client in list(self.clients.items()):
            if now - client["seen"] > CLIENT_TIMEOUT:
                del self.clients[token]
        for call_id, call in list(self.calls.items()):
            if call["status"] == "ended":
                if now - call["ended_at"] > END_TTL:
                    del self.calls[call_id]
                continue
            if any(member not in self.clients for member in call["members"]):
                self.end(call, "disconnected", now)
            elif call["status"] == "waiting" and now - call["created_at"] > REQUEST_TIMEOUT:
                self.end(call, "timeout", now)

    def busy(self, token):
        return any(token in call["members"] and call["status"] != "ended" for call in self.calls.values())

    def available(self, token):
        return self.clients[token]["online"] and not self.busy(token)

    def snapshot(self, token, call_id, ack):
        incoming = []
        if self.available(token):
            incoming = [self.summary(item) for item in self.calls.values()
                        if item["status"] == "waiting" and token not in item["members"]]
        call = self.calls.get(call_id)
        current = None
        if call and token in call["members"]:
            signal_list = call["signals"][token]
            if type(ack) is int and 0 <= ack <= call["signal_counts"][token]:
                signal_list[:] = [item for item in signal_list if item["id"] > ack]
            current = {**self.summary(call), "reason": call.get("reason"), "signals": signal_list.copy()}
        return {
            "online": self.clients[token]["online"],
            "available": sum(self.available(other) for other in self.clients if other != token),
            "incoming": incoming,
            "call": current,
        }

    @staticmethod
    def summary(call):
        return {key: call[key] for key in ("id", "mode", "topic", "status")}

    def handle(self, action, data):
        with self.lock:
            now = monotonic()
            self.expire(now)
            if action == "session":
                token = secrets.token_urlsafe(24)
                self.clients[token] = {"online": False, "seen": now}
                return {"token": token, "iceServers": ICE_SERVERS}

            token = data.get("token")
            client = self.clients.get(token) if isinstance(token, str) else None
            if client is None:
                raise APIError(HTTPStatus.UNAUTHORIZED, "Your session expired.")
            client["seen"] = now
            call_id = data.get("callId")
            if call_id is not None and not isinstance(call_id, str):
                raise APIError(HTTPStatus.BAD_REQUEST, "Invalid call ID.")
            if action == "poll":
                return self.snapshot(token, call_id, data.get("ack"))
            if action == "availability":
                client["online"] = data.get("online") is True
                return self.snapshot(token, call_id, 0)
            if action == "leave":
                del self.clients[token]
                self.expire(now)
                return {}
            if action == "request":
                mode, topic = data.get("mode"), data.get("topic")
                if mode not in ("audio", "video") or not isinstance(topic, str) or topic not in TOPICS:
                    raise APIError(HTTPStatus.BAD_REQUEST, "Invalid call options.")
                if self.busy(token):
                    raise APIError(HTTPStatus.CONFLICT, "You already have an active call request.")
                call_id = secrets.token_urlsafe(16)
                call = {"id": call_id, "mode": mode, "topic": topic, "status": "waiting", "members": [token],
                        "created_at": now, "signals": {token: []}, "signal_counts": {token: 0}}
                self.calls[call_id] = call
                return self.summary(call)

            call = self.calls.get(call_id)
            if action == "accept":
                if not call or call["status"] != "waiting" or token in call["members"] or not self.available(token):
                    raise APIError(HTTPStatus.CONFLICT, "This call is no longer available.")
                call["members"].append(token)
                call["signals"][token] = []
                call["signal_counts"][token] = 0
                call["status"] = "matched"
                return self.summary(call)
            if not call or token not in call["members"]:
                raise APIError(HTTPStatus.NOT_FOUND, "Call not found.")
            if action == "end":
                if call["status"] != "ended":
                    self.end(call, "finished", now)
                return {}
            if action == "signal":
                if call["status"] != "matched":
                    raise APIError(HTTPStatus.CONFLICT, "The call is no longer active.")
                other = next(member for member in call["members"] if member != token)
                signal = data.get("signal")
                if not isinstance(signal, dict) or signal.get("kind") not in ("description", "candidate"):
                    raise APIError(HTTPStatus.BAD_REQUEST, "Invalid call signal.")
                if len(call["signals"][other]) >= 150:
                    raise APIError(HTTPStatus.TOO_MANY_REQUESTS, "The call can’t receive more connection messages.")
                call["signal_counts"][other] += 1
                call["signals"][other].append({**signal, "id": call["signal_counts"][other]})
                return {}
            raise APIError(HTTPStatus.NOT_FOUND, "Action not found.")


class Handler(BaseHTTPRequestHandler):
    calls = Calls()

    def respond(self, status, content_type, data):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", "default-src 'self'; base-uri 'none'; frame-ancestors 'none'; object-src 'none'")
        self.end_headers()
        try:
            self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def do_GET(self):
        asset = ASSETS.get(urlsplit(self.path).path)
        if not asset or not (ROOT / asset[0]).is_file():
            self.send_error(HTTPStatus.NOT_FOUND)
            return
        self.respond(HTTPStatus.OK, asset[1], (ROOT / asset[0]).read_bytes())

    def do_POST(self):
        path = urlsplit(self.path).path
        try:
            action = path.removeprefix("/api/")
            if not path.startswith("/api/") or action not in {"session", "poll", "availability", "request", "accept", "signal", "end", "leave"}:
                raise APIError(HTTPStatus.NOT_FOUND, "Action not found.")
            if self.headers.get("Sec-Fetch-Site") not in (None, "same-origin", "none"):
                raise APIError(HTTPStatus.FORBIDDEN, "Requests must come from this app.")
            if self.headers.get_content_type() != "application/json":
                raise APIError(HTTPStatus.UNSUPPORTED_MEDIA_TYPE, "Send a JSON request.")
            size = int(self.headers.get("Content-Length", 0))
            if not 0 < size <= 65536:
                raise APIError(HTTPStatus.BAD_REQUEST, "Invalid request size.")
            data = json.loads(self.rfile.read(size))
            if not isinstance(data, dict):
                raise ValueError
            response, status = self.calls.handle(action, data), HTTPStatus.OK
        except APIError as error:
            response, status = {"error": str(error)}, error.status
        except (ValueError, UnicodeDecodeError):
            response, status = {"error": "Invalid request."}, HTTPStatus.BAD_REQUEST
        self.respond(status, "application/json; charset=utf-8", json.dumps(response).encode())

    def log_message(self, format, *args):
        if self.path != "/api/poll":
            super().log_message(format, *args)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=int(os.environ.get("PORT", "8000")))
    args = parser.parse_args()
    with ThreadingHTTPServer((args.host, args.port), Handler) as server:
        print(f"Nayana is running at http://{args.host}:{server.server_port}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
