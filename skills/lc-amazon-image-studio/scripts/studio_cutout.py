#!/usr/bin/env python3
"""Layout drafts (V8.3): cut the product out of chosen photos and place it where the template
wants it, on a pale grey canvas.

Who cuts: on a Mac (macOS 14+) the bundled `tools/mac/lc-subject-mask` (Apple Vision, local, free,
about a second for a whole set); photos it cannot cut, and every photo on Windows / Linux, go to the
Yixun backend (Tencent matting, 1 point per photo; the reply is WebP when Pillow can read it).

The draft is attached first as the image to edit; the original photos stay attached after it, so a
part the matting lost is still visible to the image model. Every failure falls back to the V8.2
photo-only references: nothing here can stop a set. The token is sent only to the configured
https backend and is never printed; redirects are refused so it cannot travel elsewhere.
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

PNG = b"\x89PNG\r\n\x1a\n"
MAC_TOOL = "tools/mac/lc-subject-mask"
MAC_TOOL_SHA256 = "0ec173cc5b7c58d9eca29b73528e6c71eade6133a94cf8e8be50089d9365b192"
SERVER_ONLY = "LC_STUDIO_SERVER_MATTING_ONLY"      # =1: skip the Mac tool (diagnosis)
SEND_EDGE = 2048
GREY = (232, 232, 230)
GROW = 1.12          # template product boxes read small once the product is really cut out
MARGIN = 0.04
STOP = {"no_token", "bad_url", "401", "402", "403", "404", "network"}   # the next photo would fail too
REASONS = {"no_token": "config.json has no backend_token", "bad_url": "the matting address is not https",
           "401": "the token was refused", "402": "not enough Yixun points", "403": "the account has no permission",
           "404": "the matting service is not available on this backend yet", "429": "too many cutouts for now",
           "network": "the matting service could not be reached (check the host's network permission)",
           "bad_result": "the service returned an unusable cutout"}


SANDBOX_NOTE = ("the host's sandbox blocks this Mac's own cutout (Neural Engine not reachable), so these photos were cut "
                "by the Yixun backend (1 point each); with Codex in full-access mode they are cut on this Mac for free")
SANDBOX_SIGNS = ("ANECF", "inference plan", "appleneuralengine")
last_mac = {"blocked": False}       # set by mac_cutouts: Vision failed the way a host sandbox makes it fail


class CutoutError(RuntimeError):
    def __init__(self, code):
        super().__init__(code)
        self.code = code

    @property
    def message(self):
        return REASONS.get(self.code, f"the matting service failed ({self.code})")


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def endpoint(skill_root):
    """(url, token) from config.json: `matting_url` if set, else backend_url + /matting."""
    try:
        config = json.loads((Path(skill_root) / "config.json").read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        raise CutoutError("no_token") from None
    token = str(config.get("backend_token") or "").strip()
    if not token:
        raise CutoutError("no_token")
    base = str(config.get("matting_url") or "").strip() or str(config.get("backend_url") or "").rstrip("/") + "/matting"
    if not base.lower().startswith("https://"):
        raise CutoutError("bad_url")
    return base.rstrip("/") + "/cutout", token


def _upload_bytes(path):
    from PIL import Image, ImageOps
    with Image.open(path) as source:
        image = ImageOps.exif_transpose(source).convert("RGB")
    image.thumbnail((SEND_EDGE, SEND_EDGE), Image.Resampling.LANCZOS)
    buffer = io.BytesIO()
    image.save(buffer, "JPEG", quality=92)
    return buffer.getvalue()


def _accept():
    """WebP is about 15x smaller than PNG; ask for it only when this Pillow can read it."""
    try:
        from PIL import features
        return "image/webp, image/png" if features.check("webp") else "image/png"
    except Exception:      # an odd Pillow build must not stop the set
        return "image/png"


def _is_image(body):
    return body.startswith(PNG) or (body[:4] == b"RIFF" and body[8:12] == b"WEBP")


def request_cutout(url, token, data, timeout=60):
    request = urllib.request.Request(url, data=data, method="POST",
                                     headers={"Authorization": f"Bearer {token}", "Content-Type": "image/jpeg",
                                              "Accept": _accept()})
    try:
        with urllib.request.build_opener(_NoRedirect).open(request, timeout=timeout) as response:
            body = response.read(32 * 1024 * 1024)
    except urllib.error.HTTPError as error:
        raise CutoutError(str(error.code)) from None
    except (urllib.error.URLError, OSError, ValueError):
        raise CutoutError("network") from None
    if not _is_image(body):
        raise CutoutError("bad_result")
    return body


def _trimmed(body):
    """The RGBA cutout cropped to the product; rejects empty or near-full-frame results."""
    import numpy as np
    from PIL import Image
    try:
        image = Image.open(io.BytesIO(body))
        image.load()
    except (OSError, ValueError):
        raise CutoutError("bad_result") from None
    if "A" not in image.getbands():
        raise CutoutError("bad_result")
    return _trim_image(image)


def _trim_image(image):
    import numpy as np
    from PIL import Image
    image = image.convert("RGBA")
    alpha = np.asarray(image.getchannel("A"))
    share = float((alpha > 128).mean())
    if not 0.01 <= share <= 0.95:
        raise CutoutError("bad_result")
    box = Image.fromarray(((alpha > 16) * 255).astype("uint8")).getbbox()
    return image.crop(box)


def mac_tool(skill_root):
    """The bundled Vision matting tool when it can run here, else None (never raises)."""
    if sys.platform != "darwin" or os.environ.get(SERVER_ONLY) == "1":
        return None
    path = Path(skill_root) / MAC_TOOL
    try:
        if path.is_symlink() or not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != MAC_TOOL_SHA256:
            return None
        if not os.access(path, os.X_OK):
            path.chmod(path.stat().st_mode | 0o111)
        subprocess.run(["/usr/bin/xattr", "-d", "com.apple.quarantine", str(path)], capture_output=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return None
    return path if os.access(path, os.X_OK) else None


def mac_cutouts(tool, items, *, run=subprocess.run):
    """{photo id: trimmed RGBA image} for the (photo id, upright JPEG bytes) pairs Vision could cut."""
    from PIL import Image
    out = {}
    with tempfile.TemporaryDirectory(prefix="lc-mask-") as folder:
        pairs = []
        for index, (photo_id, data) in enumerate(items):
            source, mask = Path(folder) / f"{index}.jpg", Path(folder) / f"{index}.png"
            source.write_bytes(data)
            pairs.append((photo_id, source, mask))
        try:
            done = run([str(tool), *[str(path) for _, source, mask in pairs for path in (source, mask)]],
                       capture_output=True, text=True, timeout=60 + 5 * len(pairs))
        except (OSError, subprocess.SubprocessError, ValueError):
            return out
        lines = (done.stdout or "").splitlines()
        cut = {Path(line.split()[1]).name for line in lines if line.startswith("OK ") and len(line.split()) > 1}
        last_mac["blocked"] = any(line.startswith("ERR ") and any(sign in line for sign in SANDBOX_SIGNS) for line in lines)
        for photo_id, source, mask in pairs:
            if mask.name not in cut:
                continue
            try:
                with Image.open(source) as picture, Image.open(mask) as alpha:
                    image = picture.convert("RGB")
                    image.putalpha(alpha.convert("L").resize(image.size))
                out[photo_id] = _trim_image(image)
            except (OSError, ValueError, CutoutError):
                continue
    return out


def fetch(project_dir, photos, skill_root, *, call=None, mac=None):
    """{photo id: cutout path} that worked, points used now, one note per problem, and how many were cut on this Mac.

    Cutouts are cached by the photo's sha256, so planning again neither cuts nor charges again."""
    call = call or request_cutout
    folder = Path(project_dir) / "cutouts"
    done, missing, notes, points = {}, [], [], 0
    for photo in photos:
        target = folder / f"{photo['sha256'][:16]}.png"
        if target.is_file():
            done[photo["id"]] = target
        else:
            missing.append((photo, target))

    def upright(photo):
        path = Path(photo["path"])
        return _upload_bytes(path if path.is_absolute() else Path(project_dir) / path)

    local = 0
    tool = mac(skill_root) if mac else mac_tool(skill_root)
    if missing and tool:
        items = []
        for photo, _ in missing:
            try:
                items.append((photo["id"], upright(photo)))
            except OSError:
                continue
        images = mac_cutouts(tool, items)
        for photo, target in missing:
            if photo["id"] in images:
                folder.mkdir(parents=True, exist_ok=True)
                images[photo["id"]].save(target, "PNG")
                done[photo["id"]] = target
                local += 1
        missing = [(photo, target) for photo, target in missing if photo["id"] not in done]
        if missing and last_mac["blocked"]:
            notes.append(SANDBOX_NOTE)
    if not missing:
        return done, 0, notes, local
    try:
        url, token = endpoint(skill_root)
    except CutoutError as error:
        return done, 0, [error.message], local

    def one(photo):
        return call(url, token, upright(photo))

    def run(pair):
        photo, target = pair
        try:
            body = one(photo)
        except CutoutError as error:
            return photo, target, None, error, 0
        except OSError:
            return photo, target, None, CutoutError("bad_result"), 0
        try:
            return photo, target, _trimmed(body), None, 1
        except CutoutError as error:
            return photo, target, None, error, 1

    # the first photo goes alone: a refusal (no points, no permission, offline) must not be repeated
    results = [run(missing[0])]
    first_error = results[0][3]
    if len(missing) > 1 and not (first_error and first_error.code in STOP):
        with ThreadPoolExecutor(max_workers=3) as pool:
            results.extend(pool.map(run, missing[1:]))
    for photo, target, image, error, charged in results:
        points += charged
        if error:
            notes.append(f"{photo['id']}: {error.message}")
            continue
        folder.mkdir(parents=True, exist_ok=True)
        image.save(target, "PNG")
        done[photo["id"]] = target
    return done, points, list(dict.fromkeys(notes)), local


def _brighten(image):
    """A gentle lift for a dim phone photo; dark products stay as they are."""
    import numpy as np
    from PIL import Image
    pixels = np.asarray(image).astype(np.float32)
    solid = pixels[..., 3] > 128
    if not solid.any():
        return image
    light = pixels[..., :3][solid] @ np.array([0.2126, 0.7152, 0.0722], dtype=np.float32)
    if float(np.median(light)) < 90:
        return image
    gain = min(1.18, max(1.0, 235.0 / max(float(np.percentile(light, 95)), 1.0)))
    pixels[..., :3] = np.clip(pixels[..., :3] * gain, 0, 255)
    return Image.fromarray(pixels.astype("uint8"), "RGBA")


def placement(box, size, cut_size):
    """(left, top, width, height) in pixels: the cutout fitted into the grown template box.

    `box` is (x, y, w, h) as fractions of the frame."""
    width, height = size
    x, y, w, h = box
    cx, cy = x + w / 2, y + h / 2
    w, h = min(w * GROW, 1 - 2 * MARGIN), min(h * GROW, 1 - 2 * MARGIN)
    scale = min(w * width / cut_size[0], h * height / cut_size[1])
    new_w, new_h = max(1, round(cut_size[0] * scale)), max(1, round(cut_size[1] * scale))
    left = min(max(round(cx * width - new_w / 2), round(MARGIN * width)), round((1 - MARGIN) * width) - new_w)
    top = min(max(round(cy * height - new_h / 2), round(MARGIN * height)), round((1 - MARGIN) * height) - new_h)
    return left, top, new_w, new_h


def draft(project_dir, slot_id, cutout_path, box, frame_size):
    """Write drafts/<slot>.jpg and return its project-relative path. frame_size is "WxH"."""
    from PIL import Image
    width, height = (int(value) for value in str(frame_size).lower().split("x"))
    with Image.open(cutout_path) as source:
        cut = _brighten(source.convert("RGBA"))
    left, top, new_w, new_h = placement(box, (width, height), cut.size)
    cut = cut.resize((new_w, new_h), Image.Resampling.LANCZOS)
    canvas = Image.new("RGB", (width, height), GREY)
    canvas.paste(cut, (left, top), cut)
    target = Path(project_dir) / "drafts" / f"{slot_id}.jpg"
    target.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(target, "JPEG", quality=93)
    return f"drafts/{slot_id}.jpg"
