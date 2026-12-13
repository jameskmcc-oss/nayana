from http import HTTPStatus
import unittest

from server import APIError, Calls


class CallHandoffTests(unittest.TestCase):
    def setUp(self):
        self.calls = Calls()
        self.caller, self.volunteer, self.other = (
            self.calls.handle("session", {})["token"] for _ in range(3)
        )
        self.act(self.volunteer, "availability", online=True)
        self.act(self.other, "availability", online=True)

    def act(self, token, action, **data):
        approved = {self.volunteer: "volunteer", self.other: "other"}
        return self.calls.handle(action, {"token": token, **data}, lambda: approved.get(token))

    def test_contacts_are_only_visible_to_matched_participants(self):
        cases = (
            ("phone", "audio", "+91 98765 43210", "+919876543210", "+12025550123"),
            ("signal", "audio", "https://signal.me/#eu/Caller", "https://signal.me/#eu/Caller", "https://signal.me/#eu/Volunteer"),
            ("signal", "video", "https://signal.me/#eu/Caller", "https://signal.me/#eu/Caller", "https://signal.me/#eu/Volunteer"),
            ("whatsapp", "audio", "+91 98765 43210", "+919876543210", "+12025550123"),
            ("whatsapp", "video", "+91 98765 43210", "+919876543210", "+12025550123"),
        )
        for provider, mode, supplied, caller_contact, volunteer_contact in cases:
            with self.subTest(provider=provider, mode=mode):
                request = self.act(self.caller, "request", provider=provider, mode=mode, topic="Read text", contact=supplied)
                call_id = request["id"]
                incoming = self.act(self.other, "poll", callId=call_id)
                self.assertEqual(incoming["incoming"], [request])
                self.assertIsNone(incoming["call"])
                self.assertNotIn("peerContact", self.act(self.caller, "poll", callId=call_id)["call"])
                with self.assertRaises(APIError):
                    self.act(self.volunteer, "accept", callId=call_id, contact="invalid")
                self.act(self.volunteer, "accept", callId=call_id, contact=volunteer_contact)
                self.assertEqual(self.act(self.volunteer, "poll", callId=call_id)["call"]["peerContact"], caller_contact)
                self.assertEqual(self.act(self.caller, "poll", callId=call_id)["call"]["peerContact"], volunteer_contact)
                self.assertIsNone(self.act(self.other, "poll", callId=call_id)["call"])
                with self.assertRaises(APIError):
                    self.act(self.other, "accept", callId=call_id, contact=volunteer_contact)
                with self.assertRaises(APIError):
                    self.act(self.caller, "signal", callId=call_id, signal={"kind": "candidate"})
                self.act(self.volunteer, "end", callId=call_id)
                self.assertNotIn("peerContact", self.act(self.caller, "poll", callId=call_id)["call"])
                self.assertFalse(self.calls.calls[call_id]["contacts"])

    def test_invalid_provider_mode_and_contact_leave_no_request(self):
        for provider, mode, contact in (
            ("phone", "video", "+12025550123"),
            ("phone", "audio", "tel:+12025550123"),
            ("signal", "audio", "https://signal.me.evil.example/#eu/Caller"),
            ("whatsapp", "video", "+12025550123?text=hello"),
            ("unknown", "audio", "+12025550123"),
        ):
            with self.subTest(provider=provider, mode=mode, contact=contact):
                with self.assertRaises(APIError) as error:
                    self.act(self.caller, "request", provider=provider, mode=mode, topic="Visual assistance", contact=contact)
                self.assertEqual(error.exception.status, HTTPStatus.BAD_REQUEST)
        self.assertFalse(self.act(self.volunteer, "poll")["incoming"])
