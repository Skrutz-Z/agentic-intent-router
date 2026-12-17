"""Official brand assets. Logo files are company-owned and used exactly as supplied in design/brand/;
nothing here redraws, recolours or generates a logo. When no file is supplied, the UIs show a text wordmark."""

from __future__ import annotations

from pathlib import Path

BRAND_DIR = Path(__file__).resolve().parents[1] / "design" / "brand"
BRAND_FILES = {
    "logo.png": "image/png",
    "logo.svg": "image/svg+xml",
    "logo-light.png": "image/png",
    "logo-light.svg": "image/svg+xml",
    "icon.png": "image/png",
    "icon.svg": "image/svg+xml",
}


def brand_path(name: str) -> Path | None:
    f = BRAND_DIR / name
    return f if name in BRAND_FILES and f.is_file() else None


def logos() -> dict[str, str | None]:
    def pick(*names: str) -> str | None:
        return next((n for n in names if brand_path(n)), None)

    return {"dark": pick("logo.svg", "logo.png"), "light": pick("logo-light.svg", "logo-light.png"), "icon": pick("icon.svg", "icon.png")}


def brand_media_type(path: Path, declared: str) -> str:
    """The real image type: supplied files are used as-is, so a JPEG saved as logo.png is served as JPEG."""
    head = path.read_bytes()[:12]
    if head.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if head.startswith(b"\x89PNG"):
        return "image/png"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "image/webp"
    return declared
