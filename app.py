import mimetypes
import os
import threading
import time
import uuid
from pathlib import Path

from flask import Flask, request, jsonify, Response, send_from_directory

from config import ARCHIVE_DIR
from crawler import Archiver
from metadata import (
    delete_archive_meta,
    list_archives,
    load_archive_meta,
    set_archive_status,
    save_archive_meta,
)

app = Flask(__name__)

# In-memory registry of active archiver instances
archivers = {}
_archivers_lock = threading.Lock()

# ── helpers ──────────────────────────────────────────────────────────

def get_archive_path(archive_id):
    return os.path.join(ARCHIVE_DIR, archive_id)


def load_settings():
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "settings.json")
    defaults = {
        "max_depth": 2,
        "max_pages": 50,
        "max_assets": 200,
        "concurrency": 4,
        "exclude_patterns": [],
        "file_types": "all",
        "user_agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36",
    }
    if os.path.isfile(path):
        try:
            import json
            with open(path, "r") as f:
                stored = json.load(f)
                defaults.update(stored)
        except (json.JSONDecodeError, OSError):
            pass
    return defaults


def save_settings(settings):
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "settings.json")
    import json
    with open(path, "w") as f:
        json.dump(settings, f, indent=2)


# ── routes ───────────────────────────────────────────────────────────

@app.route("/")
def index():
    return send_from_directory("static", "index.html")


@app.route("/static/<path:path>")
def serve_static(path):
    return send_from_directory("static", path)


@app.route("/api/archives", methods=["GET"])
def api_list_archives():
    """List all archives from the global index."""
    items = list_archives()
    items.sort(key=lambda x: x.get("created_at", 0), reverse=True)
    return jsonify(items)


@app.route("/api/archive/<archive_id>", methods=["GET"])
def api_archive_detail(archive_id):
    """Return full metadata for a single archive."""
    meta = load_archive_meta(archive_id)
    if meta is None:
        # Check if directory exists without metadata
        path = get_archive_path(archive_id)
        if os.path.isdir(path):
            return jsonify({"id": archive_id, "status": "unknown", "message": "Metadata missing — archive from older version"})
        return jsonify({"error": "Archive not found"}), 404
    return jsonify(meta)


@app.route("/api/archive", methods=["POST"])
def api_create_archive():
    """Start a new archive job."""
    data = request.get_json(silent=True) or {}
    url = data.get("url", "").strip()
    if not url:
        return jsonify({"error": "URL is required"}), 400
    if not (url.startswith("http://") or url.startswith("https://")):
        url = "https://" + url

    settings = load_settings()

    # Merge request params with defaults
    max_depth = data.get("max_depth", settings["max_depth"])
    max_pages = data.get("max_pages", settings["max_pages"])
    max_assets = data.get("max_assets", settings["max_assets"])
    exclude_patterns = data.get("exclude_patterns", settings.get("exclude_patterns", []))
    file_types = data.get("file_types", settings.get("file_types", "all"))
    concurrency = data.get("concurrency", settings.get("concurrency", 4))

    if max_pages == -1:
        max_pages = None
    if max_assets == -1:
        max_assets = None

    archive_id = str(uuid.uuid4())[:8]

    archiver = Archiver(
        archive_id=archive_id,
        start_url=url,
        max_depth=max_depth,
        max_pages=max_pages,
        max_assets=max_assets,
        exclude_patterns=exclude_patterns,
        file_types=file_types,
        concurrency=concurrency,
    )

    with _archivers_lock:
        archivers[archive_id] = archiver

    def runner():
        try:
            archiver.run()
        except Exception as exc:
            archiver._emit(status="error", message=str(exc))
            set_archive_status(archive_id, "error")

    thread = threading.Thread(target=runner, daemon=True)
    thread.start()

    return jsonify({"archive_id": archive_id, "url": url})


@app.route("/api/archive/<archive_id>/status", methods=["GET"])
def api_archive_status(archive_id):
    """SSE stream of crawl progress."""
    archiver = archivers.get(archive_id)

    def generate():
        last_payload = None
        while True:
            if archiver is None:
                meta = load_archive_meta(archive_id)
                status = meta["status"] if meta else "unknown"
                yield f"data: {__import__('json').dumps({'archive_id': archive_id, 'status': status, 'message': 'No active job'})}\n\n"
                break

            payload = archiver.progress.copy()
            if payload != last_payload:
                yield f"data: {__import__('json').dumps(payload)}\n\n"
                last_payload = payload

            if archiver.done:
                break
            time.sleep(0.3)

    return Response(generate(), mimetype="text/event-stream")


@app.route("/api/archive/<archive_id>/stop", methods=["POST"])
def api_stop_archive(archive_id):
    """Stop a running archive job."""
    archiver = archivers.get(archive_id)
    if archiver is None:
        return jsonify({"error": "No active archive job"}), 404
    if archiver.done:
        return jsonify({"error": "Archive job is already finished"}), 409
    archiver.stop()
    return jsonify({"stopped": True, "archive_id": archive_id})


@app.route("/api/archive/<archive_id>/recrawl", methods=["POST"])
def api_recrawl_archive(archive_id):
    """Re-crawl an existing archive (creates a new version)."""
    meta = load_archive_meta(archive_id)
    if meta is None:
        return jsonify({"error": "Archive not found"}), 404

    url = meta.get("url", "")
    if not url:
        return jsonify({"error": "Original URL not found in metadata"}), 400

    settings = meta.get("settings", {})
    data = request.get_json(silent=True) or {}
    max_depth = data.get("max_depth", settings.get("max_depth", 2))
    max_pages = data.get("max_pages", settings.get("max_pages", 50))
    max_assets = data.get("max_assets", settings.get("max_assets", 200))
    exclude_patterns = data.get("exclude_patterns", settings.get("exclude_patterns", []))
    file_types = data.get("file_types", settings.get("file_types", "all"))
    concurrency = data.get("concurrency", settings.get("concurrency", 4))

    if max_pages == -1:
        max_pages = None
    if max_assets == -1:
        max_assets = None

    # New archive ID for the recrawl
    new_id = str(uuid.uuid4())[:8]
    archiver = Archiver(
        archive_id=new_id,
        start_url=url,
        max_depth=max_depth,
        max_pages=max_pages,
        max_assets=max_assets,
        exclude_patterns=exclude_patterns,
        file_types=file_types,
        concurrency=concurrency,
    )

    with _archivers_lock:
        archivers[new_id] = archiver

    def runner():
        try:
            archiver.run()
        except Exception as exc:
            archiver._emit(status="error", message=str(exc))
            set_archive_status(new_id, "error")

    thread = threading.Thread(target=runner, daemon=True)
    thread.start()

    return jsonify({"archive_id": new_id, "url": url, "recrawl_of": archive_id})


@app.route("/api/archive/<archive_id>", methods=["DELETE"])
def api_delete_archive(archive_id):
    """Delete an archive from disk."""
    path = get_archive_path(archive_id)
    if os.path.isdir(path):
        import shutil
        shutil.rmtree(path)
    delete_archive_meta(archive_id)
    with _archivers_lock:
        archivers.pop(archive_id, None)
    return jsonify({"deleted": True})


@app.route("/api/settings", methods=["GET"])
def api_get_settings():
    """Return current user settings."""
    return jsonify(load_settings())


@app.route("/api/settings", methods=["POST"])
def api_save_settings():
    """Save user settings."""
    data = request.get_json(silent=True) or {}
    current = load_settings()
    current.update(data)
    save_settings(current)
    return jsonify(current)


@app.route("/browse/<archive_id>/", defaults={"file_path": ""})
@app.route("/browse/<archive_id>/<path:file_path>")
def browse_archive(archive_id, file_path):
    """Serve archived files."""
    archive_path = get_archive_path(archive_id)
    if not os.path.isdir(archive_path):
        return "Archive not found", 404

    if not file_path:
        file_path = "index.html"

    full_path = os.path.join(archive_path, file_path)
    if os.path.isdir(full_path):
        file_path = file_path.rstrip("/") + "/index.html"

    real_path = os.path.join(archive_path, file_path)
    if not os.path.isfile(real_path):
        fallback = os.path.join(archive_path, "index.html")
        if os.path.isfile(fallback):
            return send_from_directory(archive_path, "index.html")
        return "File not found", 404

    mime_type, _ = mimetypes.guess_type(real_path)
    return send_from_directory(archive_path, file_path, mimetype=mime_type)


# ── startup ──────────────────────────────────────────────────────────

if __name__ == "__main__":
    os.makedirs(ARCHIVE_DIR, exist_ok=True)
    # Ensure settings.json exists
    if not os.path.exists(os.path.join(os.path.dirname(os.path.abspath(__file__)), "settings.json")):
        save_settings(load_settings())
    app.run(host="127.0.0.1", port=5000, debug=True, threaded=True)
