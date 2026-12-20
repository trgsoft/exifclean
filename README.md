# exifclean

Zero-dependency lossless EXIF, GPS, XMP, IPTC, AI prompt, and C2PA metadata stripper for **JPEG, PNG, and WebP** images.

Requires only the Python 3.10+ standard library. Zero third-party packages, zero image re-encoding, and zero network calls.

## What It Strips (Without Touching Pixels)

| Format | Stripped Segments / Chunks | Preserved by Default |
| :--- | :--- | :--- |
| **JPEG** | `APP1` (EXIF, GPS coordinates, XMP), `APP11` (C2PA JUMBF), `APP12`, `APP13` (Photoshop/IPTC), `COM` comments | Entropy-coded image scan (zero recompression), `APP0` (JFIF), `APP2` ICC color profiles (use `--strip-icc` to remove) |
| **PNG** | `eXIf`, `tEXt` / `zTXt` / `iTXt` (XMP, Stable Diffusion & ComfyUI prompts), `tIME`, `caBX` (C2PA) | `IHDR`, `IDAT`, `IEND`, `iCCP` color profile (use `--strip-icc` to remove), transparency and APNG chunks |
| **WebP** | `EXIF`, `XMP ` RIFF chunks (and clears `VP8X` EXIF/XMP flags cleanly) | `VP8`/`VP8L` image data, `ICCP` color profile (use `--strip-icc` to remove), alpha/animation chunks |

## Install

### macOS (Homebrew)

```bash
brew tap trgsoft/tap
brew install exifclean
```

### Any OS (Zero-Install Single File)

Copy `exifclean.py` anywhere and run with Python 3.10+:

```bash
chmod +x exifclean.py
python3 exifclean.py --check photo.jpg
```

## Usage

```bash
# Audit metadata without modifying files (JSON output optional)
exifclean --check photo.jpg
exifclean --check --json -r ./photos/

# Use in CI or pre-commit hooks (exits with status 2 if metadata is found)
exifclean --check --fail-on-metadata -r ./public-assets/

# Write a clean copy without touching the original
exifclean -o clean.jpg photo.jpg
exifclean -o ./clean-folder/ -r ./raw-photos/

# Atomically strip metadata in place (temp file + fsync + os.replace)
exifclean --in-place photo.jpg
exifclean --in-place -r ./photos/

# Also strip embedded ICC color profiles
exifclean --in-place --strip-icc photo.jpg
```

## macOS Finder Quick Action

Install a right-click **Quick Action** in macOS Finder (`~/Library/Services/Strip EXIF & GPS (exifclean).workflow`):

```bash
bash macos/install-quick-action.sh
```

Or install a variant that strips metadata locally and opens Vaultron:

```bash
bash macos/install-quick-action.sh --open-vaultron
```

## Running Tests

```bash
python3 -m unittest discover -s tests -v
```

## Browser Version & Maintainer

- Offline browser EXIF/GPS & C2PA cleaners (zero uploads): https://vaultronsoft.app/tools
- Maintained by **Treegarden Software Ltd**, makers of [Vaultron](https://vaultronsoft.app/) (offline AES-256-GCM photo and PDF vault for iPhone, iPad, and Apple Silicon Mac).
