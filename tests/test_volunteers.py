from hashlib import sha256
import hmac
from http.cookiejar import CookieJar
from http.server import ThreadingHTTPServer
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from time import time
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import HTTPCookieProcessor, Request, build_opener

from cryptography.fernet import Fernet

from server import Calls, Handler
from volunteers import VerificationProviders, VolunteerDirectory


class FakeProviders(VerificationProviders):
    def __init__(self):
        super().__init__("sk_test_sample", "webhook-test-secret", "VA_test", "SK_test", "test-secret")
        self.sessions = {}

    def send_code(self, phone):
        return "VE_test"

    def check_code(self, provider_id, code):
        return provider_id == "VE_test" and code == "000000"

    def begin_identity(self, volunteer_id, previous, return_url):
        session_id = "vs_" + volunteer_id
        self.sessions[session_id] = {
            "id": session_id, "type": "document", "status": "requires_input", "livemode": False,
            "metadata": {"volunteer_id": volunteer_id}, "url": "https://verify.stripe.com/start/test",
        }
        return self.sessions[session_id]

    def identity(self, session_id):
        return self.sessions[session_id]


class QuietHandler(Handler):
    def log_message(self, *args):
        pass


class VolunteerVerificationTest(unittest.TestCase):
    admin_key = "local-test-admin-key-long-enough-to-start"

    def setUp(self):
        self.storage = TemporaryDirectory()
        self.addCleanup(self.storage.cleanup)
        self.db = Path(self.storage.name) / "volunteers.sqlite3"
        self.providers = FakeProviders()
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), QuietHandler)
        self.origin = f"http://127.0.0.1:{self.server.server_port}"
        QuietHandler.calls = Calls()
        QuietHandler.volunteers = VolunteerDirectory(self.db, Fernet.generate_key().decode(), self.admin_key,
                                                   self.origin, self.providers)
        worker = Thread(target=self.server.serve_forever, daemon=True)
        worker.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(worker.join)
        self.addCleanup(self.server.shutdown)
        self.anonymous = build_opener()
        self.volunteer = build_opener(HTTPCookieProcessor(CookieJar()))
        self.admin = build_opener(HTTPCookieProcessor(CookieJar()))

    def post(self, browser, action, data=None, *, expected=200, **headers):
        request = Request(f"{self.origin}/api/{action}", json.dumps(data or {}).encode(),
                          {"Content-Type": "application/json", "Origin": self.origin, **headers})
        try:
            with browser.open(request, timeout=5) as response:
                self.assertEqual(expected, response.status)
                return json.load(response)
        except HTTPError as response:
            self.assertEqual(expected, response.code, response.read())

    def register(self, *, legacy=False):
        challenge = self.post(self.volunteer, "volunteer/send-code", {"phone number": "+12025550199"})["challenge"]
        application = {"challenge": challenge, "code": "123456", "register": True,
                       "name": "Test Volunteer", "address": "Example unit forty-two"}
        self.post(self.volunteer, "volunteer/confirm-phone", application, expected=400)
        application["code"] = "000000"
        self.assertEqual("approved", self.post(self.volunteer, "volunteer/confirm-phone", application)["status"])
        self.post(self.anonymous, "volunteer/confirm-phone", application, expected=400)
        self.assertNotIn(b"Example unit forty-two", self.db.read_bytes())
        self.assertNotIn(b"+12025550199", self.db.read_bytes())
        if legacy:
            with QuietHandler.volunteers.db() as db:
                db.execute("UPDATE volunteers SET status = 'identity_pending'")

    def test_pages_can_register_and_go_online_with_partitioned_session(self):
        pages = "https://jameskmcc-oss.github.io"
        with patch.object(QuietHandler, "pages_origin", pages), patch.object(QuietHandler.volunteers, "secure_cookie", True):
            preflight = Request(f"{self.origin}/api/volunteer/send-code", method="OPTIONS", headers={
                "Origin": pages, "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "content-type",
            })
            with self.anonymous.open(preflight, timeout=5) as response:
                self.assertEqual(response.status, 204)
                self.assertEqual(response.headers["Access-Control-Allow-Origin"], pages)
                self.assertEqual(response.headers["Access-Control-Allow-Credentials"], "true")

            headers = {"Origin": pages, "Sec-Fetch-Site": "cross-site"}
            challenge = self.post(self.anonymous, "volunteer/send-code", {"phone number": "+12025550199"}, **headers)["challenge"]
            data = {"challenge": challenge, "code": "000000", "register": True,
                    "name": "Test Volunteer", "address": "Example unit forty-two"}
            request = Request(f"{self.origin}/api/volunteer/confirm-phone", json.dumps(data).encode(),
                              {"Content-Type": "application/json", **headers})
            with self.anonymous.open(request, timeout=5) as response:
                self.assertEqual(json.load(response)["status"], "approved")
                cookie = response.headers["Set-Cookie"]
                self.assertTrue(cookie.endswith("; HttpOnly; SameSite=None; Secure; Partitioned"))
            headers["Cookie"] = cookie.split(";", 1)[0]
            token = self.post(self.anonymous, "session", **headers)["token"]
            self.assertTrue(self.post(self.anonymous, "availability", {"token": token, "online": True}, **headers)["online"])
            self.post(self.anonymous, "admin/status", expected=403, **headers)
            self.post(self.anonymous, "volunteer/status", expected=403,
                      **{**headers, "Origin": "https://other.example"})

    def verify_identity(self, first_name="Test"):
        start = self.post(self.volunteer, "volunteer/identity")
        self.assertEqual("https://verify.stripe.com/start/test", start["url"])
        session_id, session = next(iter(self.providers.sessions.items()))
        session.update(status="verified", verified_outputs={"first_name": first_name, "last_name": "Volunteer"})
        event = {"type": "identity.verification_session.verified", "livemode": False, "data": {"object": {"id": session_id}}}
        self.post(self.anonymous, "stripe-webhook", event, expected=400, **{"Stripe-Signature": "t=0,v1=wrong"})
        timestamp = str(int(time()))
        signature = hmac.new(self.providers.webhook_secret, timestamp.encode() + b"." + json.dumps(event).encode(), sha256).hexdigest()
        header = {"Stripe-Signature": f"t={timestamp},v1={signature}"}
        self.post(self.anonymous, "stripe-webhook", event, **header)
        self.post(self.anonymous, "stripe-webhook", event, **header)
        self.assertEqual("pending_review", self.post(self.volunteer, "volunteer/status")["status"])

    def test_sms_enables_new_volunteer_access_and_suspension_ends_a_matched_call(self):
        browser_token = self.post(self.volunteer, "session")["token"]
        caller = self.post(self.anonymous, "session")["token"]
        self.post(self.anonymous, "admin/queue", expected=401)
        self.post(self.anonymous, "volunteer/status", expected=403, Origin="https://other.example")
        self.post(self.volunteer, "availability", {"token": browser_token, "online": True}, expected=403)
        self.register()
        self.post(self.admin, "admin/sign-in", {"access key": self.admin_key})
        application = self.post(self.admin, "admin/queue")["applications"][0]
        self.assertIsNone(application["identityReference"])
        self.post(self.anonymous, "availability", {"token": browser_token, "online": True}, expected=403)
        self.post(self.volunteer, "availability", {"token": browser_token, "online": True})
        call = self.post(self.anonymous, "request", {"token": caller, "topic": "Read text", "mode": "audio"})
        request = {"token": browser_token, "callId": call["id"]}
        self.assertEqual("matched", self.post(self.volunteer, "accept", request)["status"])
        self.post(self.admin, "admin/decision", {"id": application["id"], "decision": "suspend"})
        ended = self.post(self.anonymous, "poll", {"token": caller, "callId": call["id"]})
        self.assertEqual("volunteer_unavailable", ended["call"]["reason"])
        self.assertEqual(0, ended["available"])
        self.post(self.volunteer, "availability", {"token": browser_token, "online": True}, expected=403)
        self.post(self.volunteer, "volunteer/sign-out")
        for data in ({"register": False}, {"register": True, "name": "Different Name", "address": "Different address"}):
            challenge = self.post(self.volunteer, "volunteer/send-code", {"phone number": "+12025550199"})["challenge"]
            result = self.post(self.volunteer, "volunteer/confirm-phone", {**data, "challenge": challenge, "code": "000000"})
            self.assertEqual("suspended", result["status"])
        self.post(self.volunteer, "availability", {"token": browser_token, "online": True}, expected=403)

    def test_name_mismatch_requires_reviewer_acknowledgment(self):
        self.register(legacy=True)
        self.verify_identity(first_name="Different")
        self.post(self.admin, "admin/sign-in", {"access key": self.admin_key})
        application = self.post(self.admin, "admin/queue")["applications"][0]
        self.assertFalse(application["nameMatch"])
        decision = {"id": application["id"], "decision": "approve"}
        self.post(self.admin, "admin/decision", decision, expected=409)
        self.assertEqual("approved", self.post(self.admin, "admin/decision", {**decision, "nameReviewed": True})["status"])

    def test_caller_registration_and_sign_in_keep_roles_separate(self):
        browser = self.volunteer
        phone = {"phone number": "+12025550199"}
        self.assertIsNone(self.post(browser, "caller/status")["name"])
        self.post(browser, "caller/send-code", phone, expected=403, Origin="https://other.example")
        challenge = self.post(browser, "caller/send-code", phone)["challenge"]
        registration = {"challenge": challenge, "code": "000000", "register": True, "name": "Test Caller"}
        self.post(browser, "volunteer/confirm-phone", {**registration, "address": "Example unit"}, expected=400)
        self.post(browser, "caller/confirm-phone", {**registration, "code": "999999"}, expected=400)
        self.assertEqual("Test Caller", self.post(browser, "caller/confirm-phone", registration)["name"])
        self.post(browser, "caller/confirm-phone", registration, expected=400)
        self.assertIsNone(self.post(self.anonymous, "caller/status")["name"])
        self.assertEqual("signed_out", self.post(browser, "volunteer/status")["status"])
        token = self.post(browser, "session")["token"]
        self.post(browser, "availability", {"token": token, "online": True}, expected=403)
        self.assertNotIn(b"Test Caller", self.db.read_bytes())
        self.assertNotIn(b"+12025550199", self.db.read_bytes())
        self.post(browser, "caller/sign-out")
        self.assertIsNone(self.post(browser, "caller/status")["name"])
        challenge = self.post(browser, "caller/send-code", phone)["challenge"]
        sign_in = {"challenge": challenge, "code": "000000", "register": False}
        self.assertEqual("Test Caller", self.post(browser, "caller/confirm-phone", sign_in)["name"])
        self.register()
        self.assertEqual("Test Caller", self.post(browser, "caller/status")["name"])
        self.assertEqual("approved", self.post(browser, "volunteer/status")["status"])

    def test_legacy_decline_survives_registration_with_a_new_sms_code(self):
        self.register(legacy=True)
        self.verify_identity()
        self.post(self.admin, "admin/sign-in", {"access key": self.admin_key})
        application = self.post(self.admin, "admin/queue")["applications"][0]
        self.post(self.admin, "admin/decision", {"id": application["id"], "decision": "reject"})
        challenge = self.post(self.volunteer, "volunteer/send-code", {"phone number": "+12025550199"})["challenge"]
        reregister = {"challenge": challenge, "code": "000000", "register": True, "name": "Test Volunteer", "address": "Example unit"}
        self.assertEqual("rejected", self.post(self.volunteer, "volunteer/confirm-phone", reregister)["status"])

    def test_public_phone_verification_can_be_configured_without_stripe(self):
        with patch.dict(os.environ, {
            "NAYANA_PUBLIC_ORIGIN": "https://nayana.example",
            "NAYANA_VOLUNTEER_DB": str(self.db.with_name("sms-only.sqlite3")),
            "NAYANA_RECORD_KEY": Fernet.generate_key().decode(),
            "NAYANA_ADMIN_KEY": self.admin_key,
            "NAYANA_TWILIO_VERIFY_SERVICE": "VA_test",
            "NAYANA_TWILIO_KEY": "SK_test",
            "NAYANA_TWILIO_SECRET": "test-secret",
        }, clear=True):
            directory = VolunteerDirectory.from_environment()
        self.assertTrue(directory.secure_cookie)
        self.assertFalse(directory.status(None)["identityConfigured"])


if __name__ == "__main__":
    unittest.main()
