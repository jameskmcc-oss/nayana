# Nayana

Nayana connects blind and low-vision callers with sighted volunteers. The home screen offers **Video call** and **Audio call**. Open **Read text** to ask a volunteer to read aloud what you show them. **Volunteer availability** shows who is ready to help and contains the volunteer sign-in and request controls.

## Register on first open

Choose **I’m blind or have low vision** to make a caller account, or **I want to volunteer** to register as a volunteer. Caller accounts require a name and an SMS-verified phone number. New volunteers provide their name, address, and mobile number. Confirming the SMS code completes registration and enables **Go online**.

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

## Set up volunteer SMS verification

1. Install the record encryption dependency with `python -m pip install -r requirements.txt`.
2. Set the environment variables below in the backend's secret store or local shell. Keep the SQLite database and encryption key on persistent storage with access restricted to the service operator. Keep the key separate from database backups.
3. Create a Twilio Verify service with SMS enabled. In **Volunteer availability**, register with a mobile number that can receive messages. Enter the SMS code to finish registration and enable **Go online**.
4. Administrators can sign in at `/#admin` to suspend volunteers. Existing suspended and declined accounts retain their status after SMS sign-in or another registration attempt.

For applications already using the earlier identity review flow, keep the Stripe keys and existing `/api/stripe-webhook` endpoint configured until those reviews finish. It listens for the Stripe Identity session events ending in `verified`, `requires_input`, `processing`, and `canceled`. Administrators can continue those reviews from `/#admin`.

| Setting | Value |
| --- | --- |
| `NAYANA_PUBLIC_ORIGIN` | Exact origin without a trailing slash, such as `http://127.0.0.1:8000` locally or the HTTPS origin in production. |
| `NAYANA_RECORD_KEY` | Fernet key generated by `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`. |
| `NAYANA_ADMIN_KEY` | Random admin access key of at least 32 characters. Generate it with `python -c "import secrets; print(secrets.token_urlsafe(32))"`. |
| `NAYANA_VOLUNTEER_DB` | SQLite path. Defaults to `volunteers.sqlite3`. Set a path on your persistent volume for a hosted instance. |
| `NAYANA_STRIPE_KEY`, `NAYANA_STRIPE_WEBHOOK_SECRET` | Optional pair for earlier identity applications. Public sites that use them require a live Stripe API key and the webhook signing secret. |
| `NAYANA_TWILIO_VERIFY_SERVICE` | Twilio Verify service SID. Enable Fraud Guard and restrict SMS destinations to the countries you serve. |
| `NAYANA_TWILIO_KEY`, `NAYANA_TWILIO_SECRET` | Twilio API key SID and secret with permission to start and check verifications. |
| `NAYANA_TRUST_PROXY` | Optional. Set to `1` only when a trusted loopback proxy overwrites `X-Real-IP` with the client IP. Nayana uses the peer address otherwise. |

Nayana encrypts caller and volunteer account details at rest. Volunteer addresses are self-reported. SMS verification confirms control of the mobile number. The volunteer review queue is private and retains identity verification references for earlier applications.

See [Stripe Identity verification outcomes](https://docs.stripe.com/identity/handle-verification-outcomes) and [Twilio Verify setup](https://www.twilio.com/docs/verify/api).

Run `python -m unittest discover -s tests` after installing the dependency to test verification, review, and call authorization with simulated providers.

## Install Nayana

Open **Settings** and choose **Install app** on a supported browser. In Safari on iPhone or iPad, choose **Share** and then **Add to Home Screen**. Installation and offline caching require HTTPS or localhost. After the app has loaded online, the interface, accessibility settings, locally saved volunteer, and call history can still open offline. Automatic matching requires a live connection.

## Publish to GitHub Pages

The GitHub Actions workflow publishes the installable site on pushes to `main` and can also be run manually. Set the Pages publishing source to **GitHub Actions** in the repository settings. With no backend configured, the site works as a preview under `/nayana/` and supports saved-volunteer shortcuts.

In the preview, open **Volunteer availability** and choose **Try volunteer registration demo**. Enter the sample code displayed on the page, then choose **Go online in demo**. The flow uses no personal details and resets when you reload the page.

To enable live registration and automatic matching at the same Pages address:

1. Deploy `server.py` to an HTTPS Python host. Configure Twilio Verify and encrypted persistent storage as described above. On the host, set `NAYANA_PUBLIC_ORIGIN` to the backend's HTTPS origin and `NAYANA_PAGES_ORIGIN` to `https://jameskmcc-oss.github.io`.
2. Set the repository's Actions variable `NAYANA_API_ORIGIN` to the backend's HTTPS origin, without a path or trailing slash. Run **Publish Nayana to GitHub Pages** to rebuild the site.
3. Open the Pages site, choose **I want to volunteer**, complete SMS verification, and confirm **Go online** works. From a second device, request a call and verify that the volunteer receives it.

Pages sign-in uses partitioned cookies. Open `/#admin` directly on the backend for volunteer review and use that host for any outstanding legacy Stripe checks that return there.

Build the same preview locally with `python scripts/build_pages.py _site`, then serve it with `python -m http.server 8100 --directory _site`.

## Run on separate devices

Serve the same instance over HTTPS so browsers can access the camera and microphone. `--host` and `--port` set the address of the Python process. Keep the signaling service on a single process, behind the HTTPS endpoint.

The default WebRTC configuration uses a public STUN server. Set `NAYANA_ICE_SERVERS` to a JSON array of WebRTC ICE server configurations to provide TURN relay access for networks that block direct peer connections. Use expiring TURN credentials for a public rollout. Callers can request assistance without registering. Volunteers need an approved application.
