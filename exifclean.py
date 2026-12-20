#!/usr/bin/env python3
"""
exifclean - Zero-dependency lossless EXIF, GPS, XMP, IPTC, and C2PA metadata stripper.
Copyright (c) 2026 Treegarden Software Ltd (MIT License)

Strips metadata segments/chunks from JPEG, PNG, and WebP files without re-encoding pixels.
Requires only the Python 3.10+ standard library. Zero network access.
"""

from __future__ import annotations

import argparse
import json
import os
import pathlib
import struct
import sys
import tempfile
from dataclasses import dataclass, field

__version__ = "1.0.0"

JPEG_SOI = b"\xff\xd8"
PNG_SIG = b"\x89PNG\r\n\x1a\n"
SUPPORTED_EXTS = {".jpg", ".jpeg", ".png", ".webp"}


@dataclass
class InspectionResult:
    path: str
    fmt: str
    original_bytes: int
    findings: list[dict] = field(default_factory=list)
    cleaned_bytes: int | None = None
    stripped_bytes: int = 0
    error: str | None = None


# ---------------------------------------------------------------------------
# JPEG Lossless Marker Parser & Stripper
# ---------------------------------------------------------------------------

def _classify_jpeg_app(marker: int, payload: bytes, strip_icc: bool) -> tuple[bool, str | None]:
    """Return (should_strip, label) for a JPEG marker."""
    if marker == 0xFFE1:
        if payload.startswith(b"Exif\x00\x00"):
            has_gps = b"\x25\x88" in payload or b"\x88\x25" in payload
            return True, "EXIF+GPS (APP1)" if has_gps else "EXIF (APP1)"
        if payload.startswith(b"http://ns.adobe.com/xap/1.0/\x00") or b"adobe:ns:meta" in payload[:128]:
            return True, "XMP (APP1)"
        return True, "APP1 Metadata"
    if marker == 0xFFE2:
        if payload.startswith(b"ICC_PROFILE\x00"):
            return (True, "ICC Profile (APP2)") if strip_icc else (False, None)
        if payload.startswith(b"MPF\x00"):
            return False, None
        return True, "APP2 Metadata"
    if marker == 0xFFEB:
        if b"jumb" in payload[:32] or b"c2pa" in payload[:128]:
            return True, "C2PA JUMBF (APP11)"
        return True, "APP11 Metadata"
    if marker == 0xFFEC:
        return True, "APP12 PictureInfo/Ducky"
    if marker == 0xFFED:
        if payload.startswith(b"Photoshop 3.0\x00"):
            return True, "Photoshop/IPTC (APP13)"
        return True, "APP13 Metadata"
    if marker == 0xFFFE:
        return True, "JPEG Comment (COM)"
    return False, None


def process_jpeg(data: bytes, *, strip_icc: bool = False) -> tuple[bytes, list[dict]]:
    if not data.startswith(JPEG_SOI):
        raise ValueError("Invalid JPEG signature.")

    out = bytearray(JPEG_SOI)
    findings: list[dict] = []
    pos = 2
    n = len(data)

    while pos < n:
        if data[pos] != 0xFF:
            raise ValueError(f"Expected JPEG marker prefix 0xFF at offset {pos}.")
        while pos < n and data[pos] == 0xFF:
            pos += 1
        if pos >= n:
            raise ValueError("Truncated JPEG marker at end of file.")
        marker_byte = data[pos]
        pos += 1
        marker = 0xFF00 | marker_byte

        # EOI or standalone markers (RST0..RST7, TEM)
        if marker == 0xFFD9:
            out.extend(b"\xff\xd9")
            break
        if marker == 0xFF01 or (0xFFD0 <= marker <= 0xFFD7):
            out.extend(bytes([0xFF, marker_byte]))
            continue

        if pos + 2 > n:
            raise ValueError(f"Truncated JPEG segment length for marker 0x{marker:04X}.")
        seg_len = struct.unpack(">H", data[pos : pos + 2])[0]
        if seg_len < 2 or pos + seg_len > n:
            raise ValueError(f"Invalid JPEG segment length {seg_len} for marker 0x{marker:04X}.")

        payload = data[pos + 2 : pos + seg_len]
        raw_segment = bytes([0xFF, marker_byte]) + data[pos : pos + seg_len]
        pos += seg_len

        if marker == 0xFFDA:
            # Start of Scan: copy header + entropy-coded image stream verbatim to EOF
            out.extend(raw_segment)
            out.extend(data[pos:])
            break

        should_strip, label = _classify_jpeg_app(marker, payload, strip_icc)
        if should_strip:
            findings.append({
                "type": label,
                "marker": f"0x{marker:04X}",
                "bytes": len(raw_segment),
            })
        else:
            out.extend(raw_segment)

    return bytes(out), findings


# ---------------------------------------------------------------------------
# PNG Lossless Chunk Parser & Stripper
# ---------------------------------------------------------------------------

PNG_STRIP_CHUNKS = {
    b"eXIf": "EXIF (eXIf)",
    b"tEXt": "Text Metadata (tEXt)",
    b"zTXt": "Compressed Text (zTXt)",
    b"iTXt": "International Text / XMP (iTXt)",
    b"tIME": "Modification Timestamp (tIME)",
    b"caBX": "C2PA Content Credentials (caBX)",
}


def process_png(data: bytes, *, strip_icc: bool = False) -> tuple[bytes, list[dict]]:
    if not data.startswith(PNG_SIG):
        raise ValueError("Invalid PNG signature.")

    out = bytearray(PNG_SIG)
    findings: list[dict] = []
    pos = 8
    n = len(data)
    saw_iend = False

    while pos < n:
        if pos + 12 > n:
            raise ValueError(f"Truncated PNG chunk header at offset {pos}.")
        chunk_len = struct.unpack(">I", data[pos : pos + 4])[0]
        chunk_type = data[pos + 4 : pos + 8]
        chunk_end = pos + 12 + chunk_len
        if chunk_end > n:
            raise ValueError(f"Truncated PNG chunk {chunk_type!r} at offset {pos}.")

        chunk_data = data[pos + 8 : pos + 8 + chunk_len]
        raw_chunk = data[pos:chunk_end]
        pos = chunk_end

        label = PNG_STRIP_CHUNKS.get(chunk_type)
        if chunk_type == b"iCCP" and strip_icc:
            label = "ICC Profile (iCCP)"

        if label:
            # Refine AI prompt / XMP label when recognizable
            if chunk_type in (b"tEXt", b"iTXt"):
                head = chunk_data[:64]
                if head.startswith(b"XML:com.adobe.xmp"):
                    label = "XMP Metadata (iTXt)"
                elif head.startswith((b"parameters\x00", b"prompt\x00", b"workflow\x00")):
                    label = f"AI Generation Prompt ({chunk_type.decode('ascii')})"
            findings.append({
                "type": label,
                "chunk": chunk_type.decode("ascii", errors="replace"),
                "bytes": len(raw_chunk),
            })
        else:
            out.extend(raw_chunk)

        if chunk_type == b"IEND":
            saw_iend = True
            break

    if not saw_iend:
        raise ValueError("PNG missing IEND chunk.")

    return bytes(out), findings


# ---------------------------------------------------------------------------
# WebP Lossless RIFF Chunk Parser & Stripper
# ---------------------------------------------------------------------------

WEBP_STRIP_CHUNKS = {
    b"EXIF": "EXIF Metadata (EXIF)",
    b"XMP ": "XMP Metadata (XMP )",
}


def process_webp(data: bytes, *, strip_icc: bool = False) -> tuple[bytes, list[dict]]:
    if len(data) < 12 or data[:4] != b"RIFF" or data[8:12] != b"WEBP":
        raise ValueError("Invalid WebP RIFF signature.")

    riff_size = struct.unpack("<I", data[4:8])[0]
    end_limit = min(len(data), 8 + riff_size)
    pos = 12

    kept_chunks: list[tuple[bytes, bytes]] = []
    findings: list[dict] = []
    stripped_exif = False
    stripped_xmp = False
    stripped_iccp = False

    while pos < end_limit:
        if pos + 8 > end_limit:
            raise ValueError(f"Truncated WebP chunk header at offset {pos}.")
        fourcc = data[pos : pos + 4]
        chunk_size = struct.unpack("<I", data[pos + 4 : pos + 8])[0]
        padded_size = chunk_size + (chunk_size & 1)
        payload_start = pos + 8
        payload_end = payload_start + chunk_size
        if payload_start + padded_size > len(data):
            raise ValueError(f"Truncated WebP chunk {fourcc!r} at offset {pos}.")

        payload = data[payload_start:payload_end]
        total_chunk_bytes = 8 + padded_size
        pos = payload_start + padded_size

        label = WEBP_STRIP_CHUNKS.get(fourcc)
        if fourcc == b"ICCP" and strip_icc:
            label = "ICC Profile (ICCP)"

        if label:
            findings.append({
                "type": label,
                "chunk": fourcc.decode("ascii", errors="replace"),
                "bytes": total_chunk_bytes,
            })
            if fourcc == b"EXIF":
                stripped_exif = True
            elif fourcc == b"XMP ":
                stripped_xmp = True
            elif fourcc == b"ICCP":
                stripped_iccp = True
        else:
            kept_chunks.append((fourcc, payload))

    # Clear stripped metadata flags in VP8X extended header if present
    body = bytearray(b"WEBP")
    for fourcc, payload in kept_chunks:
        if fourcc == b"VP8X" and len(payload) >= 10:
            vp8x = bytearray(payload)
            if stripped_exif:
                vp8x[0] &= ~0x08
            if stripped_xmp:
                vp8x[0] &= ~0x04
            if stripped_iccp:
                vp8x[0] &= ~0x20
            payload = bytes(vp8x)
        body.extend(fourcc)
        body.extend(struct.pack("<I", len(payload)))
        body.extend(payload)
        if len(payload) & 1:
            body.append(0)

    header = b"RIFF" + struct.pack("<I", len(body))
    return header + bytes(body), findings


# ---------------------------------------------------------------------------
# Format Dispatch & File Processing
# ---------------------------------------------------------------------------

def detect_format(data: bytes) -> str:
    if data.startswith(JPEG_SOI):
        return "jpeg"
    if data.startswith(PNG_SIG):
        return "png"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    raise ValueError("Unsupported image format (expected JPEG, PNG, or WebP).")


def clean_image_bytes(data: bytes, *, strip_icc: bool = False) -> tuple[str, bytes, list[dict]]:
    fmt = detect_format(data)
    if fmt == "jpeg":
        cleaned, findings = process_jpeg(data, strip_icc=strip_icc)
    elif fmt == "png":
        cleaned, findings = process_png(data, strip_icc=strip_icc)
    else:
        cleaned, findings = process_webp(data, strip_icc=strip_icc)
    return fmt, cleaned, findings


def atomic_write_bytes(target: pathlib.Path, content: bytes) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".exifclean-", dir=str(target.parent))
    tmp_path = pathlib.Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(content)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_path, target)
    except Exception:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)
        raise


def iter_input_files(paths: list[str], recursive: bool) -> list[pathlib.Path]:
    found: list[pathlib.Path] = []
    for raw in paths:
        p = pathlib.Path(raw)
        if p.is_file():
            found.append(p)
        elif p.is_dir():
            if not recursive:
                raise ValueError(f"Directory passed without --recursive: {p}")
            for sub in sorted(p.rglob("*")):
                if sub.is_file() and sub.suffix.lower() in SUPPORTED_EXTS:
                    found.append(sub)
        else:
            raise FileNotFoundError(f"Path not found: {p}")
    return found


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="exifclean",
        description="Losslessly inspect and strip EXIF, GPS, XMP, IPTC, and C2PA metadata from JPEG, PNG, and WebP images.",
    )
    p.add_argument("paths", nargs="+", help="Image file(s) or directory (with -r/--recursive).")
    mode = p.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", action="store_true", help="Inspect metadata only without modifying files.")
    mode.add_argument("-i", "--in-place", action="store_true", help="Atomically strip metadata in place.")
    mode.add_argument("-o", "--output", help="Write cleaned copy to output file (single input) or output directory.")
    p.add_argument("-r", "--recursive", action="store_true", help="Recursively process directories.")
    p.add_argument("--strip-icc", action="store_true", help="Also remove ICC color profiles (kept by default).")
    p.add_argument("--fail-on-metadata", action="store_true", help="With --check, exit with status 2 if metadata is found.")
    p.add_argument("--json", action="store_true", help="Emit machine-readable JSON output.")
    p.add_argument("--version", action="version", version=f"exifclean {__version__}")
    return p


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        files = iter_input_files(args.paths, args.recursive)
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    if not files:
        print("No supported images found.", file=sys.stderr)
        return 1

    out_arg = pathlib.Path(args.output) if args.output else None
    if out_arg and len(files) > 1 and out_arg.suffix.lower() in SUPPORTED_EXTS:
        print("Error: --output must be a directory when processing multiple images.", file=sys.stderr)
        return 1

    results: list[dict] = []
    had_error = False
    had_metadata = False

    for src in files:
        try:
            raw = src.read_bytes()
            fmt, cleaned, findings = clean_image_bytes(raw, strip_icc=args.strip_icc)
            if findings:
                had_metadata = True
            stripped = len(raw) - len(cleaned)
            dest_str: str | None = None

            if not args.check:
                if args.in_place:
                    if findings:
                        atomic_write_bytes(src, cleaned)
                    dest_str = str(src)
                elif out_arg:
                    if len(files) == 1 and not out_arg.is_dir() and out_arg.suffix:
                        dest = out_arg
                    else:
                        dest = out_arg / src.name
                    atomic_write_bytes(dest, cleaned)
                    dest_str = str(dest)

            results.append({
                "path": str(src),
                "format": fmt,
                "originalBytes": len(raw),
                "cleanedBytes": len(cleaned),
                "strippedBytes": stripped,
                "metadataFound": len(findings) > 0,
                "findings": findings,
                "outputPath": dest_str,
            })
        except Exception as exc:
            had_error = True
            results.append({"path": str(src), "error": str(exc)})

    if args.json:
        print(json.dumps(results, indent=2))
    else:
        for r in results:
            if "error" in r:
                print(f"[ERROR] {r['path']}: {r['error']}")
                continue
            labels = ", ".join(f"{f['type']} ({f['bytes']} B)" for f in r["findings"]) or "clean (0 metadata segments)"
            if args.check:
                tag = "METADATA" if r["metadataFound"] else "CLEAN"
                print(f"[{tag}] {r['path']} ({r['format'].upper()}): {labels}")
            else:
                action = f"stripped {r['strippedBytes']} B" if r["metadataFound"] else "already clean"
                print(f"[OK] {r['path']} -> {r['outputPath']} ({action}; {labels})")

    if had_error:
        return 1
    if args.check and args.fail_on_metadata and had_metadata:
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
