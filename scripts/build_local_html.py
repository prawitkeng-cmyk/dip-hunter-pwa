#!/usr/bin/env python3
"""Build a standalone, single-file local HTML version of Dip Hunter.

Produces `dip-hunter-local.html` that can be opened directly in Google Chrome
via `file://` without GitHub Pages, without a local web server, and without
PWA installation.
"""

from __future__ import annotations

import argparse
import base64
import json
import re
from pathlib import Path


IMPORT_JSON_BUTTON_HTML = """        <button id="btnImportJson" type="button" class="btn btn-emerald" title="นำเข้าไฟล์ screener_results.json ล่าสุดจากเครื่อง">
          <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.1">
            <path stroke-linecap="round" stroke-linejoin="round" d="M4 16v1a3 3 0 003 3h10a3 3 0 003-3v-1m-4-8l-4-4m0 0L8 8m4-4v12" />
          </svg>
          <span class="btn-label-desktop">นำเข้า JSON</span>
        </button>
        <input id="localJsonFileInput" type="file" accept=".json,application/json" style="display:none;" />"""


def build_local_html(
    repo_root: Path,
    data_path: Path,
    output_path: Path,
) -> Path:
    index_html = (repo_root / "index.html").read_text(encoding="utf-8")
    styles_css = (repo_root / "styles.css").read_text(encoding="utf-8")
    app_js = (repo_root / "app.js").read_text(encoding="utf-8")
    icon_svg = (repo_root / "icon.svg").read_bytes()
    screener_data = json.loads(data_path.read_text(encoding="utf-8"))

    icon_b64 = base64.b64encode(icon_svg).decode("ascii")
    icon_data_uri = f"data:image/svg+xml;base64,{icon_b64}"

    # Safely serialize JSON for inline <script> (prevent </script> injection)
    safe_json = json.dumps(screener_data, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")

    html = index_html

    # 1. Update title for Local Offline edition
    html = re.sub(
        r"<title>.*?</title>",
        "<title>Dip Hunter (Local Chrome) — Buy-the-Dip Pullback Screener</title>",
        html,
        count=1,
        flags=re.DOTALL,
    )

    # 2. Remove PWA meta tags & manifest / external icon links
    pwa_lines_patterns = [
        r'^\s*<meta name="apple-mobile-web-app-capable"[^>]*>\s*\n?',
        r'^\s*<meta name="mobile-web-app-capable"[^>]*>\s*\n?',
        r'^\s*<meta name="apple-mobile-web-app-status-bar-style"[^>]*>\s*\n?',
        r'^\s*<meta name="apple-mobile-web-app-title"[^>]*>\s*\n?',
        r'^\s*<link rel="manifest"[^>]*>\s*\n?',
        r'^\s*<link rel="icon" type="image/png"[^>]*>\s*\n?',
        r'^\s*<link rel="apple-touch-icon"[^>]*>\s*\n?',
    ]
    for pat in pwa_lines_patterns:
        html = re.sub(pat, "", html, flags=re.MULTILINE)

    # 3. Inline SVG favicon
    html = re.sub(
        r'<link rel="icon" type="image/svg\+xml" href="icon\.svg[^"]*"\s*/>',
        f'<link rel="icon" type="image/svg+xml" href="{icon_data_uri}" />',
        html,
        count=1,
    )

    # 4. Inline CSS
    css_link_pattern = r'<link rel="stylesheet" href="styles\.css[^"]*"\s*/>'
    if not re.search(css_link_pattern, html):
        raise RuntimeError("Could not find styles.css link in index.html")
    html = re.sub(
        css_link_pattern,
        lambda _: f"<style>\n{styles_css}\n  </style>",
        html,
        count=1,
    )

    # 5. Inline brand logo image
    html = re.sub(
        r'<img src="icon-192\.png[^"]*" alt="Dip Hunter Logo" width="38" height="38"\s*/>',
        f'<img src="{icon_data_uri}" alt="Dip Hunter Logo" width="38" height="38" />',
        html,
        count=1,
    )

    # 6. Replace PWA Install button with Local JSON Import button (no app install)
    install_btn_pattern = r'^\s*<button id="btnInstallPwa"[\s\S]*?</button>'
    if not re.search(install_btn_pattern, html, flags=re.MULTILINE):
        raise RuntimeError("Could not find #btnInstallPwa button in index.html")
    html = re.sub(
        install_btn_pattern,
        lambda _: IMPORT_JSON_BUTTON_HTML,
        html,
        count=1,
        flags=re.MULTILINE,
    )

    # 7. Inline embedded screener data + app.js
    safe_app_js = app_js.replace("</script>", "<\\/script>")
    script_tag_pattern = r'<script src="app\.js[^"]*"></script>'
    if not re.search(script_tag_pattern, html):
        raise RuntimeError("Could not find app.js script tag in index.html")
    inline_scripts = (
        "<script>\n"
        "    window.__LOCAL_STANDALONE__ = true;\n"
        f"    window.__EMBEDDED_SCREENER_DATA__ = {safe_json};\n"
        "  </script>\n"
        "  <script>\n"
        f"{safe_app_js}\n"
        "  </script>"
    )
    html = re.sub(script_tag_pattern, lambda _: inline_scripts, html, count=1)

    # Sanity checks
    for forbidden in ("manifest.json", "styles.css", "app.js?v=", "icon-192.png", 'id="btnInstallPwa"'):
        if forbidden in html:
            raise RuntimeError(f"Standalone build validation failed: found leftover '{forbidden}'")

    output_path.write_text(html, encoding="utf-8")
    return output_path


def main() -> None:
    repo_root = Path(__file__).resolve().parent.parent
    parser = argparse.ArgumentParser(description="Build standalone local Chrome HTML for Dip Hunter")
    parser.add_argument(
        "--data",
        type=Path,
        default=repo_root / "data" / "screener_results.json",
        help="Path to screener_results.json",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=repo_root / "dip-hunter-local.html",
        help="Output path for standalone HTML",
    )
    args = parser.parse_args()
    out = build_local_html(repo_root=repo_root, data_path=args.data, output_path=args.output)
    size_kb = out.stat().st_size / 1024
    print(f"Built standalone local HTML: {out} ({size_kb:.1f} KB)")


if __name__ == "__main__":
    main()
