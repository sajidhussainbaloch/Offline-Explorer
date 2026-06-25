# Offline Explorer 🌐

A **professional offline website archiver** — paste a URL, download the entire site (pages, CSS, JS, images, fonts), and browse it completely offline through a modern web dashboard.

> Built with Python + Flask. Parallel crawling, retry logic, persistent metadata, and a clean UI.

---

## Features

- ⚡ **Parallel crawling** — downloads 4 pages at once (configurable up to 8 workers)
- 🔄 **Auto-retry** — failed downloads retried 3 times with exponential backoff
- 📦 **Persistent metadata** — each archive stores full stats, page list, asset breakdown, and error log in `archive.json`
- 🚫 **Exclude patterns** — skip URLs containing `/logout`, `?print=`, etc.
- 🎯 **File type filtering** — download Everything, HTML+CSS+Images, or HTML only
- 🛑 **Stop anytime** — graceful stop preserves everything downloaded so far
- 🔁 **Re-crawl** — archive the same URL again with different settings
- ⚙️ **User settings** — defaults persist across restarts in `settings.json`
- 📱 **Responsive UI** — works on desktop and mobile
- 🌙 **Clean minimal design** — not AI-generated, handcrafted CSS

---

## Quick Start

### Prerequisites
- Python 3.10+

### 1. Install

```bash
git clone https://github.com/sajidhussainbaloch/Offline-Explorer.git
cd Offline-Explorer
pip install -r requirements.txt
```

### 2. Run

```bash
python app.py
```

### 3. Open

Navigate to **[http://127.0.0.1:5000](http://127.0.0.1:5000)**

Paste a URL and click **Archive**.

---

## Screenshots

![Dashboard](screenshots/Screenshot%202026-06-25%20164320.png)
*Dashboard — create a new archive with custom options*

![Archives & Progress](screenshots/Screenshot%202026-06-25%20164539.png)
*Active crawl progress and archive list with details*

---

## Usage Guide

### Basic Archive
1. Enter a website URL (e.g. `https://example.com`)
2. Click **Archive**
3. Watch live progress — pages, assets, speed, ETA
4. Click **Browse** on the completed archive card

### Advanced Options
Click **Advanced options** to configure:
| Setting | Description |
|---------|-------------|
| **Max Depth** | How deep to follow links (0 = current page only) |
| **Max Pages** | Maximum pages to download (check "Whole website" for unlimited) |
| **Max Assets** | Maximum images/CSS/JS/fonts to download |
| **File Types** | `All files`, `HTML + CSS + Images`, or `HTML only` |
| **Exclude patterns** | Comma-separated URL fragments to skip (e.g. `/logout, /cart, ?print=`) |

### Managing Archives
- **Browse** — open the offline copy in a new tab
- **Details** — view page list, asset breakdown, errors
- **Re-crawl** — archive the same URL again with new settings
- **Delete** — remove the archive from disk

### Settings (⚙️)
Click the gear icon to set global defaults for depth, pages, assets, concurrency, and exclude patterns. These persist in `settings.json`.

---

## API Reference

| Method | Path | Description |
|--------|------|-------------|
| `POST` | `/api/archive` | Start a new archive job |
| `GET` | `/api/archive/<id>/status` | SSE progress stream |
| `GET` | `/api/archive/<id>` | Full archive detail (pages, assets, errors) |
| `GET` | `/api/archives` | List all archives |
| `POST` | `/api/archive/<id>/stop` | Stop a running crawl |
| `POST` | `/api/archive/<id>/recrawl` | Re-crawl an existing URL |
| `DELETE` | `/api/archive/<id>` | Delete an archive |
| `GET` | `/api/settings` | Get user settings |
| `POST` | `/api/settings` | Save user settings |
| `GET` | `/browse/<id>/` | Browse archived site |

### Example: Start an archive

```bash
curl -X POST http://127.0.0.1:5000/api/archive \
  -H "Content-Type: application/json" \
  -d '{
    "url": "https://example.com",
    "max_depth": 2,
    "max_pages": 50,
    "max_assets": 200,
    "file_types": "all",
    "exclude_patterns": ["/logout", "/cart"]
  }'
```

### Example: Get archive details

```bash
curl http://127.0.0.1:5000/api/archive/abc12345
```

---

## Project Structure

```
Offline-Explorer/
├── app.py               # Flask server — all API endpoints
├── crawler.py           # Parallel crawler engine
├── metadata.py          # JSON metadata manager (per-archive + global index)
├── config.py            # Configuration constants
├── settings.json        # User settings (auto-created, gitignored)
├── requirements.txt
├── static/
│   ├── index.html       # Dashboard UI
│   ├── style.css        # Minimal, clean design
│   └── app.js           # Frontend logic
├── archives/            # Downloaded archives (gitignored)
│   ├── index.json       # Global registry
│   └── <archive_id>/
│       ├── archive.json # Per-archive metadata
│       └── ...          # Downloaded pages & assets
├── .gitignore
└── README.md
```

---

## Configuration

Edit `config.py` to change:
- `DEFAULT_MAX_DEPTH` — default crawl depth (2)
- `DEFAULT_MAX_PAGES` — default page limit (50)
- `DEFAULT_MAX_ASSETS` — default asset limit (200)
- `DEFAULT_REQUEST_TIMEOUT` — HTTP timeout in seconds (20)
- `USER_AGENT` — browser user agent string

User preferences are stored in `settings.json` (auto-created) and editable via the Settings modal in the UI.

---

## Limitations

- **JavaScript rendering** is not captured. Only the raw HTML returned by the initial request is saved. For SPAs, consider a headless browser wrapper.
- **External cross-origin assets** are not downloaded (same-origin only by default).
- **Very large sites** (100K+ pages) may fill your disk. Use the Stop button or set a page limit.
- The crawl respects `max_depth` — it won't follow links beyond the configured depth.

---

## License

MIT

---

## Author

**Sajid Hussain**  
[GitHub](https://github.com/sajidhussainbaloch/Offline-Explorer)
