"""Upload safety checks - run before any file is opened by OCR or a parser.

Rejects: disallowed or spoofed types (extension vs magic bytes), executables,
double extensions, oversized files, decompression bombs, PDFs with JavaScript,
launch actions or embedded files, encrypted PDFs, and images carrying appended
executables/archives/scripts.
"""
from __future__ import annotations

import io
import re
from dataclasses import dataclass

from PIL import Image

MAGIC = {
    "png": [b"\x89PNG\r\n\x1a\n"],
    "jpg": [b"\xff\xd8\xff"],
    "jpeg": [b"\xff\xd8\xff"],
    "pdf": [b"%PDF-"],
}
DANGEROUS_SIGNATURES = {b"MZ": "Windows executable", b"\x7fELF": "Linux executable", b"PK\x03\x04": "archive",
                        b"#!": "script", b"\xca\xfe\xba\xbe": "Java/Mach-O binary"}
DANGEROUS_EXT = {"exe", "dll", "bat", "cmd", "com", "scr", "js", "vbs", "ps1", "sh", "jar", "apk", "msi", "html",
                 "htm", "svg", "hta", "lnk", "iso", "zip", "rar", "7z", "docm", "xlsm"}
PDF_ACTIVE = re.compile(rb"/(JavaScript|JS|Launch|EmbeddedFile|RichMedia|XFA|SubmitForm|ImportData)\b")


class UnsafeFile(ValueError):
    pass


@dataclass
class SafetyReport:
    kind: str           # image | pdf | text
    ext: str
    size: int


def check_file(data: bytes, filename: str, allowed: list[str], max_mb: float, max_pixels: int) -> SafetyReport:
    name = filename.lower().strip()
    parts = name.split(".")
    ext = parts[-1] if len(parts) > 1 else ""
    if any(p in DANGEROUS_EXT for p in parts[1:]):
        raise UnsafeFile(f"file type not allowed ({filename})")
    if ext not in allowed:
        raise UnsafeFile(f"unsupported file type '.{ext}'")
    if len(data) == 0:
        raise UnsafeFile("empty file")
    if len(data) > max_mb * 1024 * 1024:
        raise UnsafeFile(f"file larger than {max_mb} MB")
    for sig, what in DANGEROUS_SIGNATURES.items():
        if data.startswith(sig):
            raise UnsafeFile(f"{what} disguised as .{ext}")

    if ext in ("png", "jpg", "jpeg", "webp"):
        if ext == "webp":
            if not (data[:4] == b"RIFF" and data[8:12] == b"WEBP"):
                raise UnsafeFile("file content does not match .webp")
        elif not any(data.startswith(m) for m in MAGIC[ext]):
            raise UnsafeFile(f"file content does not match .{ext}")
        _check_image(data, ext, max_pixels)
        return SafetyReport("image", ext, len(data))
    if ext == "pdf":
        if not data.startswith(b"%PDF-"):
            raise UnsafeFile("file content does not match .pdf")
        if PDF_ACTIVE.search(data):
            raise UnsafeFile("PDF contains active content (JavaScript, launch action or embedded file)")
        if b"/Encrypt" in data:
            raise UnsafeFile("PDF is password protected; please upload an unprotected copy")
        return SafetyReport("pdf", ext, len(data))
    if ext == "txt":
        if b"\x00" in data:
            raise UnsafeFile("binary content in .txt file")
        try:
            data.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise UnsafeFile("text file is not UTF-8") from exc
        return SafetyReport("text", ext, len(data))
    raise UnsafeFile(f"unsupported file type '.{ext}'")


def _check_image(data: bytes, ext: str, max_pixels: int) -> None:
    try:
        with Image.open(io.BytesIO(data)) as im:
            w, h = im.size
            if w * h > max_pixels:
                raise UnsafeFile("image dimensions too large (possible decompression bomb)")
            im.verify()
    except UnsafeFile:
        raise
    except Exception as exc:
        raise UnsafeFile(f"corrupted or invalid image: {exc.__class__.__name__}") from exc
    # payload appended after the image end marker
    end = data.rfind(b"IEND\xaeB`\x82") + 8 if ext == "png" else data.rfind(b"\xff\xd9") + 2
    trailing = data[end:] if end > 8 else b""
    if len(trailing) > 64 and (any(sig in trailing for sig in (b"MZ", b"PK\x03\x04", b"\x7fELF"))
                               or b"<script" in trailing.lower()):
        raise UnsafeFile("image has hidden data appended after the picture")
