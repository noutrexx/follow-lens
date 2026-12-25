"""Local Flask server.

Open http://localhost:PORT in the browser. The dashboard "Refresh" button calls
/scan, which runs a scan and regenerates the dashboard. You can also trigger a
scan directly:  curl -X POST http://localhost:5005/scan
"""
from __future__ import annotations

import threading
from pathlib import Path

import i18n
import report_html
import scanner
import storage
from flask import Flask, jsonify, request, send_file, send_from_directory

ROOT = Path(__file__).resolve().parents[1]      # repo root
FRONTEND = ROOT / "frontend"
ASSETS = ROOT / "assets"

app = Flask(__name__)
_lock = threading.Lock()


@app.before_request
def _local_name_only():
    """Answer only to this machine's own name.

    A hostile site can point its domain at 127.0.0.1. The browser then treats
    this server as that site, so Origin matches Host and it could read the
    dashboard and start scans. The Host header still carries its name.
    """
    if (request.host or "").rsplit(":", 1)[0] not in ("localhost", "127.0.0.1"):
        return jsonify({"ok": False, "error": "Open FollowLens at http://localhost."}), 403
    return None


def _no_cache(resp):
    resp.headers["Cache-Control"] = "no-store, no-cache, must-revalidate"
    return resp


@app.route("/")
def landing():
    return _no_cache(send_file(FRONTEND / "landing.html"))


@app.route("/dashboard")
@app.route("/viewer.html")
def dashboard():
    out = FRONTEND / "viewer.html"
    if not out.exists():
        report_html.generate()
    return _no_cache(send_file(out))


@app.route("/assets/<path:name>")
def assets(name: str):
    return send_from_directory(ASSETS, name)


@app.route("/i18n/landing.json")
def landing_strings():
    """Landing-page copy in every supported language; the page fetches it once."""
    return jsonify({"langs": i18n.LANGS, "strings": i18n.landing_table()})


@app.route("/og.svg")
def og():
    return send_file(FRONTEND / "og.svg")


def _same_origin() -> bool:
    """Refuse scans started by some other site the browser happens to have open.

    A cross-site request always carries Origin (or at least Sec-Fetch-Site), so
    a page elsewhere cannot fire one through an <img> or a hidden form. curl and
    other local tools send neither header and stay allowed.
    """
    origin = request.headers.get("Origin")
    if origin is not None:
        return origin.rstrip("/") == request.host_url.rstrip("/")
    return request.headers.get("Sec-Fetch-Site") in (None, "same-origin", "none")


@app.route("/wait")
def scan_wait():
    """How long until a scan is allowed; the dashboard locks its button with this."""
    try:
        return jsonify(scanner.waiting(scanner.load_config()) or {})
    except scanner.ConfigError:
        return jsonify({})


@app.route("/scan", methods=["POST"])
def scan():
    if not _same_origin():
        return jsonify({"ok": False, "error": "Scans can only be started from this dashboard."}), 403
    if not _lock.acquire(blocking=False):
        return jsonify({"ok": False, "error": "A scan is already running."}), 409
    force = request.args.get("force") in ("1", "true", "yes")
    try:
        return jsonify(scanner.run_scan(force=force, only=request.args.get("target")))
    finally:
        _lock.release()


@app.route("/targets", methods=["POST"])
def add_target():
    """Track one more account: {"username": "..."}. Same origin rules as /scan."""
    if not _same_origin():
        return jsonify({"ok": False, "error": "Accounts can only be added from this dashboard."}), 403
    body = request.get_json(silent=True) or {}
    return jsonify(scanner.add_target(str(body.get("username", ""))))


@app.route("/targets/remove", methods=["POST"])
def remove_target():
    """Stop tracking one account: {"username": "..."}. History is kept."""
    if not _same_origin():
        return jsonify({"ok": False, "error": "Accounts can only be changed from this dashboard."}), 403
    body = request.get_json(silent=True) or {}
    return jsonify(scanner.remove_target(str(body.get("username", ""))))


@app.route("/session", methods=["POST"])
def connect_session():
    """Save the Instagram session pasted into the dashboard: {"sessionid": "..."}."""
    if not _same_origin():
        return jsonify({"ok": False, "error": "A session can only be set from this dashboard."}), 403
    if not _lock.acquire(blocking=False):
        return jsonify({"ok": False, "error": "A scan is already running."}), 409
    try:
        body = request.get_json(silent=True) or {}
        return jsonify(scanner.connect(str(body.get("sessionid", ""))))
    finally:
        _lock.release()


@app.route("/health")
def health():
    return jsonify({"ok": True})


def main() -> None:
    try:
        scanner.ensure_config()
        port = int(scanner.load_config().get("port", 5005))
    except scanner.ConfigError as e:
        raise SystemExit(f"\n  FollowLens cannot start: {e}\n") from None
    storage.DATA_DIR.mkdir(parents=True, exist_ok=True)
    for private in (scanner.ROOT / "config.json", storage.DATA_DIR):
        storage.lock_down(private)
    # Rebuild on every start, not only when the file is missing: the dashboard is
    # generated code, and after an update the old copy would otherwise linger
    # until the next successful scan. It only reads local snapshots, so it is cheap.
    report_html.generate()
    print(f"\n  FollowLens running:\n    landing   http://localhost:{port}\n    dashboard http://localhost:{port}/dashboard\n")
    app.run(host="127.0.0.1", port=port, debug=False)


if __name__ == "__main__":
    main()
