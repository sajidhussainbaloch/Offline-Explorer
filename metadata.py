import json
import os
import time
from pathlib import Path

from config import ARCHIVE_DIR

INDEX_FILE = "index.json"
ARCHIVE_META_FILE = "archive.json"


# ── helpers ──────────────────────────────────────────────────────────

def _archive_meta_path(archive_id):
    return os.path.join(ARCHIVE_DIR, archive_id, ARCHIVE_META_FILE)


def _index_path():
    return os.path.join(ARCHIVE_DIR, INDEX_FILE)


def _ensure_dir(path):
    Path(os.path.dirname(path)).mkdir(parents=True, exist_ok=True)


# ── index operations (fast global registry) ──────────────────────────

def load_index():
    """Return the global index dict.  Creates an empty one if missing."""
    path = _index_path()
    if not os.path.isfile(path):
        return {"archives": []}
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except (json.JSONDecodeError, OSError):
        return {"archives": []}


def save_index(index):
    """Persist the global index."""
    path = _index_path()
    _ensure_dir(path)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(index, f, indent=2, ensure_ascii=False)


def add_to_index(archive_id, url):
    """Insert a new entry into the global index."""
    idx = load_index()
    # Remove stale entry if present
    idx["archives"] = [e for e in idx["archives"] if e["id"] != archive_id]
    idx["archives"].append({
        "id": archive_id,
        "url": url,
        "domain": __import__("urllib.parse", fromlist=["urlparse"]).urlparse(url).netloc,
        "created_at": time.time(),
        "status": "starting",
    })
    save_index(idx)


def update_index(archive_id, **fields):
    """Update fields of an existing index entry."""
    idx = load_index()
    for entry in idx["archives"]:
        if entry["id"] == archive_id:
            entry.update(fields)
            break
    save_index(idx)


def remove_from_index(archive_id):
    """Delete an entry from the global index."""
    idx = load_index()
    idx["archives"] = [e for e in idx["archives"] if e["id"] != archive_id]
    save_index(idx)


def list_archives():
    """Return all index entries with size computed on the fly.
    Falls back to scanning disk for any archives not in the index."""
    idx = load_index()
    indexed_ids = {e["id"] for e in idx["archives"]}

    # Scan disk for archives not in the index
    if os.path.isdir(ARCHIVE_DIR):
        for name in os.listdir(ARCHIVE_DIR):
            archive_path = os.path.join(ARCHIVE_DIR, name)
            if os.path.isdir(archive_path) and name not in indexed_ids:
                # Attempt to load archive.json for metadata
                meta = load_archive_meta(name)
                if meta:
                    url = meta.get("url", "unknown")
                    domain = meta.get("domain", name)
                    status = meta.get("status", "complete")
                else:
                    url = "unknown"
                    domain = name
                    status = "complete"
                idx["archives"].append({
                    "id": name,
                    "url": url,
                    "domain": domain,
                    "created_at": os.path.getmtime(archive_path),
                    "status": status,
                })

    for entry in idx["archives"]:
        path = os.path.join(ARCHIVE_DIR, entry["id"])
        entry["size"] = _dir_size(path)
    return idx["archives"]


# ── per-archive metadata ─────────────────────────────────────────────

def load_archive_meta(archive_id):
    """Return the full metadata dict for a single archive, or None."""
    path = _archive_meta_path(archive_id)
    if not os.path.isfile(path):
        return None
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except (json.JSONDecodeError, OSError):
        return None


def save_archive_meta(archive_id, meta):
    """Write the full metadata dict for an archive."""
    path = _archive_meta_path(archive_id)
    _ensure_dir(path)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(meta, f, indent=2, ensure_ascii=False)


def create_archive_meta(archive_id, url, settings):
    """Create a fresh metadata dict and persist it."""
    domain = __import__("urllib.parse", fromlist=["urlparse"]).urlparse(url).netloc
    meta = {
        "id": archive_id,
        "url": url,
        "domain": domain,
        "status": "starting",
        "created_at": time.time(),
        "crawl_duration_sec": None,
        "settings": settings,
        "stats": {
            "pages_found": 0,
            "pages_downloaded": 0,
            "assets_found": 0,
            "assets_downloaded": 0,
            "size_bytes": 0,
            "errors": 0,
        },
        "errors": [],
        "pages": [],
        "assets_by_type": {},
    }
    save_archive_meta(archive_id, meta)
    add_to_index(archive_id, url)
    return meta


def update_archive_stats(archive_id, **stat_fields):
    """Merge fields into the stats dict of an archive."""
    meta = load_archive_meta(archive_id)
    if meta is None:
        return
    meta["stats"].update(stat_fields)
    # Refresh size from disk
    meta["stats"]["size_bytes"] = _dir_size(os.path.join(ARCHIVE_DIR, archive_id))
    save_archive_meta(archive_id, meta)
    update_index(archive_id, size=meta["stats"]["size_bytes"])


def append_archive_error(archive_id, url, reason):
    """Log a crawl error."""
    meta = load_archive_meta(archive_id)
    if meta is None:
        return
    meta["errors"].append({
        "url": url,
        "reason": reason,
        "time": time.time(),
    })
    meta["stats"]["errors"] = len(meta["errors"])
    save_archive_meta(archive_id, meta)


def append_archive_page(archive_id, url, local_path, size, status="ok"):
    """Record a downloaded page."""
    meta = load_archive_meta(archive_id)
    if meta is None:
        return
    meta["pages"].append({
        "url": url,
        "local_path": local_path,
        "size": size,
        "status": status,
    })
    meta["stats"]["pages_downloaded"] = len([p for p in meta["pages"] if p["status"] == "ok"])
    save_archive_meta(archive_id, meta)


def set_archive_status(archive_id, status):
    """Update the overall status of an archive."""
    meta = load_archive_meta(archive_id)
    if meta is None:
        return
    meta["status"] = status
    if status in ("complete", "error", "stopped"):
        meta["crawl_duration_sec"] = time.time() - meta.get("_started_at", time.time())
    save_archive_meta(archive_id, meta)
    update_index(archive_id, status=status)


def mark_archive_started(archive_id):
    """Record the crawl start time."""
    meta = load_archive_meta(archive_id)
    if meta is None:
        return
    meta["_started_at"] = time.time()
    save_archive_meta(archive_id, meta)


def record_asset(archive_id, url, local_path, content_type):
    """Track a downloaded asset by type."""
    meta = load_archive_meta(archive_id)
    if meta is None:
        return
    # Classify
    ct = (content_type or "").lower()
    if "image" in ct:
        cat = "images"
    elif "css" in ct:
        cat = "css"
    elif "javascript" in ct or "ecmascript" in ct:
        cat = "js"
    elif "font" in ct or "woff" in ct or "otf" in ct:
        cat = "fonts"
    elif "pdf" in ct:
        cat = "pdfs"
    else:
        # Guess from extension
        ext = os.path.splitext(local_path)[1].lower()
        if ext in (".jpg", ".jpeg", ".png", ".gif", ".webp", ".svg", ".ico"):
            cat = "images"
        elif ext in (".css",):
            cat = "css"
        elif ext in (".js",):
            cat = "js"
        elif ext in (".woff", ".woff2", ".ttf", ".otf", ".eot"):
            cat = "fonts"
        elif ext in (".pdf",):
            cat = "pdfs"
        else:
            cat = "other"
    meta["assets_by_type"][cat] = meta["assets_by_type"].get(cat, 0) + 1
    meta["stats"]["assets_downloaded"] = sum(meta["assets_by_type"].values())
    save_archive_meta(archive_id, meta)


def delete_archive_meta(archive_id):
    """Remove metadata for a deleted archive."""
    path = _archive_meta_path(archive_id)
    if os.path.isfile(path):
        os.remove(path)
    remove_from_index(archive_id)


# ── internal ──────────────────────────────────────────────────────────

def _dir_size(path):
    total = 0
    if not os.path.isdir(path):
        return total
    for root, _dirs, files in os.walk(path):
        for name in files:
            if name == ARCHIVE_META_FILE:
                continue  # don't count metadata in size
            fp = os.path.join(root, name)
            try:
                total += os.path.getsize(fp)
            except OSError:
                pass
    return total
