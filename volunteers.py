"""Nayana account registration, provider checks, and volunteer review."""

from base64 import b64encode, urlsafe_b64decode
from contextlib import contextmanager
import hashlib
import hmac
from http import HTTPStatus
from http.cookies import SimpleCookie
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
from threading import Lock
from time import time
import unicodedata
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode, urlsplit
from urllib.request import Request, urlopen


class VolunteerError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


def required_text(data, key, limit):
    value = data.get(key)
    if not isinstance(value, str) or not 0 < len(value.strip()) <= limit:
        raise VolunteerError(HTTPStatus.BAD_REQUEST, f"Enter a valid {key}.")
    return value.strip()


def normal_name(value):
    return "".join(char for char in unicodedata.normalize("NFKD", value).casefold() if char.isalnum())


class VerificationProviders:
    def __init__(self, stripe_key, webhook_secret, twilio_service, twilio_key, twilio_secret):
        self.stripe_key = stripe_key
        self.webhook_secret = webhook_secret.encode() if webhook_secret else None
        self.live = bool(stripe_key and stripe_key.startswith(("sk_live_", "rk_live_")))
        self.twilio_url = "https://verify.twilio.com/v2/Services/" + quote(twilio_service, safe="")
        self.twilio_auth = "Basic " + b64encode(f"{twilio_key}:{twilio_secret}".encode()).decode()

    @staticmethod
    def request(url, auth, form=None, extra_headers=None):
        body = urlencode(form).encode() if form is not None else None
        headers = {"Authorization": auth, "Accept": "application/json", **(extra_headers or {})}
        if body is not None:
            headers["Content-Type"] = "application/x-www-form-urlencoded"
        try:
            with urlopen(Request(url, data=body, headers=headers), timeout=12) as response:
                return json.load(response)
        except HTTPError as error:
            if error.code in (400, 404) and url.endswith("/VerificationCheck"):
                return {"status": "invalid"}
            if error.code == 429:
                raise VolunteerError(HTTPStatus.TOO_MANY_REQUESTS, "Too many verification attempts. Try again later.") from None
        except (URLError, TimeoutError, ValueError):
            pass
        raise VolunteerError(HTTPStatus.BAD_GATEWAY, "The verification service is unavailable. Try again later.")

    def send_code(self, phone):
        result = self.request(self.twilio_url + "/Verifications", self.twilio_auth, {"To": phone, "Channel": "sms"})
        return result["sid"]

    def check_code(self, provider_id, code):
        result = self.request(self.twilio_url + "/VerificationCheck", self.twilio_auth, {"VerificationSid": provider_id, "Code": code})
        return result.get("status") == "approved"

    def begin_identity(self, volunteer_id, previous, return_url):
        return self.request(
            "https://api.stripe.com/v1/identity/verification_sessions",
            f"Bearer {self.stripe_key}",
            {"type": "document", "return_url": return_url, "metadata[volunteer_id]": volunteer_id},
            {"Idempotency-Key": f"nayana-{volunteer_id}-{previous or 'initial'}"},
        )

    def identity(self, session_id):
        url = "https://api.stripe.com/v1/identity/verification_sessions/" + quote(session_id, safe="")
        return self.request(url + "?expand%5B%5D=verified_outputs", f"Bearer {self.stripe_key}")

    def webhook(self, body, signature):
        if not self.webhook_secret:
            raise VolunteerError(HTTPStatus.SERVICE_UNAVAILABLE, "Legacy identity verification is unavailable.")
        values = {}
        for value in (signature or "").split(","):
            key, separator, part = value.partition("=")
            if separator:
                values.setdefault(key.strip(), []).append(part)
        try:
            timestamp = values["t"][0]
            if abs(time() - int(timestamp)) > 300:
                raise ValueError
            expected = hmac.new(self.webhook_secret, timestamp.encode() + b"." + body, hashlib.sha256).hexdigest()
            if not any(hmac.compare_digest(item.encode(), expected.encode()) for item in values.get("v1", [])):
                raise ValueError
            event = json.loads(body)
            if not isinstance(event, dict) or event.get("livemode") is not self.live:
                raise ValueError
            return event
        except (KeyError, ValueError, UnicodeError):
            raise VolunteerError(HTTPStatus.BAD_REQUEST, "Invalid verification notification.") from None


class VolunteerDirectory:
    VOLUNTEER_COOKIE = "nayana_volunteer"
    CALLER_COOKIE = "nayana_caller"
    ADMIN_COOKIE = "nayana_admin"
    CHALLENGE_LIFETIME = 600

    @classmethod
    def from_environment(cls):
        variables = (
            "NAYANA_RECORD_KEY", "NAYANA_ADMIN_KEY", "NAYANA_PUBLIC_ORIGIN",
            "NAYANA_TWILIO_VERIFY_SERVICE", "NAYANA_TWILIO_KEY", "NAYANA_TWILIO_SECRET",
        )
        values = {key: os.environ.get(key) for key in variables}
        if not any(values.values()):
            return None
        missing = [key for key, value in values.items() if not value]
        if missing:
            raise ValueError("Volunteer verification requires " + ", ".join(missing))
        stripe_key = os.environ.get("NAYANA_STRIPE_KEY")
        webhook_secret = os.environ.get("NAYANA_STRIPE_WEBHOOK_SECRET")
        if bool(stripe_key) != bool(webhook_secret):
            raise ValueError("Legacy Stripe verification requires both its API key and webhook secret.")
        providers = VerificationProviders(stripe_key, webhook_secret, *(values[key] for key in variables[3:]))
        return cls(
            os.environ.get("NAYANA_VOLUNTEER_DB", "volunteers.sqlite3"), values["NAYANA_RECORD_KEY"],
            values["NAYANA_ADMIN_KEY"], values["NAYANA_PUBLIC_ORIGIN"], providers,
        )

    def __init__(self, database, record_key, admin_key, origin, providers):
        from cryptography.fernet import Fernet

        host = urlsplit(origin)
        local = host.scheme == "http" and host.hostname in {"localhost", "127.0.0.1", "::1"}
        if not host.hostname or host.username or host.password or host.path or host.query or host.fragment:
            raise ValueError("NAYANA_PUBLIC_ORIGIN must be an origin without a path or trailing slash.")
        if not local and host.scheme != "https":
            raise ValueError("Public phone verification requires HTTPS.")
        if not local and providers.stripe_key and not providers.live:
            raise ValueError("Public legacy Stripe verification requires a live Stripe key.")
        if len(admin_key) < 32:
            raise ValueError("NAYANA_ADMIN_KEY must contain at least 32 characters.")
        self.database = Path(database)
        self.cipher = Fernet(record_key.encode())
        self.lookup_key = hmac.digest(urlsafe_b64decode(record_key), b"nayana-phone-index", "sha256")
        self.admin_key = hashlib.sha256(admin_key.encode()).digest()
        self.origin = origin
        self.secure_cookie = host.scheme == "https"
        self.providers = providers
        self.limits = {}
        self.limit_lock = Lock()

        with self.db() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS volunteers (
                    id TEXT PRIMARY KEY, phone_lookup TEXT UNIQUE NOT NULL, profile BLOB NOT NULL,
                    status TEXT NOT NULL DEFAULT 'identity_pending', identity_id TEXT UNIQUE,
                    identity_state TEXT NOT NULL DEFAULT 'not_started', name_match INTEGER,
                    created_at INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS challenges (
                    id TEXT PRIMARY KEY, phone BLOB NOT NULL, provider_id TEXT NOT NULL,
                    expires INTEGER NOT NULL, attempts INTEGER NOT NULL DEFAULT 0
                );
                CREATE TABLE IF NOT EXISTS callers (
                    id TEXT PRIMARY KEY, phone_lookup TEXT UNIQUE NOT NULL, profile BLOB NOT NULL,
                    created_at INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS sessions (
                    token_hash TEXT PRIMARY KEY, holder TEXT NOT NULL, expires INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS decisions (
                    volunteer_id TEXT NOT NULL, decision TEXT NOT NULL, decided_at INTEGER NOT NULL
                );
            """)

    @contextmanager
    def db(self):
        db = sqlite3.connect(self.database)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    def encode(self, value):
        return self.cipher.encrypt(json.dumps(value, ensure_ascii=False).encode())

    def decode(self, value):
        return json.loads(self.cipher.decrypt(value))

    def limit(self, key, maximum, seconds):
        now = time()
        with self.limit_lock:
            for expired in [item for item, (_, end) in self.limits.items() if end <= now]:
                del self.limits[expired]
            count, end = self.limits.get(key, (0, now + seconds))
            if count >= maximum:
                raise VolunteerError(HTTPStatus.TOO_MANY_REQUESTS, "Too many attempts. Try again later.")
            self.limits[key] = (count + 1, end)

    def send_code(self, data, client_address, *, caller=False):
        phone = re.sub(r"[\s()\-]", "", required_text(data, "phone number", 35))
        if not re.fullmatch(r"\+[1-9][0-9]{6,14}", phone):
            raise VolunteerError(HTTPStatus.BAD_REQUEST, "Enter your phone number with its country code, such as +91 for India.")
        phone_lookup = hmac.new(self.lookup_key, phone.encode(), hashlib.sha256).hexdigest()
        self.limit(("sms-address", client_address), 20, 3600)
        self.limit(("sms-phone", phone_lookup), 4, 3600)
        self.limit(("sms-service",), 120, 3600)
        provider_id = self.providers.send_code(phone)
        challenge = ("caller." if caller else "") + secrets.token_urlsafe(24)
        now = int(time())
        with self.db() as db:
            db.execute("DELETE FROM challenges WHERE expires <= ?", (now,))
            db.execute("INSERT INTO challenges (id, phone, provider_id, expires) VALUES (?, ?, ?, ?)",
                       (challenge, self.encode(phone), provider_id, now + self.CHALLENGE_LIFETIME))
        return {"challenge": challenge}

    def confirm_phone(self, data, *, caller=False):
        challenge = required_text(data, "challenge", 64)
        if challenge.startswith("caller.") != caller:
            raise VolunteerError(HTTPStatus.BAD_REQUEST, "Request a new code for this account type.")
        code = required_text(data, "code", 12)
        if not re.fullmatch(r"[0-9]{4,10}", code):
            raise VolunteerError(HTTPStatus.BAD_REQUEST, "Enter the code from the text message.")
        registering = data.get("register") is True
        if registering:
            name = required_text(data, "name", 150)
            profile = {"name": name}
            if not caller:
                profile["address"] = required_text(data, "address", 500)
        now = int(time())
        with self.db() as db:
            changed = db.execute("UPDATE challenges SET attempts = attempts + 1 WHERE id = ? AND expires > ? AND attempts < 5",
                                 (challenge, now)).rowcount
            item = db.execute("SELECT phone, provider_id FROM challenges WHERE id = ?", (challenge,)).fetchone()
        if not changed:
            raise VolunteerError(HTTPStatus.BAD_REQUEST, "This code expired or reached its attempt limit. Request a new code.")
        if not self.providers.check_code(item["provider_id"], code):
            raise VolunteerError(HTTPStatus.BAD_REQUEST, "That code could not be verified. Check the message and try again.")
        phone = self.decode(item["phone"])
        lookup = hmac.new(self.lookup_key, phone.encode(), hashlib.sha256).hexdigest()
        table = "callers" if caller else "volunteers"
        cookie_name = self.CALLER_COOKIE if caller else self.VOLUNTEER_COOKIE
        with self.db() as db:
            if not db.execute("DELETE FROM challenges WHERE id = ?", (challenge,)).rowcount:
                raise VolunteerError(HTTPStatus.CONFLICT, "This code was already used. Request a new one.")
            if registering:
                encrypted = self.encode({**profile, "phone": phone})
                account_id = ("caller." if caller else "") + secrets.token_urlsafe(18)
                if caller:
                    db.execute("INSERT INTO callers (id, phone_lookup, profile, created_at) VALUES (?, ?, ?, ?) "
                               "ON CONFLICT(phone_lookup) DO NOTHING", (account_id, lookup, encrypted, now))
                else:
                    db.execute("INSERT INTO volunteers (id, phone_lookup, profile, created_at, status) "
                               "VALUES (?, ?, ?, ?, 'approved') ON CONFLICT(phone_lookup) DO NOTHING",
                               (account_id, lookup, encrypted, now))
            account = db.execute(f"SELECT * FROM {table} WHERE phone_lookup = ?", (lookup,)).fetchone()
            cookie = self.issue_cookie(db, cookie_name, account["id"], 86400) if account else None
        if not account:
            message = "There is no caller account for this phone number. Choose Register first." if caller else (
                "There is no application for this phone number. Choose Register to apply."
            )
            raise VolunteerError(HTTPStatus.NOT_FOUND, message)
        return (self.caller_status(account) if caller else self.status(account)), cookie

    def cookie_value(self, name, token, age):
        secure = "; Secure" if self.secure_cookie else ""
        return f"{name}={token}; Path=/; Max-Age={age}; HttpOnly; SameSite=Lax{secure}"

    def issue_cookie(self, db, name, holder, age):
        token = secrets.token_urlsafe(32)
        now = int(time())
        db.execute("DELETE FROM sessions WHERE expires <= ?", (now,))
        db.execute("INSERT INTO sessions VALUES (?, ?, ?)", (self.token_hash(token), holder, now + age))
        return self.cookie_value(name, token, age)

    @staticmethod
    def token_hash(token):
        return hashlib.sha256(token.encode()).hexdigest()

    @staticmethod
    def token(cookie_header, name):
        from http.cookies import CookieError

        cookie = SimpleCookie()
        try:
            cookie.load(cookie_header or "")
        except CookieError:
            return ""
        return cookie[name].value if name in cookie else ""

    def session(self, cookie_header, name):
        token = self.token(cookie_header, name)
        if not re.fullmatch(r"[A-Za-z0-9_-]{43}", token):
            return None
        with self.db() as db:
            row = db.execute("SELECT holder FROM sessions WHERE token_hash = ? AND expires > ?",
                             (self.token_hash(token), int(time()))).fetchone()
        return row["holder"] if row else None

    def logout(self, cookie_header, name):
        token = self.token(cookie_header, name)
        if token:
            with self.db() as db:
                db.execute("DELETE FROM sessions WHERE token_hash = ?", (self.token_hash(token),))
        return self.cookie_value(name, "", 0)

    def volunteer(self, cookie_header):
        holder = self.session(cookie_header, self.VOLUNTEER_COOKIE)
        if not holder or holder == "admin":
            return None
        with self.db() as db:
            return db.execute("SELECT * FROM volunteers WHERE id = ?", (holder,)).fetchone()

    def caller(self, cookie_header):
        holder = self.session(cookie_header, self.CALLER_COOKIE)
        if not holder or not holder.startswith("caller."):
            return None
        with self.db() as db:
            return db.execute("SELECT * FROM callers WHERE id = ?", (holder,)).fetchone()

    def caller_status(self, account):
        return {"configured": True, "name": self.decode(account["profile"])["name"] if account else None}

    def approved(self, cookie_header):
        applicant = self.volunteer(cookie_header)
        return applicant["id"] if applicant and applicant["status"] == "approved" else None

    def status(self, applicant):
        return {"configured": True, "status": applicant["status"] if applicant else "signed_out",
                "identityState": applicant["identity_state"] if applicant else None,
                "identityConfigured": bool(self.providers.stripe_key)}

    def check_applicant(self, cookie_header):
        applicant = self.volunteer(cookie_header)
        if not applicant:
            raise VolunteerError(HTTPStatus.UNAUTHORIZED, "Sign in to manage your application.")
        return applicant

    def identity(self, cookie_header, start):
        applicant = self.check_applicant(cookie_header)
        if applicant["status"] != "identity_pending":
            return self.status(applicant)
        if not self.providers.stripe_key:
            raise VolunteerError(HTTPStatus.SERVICE_UNAVAILABLE, "Legacy identity verification is unavailable.")
        self.limit(("identity", applicant["id"]), 12, 300)
        session_id = applicant["identity_id"]
        result = self.providers.identity(session_id) if session_id else None
        if start and (not result or result["status"] == "canceled"):
            result = self.providers.begin_identity(applicant["id"], session_id, self.origin + "/#volunteer")
            self.validate_provider_session(result, applicant["id"])
            with self.db() as db:
                db.execute("UPDATE volunteers SET identity_id = ?, identity_state = ? "
                           "WHERE id = ? AND identity_id IS ? AND status = 'identity_pending'",
                           (result["id"], result["status"], applicant["id"], session_id))
        if result:
            self.apply_identity(result, applicant["id"])
        applicant = self.check_applicant(cookie_header)
        response = self.status(applicant)
        if start and result and result["id"] == applicant["identity_id"] and result["status"] == "requires_input":
            url = urlsplit(result.get("url") or "")
            if url.scheme == "https" and url.hostname == "verify.stripe.com":
                response["url"] = result["url"]
        return response

    def validate_provider_session(self, result, volunteer_id):
        if (result.get("metadata", {}).get("volunteer_id") != volunteer_id
                or result.get("livemode") is not self.providers.live or result.get("type") != "document"):
            raise VolunteerError(HTTPStatus.BAD_GATEWAY, "The identity check could not be matched to your application.")

    def apply_identity(self, result, volunteer_id):
        self.validate_provider_session(result, volunteer_id)
        status = result.get("status")
        if status not in {"requires_input", "processing", "verified", "canceled"}:
            return
        with self.db() as db:
            row = db.execute("SELECT profile FROM volunteers WHERE id = ? AND identity_id = ? AND status = 'identity_pending'",
                             (volunteer_id, result["id"])).fetchone()
            if not row:
                return
            name_match = None
            if status == "verified":
                outputs = result.get("verified_outputs") or {}
                verified_name = normal_name(" ".join([outputs.get("first_name") or "", outputs.get("last_name") or ""]))
                name_match = int(bool(verified_name) and verified_name == normal_name(self.decode(row["profile"])["name"]))
            db.execute("UPDATE volunteers SET identity_state = ?, status = ?, name_match = ? "
                       "WHERE id = ? AND identity_id = ? AND status = 'identity_pending'",
                       (status, "pending_review" if status == "verified" else "identity_pending", name_match,
                        volunteer_id, result["id"]))

    def webhook(self, body, signature):
        event = self.providers.webhook(body, signature)
        if event.get("type") not in {"identity.verification_session.verified", "identity.verification_session.requires_input",
                                     "identity.verification_session.processing", "identity.verification_session.canceled"}:
            return
        session_id = event.get("data", {}).get("object", {}).get("id")
        if not isinstance(session_id, str):
            raise VolunteerError(HTTPStatus.BAD_REQUEST, "Missing identity verification session.")
        with self.db() as db:
            row = db.execute("SELECT id FROM volunteers WHERE identity_id = ? AND status = 'identity_pending'", (session_id,)).fetchone()
        if row:
            self.apply_identity(self.providers.identity(session_id), row["id"])

    def admin_login(self, data, address):
        self.limit(("admin", address), 8, 900)
        candidate = required_text(data, "access key", 2048)
        if not hmac.compare_digest(hashlib.sha256(candidate.encode()).digest(), self.admin_key):
            raise VolunteerError(HTTPStatus.UNAUTHORIZED, "The admin access key is incorrect.")
        with self.db() as db:
            return self.issue_cookie(db, self.ADMIN_COOKIE, "admin", 14400)

    def require_admin(self, cookie_header):
        if self.session(cookie_header, self.ADMIN_COOKIE) != "admin":
            raise VolunteerError(HTTPStatus.UNAUTHORIZED, "Sign in to review applications.")

    def review_queue(self):
        with self.db() as db:
            rows = db.execute("SELECT * FROM volunteers WHERE status != 'identity_pending' "
                              "ORDER BY status != 'pending_review', created_at DESC").fetchall()
        return [{"id": row["id"], "status": row["status"], "identityReference": row["identity_id"],
                 "nameMatch": bool(row["name_match"]), **self.decode(row["profile"])} for row in rows]

    def decide(self, data):
        volunteer_id = required_text(data, "id", 64)
        decision = required_text(data, "decision", 15)
        transitions = {"approve": ("pending_review", "approved"), "reject": ("pending_review", "rejected"),
                       "suspend": ("approved", "suspended")}
        if decision not in transitions:
            raise VolunteerError(HTTPStatus.BAD_REQUEST, "Invalid review decision.")
        previous, following = transitions[decision]
        with self.db() as db:
            changed = db.execute("UPDATE volunteers SET status = ? WHERE id = ? AND status = ? "
                                 "AND (? = 'suspend' OR identity_state = 'verified') "
                                 "AND (? != 'approve' OR name_match = 1 OR ?)",
                                 (following, volunteer_id, previous, decision, decision, data.get("nameReviewed") is True)).rowcount
            if not changed:
                raise VolunteerError(HTTPStatus.CONFLICT, "The application changed, or the applicant’s name still needs review.")
            db.execute("INSERT INTO decisions VALUES (?, ?, ?)", (volunteer_id, following, int(time())))
        return volunteer_id, following
