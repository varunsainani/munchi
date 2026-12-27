"""Puts the website together in dist: python build.py <address of the site>

Takes Munchi-Setup.exe and Munchi.apk from the folder above.
"""

import hashlib
import json
import shutil
import sys
from pathlib import Path

import qrcode

HERE, OUT = Path(__file__).parent, Path(__file__).parent / "dist"
PART = 20 * 1024 * 1024
address = sys.argv[1].rstrip("/")


def code(words: str) -> str:
    made = qrcode.QRCode(border=1)
    made.add_data(words)
    rows = made.get_matrix()
    path = "".join(f"M{x} {y}h1v1h-1z" for y, row in enumerate(rows) for x, dark in enumerate(row) if dark)
    return f'<svg viewBox="0 0 {len(rows)} {len(rows)}" shape-rendering="crispEdges" role="img" aria-label="Code that opens this page"><path fill="#2b0b18" d="{path}"/></svg>'


shutil.rmtree(OUT, ignore_errors=True)
(OUT / "download/parts").mkdir(parents=True)
for name in ("style.css", "page.js", "icon.svg", "privacy.html", "404.html"):
    shutil.copy(HERE / name, OUT / name)
for name in ("pictures", "fonts"):
    shutil.copytree(HERE / name, OUT / name)

# Cloudflare Pages: only the installer and the form need the small program, everything else is plain files.
shutil.copy(HERE / "worker.js", OUT / "_worker.js")
(OUT / "_routes.json").write_text(json.dumps({"version": 1, "include": ["/download/Munchi-Setup.exe", "/ask"], "exclude": []}))

setup, apk = (HERE.parent / "Munchi-Setup.exe").read_bytes(), (HERE.parent / "Munchi.apk").read_bytes()
shutil.copy(HERE.parent / "Munchi.apk", OUT / "download/Munchi.apk")
parts = []
for n, start in enumerate(range(0, len(setup), PART), 1):
    (OUT / f"download/parts/{n}.bin").write_bytes(setup[start:start + PART])
    parts.append(f"/download/parts/{n}.bin")
facts = {"size": len(setup), "sha256": hashlib.sha256(setup).hexdigest(), "parts": parts}
(OUT / "download/parts/list.json").write_text(json.dumps(facts))

page = (HERE / "index.html").read_text(encoding="utf-8")
for mark, value in {
    "SETUP_MB": round(len(setup) / 1e6), "APK_MB": round(len(apk) / 1e6), "SETUP_SHA": facts["sha256"], "APK_SHA": hashlib.sha256(apk).hexdigest(),
    "ADDRESS": address.removeprefix("https://"), "QR": code(address),
}.items():
    page = page.replace("{{" + mark + "}}", str(value))
assert "{{" not in page
(OUT / "index.html").write_text(page, encoding="utf-8")
(OUT / "_headers").write_text("""/*
  Content-Security-Policy: default-src 'none'; script-src 'self'; connect-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; font-src 'self'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'
  Strict-Transport-Security: max-age=31536000
  X-Content-Type-Options: nosniff
  Referrer-Policy: no-referrer
  Permissions-Policy: microphone=(), camera=(), geolocation=()
/fonts/*
  Cache-Control: public, max-age=31536000, immutable
/pictures/*
  Cache-Control: public, max-age=86400
/download/Munchi.apk
  Content-Type: application/vnd.android.package-archive
  Content-Disposition: attachment; filename="Munchi.apk"
""")
print(f"{len(list(OUT.rglob('*')))} files, installer in {len(parts)} parts, sha256 {facts['sha256'][:12]}")
