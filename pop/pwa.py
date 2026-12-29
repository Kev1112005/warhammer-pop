"""Offline-first PWA assets, Sync & Backup modal, and print triggers.

Python 3 standard library only — strictly deterministic, zero timestamps,
zero external URLs.
"""

from __future__ import annotations

import hashlib
import html
import json
from pathlib import Path

PWA_ICON_SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 512 512">\n'
    '  <rect width="512" height="512" rx="96" fill="#121418"/>\n'
    '  <rect x="28" y="28" width="456" height="456" rx="74" fill="none" '
    'stroke="#cfa65a" stroke-opacity="0.24" stroke-width="6"/>\n'
    '  <circle cx="256" cy="256" r="158" fill="none" '
    'stroke="#cfa65a" stroke-opacity="0.22" stroke-width="5"/>\n'
    '  <path d="M256 146l24 86 86 24-86 24-24 86-24-86-86-24 86-24z" '
    'transform="rotate(45 256 256)" fill="#8c6d38" fill-opacity="0.58"/>\n'
    '  <path d="M256 76l54 126 126 54-126 54-54 126-54-126-126-54 126-54z" '
    'fill="#cfa65a"/>\n'
    '  <circle cx="256" cy="256" r="28" fill="#121418"/>\n'
    '  <circle cx="256" cy="256" r="14" fill="#f0cb7e"/>\n'
    "</svg>\n"
)

PRECACHE_EXTENSIONS = frozenset({
    ".html",
    ".css",
    ".js",
    ".webmanifest",
    ".svg",
    ".ics",
    ".jpg",
    ".jpeg",
    ".png",
    ".webp",
})


def build_manifest() -> str:
    """Return pretty-printed deterministic JSON for docs/manifest.webmanifest."""
    manifest = {
        "name": "Warhammer Pile of Potential",
        "short_name": "Warhammer PoP",
        "description": "Personal Warhammer miniature archive, Hobby Bench, and build plans.",
        "start_url": "./index.html",
        "scope": "./",
        "display": "standalone",
        "background_color": "#121418",
        "theme_color": "#121418",
        "icons": [
            {
                "src": "assets/icon.svg",
                "sizes": "any",
                "type": "image/svg+xml",
                "purpose": "any maskable",
            }
        ],
    }
    return json.dumps(manifest, indent=2) + "\n"


def compute_cache_version(file_map: dict[str, bytes]) -> str:
    """Compute a deterministic 12-char hex SHA-256 hash over sorted (path, bytes)."""
    h = hashlib.sha256()
    normalized: list[tuple[str, bytes]] = []
    for rel_path, content in file_map.items():
        norm = str(rel_path).replace("\\", "/")
        raw = content.encode("utf-8") if isinstance(content, str) else bytes(content)
        normalized.append((norm, raw))
    normalized.sort(key=lambda item: item[0])
    for norm, raw in normalized:
        h.update(norm.encode("utf-8"))
        h.update(b"\0")
        h.update(str(len(raw)).encode("ascii"))
        h.update(b"\0")
        h.update(raw)
        h.update(b"\n")
    return h.hexdigest()[:12]


def _normalize_precache_url(path: str) -> str:
    clean = str(path).replace("\\", "/").lstrip("/")
    while clean.startswith("./"):
        clean = clean[2:]
    return "./" + clean


def build_service_worker(precache_paths: list[str], cache_version: str) -> str:
    """Generate Safari 15.6-safe offline-first docs/sw.js."""
    sorted_urls = sorted({_normalize_precache_url(p) for p in precache_paths if p})
    cache_name = f"warhammer-pop-{cache_version}"
    precache_json = json.dumps(sorted_urls, indent=2)
    return (
        "/* Warhammer Pile of Potential — Offline Service Worker.\n"
        "   Generated automatically by pop/pwa.py; do not hand-edit. */\n"
        "(function () {\n"
        '  "use strict";\n\n'
        '  var CACHE_PREFIX = "warhammer-pop-";\n'
        f"  var CACHE_NAME = {json.dumps(cache_name)};\n"
        f"  var PRECACHE = {precache_json};\n\n"
        '  self.addEventListener("install", function (event) {\n'
        "    event.waitUntil(\n"
        "      caches.open(CACHE_NAME).then(function (cache) {\n"
        "        return cache.addAll(PRECACHE);\n"
        "      }).then(function () {\n"
        "        return self.skipWaiting();\n"
        "      })\n"
        "    );\n"
        "  });\n\n"
        '  self.addEventListener("activate", function (event) {\n'
        "    event.waitUntil(\n"
        "      caches.keys().then(function (keys) {\n"
        "        return Promise.all(\n"
        "          keys.filter(function (key) {\n"
        "            return key.indexOf(CACHE_PREFIX) === 0 && key !== CACHE_NAME;\n"
        "          }).map(function (key) {\n"
        "            return caches.delete(key);\n"
        "          })\n"
        "        );\n"
        "      }).then(function () {\n"
        "        return self.clients.claim();\n"
        "      })\n"
        "    );\n"
        "  });\n\n"
        '  self.addEventListener("fetch", function (event) {\n'
        "    var req = event.request;\n"
        '    if (!req || req.method !== "GET") return;\n'
        "    var url;\n"
        "    try {\n"
        "      url = new URL(req.url);\n"
        "    } catch (e) {\n"
        "      return;\n"
        "    }\n"
        "    if (url.origin !== self.location.origin) return;\n\n"
        '    var accept = req.headers ? (req.headers.get("accept") || "") : "";\n'
        '    var isNav = req.mode === "navigate" || accept.indexOf("text/html") !== -1;\n\n'
        "    event.respondWith(\n"
        "      caches.open(CACHE_NAME).then(function (cache) {\n"
        "        return cache.match(req, { ignoreSearch: true }).then(function (cached) {\n"
        "          var networkFetch = fetch(req).then(function (response) {\n"
        '            if (response && response.ok && response.type === "basic") {\n'
        "              return cache.put(req, response.clone()).then(function () {\n"
        "                return response;\n"
        "              });\n"
        "            }\n"
        "            return response;\n"
        "          }).catch(function () {\n"
        "            if (cached) return cached;\n"
        "            if (isNav) {\n"
        '              return cache.match("./index.html").then(function (fallback) {\n'
        '                return fallback || new Response("Offline", {\n'
        "                  status: 503,\n"
        '                  statusText: "Service Unavailable",\n'
        '                  headers: { "Content-Type": "text/plain; charset=utf-8" }\n'
        "                });\n"
        "              });\n"
        "            }\n"
        '            return new Response("", { status: 504, statusText: "Offline" });\n'
        "          });\n\n"
        "          if (cached) {\n"
        "            if (event.waitUntil) event.waitUntil(networkFetch);\n"
        "            return cached;\n"
        "          }\n"
        "          return networkFetch;\n"
        "        });\n"
        "      })\n"
        "    );\n"
        "  });\n"
        "})();\n"
    )


def write_pwa_files(docs_dir: Path) -> dict:
    """Write icon.svg, manifest.webmanifest, and content-hashed sw.js into docs_dir."""
    docs_path = Path(docs_dir)
    assets_dir = docs_path / "assets"
    assets_dir.mkdir(parents=True, exist_ok=True)

    (assets_dir / "icon.svg").write_text(PWA_ICON_SVG, encoding="utf-8")
    (docs_path / "manifest.webmanifest").write_text(build_manifest(), encoding="utf-8")

    file_map: dict[str, bytes] = {}
    precache_paths: list[str] = []

    for path in sorted(docs_path.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(docs_path)
        if any(part.startswith(".") for part in rel.parts):
            continue
        rel_posix = rel.as_posix()
        if rel_posix == "sw.js":
            continue
        file_map[rel_posix] = path.read_bytes()
        if path.suffix.lower() in PRECACHE_EXTENSIONS:
            precache_paths.append(_normalize_precache_url(rel_posix))

    precache_paths.sort()
    cache_version = compute_cache_version(file_map)
    sw_text = build_service_worker(precache_paths, cache_version)
    (docs_path / "sw.js").write_text(sw_text, encoding="utf-8")

    return {
        "version": cache_version,
        "precache_count": len(precache_paths),
    }


def render_sync_modal() -> str:
    """Render the shared Sync & Backup modal and incoming #pop-sync banner."""
    return (
        '<aside class="sync-import-banner" id="sync-import-banner" role="region" '
        'aria-label="Incoming sync link" hidden>'
        '<div class="sync-banner-inner">'
        '<div class="sync-banner-copy">'
        '<span class="sync-banner-kicker">Portable State Sync</span>'
        '<p class="sync-banner-summary" id="sync-banner-summary">'
        "Sync link detected. Review before merging into this device."
        "</p>"
        "</div>"
        '<div class="sync-banner-actions">'
        '<button type="button" class="bench-primary-btn sync-banner-btn" id="sync-banner-merge">'
        "Import from Sync Link (Merge)"
        "</button>"
        '<button type="button" class="toggle-btn sync-banner-btn" id="sync-banner-dismiss">'
        "Dismiss"
        "</button>"
        "</div>"
        "</div>"
        "</aside>\n"
        '<div class="sync-modal" id="sync-modal" role="dialog" aria-modal="true" '
        'aria-labelledby="sync-modal-title" hidden>'
        '<div class="sync-modal-backdrop" data-sync-close></div>'
        '<div class="sync-modal-dialog" role="document">'
        '<div class="sync-modal-head">'
        "<div>"
        '<div class="picker-kicker">Desk &amp; Convention Sync</div>'
        '<h2 class="sync-modal-title" id="sync-modal-title">Sync &amp; Backup</h2>'
        "</div>"
        '<button type="button" class="toggle-btn sync-close-btn" id="sync-close-btn" '
        'data-sync-close aria-label="Close Sync and Backup">&times;</button>'
        "</div>"
        '<section class="sync-section" aria-label="Saved state on this device">'
        '<h3 class="sync-section-title">Saved on This Device</h3>'
        '<div class="sync-stats-grid" id="sync-summary-list">'
        '<div class="sync-stat-card">'
        '<span class="sync-stat-label">Plan Ticks</span>'
        '<span class="sync-stat-val" id="sync-stat-plans">0</span>'
        "</div>"
        '<div class="sync-stat-card">'
        '<span class="sync-stat-label">Forge Sessions</span>'
        '<span class="sync-stat-val" id="sync-stat-forge">0</span>'
        "</div>"
        '<div class="sync-stat-card">'
        '<span class="sync-stat-label">Recipe Steps</span>'
        '<span class="sync-stat-val" id="sync-stat-recipes">0</span>'
        "</div>"
        '<div class="sync-stat-card">'
        '<span class="sync-stat-label">Paint Rack</span>'
        '<span class="sync-stat-val" id="sync-stat-rack">0</span>'
        "</div>"
        '<div class="sync-stat-card">'
        '<span class="sync-stat-label">Staged Updates</span>'
        '<span class="sync-stat-val" id="sync-stat-staged">0</span>'
        "</div>"
        '<div class="sync-stat-card">'
        '<span class="sync-stat-label">Saved Keys</span>'
        '<span class="sync-stat-val" id="sync-stat-total">0</span>'
        "</div>"
        "</div>"
        "</section>"
        '<section class="sync-section" aria-label="Export local state">'
        '<h3 class="sync-section-title">Transfer or Export</h3>'
        '<p class="sync-help">Copy a portable sync link to open on your phone or iPad, '
        "or export a JSON backup file.</p>"
        '<div class="sync-btn-row">'
        '<button type="button" class="bench-primary-btn" id="sync-copy-link-btn">'
        "Copy Sync Link"
        "</button>"
        '<button type="button" class="toggle-btn" id="sync-copy-json-btn">'
        "Copy JSON"
        "</button>"
        '<button type="button" class="toggle-btn" id="sync-download-json-btn">'
        "Download JSON"
        "</button>"
        "</div>"
        '<p class="sync-status" id="sync-export-status" role="status" aria-live="polite"></p>'
        "</section>"
        '<section class="sync-section" aria-label="Import state backup">'
        '<h3 class="sync-section-title">Import Backup</h3>'
        '<div class="sync-import-controls">'
        '<label class="sync-field-label" for="sync-import-text">'
        "Paste backup JSON or a <code>#pop-sync=</code> link"
        "</label>"
        '<textarea class="sync-textarea" id="sync-import-text" rows="4" '
        'placeholder=\'{"v": 1, "keys": { ... }}\'></textarea>'
        '<div class="sync-file-row">'
        '<label class="toggle-btn sync-file-label" for="sync-import-file">'
        "Choose .json File"
        "</label>"
        '<input class="sync-file-input" id="sync-import-file" type="file" '
        'accept=".json,application/json">'
        '<span class="sync-file-name" id="sync-file-name">No file chosen</span>'
        "</div>"
        '<fieldset class="sync-mode-fieldset">'
        '<legend class="sync-field-label">Import mode</legend>'
        '<label class="sync-radio-pill" for="sync-mode-merge">'
        '<input type="radio" id="sync-mode-merge" name="sync-import-mode" value="merge" checked>'
        "<span><strong>Merge</strong> &mdash; combine with existing device progress</span>"
        "</label>"
        '<label class="sync-radio-pill" for="sync-mode-replace">'
        '<input type="radio" id="sync-mode-replace" name="sync-import-mode" value="replace">'
        "<span><strong>Replace</strong> &mdash; overwrite local saved state</span>"
        "</label>"
        "</fieldset>"
        '<div class="sync-btn-row">'
        '<button type="button" class="bench-primary-btn" id="sync-import-btn">'
        "Import State"
        "</button>"
        "</div>"
        '<p class="sync-status" id="sync-import-status" role="status" aria-live="polite"></p>'
        "</div>"
        "</section>"
        '<p class="sync-pwa-status" id="sync-pwa-status">'
        "Offline-ready site &middot; All state stays locally in your browser."
        "</p>"
        "</div>"
        "</div>\n"
    )


def render_sync_trigger() -> str:
    """Render the compact Sync & Backup trigger button for the site footer."""
    return (
        '<button type="button" class="link-btn sync-open-btn" '
        'id="sync-open-btn" data-sync-open>⇄ Sync &amp; Backup</button>'
    )


def render_print_button(label: str = "Print Bench Sheet") -> str:
    """Render a compact print trigger button for plan pages and recipe sections."""
    return (
        '<button type="button" class="toggle-btn print-bench-btn" '
        f"data-print-sheet>🖨️ {html.escape(label)}</button>"
    )
