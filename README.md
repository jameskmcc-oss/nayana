# Nayana

Nayana is a browser app that connects blind and low-vision callers with sighted volunteers. Callers can request audio or share their camera so a volunteer can read text, identify an item, or describe surroundings. Volunteers answer using their microphone.

## Run locally

Use Python 3.10 or later. The app has no third-party Python dependencies.

```sh
python server.py
```

1. Open [Nayana](http://127.0.0.1:8000) in two browser windows. Use headphones or mute one microphone to prevent feedback if both windows are on the same device.
2. In one window, open **Volunteer mode** and choose **Go online**. Keep that tab open.
3. In the other window, select **Call a volunteer**, choose a call type, and grant media permissions. The volunteer can then choose **Answer**.

Call history and accessibility preferences are stored in the current browser. The server keeps volunteer availability, queued requests, and WebRTC signaling in memory. Nayana does not store call media. Unanswered requests expire after three minutes.

## Install Nayana

Use **Install app** on a supported browser. In Safari on iPhone or iPad, choose **Share** and then **Add to Home Screen**. Installation and offline caching require HTTPS or localhost. After the app has loaded online, the interface, accessibility settings, and local call history can still open offline. Requesting and answering calls require a live connection.

## Publish the GitHub Pages preview

The GitHub Actions workflow publishes the installable preview on pushes to `main` and can also be run manually. Set the Pages publishing source to **GitHub Actions** in the repository settings. The preview works under `/nayana/` and reports that live calling is unavailable. GitHub Pages serves static files. The Python signaling service is required for real calls.

Build the same preview locally with `python scripts/build_pages.py _site`, then serve it with `python -m http.server 8100 --directory _site`.

## Run on separate devices

Serve the same instance over HTTPS so browsers can access the camera and microphone. `--host` and `--port` set the address of the Python process. Keep the signaling service on a single process, behind the HTTPS endpoint.

The default WebRTC configuration uses a public STUN server. Set `NAYANA_ICE_SERVERS` to a JSON array of WebRTC ICE server configurations to provide TURN relay access for networks that block direct peer connections. For a public rollout, supply expiring TURN credentials and add volunteer identity verification and a reporting flow. This version uses anonymous browser sessions.
