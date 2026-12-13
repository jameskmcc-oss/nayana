# Nayana

Nayana connects blind and low-vision callers with sighted volunteers. The home screen offers **Video call** and **Audio call**. Open **Read text** to ask a volunteer to read aloud what you show them. **Volunteer availability** shows who is ready to help and contains the volunteer sign-in and request controls.

## Register on first open

Choose **I’m blind or have low vision** to make a caller account, or **I want to volunteer** to start a volunteer application. Caller accounts require a name and an SMS-verified phone number. Volunteer applicants provide their legal name, address, and phone number, then complete the SMS and Stripe Identity checks for administrator approval.

The GitHub Pages preview and local instances without verification settings offer a device-only caller profile. This profile asks only for a name and can be used with saved-volunteer shortcuts. Full caller and volunteer registration use the configured Python service. You can return to either registration or sign-in flow from **Settings → Registration and accounts**.

## Call a saved volunteer

Open **Settings**, enter the name of a volunteer you already know and at least one contact method, then choose **Save volunteer**. From **Audio call** or **Video call**, choose **Saved volunteer** and open the calling app. Mobile SIM opens the phone dialer for audio only. Signal and WhatsApp open the volunteer's chat so you can start the requested call in that app.

This works in the GitHub Pages preview without the matching service. The contact stays in the current browser. You can update or remove it in **Settings**. Each person can save the other's contact on their own device if both want a shortcut. Live availability and automatic matching require the Python service.

## Run locally

Use Python 3.10 or later. The interface and calling server can start without verification credentials. Volunteer registration and availability become active after verification is configured.

```sh
python server.py
```

1. Open [Nayana](http://127.0.0.1:8000) in two browser windows. Use headphones or mute one microphone to prevent feedback if both windows are on the same device.
2. In one window, sign in as an approved volunteer under **Volunteer availability** and choose **Go online**. Keep that tab open.
3. In the other window, select **Video call** or **Audio call**, choose a calling method, and submit the request. The volunteer can then choose **Answer**.

| Calling method | What each participant does |
| --- | --- |
| Nayana | Grant browser media access. The caller can share their camera for video, and the volunteer answers with their microphone. |
| Mobile SIM | Choose **Audio call** and enter the phone number you agree to share. Either participant can open their phone dialer after matching and place the call. |
| Signal | Enter the Signal username share link from your Signal profile. After matching, either participant can open the other person's Signal chat, then start the requested audio or video call. |
| WhatsApp | Enter the international phone number associated with your WhatsApp account. After matching, either participant can open the other person's chat, then start the requested audio or video call. |

The call request server gives each contact only to the matched participant. Contacts supplied for a call are kept in memory until the request ends. Using a personal phone number can reveal it in either participant's external app. Keep the Nayana request open until the other person has opened their calling app. **Done** closes the Nayana request. End an external call in the app where you placed or answered it.

Call history and accessibility preferences are stored in the current browser. History tracks connected Nayana calls and when someone opened an external calling app. The server keeps volunteer availability, queued requests, and WebRTC signaling in memory. Nayana does not store call media. Unanswered requests expire after three minutes.

## Verify and approve volunteers

1. Install the record encryption dependency with `python -m pip install -r requirements.txt`.
2. Set the environment variables below in the backend's secret store or local shell. Keep the SQLite database and encryption key on persistent storage with access restricted to the service operator. Keep the key separate from database backups.
3. In Stripe, subscribe the backend endpoint `/api/stripe-webhook` to `identity.verification_session.verified`, `identity.verification_session.requires_input`, `identity.verification_session.processing`, and `identity.verification_session.canceled`. Keep the full webhook URL rooted at the configured HTTPS origin. On localhost, applicants can use **Refresh application status** after the Stripe check, and you can forward events with the Stripe CLI for testing.
4. Applicants enter their name, address, and phone in **Volunteer availability**, confirm the text code, and complete the hosted Stripe identity document check. Reviewers sign in at `/#admin`, review the application, and approve or decline it. Review any name mismatch in Stripe before approving. Admins can suspend approved volunteers.

| Setting | Value |
| --- | --- |
| `NAYANA_PUBLIC_ORIGIN` | Exact origin without a trailing slash, such as `http://127.0.0.1:8000` locally or the HTTPS origin in production. Public origins require a live Stripe key. |
| `NAYANA_RECORD_KEY` | Fernet key generated by `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`. |
| `NAYANA_ADMIN_KEY` | Random admin access key of at least 32 characters. Generate it with `python -c "import secrets; print(secrets.token_urlsafe(32))"`. |
| `NAYANA_VOLUNTEER_DB` | SQLite path. Defaults to `volunteers.sqlite3`. Set a path on your persistent volume for a hosted instance. |
| `NAYANA_STRIPE_KEY` | Stripe API key with permission to create and retrieve Identity verification sessions and read verified outputs for the name comparison. |
| `NAYANA_STRIPE_WEBHOOK_SECRET` | Signing secret for this webhook endpoint. |
| `NAYANA_TWILIO_VERIFY_SERVICE` | Twilio Verify service SID. Enable Fraud Guard and restrict SMS destinations to the countries you serve. |
| `NAYANA_TWILIO_KEY`, `NAYANA_TWILIO_SECRET` | Twilio API key SID and secret with permission to start and check verifications. |
| `NAYANA_TRUST_PROXY` | Optional. Set to `1` only when a trusted loopback proxy overwrites `X-Real-IP` with the client IP. Nayana uses the peer address otherwise. |

Nayana encrypts caller and volunteer account details at rest. The volunteer review queue is private. Stripe handles identity documents, and Nayana keeps the verification reference, outcome, and name match result. Volunteer addresses are self-reported. If proof of address becomes a requirement, choose a provider flow that supports it before treating addresses as verified.

See [Stripe Identity verification outcomes](https://docs.stripe.com/identity/handle-verification-outcomes) and [Twilio Verify setup](https://www.twilio.com/docs/verify/api).

Run `python -m unittest discover -s tests` after installing the dependency to test verification, review, and call authorization with simulated providers.

## Install Nayana

Open **Settings** and choose **Install app** on a supported browser. In Safari on iPhone or iPad, choose **Share** and then **Add to Home Screen**. Installation and offline caching require HTTPS or localhost. After the app has loaded online, the interface, accessibility settings, locally saved volunteer, and call history can still open offline. Automatic matching requires a live connection.

## Publish the GitHub Pages preview

The GitHub Actions workflow publishes the installable preview on pushes to `main` and can also be run manually. Set the Pages publishing source to **GitHub Actions** in the repository settings. The preview works under `/nayana/` and supports saved-volunteer shortcuts. The HTTPS Python service is required for registration, administration, and calls that use automatic volunteer matching.

Build the same preview locally with `python scripts/build_pages.py _site`, then serve it with `python -m http.server 8100 --directory _site`.

## Run on separate devices

Serve the same instance over HTTPS so browsers can access the camera and microphone. `--host` and `--port` set the address of the Python process. Keep the signaling service on a single process, behind the HTTPS endpoint.

The default WebRTC configuration uses a public STUN server. Set `NAYANA_ICE_SERVERS` to a JSON array of WebRTC ICE server configurations to provide TURN relay access for networks that block direct peer connections. Use expiring TURN credentials for a public rollout. Callers can request assistance without registering. Volunteers need an approved application.
