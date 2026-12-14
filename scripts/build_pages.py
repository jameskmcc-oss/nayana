"""Build Nayana for GitHub Pages, optionally with a live backend."""

from argparse import ArgumentParser
from hashlib import sha256
from html import escape
import os
from pathlib import Path
from shutil import copyfile
from urllib.parse import urlsplit


ROOT = Path(__file__).resolve().parents[1]
ASSETS = (
    "app.js", "volunteer-portal.js", "caller-portal.js", "styles.css", "manifest.webmanifest",
    "icon-192.png", "icon-512.png", "icon-maskable-512.png", "volunteer.png",
)


def build(output, api_origin=""):
    if api_origin:
        origin = urlsplit(api_origin)
        if (origin.scheme != "https" or not origin.hostname or origin.username is not None
                or origin.path or api_origin != f"https://{origin.netloc}"
                or any(character.isspace() or character == "\\" for character in api_origin)):
            raise ValueError("NAYANA_API_ORIGIN must be an HTTPS origin without a trailing slash")

    output.mkdir(parents=True, exist_ok=True)
    for asset in ASSETS:
        copyfile(ROOT / asset, output / asset)

    local_mode = '<meta name="nayana-mode" content="local">'
    index = (ROOT / "index.html").read_text(encoding="utf-8")
    if index.count(local_mode) != 1:
        raise ValueError("Expected one local app mode in index.html")
    pages_mode = '<meta name="nayana-mode" content="preview">'
    if api_origin:
        pages_mode = ('<meta name="nayana-mode" content="live">\n'
                      f'  <meta name="nayana-api-origin" content="{escape(api_origin, quote=True)}">')
    index = index.replace(local_mode, pages_mode)
    (output / "index.html").write_text(index, encoding="utf-8")

    worker = (ROOT / "sw.js").read_text(encoding="utf-8")
    version = sha256(worker.encode())
    for name in ("index.html", *ASSETS):
        version.update((output / name).read_bytes())
    marker = "${cachePrefix}v11"
    if worker.count(marker) != 1:
        raise ValueError("Expected one cache version in sw.js")
    (output / "sw.js").write_text(worker.replace(marker, "${cachePrefix}" + version.hexdigest()[:16]), encoding="utf-8")


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    build(parser.parse_args().output, os.environ.get("NAYANA_API_ORIGIN", ""))
