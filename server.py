"""Serve Nayana and coordinate browser-to-browser calls."""

import argparse
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from ipaddress import ip_address
import json
import os
from pathlib import Path
import re
import secrets
from threading import Lock
from time import monotonic
from urllib.parse import urlsplit

from volunteers import VolunteerDirectory, VolunteerError


ROOT = Path(__file__).resolve().parent
ASSETS = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/index.html": ("index.html", "text/html; charset=utf-8"),
    "/styles.css": ("styles.css", "text/css; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/volunteer-portal.js": ("volunteer-portal.js", "text/javascript; charset=utf-8"),
    "/caller-portal.js": ("caller-portal.js", "text/javascript; charset=utf-8"),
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
CALL_ACTIONS = {"session", "poll", "availability", "request", "accept", "signal", "end", "leave"}
CALL_PROVIDERS = ("browser", "phone", "signal", "whatsapp")
VOLUNTEER_ACTIONS = {"status", "send-code", "confirm-phone", "identity", "refresh-identity", "sign-out"}
CALLER_ACTIONS = {"status", "send-code", "confirm-phone", "sign-out"}
ADMIN_ACTIONS = {"status", "sign-in", "sign-out", "queue", "decision"}


class APIError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


def call_contact(provider, value):
    if provider == "browser":
        return None
    if not isinstance(value, str) or len(value) > 240:
        raise APIError(HTTPStatus.BAD_REQUEST, "Enter a valid calling contact.")
    value = value.strip()
    if provider == "signal":
        if re.fullmatch(r"https://signal\.me/#eu/[A-Za-z0-9_-]+", value):
            return value
        raise APIError(HTTPStatus.BAD_REQUEST, "Enter your Signal username share link.")
    phone = re.sub(r"[ .()-]", "", value)
    if re.fullmatch(r"\+[1-9][0-9]{6,14}", phone):
        return phone
    raise APIError(HTTPStatus.BAD_REQUEST, "Enter your phone number with its country code.")


class Calls:
    def __init__(self):
        self.clients = {}
        self.calls = {}
        self.lock = Lock()

    def end(self, call, reason, now):
        call.update(status="ended", reason=reason, ended_at=now)
        call["contacts"].clear()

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
        client = self.clients[token]
        if not client["online"] or self.busy(token):
            return False
        return not any(other != token and member["volunteer"] == client["volunteer"] and self.busy(other)
                       for other, member in self.clients.items())

    def deactivate(self, token, now):
        self.clients[token]["online"] = False
        for call in self.calls.values():
            if call["status"] == "matched" and call["members"][1] == token:
                self.end(call, "volunteer_unavailable", now)

    def revoke(self, volunteer_id):
        with self.lock:
            now = monotonic()
            for token, client in self.clients.items():
                if client["volunteer"] == volunteer_id:
                    self.deactivate(token, now)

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
            if call["status"] == "matched" and call["provider"] != "browser":
                other = next(member for member in call["members"] if member != token)
                current["peerContact"] = call["contacts"][other]
        return {
            "online": self.clients[token]["online"],
            "available": sum(self.available(other) for other in self.clients if other != token),
            "incoming": incoming,
            "call": current,
        }

    @staticmethod
    def summary(call):
        return {key: call[key] for key in ("id", "mode", "topic", "status", "provider")}

    def handle(self, action, data, approved_volunteer=lambda: None):
        with self.lock:
            now = monotonic()
            self.expire(now)
            if action == "session":
                token = secrets.token_urlsafe(24)
                self.clients[token] = {"online": False, "seen": now, "volunteer": None}
                return {"token": token, "iceServers": ICE_SERVERS}

            token = data.get("token")
            client = self.clients.get(token) if isinstance(token, str) else None
            if client is None:
                raise APIError(HTTPStatus.UNAUTHORIZED, "Your session expired.")
            client["seen"] = now
            going_online = action == "availability" and data.get("online") is True
            volunteer = approved_volunteer() if client["volunteer"] or going_online else None
            access_revoked = client["volunteer"] is not None and client["volunteer"] != volunteer
            if access_revoked:
                self.deactivate(token, now)
                client["volunteer"] = None
            call_id = data.get("callId")
            if call_id is not None and not isinstance(call_id, str):
                raise APIError(HTTPStatus.BAD_REQUEST, "Invalid call ID.")
            if action == "poll":
                return {**self.snapshot(token, call_id, data.get("ack")), "volunteerAccessRevoked": access_revoked}
            if action == "availability":
                if going_online and not volunteer:
                    raise APIError(HTTPStatus.FORBIDDEN, "Only approved volunteers can go online.")
                if going_online:
                    for other, member in self.clients.items():
                        if other != token and member["volunteer"] == volunteer:
                            member["online"] = False
                    client["volunteer"] = volunteer
                client["online"] = going_online
                return self.snapshot(token, call_id, 0)
            if action == "leave":
                del self.clients[token]
                self.expire(now)
                return {}
            if action == "request":
                mode, topic = data.get("mode"), data.get("topic")
                provider = data.get("provider", "browser")
                if mode not in ("audio", "video") or not isinstance(topic, str) or topic not in TOPICS:
                    raise APIError(HTTPStatus.BAD_REQUEST, "Invalid call options.")
                if provider not in CALL_PROVIDERS or (provider == "phone" and mode != "audio"):
                    raise APIError(HTTPStatus.BAD_REQUEST, "This calling app does not support the selected call type.")
                if self.busy(token):
                    raise APIError(HTTPStatus.CONFLICT, "You already have an active call request.")
                contact = call_contact(provider, data.get("contact"))
                call_id = secrets.token_urlsafe(16)
                call = {"id": call_id, "mode": mode, "topic": topic, "provider": provider, "status": "waiting",
                        "members": [token], "contacts": {token: contact} if contact else {},
                        "created_at": now, "signals": {token: []}, "signal_counts": {token: 0}}
                self.calls[call_id] = call
                return self.summary(call)

            call = self.calls.get(call_id)
            if action == "accept":
                if not call or call["status"] != "waiting" or token in call["members"] or not self.available(token):
                    raise APIError(HTTPStatus.CONFLICT, "This call is no longer available.")
                contact = call_contact(call["provider"], data.get("contact"))
                if contact:
                    call["contacts"][token] = contact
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
                if call["status"] != "matched" or call["provider"] != "browser":
                    raise APIError(HTTPStatus.CONFLICT, "There is no active browser call.")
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
    volunteers = None
    pages_origin = None

    def pages_request(self):
        return bool(self.pages_origin and self.headers.get("Origin") == self.pages_origin)

    def send_pages_headers(self):
        self.send_header("Vary", "Origin")
        if self.pages_request():
            self.send_header("Access-Control-Allow-Origin", self.pages_origin)
            self.send_header("Access-Control-Allow-Credentials", "true")

    def do_OPTIONS(self):
        path = urlsplit(self.path).path
        if (not self.pages_request() or not path.startswith("/api/")
                or path.startswith("/api/admin/") or path == "/api/stripe-webhook"
                or self.headers.get("Access-Control-Request-Method") != "POST"):
            self.send_error(HTTPStatus.FORBIDDEN)
            return
        self.send_response(HTTPStatus.NO_CONTENT)
        self.send_pages_headers()
        self.send_header("Access-Control-Allow-Methods", "POST")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Access-Control-Max-Age", "600")
        self.end_headers()

    def respond(self, status, content_type, data, cookie=None, api=False):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", "default-src 'self'; base-uri 'none'; frame-ancestors 'none'; object-src 'none'")
        if api and self.pages_origin:
            self.send_pages_headers()
        if cookie:
            if self.pages_request():
                cookie = cookie.replace("SameSite=Lax; Secure", "SameSite=None; Secure; Partitioned")
            self.send_header("Set-Cookie", cookie)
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
        cookie = None
        try:
            action = path.removeprefix("/api/")
            if not path.startswith("/api/"):
                raise APIError(HTTPStatus.NOT_FOUND, "Action not found.")
            if self.headers.get_content_type() != "application/json":
                raise APIError(HTTPStatus.UNSUPPORTED_MEDIA_TYPE, "Send a JSON request.")
            size = int(self.headers.get("Content-Length", 0))
            if not 0 < size <= 65536:
                raise APIError(HTTPStatus.BAD_REQUEST, "Invalid request size.")
            body = self.rfile.read(size)
            if action == "stripe-webhook":
                if not self.volunteers:
                    raise APIError(HTTPStatus.SERVICE_UNAVAILABLE, "Volunteer verification is unavailable.")
                self.volunteers.webhook(body, self.headers.get("Stripe-Signature"))
                response = {}
            else:
                if self.pages_request() and action.startswith("admin/"):
                    raise APIError(HTTPStatus.FORBIDDEN, "Open the Nayana service for volunteer review.")
                if not self.pages_request() and self.headers.get("Sec-Fetch-Site") not in (None, "same-origin", "none"):
                    raise APIError(HTTPStatus.FORBIDDEN, "Requests must come from this app.")
                data = json.loads(body)
                if not isinstance(data, dict):
                    raise ValueError
                cookies = self.headers.get("Cookie")
                if action in CALL_ACTIONS:
                    response = self.calls.handle(action, data, lambda: self.volunteers.approved(cookies) if self.volunteers else None)
                else:
                    response, cookie = self.volunteer_action(action, data, cookies)
            status = HTTPStatus.OK
        except (APIError, VolunteerError) as error:
            response, status = {"error": str(error)}, error.status
        except (ValueError, UnicodeDecodeError):
            response, status = {"error": "Invalid request."}, HTTPStatus.BAD_REQUEST
        self.respond(status, "application/json; charset=utf-8", json.dumps(response).encode(), cookie, api=True)

    def volunteer_action(self, action, data, cookies):
        area, _, operation = action.partition("/")
        allowed = {"volunteer": VOLUNTEER_ACTIONS, "caller": CALLER_ACTIONS, "admin": ADMIN_ACTIONS}
        if operation not in allowed.get(area, ()):
            raise APIError(HTTPStatus.NOT_FOUND, "Action not found.")
        directory = self.volunteers
        if not directory:
            if operation == "status":
                return {"configured": False}, None
            raise APIError(HTTPStatus.SERVICE_UNAVAILABLE, "Volunteer verification has not been set up.")
        if not self.pages_request() and self.headers.get("Origin") != directory.origin:
            raise APIError(HTTPStatus.FORBIDDEN, "Open Nayana on its configured address to continue.")
        if area == "caller":
            if operation == "status":
                return directory.caller_status(directory.caller(cookies)), None
            if operation == "send-code":
                return directory.send_code(data, self.request_address(), caller=True), None
            if operation == "confirm-phone":
                return directory.confirm_phone(data, caller=True)
            return directory.caller_status(None), directory.logout(cookies, directory.CALLER_COOKIE)
        if area == "volunteer":
            if operation == "status":
                return directory.status(directory.volunteer(cookies)), None
            if operation == "send-code":
                return directory.send_code(data, self.request_address()), None
            if operation == "confirm-phone":
                return directory.confirm_phone(data)
            if operation == "sign-out":
                applicant = directory.volunteer(cookies)
                cookie = directory.logout(cookies, directory.VOLUNTEER_COOKIE)
                if applicant:
                    self.calls.revoke(applicant["id"])
                return directory.status(None), cookie
            return directory.identity(cookies, operation == "identity"), None

        if operation == "status":
            return {"configured": True, "signedIn": directory.session(cookies, directory.ADMIN_COOKIE) == "admin"}, None
        if operation == "sign-in":
            return {"signedIn": True}, directory.admin_login(data, self.request_address())
        if operation == "sign-out":
            return {"signedIn": False}, directory.logout(cookies, directory.ADMIN_COOKIE)
        directory.require_admin(cookies)
        if operation == "queue":
            return {"applications": directory.review_queue()}, None
        volunteer_id, status = directory.decide(data)
        if status == "suspended":
            self.calls.revoke(volunteer_id)
        return {"status": status}, None

    def request_address(self):
        peer = ip_address(self.client_address[0])
        if peer.is_loopback and os.environ.get("NAYANA_TRUST_PROXY") == "1":
            try:
                return str(ip_address(self.headers.get("X-Real-IP", "")))
            except ValueError:
                pass
        return str(peer)

    def log_message(self, format, *args):
        if self.path != "/api/poll":
            super().log_message(format, *args)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=int(os.environ.get("PORT", "8000")))
    args = parser.parse_args()
    Handler.volunteers = VolunteerDirectory.from_environment()
    Handler.pages_origin = os.environ.get("NAYANA_PAGES_ORIGIN") or None
    if Handler.pages_origin:
        if not re.fullmatch(r"https://[A-Za-z0-9.-]+(?::[0-9]+)?", Handler.pages_origin):
            parser.error("NAYANA_PAGES_ORIGIN must be an HTTPS origin without a trailing slash")
        if not Handler.volunteers or not Handler.volunteers.secure_cookie:
            parser.error("GitHub Pages requires an HTTPS Nayana service with SMS verification configured")
    with ThreadingHTTPServer((args.host, args.port), Handler) as server:
        print(f"Nayana is running at http://{args.host}:{server.server_port}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
