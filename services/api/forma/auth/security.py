"""FORMA Studio — Local Security, Path Containment, Session & Input Guards (spec.md §13)."""

from __future__ import annotations

import hashlib
import hmac
import secrets
import zipfile
from io import BytesIO
from pathlib import Path
from typing import Any

from fastapi import HTTPException, Request
from PIL import Image

MAX_IMAGE_BYTES = 50 * 1024 * 1024  # 50 MiB
MAX_IMAGE_PIXELS = 48_000_000  # 48 MP
Image.MAX_IMAGE_PIXELS = MAX_IMAGE_PIXELS

ALLOWED_IMAGE_MIMES = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
}

ALLOWED_HOSTS_PREFIXES = ("127.0.0.1", "localhost")


class LocalSessionManager:
    """In-memory single-user local session manager (secrets never stored in SQLite)."""

    def __init__(self) -> None:
        self.bootstrap_token: str = secrets.token_urlsafe(32)
        self.bootstrap_consumed: bool = False
        self.sessions: dict[str, str] = {}  # session_id -> csrf_token

    def consume_bootstrap(self, token: str) -> tuple[str, str]:
        if self.bootstrap_consumed or not hmac.compare_digest(token, self.bootstrap_token):
            raise HTTPException(
                status_code=401,
                detail={
                    "code": "INVALID_INPUT",
                    "message": "Invalid or already-consumed bootstrap token.",
                    "retryable": False,
                    "details": {},
                    "job_id": None,
                },
            )
        self.bootstrap_consumed = True
        return self.create_session()

    def create_session(self) -> tuple[str, str]:
        sid = secrets.token_urlsafe(32)
        csrf = secrets.token_urlsafe(24)
        self.sessions[sid] = csrf
        return sid, csrf

    def validate_request(self, request: Request, require_csrf: bool = False) -> None:
        host = (request.headers.get("host") or "").split(":")[0].lower()
        if host and host not in ALLOWED_HOSTS_PREFIXES and host != "testserver":
            raise HTTPException(
                status_code=403,
                detail={
                    "code": "PATH_SCOPE_DENIED",
                    "message": f"Disallowed Host header: {host}",
                    "retryable": False,
                    "details": {},
                    "job_id": None,
                },
            )

        origin = request.headers.get("origin")
        if origin:
            stripped = origin.replace("http://", "").replace("https://", "")
            origin_host = stripped.split("/")[0].split(":")[0].lower()
            if origin_host not in ALLOWED_HOSTS_PREFIXES:
                raise HTTPException(
                    status_code=403,
                    detail={
                        "code": "PATH_SCOPE_DENIED",
                        "message": "Cross-origin requests are blocked.",
                        "retryable": False,
                        "details": {"origin": origin},
                        "job_id": None,
                    },
                )

        if require_csrf:
            sid = request.cookies.get("forma_session")
            csrf_hdr = request.headers.get("x-forma-csrf")
            if not sid or sid not in self.sessions:
                raise HTTPException(
                    status_code=401,
                    detail={
                        "code": "HOST_NOT_READY",
                        "message": "Missing or invalid local session.",
                        "retryable": False,
                        "details": {},
                        "job_id": None,
                    },
                )
            if not csrf_hdr or not hmac.compare_digest(csrf_hdr, self.sessions[sid]):
                raise HTTPException(
                    status_code=403,
                    detail={
                        "code": "PATH_SCOPE_DENIED",
                        "message": "Missing or invalid CSRF token.",
                        "retryable": False,
                        "details": {},
                        "job_id": None,
                    },
                )


def safe_resolve_within(root: Path, relpath: str) -> Path:
    """Resolve relpath strictly inside root; reject traversal, absolute paths, and symlink escapes."""
    if not relpath or relpath.startswith("/") or "\\" in relpath:
        raise ValueError(f"PATH_SCOPE_DENIED: invalid relative path '{relpath}'")
    root_real = root.resolve()
    candidate = (root_real / relpath).resolve()
    try:
        candidate.relative_to(root_real)
    except ValueError as exc:
        raise ValueError(f"PATH_SCOPE_DENIED: '{relpath}' escapes workspace root") from exc

    # Also check intermediate path segments for symlinks pointing outside root
    cur = root_real
    for part in Path(relpath).parts:
        if part in ("", ".", ".."):
            raise ValueError(f"PATH_SCOPE_DENIED: disallowed path segment '{part}'")
        cur = cur / part
        if cur.is_symlink():
            target = cur.resolve()
            try:
                target.relative_to(root_real)
            except ValueError as exc:
                raise ValueError(f"PATH_SCOPE_DENIED: symlink '{part}' escapes workspace") from exc
    return candidate


def detect_image_mime(data: bytes) -> str | None:
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


def validate_image_upload(data: bytes) -> dict[str, Any]:
    """Validate size, magic bytes, and decoded pixel count (decompression bomb guard)."""
    if len(data) == 0:
        raise ValueError("INVALID_INPUT: empty file")
    if len(data) > MAX_IMAGE_BYTES:
        raise ValueError(f"RESOURCE_LIMIT: image exceeds {MAX_IMAGE_BYTES} bytes")

    mime = detect_image_mime(data)
    if mime not in ALLOWED_IMAGE_MIMES:
        raise ValueError("INVALID_INPUT: unsupported image format (allowed: JPEG, PNG, WebP)")

    try:
        with Image.open(BytesIO(data)) as img:
            width, height = img.size
            if width * height > MAX_IMAGE_PIXELS:
                raise ValueError("RESOURCE_LIMIT: image exceeds 48 MP decode limit")
            img.verify()
    except Image.DecompressionBombError as exc:
        raise ValueError("RESOURCE_LIMIT: image decompression bomb rejected") from exc
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError(f"INVALID_INPUT: corrupt image data ({exc})") from exc

    return {
        "mime": mime,
        "ext": ALLOWED_IMAGE_MIMES[mime],
        "width": width,
        "height": height,
        "bytes": len(data),
        "sha256": hashlib.sha256(data).hexdigest(),
    }


def validate_zip_archive(zip_path: Path, max_total_bytes: int = 500 * 1024 * 1024) -> list[str]:
    """Reject zip-slip, absolute paths, symlinks, and excessive decompressed size."""
    total = 0
    names: list[str] = []
    with zipfile.ZipFile(zip_path, "r") as zf:
        for info in zf.infolist():
            name = info.filename
            if name.startswith("/") or ".." in Path(name).parts or "\\" in name:
                raise ValueError(f"PATH_SCOPE_DENIED: unsafe archive member '{name}'")
            # Check Unix symlink mode bits in external_attr
            mode = (info.external_attr >> 16) & 0o170000
            if mode == 0o120000:
                raise ValueError(f"PATH_SCOPE_DENIED: symlink entry disallowed in archive '{name}'")
            total += info.file_size
            if total > max_total_bytes:
                raise ValueError("RESOURCE_LIMIT: archive decompressed size exceeds limit")
            names.append(name)
    return names
