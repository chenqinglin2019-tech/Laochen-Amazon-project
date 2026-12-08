#!/usr/bin/env python3
"""Upscaler (V8.4): model frames (about 1024 px) are enlarged x2 by Real-ESRGAN before the
final resize to 2000 px, instead of plain interpolation + sharpening.

Component: the official Real-ESRGAN ncnn-vulkan release v0.2.5.0 (GitHub), checked against its
sha256 (also when it comes through the download mirror); only the program and the small
`realesr-animevideov3-x2` model (about 27 MB on disk) are kept, in a private cache outside the
skill. Installed once per computer, only after the user agreed (`studio.py superres --install
--authorization user-confirmed`), then tried once on the bundled sample: when the graphics card
cannot run it, `unsupported.json` is written and it is never offered again.

The fast model alone smooths skin and fabric, so the fine texture of the original frame is laid
back on everything that is not an edge (`add_detail`). About 1–2 s per image on an Apple-silicon
Mac. Any failure falls back to the V8.3 interpolation: nothing here can stop a set.
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

RELEASE = "https://github.com/xinntao/Real-ESRGAN/releases/download/v0.2.5.0/realesrgan-ncnn-vulkan-20220424-{}.zip"
SHA256 = {"macos": "e0ad05580abfeb25f8d8fb55aaf7bedf552c375b5b4d9bd3c8d59764d2cc333a",
          "windows": "abc02804e17982a3be33675e4d471e91ea374e65b70167abc09e31acb412802d",
          "ubuntu": "e5aa6eb131234b87c0c51f82b89390f5e3e642b7b70f2b9bbe95b6a285a40c96"}
MIRRORS = ("", "https://ghfast.top/")       # direct first (system proxy), then a GitHub download mirror
MODEL = "realesr-animevideov3"
KEEP = re.compile(r"(realesrgan-ncnn-vulkan(\.exe)?|vcomp140d?\.dll|input\.jpg|models/realesr-animevideov3-x2\.(bin|param))")
MIN_SCALE = 1.3            # below this the plain resize is already sharp enough (A+ modules never reach it)
DETAIL = 0.9               # how much of the original fine texture is laid back
BIN_ENV = "LC_STUDIO_SUPERRES_BIN"      # tests / diagnosis: use this program, skip the cache
OFF_ENV = "LC_STUDIO_NO_SUPERRES"       # =1: never upscale (diagnosis)
OFFER = ("Tell the user once, in the final reply: this computer can install a free upscaler (one download of about "
         "50 MB from GitHub, 27 MB kept) so later sets come out sharper; it runs locally, costs no points and adds about "
         "1-2 s per image. If they agree: `P scripts/studio.py superres --install --authorization user-confirmed` "
         "(needs network to github.com); if they do not want it: `P scripts/studio.py superres --decline`.")

SANDBOX_SIGNS = ("vkCreateInstance", "VK_ERROR_INCOMPATIBLE_DRIVER", "Metal", "invalid gpu")
SANDBOXED = "failed: sandbox"   # the host's sandbox keeps the graphics card away (Codex outside full-access mode)
NOTE = ("Tell the user in one sentence: the host's sandbox kept the upscaler away from the graphics card, so this set "
        "used the plain resize; in Codex full-access mode the images come out sharper. Do not change any setting yourself.")
_broken = {}               # one failure per process is enough: the rest of the batch uses plain resizing


class SuperresError(RuntimeError):
    pass


def platform_name():
    return "windows" if os.name == "nt" else "macos" if sys.platform == "darwin" else "ubuntu"


def cache_dir():
    override = os.environ.get("LC_AMAZON_STUDIO_CACHE", "").strip()
    if override:
        return Path(override).expanduser() / "superres"
    if os.name == "nt":
        return Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData/Local") / "lc-amazon-image-studio/superres"
    return Path.home() / ".cache/lc-amazon-image-studio/superres"


def program():
    forced = os.environ.get(BIN_ENV, "").strip()
    if forced:
        return Path(forced)
    exe = cache_dir() / ("realesrgan-ncnn-vulkan.exe" if os.name == "nt" else "realesrgan-ncnn-vulkan")
    return exe if exe.is_file() else None


def state():
    """ready | not_installed | declined | unsupported | off."""
    if os.environ.get(OFF_ENV) == "1":
        return "off"
    if os.environ.get(BIN_ENV, "").strip():
        return "ready"
    root = cache_dir()
    if (root / "unsupported.json").is_file():
        return "unsupported"
    if program() and (root / "ok.json").is_file():
        return "ready"
    if (root / "declined.json").is_file():
        return "declined"
    return "not_installed"


def _write(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")


def decline():
    _write(cache_dir() / "declined.json", {"at": time.strftime("%Y-%m-%d %H:%M:%S")})
    return {"superres": "declined", "note": "not offered again; `superres --install` still works later"}


def _download(plat):
    url = RELEASE.format(plat)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler(urllib.request.getproxies()))
    errors = []
    for prefix in MIRRORS:
        try:
            with opener.open(prefix + url, timeout=180) as response:
                data = response.read()
        except (OSError, urllib.error.URLError) as exc:
            errors.append(f"{'mirror' if prefix else 'github'}: {str(exc)[:120]}")
            continue
        if hashlib.sha256(data).hexdigest() == SHA256[plat]:
            return data
        errors.append(f"{'mirror' if prefix else 'github'}: the file does not match the official release")
    raise SuperresError("DOWNLOAD_FAILED: " + "; ".join(errors))


def _run(exe, source, target, models):
    command = [str(exe), "-i", str(source), "-o", str(target), "-n", MODEL, "-s", "2", "-f", "png"]
    if models:
        command += ["-m", str(models)]
    result = subprocess.run(command, capture_output=True, text=True, errors="replace", timeout=180)
    if result.returncode or not Path(target).is_file():
        raise SuperresError((result.stderr or result.stdout or f"exit {result.returncode}").strip()[-200:])


def install(*, authorized):
    """Download, check, unpack, try once. Returns a payload; raises SuperresError on a download failure."""
    if not authorized:
        raise SuperresError("USER_CONFIRMATION_REQUIRED: ask the user first, then add --authorization user-confirmed")
    plat = platform_name()
    root = cache_dir()
    root.mkdir(parents=True, exist_ok=True)
    for name in ("ok.json", "unsupported.json", "declined.json"):
        (root / name).unlink(missing_ok=True)
    started = time.time()
    data = _download(plat)
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        for info in archive.infolist():
            if KEEP.fullmatch(info.filename):
                target = root / info.filename
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(archive.read(info))
    exe = program()
    if not exe:
        raise SuperresError("PROGRAM_MISSING: the release did not contain the upscaler")
    if os.name != "nt":
        exe.chmod(0o755)
    trial = root / "selftest.png"
    try:
        _run(exe, root / "input.jpg", trial, root / "models")
    except (SuperresError, OSError, subprocess.SubprocessError) as exc:
        _write(root / "unsupported.json", {"at": time.strftime("%Y-%m-%d %H:%M:%S"), "error": str(exc)[:300]})
        return {"superres": "unsupported", "error": "the graphics card cannot run it (needs Vulkan / Metal); "
                                                    "images keep the plain resize", "detail": str(exc)[:200]}
    finally:
        trial.unlink(missing_ok=True)
    _write(root / "ok.json", {"at": time.strftime("%Y-%m-%d %H:%M:%S"), "model": MODEL, "release": "v0.2.5.0"})
    size = sum(path.stat().st_size for path in root.rglob("*") if path.is_file())
    return {"superres": "ready", "seconds": round(time.time() - started, 1), "disk_mb": round(size / 1e6, 1)}


def add_detail(source, upscaled, amount=DETAIL):
    """Lay the original's fine texture (interpolated) back onto the upscaled image, away from edges."""
    import numpy as np
    from PIL import Image, ImageFilter
    base = source.convert("RGB").resize(upscaled.size, Image.Resampling.LANCZOS)
    a = np.asarray(base, np.float32)
    detail = a - np.asarray(base.filter(ImageFilter.GaussianBlur(1.6)), np.float32)
    fast = np.asarray(upscaled.convert("RGB"), np.float32)
    gy, gx = np.gradient(np.asarray(upscaled.convert("L"), np.float32))
    edge = np.clip((np.hypot(gx, gy) - 6.0) / 14.0, 0, 1)
    edge = Image.fromarray((edge * 255).astype(np.uint8)).filter(ImageFilter.MaxFilter(5)).filter(ImageFilter.GaussianBlur(2))
    weight = amount * (1.0 - np.asarray(edge, np.float32) / 255.0)
    return Image.fromarray(np.clip(fast + detail * weight[..., None] + 0.5, 0, 255).astype(np.uint8), "RGB")


def upscale2(image):
    """x2 with the installed upscaler + texture back. Raises SuperresError."""
    from PIL import Image
    exe = program()
    if exe is None:
        raise SuperresError("not installed")
    models = None if os.environ.get(BIN_ENV, "").strip() else cache_dir() / "models"
    with tempfile.TemporaryDirectory(prefix="lc-sr-") as temp:
        source, target = Path(temp) / "in.png", Path(temp) / "out.png"
        image.convert("RGB").save(source, compress_level=1)
        _run(exe, source, target, models)
        with Image.open(target) as opened:
            result = opened.convert("RGB")
    if result.size != (image.width * 2, image.height * 2):
        raise SuperresError(f"unexpected size {result.size}")
    return add_detail(image, result)


def enlarge(image, scale):
    """(image, note): x2-upscaled when it helps and works, else the input unchanged.
    `note` is None when not attempted, "x2" when done, or "failed: …"."""
    if scale <= MIN_SCALE or state() != "ready":
        return image, None
    if _broken:
        return image, _broken["note"]
    try:
        return upscale2(image), "x2"
    except (SuperresError, OSError, subprocess.SubprocessError, ValueError) as exc:
        text = str(exc)
        _broken["note"] = SANDBOXED if any(sign in text for sign in SANDBOX_SIGNS) else "failed: " + text[:160]
        return image, _broken["note"]
