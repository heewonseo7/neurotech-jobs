"""Best-effort cache of public website icons for the static board.

The job updater owns the cache; a failed icon request never affects a listing.
Only small raster images from the public favicon endpoint are accepted.
"""
from __future__ import annotations

import re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.request import Request, urlopen

_DOMAIN = re.compile(r"[a-z0-9-]+(?:\.[a-z0-9-]+)+\Z", re.I)
_MAX_BYTES = 128 * 1024
_EXTENSIONS = ("png", "ico", "jpg", "gif", "webp")


def cached_assets(root: Path, domains: list[str]) -> dict[str, str]:
    assets = {}
    for domain in sorted(set(domains)):
        if not _DOMAIN.fullmatch(domain):
            continue
        for ext in _EXTENSIONS:
            name = f"{domain}.{ext}"
            if (root / "data" / "logos" / name).is_file():
                assets[domain] = name
                break
    return assets


def image_extension(data: bytes) -> str:
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if data.startswith(b"\x00\x00\x01\x00"):
        return "ico"
    if data.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if data.startswith((b"GIF87a", b"GIF89a")):
        return "gif"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    return ""


def _download(domain: str) -> bytes:
    req = Request(f"https://icons.duckduckgo.com/ip3/{domain}.ico",
                  headers={"User-Agent": "neurotech-jobs/1.0", "Accept": "image/*"})
    with urlopen(req, timeout=5) as response:
        return response.read(_MAX_BYTES + 1)


def refresh(root: Path, domains: list[str], download=_download) -> dict[str, str]:
    """Download missing icons concurrently. Keep any previously cached images."""
    assets = cached_assets(root, domains)
    missing = [d for d in sorted(set(domains)) if _DOMAIN.fullmatch(d) and d not in assets]
    directory = root / "data" / "logos"

    def fetch(domain: str) -> None:
        try:
            data = download(domain)
            ext = image_extension(data)
            if not ext or len(data) > _MAX_BYTES:
                return
            directory.mkdir(parents=True, exist_ok=True)
            (directory / f"{domain}.{ext}").write_bytes(data)
        except Exception:
            # An unavailable icon is cosmetic; show the organization initials.
            return

    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(fetch, missing))
    return cached_assets(root, domains)
