import hashlib
import mimetypes
import os
import queue
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from urllib.parse import urldefrag, urljoin, urlparse

import requests
from bs4 import BeautifulSoup

from config import (
    ARCHIVE_DIR,
    DEFAULT_MAX_ASSETS,
    DEFAULT_MAX_DEPTH,
    DEFAULT_MAX_PAGES,
    DEFAULT_REQUEST_TIMEOUT,
    USER_AGENT,
)
from metadata import (
    add_to_index,
    append_archive_error,
    append_archive_page,
    delete_archive_meta,
    load_archive_meta,
    mark_archive_started,
    record_asset,
    save_archive_meta,
    set_archive_status,
    update_archive_stats,
)


class Archiver:
    """Parallel website archiver with retry, exclude patterns, and metadata."""

    PAGE_TAGS = [("a", "href")]
    ASSET_TAGS = [
        ("link", "href"),
        ("script", "src"),
        ("img", "src"),
        ("source", "src"),
        ("video", "src"),
        ("audio", "src"),
        ("embed", "src"),
        ("iframe", "src"),
        ("object", "data"),
        ("img", "srcset"),
    ]

    def __init__(
        self,
        archive_id,
        start_url,
        max_depth=DEFAULT_MAX_DEPTH,
        max_pages=DEFAULT_MAX_PAGES,
        max_assets=DEFAULT_MAX_ASSETS,
        exclude_patterns=None,
        file_types=None,
        concurrency=4,
    ):
        self.archive_id = archive_id
        self.start_url = start_url
        self.max_depth = max_depth
        self.max_pages = max_pages
        self.max_assets = max_assets
        self.exclude_patterns = exclude_patterns or []
        self.file_types = file_types or "all"  # "html_only", "html_css_images", "all"
        self.concurrency = concurrency or 4

        self.archive_path = os.path.join(ARCHIVE_DIR, archive_id)
        self.domain = urlparse(start_url).netloc.lower()
        self.base_prefix = f"/browse/{archive_id}/"

        self.session = requests.Session()
        self.session.headers.update({"User-Agent": USER_AGENT})

        # Thread-safe state
        self._lock = threading.RLock()
        self._stop_event = threading.Event()

        # Page tracking
        self._page_queue = queue.Queue()
        self._pages_found = set()
        self._pages_done = set()
        self._pages_queued = 0
        self._pages_downloaded = 0

        # Asset tracking
        self._assets_found = set()
        self._asset_paths = {}
        self._assets_downloaded = 0

        # ETA / speed tracking
        self._start_time = None
        self._page_times = []  # last N download durations

        self.progress = {
            "archive_id": archive_id,
            "status": "starting",
            "pages_found": 0,
            "pages_downloaded": 0,
            "assets_found": 0,
            "assets_downloaded": 0,
            "current_url": "",
            "current_depth": 0,
            "depth_limit": max_depth if max_depth is not None else "∞",
            "eta_seconds": None,
            "speed_pages_per_min": None,
            "errors_so_far": 0,
            "message": "",
        }

    # ── public API ──────────────────────────────────────────────────

    def stop(self):
        self._stop_event.set()
        self._emit(status="stopping", message="Stopping…")

    @property
    def done(self):
        return self.progress["status"] in ("complete", "error", "stopped")

    def run(self):
        os.makedirs(self.archive_path, exist_ok=True)
        self._start_time = time.time()

        # Initialize metadata
        settings = {
            "max_depth": self.max_depth,
            "max_pages": self.max_pages,
            "max_assets": self.max_assets,
            "exclude_patterns": self.exclude_patterns,
            "file_types": self.file_types,
            "concurrency": self.concurrency,
        }
        save_archive_meta(self.archive_id, {
            "id": self.archive_id,
            "url": self.start_url,
            "domain": self.domain,
            "status": "running",
            "created_at": self._start_time,
            "crawl_duration_sec": None,
            "settings": settings,
            "stats": {"pages_found": 0, "pages_downloaded": 0, "assets_found": 0, "assets_downloaded": 0, "size_bytes": 0, "errors": 0},
            "errors": [],
            "pages": [],
            "assets_by_type": {},
        })
        # Ensure index entry exists
        add_to_index(self.archive_id, self.start_url)
        mark_archive_started(self.archive_id)

        self._emit(status="running", current_url=self.start_url)

        # Seed the queue
        self._queue_page(self.start_url, 0)

        workers = min(self.concurrency, 8)  # cap at 8
        with ThreadPoolExecutor(max_workers=workers) as executor:
            futures = set()
            while not self._stop_event.is_set():
                # Submit new workers while queue has items
                while len(futures) < workers * 2:  # keep pipeline full
                    try:
                        url, depth = self._page_queue.get_nowait()
                    except queue.Empty:
                        break
                    future = executor.submit(self._process_page, url, depth)
                    futures.add(future)

                if not futures:
                    break  # no work and nothing in flight

                # Wait for at least one to complete
                done, futures = self._wait_for_any(futures, timeout=0.3)

                if self.max_pages is not None and self._pages_downloaded >= self.max_pages:
                    break

            # Cancel remaining
            for f in futures:
                f.cancel()

        self._save_final_metadata()

        if self._stop_event.is_set():
            self._emit(status="stopped", message="Archive stopped by user")
            set_archive_status(self.archive_id, "stopped")
        elif self.progress["status"] != "error":
            self._emit(status="complete", message="Archive complete")
            set_archive_status(self.archive_id, "complete")

    # ── internal helpers ────────────────────────────────────────────

    def _wait_for_any(self, futures, timeout=0.3):
        """Wait for any future to complete and return (done, remaining)."""
        done = set()
        remaining = set()
        try:
            for f in as_completed(futures, timeout=timeout):
                done.add(f)
        except TimeoutError:
            pass
        remaining = futures - done
        return done, remaining

    def _emit(self, **kwargs):
        with self._lock:
            self.progress.update(kwargs)

    def _now(self):
        return time.time()

    def _update_speed_eta(self):
        """Recalculate speed and ETA based on recent download times."""
        with self._lock:
            if not self._page_times:
                return
            # Sliding window of last 10 pages
            recent = self._page_times[-10:]
            avg_time = sum(recent) / len(recent)
            speed = 60.0 / avg_time if avg_time > 0 else 0
            remaining = (self.progress["pages_found"] or 1) - self._pages_downloaded
            eta = remaining * avg_time if remaining > 0 else 0
            self.progress["speed_pages_per_min"] = round(speed, 1)
            self.progress["eta_seconds"] = round(eta)

    def _should_exclude(self, url):
        """Check if a URL matches any exclude pattern."""
        for pattern in self.exclude_patterns:
            if pattern in url:
                return True
        return False

    def _should_download_asset(self, content_type, ext):
        """Check if this asset type should be downloaded based on file_types setting."""
        if self.file_types == "all":
            return True
        ct = (content_type or "").lower()
        ext = ext.lower()
        if self.file_types == "html_only":
            return False  # no assets at all
        if self.file_types == "html_css_images":
            if "image" in ct:
                return True
            if "css" in ct:
                return True
            if ext in (".jpg", ".jpeg", ".png", ".gif", ".webp", ".svg", ".ico"):
                return True
            if ext in (".css",):
                return True
            return False
        return True

    # ── URL helpers ─────────────────────────────────────────────────

    def _normalize_url(self, url, base_url):
        url = urljoin(base_url, url)
        url, _ = urldefrag(url)
        return url

    def _is_internal(self, url):
        parsed = urlparse(url)
        if parsed.scheme not in ("http", "https", ""):
            return False
        target = parsed.netloc.lower()
        return target == self.domain or target == ""

    def _page_local_path(self, url):
        path = self._url_to_local_path(url)
        if not os.path.splitext(path)[1]:
            path += ".html"
        return path

    def _url_to_local_path(self, url):
        parsed = urlparse(url)
        path = parsed.path.lstrip("/")
        if not path:
            path = "index.html"
        elif path.endswith("/"):
            path = path.rstrip("/") + "/index.html"
        segments = []
        for seg in path.split("/"):
            seg = re.sub(r'[\\<>:"|?*]', "_", seg)
            seg = seg.replace("..", "_")
            if not seg:
                seg = "_"
            segments.append(seg)
        path = "/".join(segments)
        if parsed.query:
            qhash = hashlib.md5(parsed.query.encode("utf-8")).hexdigest()[:8]
            base, ext = os.path.splitext(path)
            ext = ext or ".html"
            path = f"{base}_q{qhash}{ext}"
        return path

    def _full_local_path(self, rel):
        return os.path.join(self.archive_path, *rel.split("/"))

    def _save_file(self, rel_path, content, binary=True):
        full = self._full_local_path(rel_path)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        mode = "wb" if binary else "w"
        with open(full, mode, encoding=None if binary else "utf-8") as f:
            f.write(content)
        return rel_path

    def _rewrite_url(self, local_path):
        return self.base_prefix + local_path.replace("\\", "/")

    # ── fetching with retry ─────────────────────────────────────────

    def _fetch(self, url, stream=False):
        if self._stop_event.is_set():
            return None
        max_retries = 3
        delays = [1, 4, 9]
        for attempt in range(max_retries):
            try:
                resp = self.session.get(url, timeout=DEFAULT_REQUEST_TIMEOUT, stream=stream)
                resp.raise_for_status()
                return resp
            except requests.exceptions.Timeout:
                reason = f"Timeout (attempt {attempt + 1}/{max_retries})"
            except requests.exceptions.ConnectionError:
                reason = f"Connection error (attempt {attempt + 1}/{max_retries})"
            except requests.exceptions.HTTPError as e:
                code = e.response.status_code if e.response is not None else "?"
                reason = f"HTTP {code} (attempt {attempt + 1}/{max_retries})"
                if code in (403, 404, 410):
                    # Don't retry these
                    with self._lock:
                        self._emit(errors_so_far=self.progress["errors_so_far"] + 1)
                    append_archive_error(self.archive_id, url, reason)
                    return None
            except Exception as exc:
                reason = f"{exc} (attempt {attempt + 1}/{max_retries})"

            if attempt < max_retries - 1:
                time.sleep(delays[attempt])
            else:
                with self._lock:
                    self._emit(errors_so_far=self.progress["errors_so_far"] + 1)
                append_archive_error(self.archive_id, url, reason)
        return None

    # ── page queue ──────────────────────────────────────────────────

    def _queue_page(self, url, depth):
        if url in self._pages_found:
            return
        if self._should_exclude(url):
            return
        if self.max_pages is not None and len(self._pages_found) >= self.max_pages:
            return
        if depth > self.max_depth:
            return
        self._pages_found.add(url)
        self._page_queue.put((url, depth))
        with self._lock:
            self._pages_queued += 1
            self._emit(pages_found=len(self._pages_found))
            update_archive_stats(self.archive_id, pages_found=len(self._pages_found))

    # ── asset downloading ───────────────────────────────────────────

    def _download_asset(self, url):
        url, _ = urldefrag(url)
        with self._lock:
            if url in self._asset_paths:
                return self._asset_paths[url]
            if self.max_assets is not None and len(self._assets_found) >= self.max_assets:
                return None

        self._emit(current_url=url)
        resp = self._fetch(url)
        if resp is None:
            with self._lock:
                self._assets_found.add(url)
            return None

        local_path = self._url_to_local_path(url)
        content_type = (resp.headers.get("content-type") or "").split(";")[0].lower()
        guessed = mimetypes.guess_extension(content_type)
        base, ext = os.path.splitext(local_path)
        if guessed and not ext:
            local_path = base + guessed
        elif content_type == "text/css" and ext != ".css":
            local_path = base + ".css"

        # Check file type filter
        ext = os.path.splitext(local_path)[1]
        if not self._should_download_asset(content_type, ext):
            return None

        with self._lock:
            self._assets_found.add(url)
            self._asset_paths[url] = local_path
            update_archive_stats(self.archive_id, assets_found=len(self._assets_found))

        if content_type == "text/css" or local_path.endswith(".css"):
            css_text = resp.text
            css_text = self._rewrite_css(css_text, url)
            self._save_file(local_path, css_text, binary=False)
        else:
            self._save_file(local_path, resp.content, binary=True)

        with self._lock:
            self._assets_downloaded += 1
            self._emit(assets_downloaded=self._assets_downloaded)

        record_asset(self.archive_id, url, local_path, content_type)
        return local_path

    # ── CSS rewriting ───────────────────────────────────────────────

    def _rewrite_css(self, css_text, base_url):
        def repl(m):
            raw = m.group(1).strip('"\' ')
            full = self._normalize_url(raw, base_url)
            if not self._is_internal(full):
                return m.group(0)
            ap = self._download_asset(full)
            if not ap:
                return m.group(0)
            return f'url("{self._rewrite_url(ap)}")'

        return re.sub(r"url\(\s*([^)]+)\s*\)", repl, css_text)

    # ── page processing ─────────────────────────────────────────────

    def _process_page(self, url, depth):
        if self._stop_event.is_set():
            return
        with self._lock:
            if url in self._pages_done:
                return
            self._pages_done.add(url)

        t0 = self._now()
        self._emit(current_url=url, current_depth=depth)

        resp = self._fetch(url)
        if resp is None:
            return

        content_type = (resp.headers.get("content-type") or "").split(";")[0].lower()
        if "html" not in content_type:
            self._download_asset(url)
            return

        html = resp.text
        if not html:
            return

        soup = BeautifulSoup(html, "html.parser")
        base_url = url
        base_tag = soup.find("base", href=True)
        if base_tag:
            base_url = self._normalize_url(base_tag["href"], url)

        local_path = self._page_local_path(url)

        # Rewrite page links
        for tag_name, attr_name in self.PAGE_TAGS:
            for tag in soup.find_all(tag_name):
                value = tag.get(attr_name)
                if not value or value.startswith(("#", "javascript:", "mailto:", "tel:")):
                    continue
                full = self._normalize_url(value, base_url)
                if not self._is_internal(full):
                    continue
                self._queue_page(full, depth + 1)
                tag[attr_name] = self._rewrite_url(self._page_local_path(full))

        # Rewrite asset references
        for tag_name, attr_name in self.ASSET_TAGS:
            for tag in soup.find_all(tag_name):
                value = tag.get(attr_name)
                if not value:
                    continue
                if attr_name == "srcset":
                    tag[attr_name] = self._rewrite_srcset(value, base_url)
                    continue
                full = self._normalize_url(value, base_url)
                if not self._is_internal(full):
                    continue
                ap = self._download_asset(full)
                if ap:
                    tag[attr_name] = self._rewrite_url(ap)

        # Rewrite inline CSS
        for style in soup.find_all("style"):
            if style.string:
                style.string = self._rewrite_css(style.string, base_url)
        for tag in soup.find_all(style=True):
            tag["style"] = self._rewrite_css(tag["style"], base_url)

        self._save_file(local_path, str(soup), binary=False)

        # Track timing and update stats
        elapsed = self._now() - t0
        with self._lock:
            self._pages_downloaded += 1
            self._page_times.append(elapsed)
            self._emit(pages_downloaded=self._pages_downloaded)

        # Persist metadata
        page_size = os.path.getsize(self._full_local_path(local_path))
        append_archive_page(self.archive_id, url, local_path, page_size)

        # Update disk size periodically (every 10 pages)
        if self._pages_downloaded % 10 == 0:
            total = self._dir_size()
            update_archive_stats(self.archive_id, size_bytes=total)

        self._update_speed_eta()

    def _rewrite_srcset(self, srcset, base_url):
        parts = []
        for entry in srcset.split(","):
            entry = entry.strip()
            if not entry:
                continue
            pieces = entry.split()
            url = pieces[0]
            desc = " ".join(pieces[1:])
            full = self._normalize_url(url, base_url)
            if self._is_internal(full):
                ap = self._download_asset(full)
                if ap:
                    url = self._rewrite_url(ap)
            parts.append(f"{url} {desc}" if desc else url)
        return ", ".join(parts)

    # ── finalisation ────────────────────────────────────────────────

    def _save_final_metadata(self):
        total = self._dir_size()
        update_archive_stats(
            self.archive_id,
            size_bytes=total,
            pages_found=len(self._pages_found),
            assets_found=len(self._assets_found),
        )

    def _dir_size(self):
        total = 0
        if not os.path.isdir(self.archive_path):
            return 0
        for root, _dirs, files in os.walk(self.archive_path):
            for name in files:
                if name == "archive.json":
                    continue
                fp = os.path.join(root, name)
                try:
                    total += os.path.getsize(fp)
                except OSError:
                    pass
        return total


# ── backward-compatible alias ───────────────────────────────────────
Archiver_v1 = Archiver
