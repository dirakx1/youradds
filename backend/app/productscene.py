"""Premium product scene: the owner's REAL product photo placed in a styled scene by Higgsfield Marketing Studio
(preset mode). The model is told to add no text, so the headline, price and button are still drawn by render.py.

Higgsfield has to fetch the photo from a public https URL, so it is staged for a few minutes under an unguessable
name (GET /api/scene-inputs/<token>.jpg, no login) and deleted as soon as generation ends. Findings from the spike:
docs/higgsfield-marketing-studio-findings.md."""
from __future__ import annotations
import io
import logging
import re
import secrets
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx
from fastapi import APIRouter, HTTPException
from fastapi.responses import Response
from PIL import Image

from . import ai, imagegen
from .config import CREATIVES_DIR, env

log = logging.getLogger("yourads.productscene")
MODEL = "marketing-studio/image"
PRESETS_URL = f"{imagegen.BASE}/marketing-studio/image/presets"
# Only presets that show the product on its own. Never the ones that draw headlines, comparisons or reviews
# (Ads Studio invented testimonials) and not the ones that need a hand or a specific food. Resolved by NAME at run time:
# Higgsfield edits its preset catalog, so ids are never stored.
STYLES = ("Sand Dune Plinth", "Push-Up Pedestal", "Purple Pedestal", "Giant Pack Stage", "Pink Flat Lay",
          "Ingredient Halo", "White Archway", "Clay Dreamscape", "Torn Kraft Window", "Capsule Ring")
DEFAULT_STYLE = STYLES[0]
ASSUMED_USD = 0.40            # per image when Higgsfield gives no estimate (measured: $0.373 at 2K)
INPUT_DIR = CREATIVES_DIR.parent / "scene_inputs"
TTL = 3600                    # seconds a staged photo stays reachable (scenes take ~2 min; a video may queue for a while)
NAME_RE = re.compile(r"^[A-Za-z0-9_-]{20,64}\.jpg$")

public = APIRouter()          # fetched by Higgsfield: no session header
_presets = {"at": 0.0, "ids": {}}


def cap() -> float:
    try:
        return float(env("PRODUCT_SCENE_MAX_USD") or 2.0)
    except ValueError:
        return 2.0


def base_url() -> str:
    return (env("PUBLIC_BASE_URL") or "https://youradds.co").rstrip("/")


# ---- staging the photo -------------------------------------------------------------------------------------------
def sweep(now: float | None = None):
    """Delete staged photos older than TTL (leftovers from a crash). Called at startup and before each staging."""
    now = now or time.time()
    if not INPUT_DIR.is_dir():
        return
    for f in INPUT_DIR.iterdir():
        try:
            if f.is_file() and now - f.stat().st_mtime > TTL:
                f.unlink()
        except OSError:
            pass


def stage(photo: Image.Image) -> tuple[str, Path]:
    """Save the photo (flattened on white, at most 2048 px, no metadata) and return (public URL, file)."""
    sweep()
    INPUT_DIR.mkdir(parents=True, exist_ok=True)
    rgba = photo.convert("RGBA")
    flat = Image.new("RGB", rgba.size, (255, 255, 255))
    flat.paste(rgba, mask=rgba.split()[3])
    flat.thumbnail((2048, 2048))
    name = f"{secrets.token_urlsafe(24)}.jpg"
    path = INPUT_DIR / name
    flat.save(path, "JPEG", quality=92)
    return f"{base_url()}/api/scene-inputs/{name}", path


@public.get("/api/scene-inputs/{name}")
def staged_photo(name: str):
    path = INPUT_DIR / name
    if not NAME_RE.match(name) or not path.is_file() or time.time() - path.stat().st_mtime > TTL:
        raise HTTPException(404, "not found")
    return Response(path.read_bytes(), media_type="image/jpeg",
                    headers={"Cache-Control": "no-store", "X-Robots-Tag": "noindex"})


# ---- Higgsfield calls ----------------------------------------------------------------------------------------------
def preset_id(style: str, key: str) -> str:
    """Id of a preset by name (catalog cached for an hour). Raises ImageGenError when it is not offered right now."""
    if style not in STYLES:
        raise imagegen.ImageGenError("unknown style")
    if time.time() - _presets["at"] > 3600 or style not in _presets["ids"]:
        ids, cursor = {}, None
        try:
            for _ in range(10):
                r = httpx.get(PRESETS_URL, params={"size": 50, **({"cursor": cursor} if cursor else {})},
                              headers={"Authorization": imagegen._auth(key)}, timeout=30)
                imagegen._check(r)
                d = r.json()
                ids.update({i["name"]: i["id"] for i in d.get("items", []) if i.get("name") in STYLES and i.get("id")})
                cursor = d.get("cursor")
                if not cursor:
                    break
        except (httpx.HTTPError, ValueError, KeyError):
            raise imagegen.ImageGenError("could not read the style list")
        _presets.update(at=time.time(), ids=ids)
    if style not in _presets["ids"]:
        raise imagegen.ImageGenError(f'style "{style}" is not available right now')
    return _presets["ids"][style]


def prompt(product: str) -> str:
    """Fixed wording, tested in the spike. Only the product NAME goes in: descriptions could smuggle in claims."""
    name = re.sub(r"\s+", " ", product).strip()[:80].replace("'", "")
    return (f"Anuncio de producto para '{name}'. Mantén el producto exactamente como en la foto de referencia, sin "
            "cambiar su diseño, su forma ni su texto. No agregues ningún titular, eslogan, precio, botón ni texto en la "
            "imagen: el único texto visible debe ser el impreso en el empaque. Mantén despejada la parte superior de la "
            "imagen. Do not add any headline, slogan, caption or other text to the image; the only visible text is what "
            "is printed on the product. Do not add people.")


def body(product: str, image_url: str, ratio: str, pid: str) -> dict:
    # additionalProperties is false on this model; aspect_ratio has no 4:5 (imagegen.nearest_ratio picks the closest)
    return {"prompt": prompt(product), "enhance_prompt": True, "preset_id": pid, "image_urls": [image_url],
            "quality": "high", "resolution": "2k", "aspect_ratio": ratio}


def make(photo: Image.Image, product: str, style: str, ratios: set[str], key: str, limit: float | None = None):
    """One scene per distinct aspect ratio. Returns (scenes by ratio, cost in USD, warnings). A ratio that fails or is
    rejected by the quality check is simply missing, and the caller falls back to the normal background for it.
    Raises HTTPException(400) before spending anything when the estimate is over the cap."""
    limit = cap() if limit is None else limit
    ratios = sorted(ratios)
    warnings: list[str] = []
    try:
        pid = preset_id(style, key)
    except imagegen.ImageGenError as e:
        return {}, 0.0, [f"Premium scene unavailable: {e} - used the normal background"]
    url, path = stage(photo)
    try:
        est = {r: imagegen.estimate_body_usd(MODEL, body(product, url, r, pid), key) for r in ratios}
        if any(v is None for v in est.values()):
            warnings.append("Could not get a cost estimate from Higgsfield; assumed "
                            f"${ASSUMED_USD:.2f} per image.")
        per = {r: (v if v is not None else ASSUMED_USD) for r, v in est.items()}
        total = sum(per.values())
        if total > limit:
            raise HTTPException(400, f"estimated premium scene cost ${total:.2f} exceeds PRODUCT_SCENE_MAX_USD (${limit:.2f})")

        def one(ratio):
            d = imagegen._submit_wait(MODEL, body(product, url, ratio, pid), 420, key, interval=3)
            img = imagegen.download_image(d)
            ok, why = ai.qa_product_scene(img)
            return img, ok, why

        scenes, spent = {}, 0.0
        with ThreadPoolExecutor(max_workers=min(3, len(ratios))) as ex:
            futs = {r: ex.submit(one, r) for r in ratios}
            for r, f in futs.items():
                try:
                    img, ok, why = f.result()
                    spent += per[r]                       # a finished generation is billed even if we then reject it
                    if ok:
                        scenes[r] = img
                    else:
                        warnings.append(f"{r} premium scene rejected by quality check ({why}) - used the normal background")
                except imagegen.ImageGenError as e:
                    warnings.append(f"{r} premium scene failed: {e} - used the normal background")
        return scenes, round(spent, 4), warnings
    finally:
        path.unlink(missing_ok=True)
