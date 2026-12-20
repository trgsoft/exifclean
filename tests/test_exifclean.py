import io
import json
import pathlib
import struct
import tempfile
import unittest
import zlib
from contextlib import redirect_stdout

import exifclean


def make_jpeg_segment(marker_byte: int, payload: bytes) -> bytes:
    return bytes([0xFF, marker_byte]) + struct.pack(">H", len(payload) + 2) + payload


def make_test_jpeg() -> bytes:
    app0 = make_jpeg_segment(0xE0, b"JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00")
    # APP1 EXIF with GPS IFD tag (0x8825)
    app1_exif = make_jpeg_segment(0xE1, b"Exif\x00\x00MM\x00*\x00\x00\x00\x08\x00\x01\x88\x25\x00\x04")
    app1_xmp = make_jpeg_segment(0xE1, b"http://ns.adobe.com/xap/1.0/\x00<x:xmpmeta>secret</x:xmpmeta>")
    app2_icc = make_jpeg_segment(0xE2, b"ICC_PROFILE\x00\x01\x01iccdata")
    app11_c2pa = make_jpeg_segment(0xEB, b"\x00\x00\x00\x10jumbc2pa-manifest")
    app13_iptc = make_jpeg_segment(0xED, b"Photoshop 3.0\x008BIMiptc")
    com = make_jpeg_segment(0xFE, b"Camera private comment")
    dqt = make_jpeg_segment(0xDB, b"\x00" + bytes(64))
    sof0 = make_jpeg_segment(0xC0, b"\x08\x00\x01\x00\x01\x01\x01\x11\x00")
    sos = make_jpeg_segment(0xDA, b"\x01\x01\x00\x00\x3f\x00")
    scan_data = b"\xaa\xbb\xcc\xdd\xff\xd9"
    return b"\xff\xd8" + app0 + app1_exif + app1_xmp + app2_icc + app11_c2pa + app13_iptc + com + dqt + sof0 + sos + scan_data


def make_png_chunk(chunk_type: bytes, data: bytes) -> bytes:
    crc = zlib.crc32(chunk_type + data) & 0xFFFFFFFF
    return struct.pack(">I", len(data)) + chunk_type + data + struct.pack(">I", crc)


def make_test_png() -> bytes:
    ihdr = make_png_chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0))
    iccp = make_png_chunk(b"iCCP", b"sRGB\x00\x00" + zlib.compress(b"icc"))
    exif = make_png_chunk(b"eXIf", b"MM\x00*\x00\x00\x00\x08")
    text_ai = make_png_chunk(b"tEXt", b"parameters\x00masterpiece, prompt details")
    itxt_xmp = make_png_chunk(b"iTXt", b"XML:com.adobe.xmp\x00\x00\x00\x00\x00<xmp/>")
    cabx = make_png_chunk(b"caBX", b"c2pa-jumbf-box")
    idat = make_png_chunk(b"IDAT", zlib.compress(b"\x00\xff\x00\x00"))
    iend = make_png_chunk(b"IEND", b"")
    return exifclean.PNG_SIG + ihdr + iccp + exif + text_ai + itxt_xmp + cabx + idat + iend


def make_webp_chunk(fourcc: bytes, data: bytes) -> bytes:
    pad = b"\x00" if (len(data) & 1) else b""
    return fourcc + struct.pack("<I", len(data)) + data + pad


def make_test_webp() -> bytes:
    # VP8X flags: ICC (0x20) | EXIF (0x08) | XMP (0x04) = 0x2C
    vp8x = make_webp_chunk(b"VP8X", bytes([0x2C, 0, 0, 0, 0, 0, 0, 0, 0, 0]))
    iccp = make_webp_chunk(b"ICCP", b"iccpdata")
    vp8l = make_webp_chunk(b"VP8L", b"\x2f\x00\x00\x00\x10\x07\x10\x11")
    exif = make_webp_chunk(b"EXIF", b"Exif\x00\x00GPS")
    xmp = make_webp_chunk(b"XMP ", b"<x:xmpmeta/>")
    body = b"WEBP" + vp8x + iccp + vp8l + exif + xmp
    return b"RIFF" + struct.pack("<I", len(body)) + body


class TestExifClean(unittest.TestCase):
    def test_jpeg_lossless_strip_and_keep_icc_by_default(self):
        raw = make_test_jpeg()
        fmt, cleaned, findings = exifclean.clean_image_bytes(raw)
        self.assertEqual(fmt, "jpeg")
        labels = [f["type"] for f in findings]
        self.assertIn("EXIF+GPS (APP1)", labels)
        self.assertIn("XMP (APP1)", labels)
        self.assertIn("C2PA JUMBF (APP11)", labels)
        self.assertIn("Photoshop/IPTC (APP13)", labels)
        self.assertIn("JPEG Comment (COM)", labels)
        # ICC kept by default
        self.assertIn(b"ICC_PROFILE\x00", cleaned)
        # Scan bytes preserved verbatim
        self.assertTrue(cleaned.endswith(b"\xaa\xbb\xcc\xdd\xff\xd9"))
        # Sensitive metadata gone
        self.assertNotIn(b"Exif\x00\x00", cleaned)
        self.assertNotIn(b"secret", cleaned)
        self.assertNotIn(b"c2pa-manifest", cleaned)
        self.assertNotIn(b"Camera private comment", cleaned)

        # Idempotent second pass
        _, cleaned2, findings2 = exifclean.clean_image_bytes(cleaned)
        self.assertEqual(findings2, [])
        self.assertEqual(cleaned, cleaned2)

        # Optional --strip-icc removes APP2 ICC
        _, cleaned_no_icc, findings_icc = exifclean.clean_image_bytes(raw, strip_icc=True)
        self.assertNotIn(b"ICC_PROFILE\x00", cleaned_no_icc)
        self.assertIn("ICC Profile (APP2)", [f["type"] for f in findings_icc])

    def test_png_lossless_strip_exif_ai_prompts_xmp_and_c2pa(self):
        raw = make_test_png()
        fmt, cleaned, findings = exifclean.clean_image_bytes(raw)
        self.assertEqual(fmt, "png")
        labels = [f["type"] for f in findings]
        self.assertIn("EXIF (eXIf)", labels)
        self.assertIn("AI Generation Prompt (tEXt)", labels)
        self.assertIn("XMP Metadata (iTXt)", labels)
        self.assertIn("C2PA Content Credentials (caBX)", labels)
        self.assertIn(b"IHDR", cleaned)
        self.assertIn(b"iCCP", cleaned)
        self.assertIn(b"IDAT", cleaned)
        self.assertIn(b"IEND", cleaned)
        self.assertNotIn(b"masterpiece", cleaned)
        self.assertNotIn(b"c2pa-jumbf-box", cleaned)

        _, cleaned2, findings2 = exifclean.clean_image_bytes(cleaned)
        self.assertEqual(findings2, [])
        self.assertEqual(cleaned, cleaned2)

    def test_webp_strip_updates_riff_size_and_vp8x_flags(self):
        raw = make_test_webp()
        fmt, cleaned, findings = exifclean.clean_image_bytes(raw)
        self.assertEqual(fmt, "webp")
        self.assertEqual(len(findings), 2)
        self.assertNotIn(b"EXIF", cleaned)
        self.assertNotIn(b"XMP ", cleaned)
        self.assertIn(b"ICCP", cleaned)
        self.assertIn(b"VP8L", cleaned)
        # Verify RIFF length matches exact remaining bytes
        riff_len = struct.unpack("<I", cleaned[4:8])[0]
        self.assertEqual(riff_len, len(cleaned) - 8)
        # Verify VP8X flags cleared EXIF (0x08) and XMP (0x04) while keeping ICC (0x20)
        vp8x_idx = cleaned.index(b"VP8X")
        vp8x_flags = cleaned[vp8x_idx + 8]
        self.assertEqual(vp8x_flags, 0x20)

        _, cleaned2, findings2 = exifclean.clean_image_bytes(cleaned)
        self.assertEqual(findings2, [])
        self.assertEqual(cleaned, cleaned2)

    def test_cli_check_inplace_output_and_recursive(self):
        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            jpg = root / "sample.jpg"
            png = root / "sub" / "ai.png"
            png.parent.mkdir()
            jpg.write_bytes(make_test_jpeg())
            png.write_bytes(make_test_png())

            # --check --fail-on-metadata returns exit code 2 and emits valid JSON
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = exifclean.main(["--check", "--fail-on-metadata", "--json", "-r", str(root)])
            self.assertEqual(rc, 2)
            report = json.loads(buf.getvalue())
            self.assertEqual(len(report), 2)
            self.assertTrue(all(r["metadataFound"] for r in report))

            # -o single file output preserves original untouched
            out_jpg = root / "clean.jpg"
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = exifclean.main(["-o", str(out_jpg), str(jpg)])
            self.assertEqual(rc, 0)
            self.assertTrue(out_jpg.exists())
            self.assertIn(b"Exif\x00\x00", jpg.read_bytes())
            self.assertNotIn(b"Exif\x00\x00", out_jpg.read_bytes())

            # --in-place recursively cleans both originals
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = exifclean.main(["--in-place", "-r", str(root)])
            self.assertEqual(rc, 0)

            # Subsequent --check --fail-on-metadata returns 0
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = exifclean.main(["--check", "--fail-on-metadata", "-r", str(root)])
            self.assertEqual(rc, 0)

    def test_rejects_unsupported_and_truncated_files(self):
        with self.assertRaises(ValueError):
            exifclean.clean_image_bytes(b"NOT_AN_IMAGE_FORMAT")
        with self.assertRaises(ValueError):
            exifclean.clean_image_bytes(b"\xff\xd8\xff\xe1\x00\x50short")


if __name__ == "__main__":
    unittest.main()
