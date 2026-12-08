"""Set look (V8.2): intensity, colours, signature element and evidence devices for every secondary image.

Everything here is compiled locally into the prompt, so the agent only writes a few optional words in
plan.json (`world`, per-slot `device`); defaults come from the product category, the product photos
and the slot role. Rules taken from the 易逊 visual workshop (visual hammer, density levels, device
rotation, typography hierarchy) and its lighting test (2026-12): the product photos give identity, not
light; a light product needs a mid-tone setting behind it; the accent colour never sits directly behind
product parts of the same colour.
"""
from __future__ import annotations

import colorsys
import re

INTENSITIES = ("restrained", "standard", "bold")
HEX = re.compile(r"^#[0-9A-Fa-f]{6}$")
DEVICES = ("hero", "inventory", "measure", "callouts", "zoom", "steps", "compare", "icons", "grid", "numbers")

# Category words -> intensity (care / medical / baby read calm; food / supplements / pets / beauty read loud).
RESTRAINED_WORDS = re.compile(
    r"\b(sitz|bath|toilet|bidet|medical|health|hospital|mobility|walker|cane|brace|support|orthopedic|posture|baby|infant|"
    r"newborn|toddler|nursery|postpartum|maternity|pregnan\w*|care|hygien\w*|incontinen\w*|massag\w*|therap\w*|pain|"
    r"bandage|first aid|senior|elderly|pill|wellness|sleep|pillow|mattress|bedding|luxury|jewel\w*|watch)\b", re.I)
BOLD_WORDS = re.compile(
    r"\b(food|snack|candy|gumm\w*|chocolate|coffee|tea|drink|beverage|juice|protein|supplement|vitamin\w*|capsule|powder|"
    r"collagen|pet|dog|puppy|cat|kitten|treat|chew|toy|makeup|cosmetic|lipstick|lip|nail|beauty|serum|skincare|"
    r"shampoo|perfume|fragrance|party|kids?|game|sport\w*|fitness|gym)\b", re.I)

DEFAULT_ACCENT = {"restrained": "#5B7FA6", "standard": "#2F6FB0", "bold": "#E4572E"}
DEFAULT_INK = "#1F2A3A"

LOOK = {
    "restrained": "calm and premium, soft window light, hairline graphics, nothing flying",
    "standard": "confident commercial, crisp graphics, the product large and bright",
    "bold": "high-impact advert, energetic related elements around the product, heavy poster headline",
}
SURFACE = {
    "restrained": "a real setting with depth on a warm mid-tone surface (light oak, linen or stone), soft greige wall",
    "standard": "a real setting with depth on a mid-tone surface, or one broad mid-tone colour panel",
    "bold": "a saturated accent-colour field with a bright pool of light behind the product",
}
HEADLINE_WIDTH = {"restrained": "45-60%", "standard": "50-65%", "bold": "55-72%"}

DEVICE_LINE = {
    "hero": "the product in its real setting as the clear hero; at most one small pill label, no badges",
    "inventory": "an inventory layout: every included part laid out neatly and fully visible, each with its own pill "
                 "label joined to it by a thin leader line",
    "measure": "clean measurement brackets with the exact sizes from the text, drawn along the product edges they name",
    "callouts": "thin leader lines from the named parts to pill labels",
    "zoom": "one circular zoom inset that magnifies the named detail exactly as the product detail photo shows it, joined "
            "to its place by a thin line",
    "steps": "numbered step cards side by side, each a small picture of one real step with its caption",
    "compare": "a split comparison: the problem state on one side, the product solving it on the other, one short label each",
    "icons": "a neat row of simple line icons, each with its short label",
    "grid": "a small grid of real use scenes, one caption under each",
    "numbers": "one or two oversized numbers from the text as graphic anchors, each with a short label",
}
CALLOUT_STYLE = {
    "hero": "small pill label", "inventory": "pill label with a thin leader line to the part it names",
    "measure": "dimension label on its measurement bracket", "callouts": "pill label with a thin leader line to the part it names",
    "zoom": "pill label with a thin leader line to the part it names", "steps": "numbered step caption, in order",
    "compare": "short label on its side of the comparison", "icons": "short label under its line icon",
    "grid": "caption under its scene", "numbers": "short label next to its number",
}
RECIPE_DEVICE = {"steps": "steps", "scene_grid": "grid"}     # detail roles already default to callouts
COLOUR_HUES = {        # name pattern -> hue range in degrees (low, high; low > high wraps past red)
    "red": (r"\b(red|crimson|scarlet|burgundy)\b", (345, 15)), "orange": (r"\b(orange|coral)\b", (15, 40)),
    "yellow": (r"\b(yellow|gold|golden|mustard)\b", (40, 66)), "green": (r"\b(green|mint|sage|lime)\b", (66, 165)),
    "teal": (r"\b(teal|turquoise|aqua|cyan)\b", (165, 200)), "blue": (r"\b(blue|navy|cobalt)\b", (195, 252)),
    "purple": (r"\b(purple|violet|lavender|lilac)\b", (252, 295)), "pink": (r"\b(pink|magenta|fuchsia|rose)\b", (295, 345)),
}
ROLE_DEVICE = {
    "size_or_components": "inventory", "primary_use_case": "hero", "compatibility_or_installation": "steps",
    "material_or_detail": "callouts", "storage_or_package": "inventory", "problem_solution": "compare",
    "a_plus_header": "hero", "a_plus_feature": "icons", "a_plus_detail": "callouts", "a_plus_lifestyle": "hero",
    "a_plus_comparison": "compare", "a_plus_story": "hero",
}
NUMBER_WITH_UNIT = re.compile(r"\d\s*(cm|mm|m|in|inch|inches|ft|\"|lb|lbs|kg|g|oz|ml|l)\b", re.I)

RELIGHT = ("Light: relight the product like a studio product shot - soft key light from the upper left, crisp highlights "
           "on edges and rims, soft contact shadow; clearly brighter or darker than what is right behind it.")


def intensity_for(product):
    """Auto intensity from the product name and look (category words)."""
    text = f"{product.get('name', '')} {product.get('look', '')}"
    if RESTRAINED_WORDS.search(text):
        return "restrained"
    if BOLD_WORDS.search(text):
        return "bold"
    return "standard"


def colour_words(text):
    """Saturated colour names in the product text, in a fixed order (cream, white, wood... are not accents)."""
    return [name for name, (pattern, _) in COLOUR_HUES.items() if re.search(pattern, text or "", re.I)]


def accent_from_pixels(pixels, colours=None, *, strict=False):
    """Most frequent saturated product hue as #RRGGBB, or None (pixels: N x 3 float array).

    colours: colour names from the product text; their hues are preferred. strict (a photo whose
    background could not be cut away): only those hues count, so a wood floor or a wall never wins."""
    import numpy as np
    if pixels is None or not len(pixels):
        return None
    chroma = pixels.max(axis=1) - pixels.min(axis=1)
    luminance = pixels @ np.asarray([0.299, 0.587, 0.114], np.float32)
    keep = (chroma >= (60 if strict else 45)) & (luminance > 40) & (luminance < 235)
    vivid = pixels[keep][:: max(1, int(keep.sum()) // 4000)]
    if len(vivid) < 50:
        return None
    hues = np.asarray([colorsys.rgb_to_hsv(*(value / 255.0))[0] * 360 for value in vivid])
    if colours:
        named = np.zeros(len(vivid), bool)
        for name in colours:
            low, high = COLOUR_HUES[name][1]
            named |= (hues >= low) & (hues < high) if low < high else (hues >= low) | (hues < high)
        if named.sum() >= 50:
            vivid, hues = vivid[named], hues[named]
        elif strict:
            return None
    if strict and not colours:
        return None
    if not strict and not colours and keep.mean() < 0.004:
        return None
    bins = np.floor(hues / 30).astype(int) % 12
    best = int(np.bincount(bins, minlength=12).argmax())
    rgb = np.median(vivid[bins == best], axis=0) / 255.0
    hue, light, sat = colorsys.rgb_to_hls(*rgb)     # phone light washes colours out: keep the hue, make it a label colour
    rgb = colorsys.hls_to_rgb(hue, min(max(light, 0.30), 0.48), max(sat, 0.45))
    return "#%02X%02X%02X" % tuple(int(round(v * 255)) for v in rgb)


def photo_accent(path, colours=None):
    """Accent sampled from one product photo (plain backdrop: cut-out pixels; otherwise its centre, named colours only)."""
    import studio_main
    image, alpha = studio_main.open_normalized(path)
    image = image.copy()
    image.thumbnail((900, 900))
    if alpha is not None:
        alpha = alpha.resize(image.size)
    pixels, source = studio_main.product_colours(image, alpha)
    return accent_from_pixels(pixels, colours, strict=source != "cutout")


def device_for(slot, entry, recipe):
    """(device, reason) for a secondary slot: the agent's choice, else the template recipe, else the slot role."""
    if entry.get("device"):
        return entry["device"], "plan"
    if recipe in RECIPE_DEVICE:
        return RECIPE_DEVICE[recipe], "template"
    device = ROLE_DEVICE.get(slot["role"], "callouts")
    copy = entry.get("copy") or {}
    words = " ".join([copy.get("headline") or "", copy.get("subline") or "", *(copy.get("callouts") or [])])
    if device == "inventory" and NUMBER_WITH_UNIT.search(words) and len(copy.get("callouts") or []) <= 2:
        device = "measure"
    if device in {"inventory", "callouts", "icons"} and not copy.get("callouts"):
        device = "hero"
    return device, "role"


def rotation_warnings(order, devices):
    """Adjacent images with the same device, or one device more than twice (hero may repeat twice)."""
    warnings, counts, previous = [], {}, None
    for slot_id in order:
        device = devices.get(slot_id)
        if not device:
            previous = None
            continue
        counts[device] = counts.get(device, 0) + 1
        if device == previous and device != "hero":
            warnings.append({"path": f"$.slots.{slot_id}.device", "code": "ROTATION",
                             "message": f"same evidence device ({device}) as the image before; pick another device"})
        previous = device
    for device, count in counts.items():
        if count > 2:
            warnings.append({"path": "$.slots", "code": "ROTATION",
                             "message": f"{device} used {count} times; use one device at most twice per set"})
    return warnings


def resolve(plan, accent_auto=None):
    """The set's world with every default filled in (stored in the plan snapshot)."""
    world = dict(plan.get("world") or {})
    intensity = world.get("intensity") or intensity_for(plan.get("product") or {})
    return {"intensity": intensity, "intensity_source": "plan" if world.get("intensity") else "category",
            "accent": world.get("accent") or accent_auto or DEFAULT_ACCENT[intensity],
            "accent_source": "plan" if world.get("accent") else ("product" if accent_auto else "default"),
            "ink": world.get("ink") or DEFAULT_INK, "field": world.get("field") or "",
            "hammer": world.get("hammer") or ""}


def look_lines(world, device, kind, own_palette=False):
    """Set look, signature element, evidence graphic and hierarchy lines (own_palette: a user template sets colours)."""
    intensity = world["intensity"]
    surface = f"background colour {world['field']}" if world.get("field") else SURFACE[intensity]
    colours = "" if own_palette else (f" Accent {world['accent']} for the signature element, labels and one headline word "
                                      f"(never right behind product parts of that colour); text {world['ink']}.")
    lines = [f"Set look (every image): {LOOK[intensity]}; {surface}.{colours}"]
    if world.get("hammer"):
        lines.append(f"Signature element: {world['hammer'].rstrip(' .')}, in a form that suits this layout.")
    lines.append(f"Graphic device: {DEVICE_LINE[device]}.")
    width = HEADLINE_WIDTH[intensity] if kind != "a_plus" else "35-60%"
    lines.append(f"Hierarchy: headline about {width} of the width and about 3x the small text; the product is the largest "
                 "object; no large empty flat area.")
    return lines
