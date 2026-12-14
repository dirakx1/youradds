import base64
import binascii
import io
import re
import uuid
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import delete as sa_delete, select, update
from PIL import Image, UnidentifiedImageError

from concurrent.futures import ThreadPoolExecutor
from . import ai, brand, creds, imagegen, plans, productscene
from .auth import current_user
from .config import CREATIVES_DIR, env
from .db import session_scope
from .models import Campaign, Creative
from .render import FORMATS, THEMES, render, theme_words, valid_theme

router = APIRouter(prefix="/api/creatives", dependencies=[Depends(current_user)])
MAX_UPLOAD = 8 * 1024 * 1024
LANGS = {"en": "English", "es": "Spanish", "pt": "Portuguese", "fr": "French", "de": "German", "it": "Italian"}


class Testimonial(BaseModel):
    name: str = Field(max_length=40)
    text: str = Field(max_length=140)


class GenIn(BaseModel):
    platforms: list[str] = Field(min_length=1)
    product: str = Field("", max_length=80)            # empty = the brand's first product
    description: str = Field("", max_length=500)       # empty = from the brand's product
    audience: str = Field("", max_length=120)          # empty = the brand's ideal customer
    tone: str = Field("", max_length=60)               # empty = the brand's tone
    language: str = ""                                 # empty = the brand's language
    theme: str = ""                                    # empty = the brand palette (or purple without a brand)
    price: str = Field("", max_length=20)
    social_proof: str = Field("", max_length=50)       # user-supplied and true, e.g. "4.8/5 from 1,200 reviews"
    testimonials: list[Testimonial] = Field(default_factory=list, max_length=3)  # real ones only
    scene: bool = False                                # AI background scenes via Higgsfield
    scene_hint: str = Field("", max_length=200)        # optional art direction, e.g. "cozy bedroom at night"
    product_scene: bool = False                        # premium: the real product photo placed in a styled scene (needs product_image)
    product_scene_style: str = Field(productscene.DEFAULT_STYLE, max_length=40)
    headline: str = Field("", max_length=80)           # the owner's own ad text (e.g. edited in the plan) beats generated copy
    subheadline: str = Field("", max_length=300)
    cta: str = Field("", max_length=30)
    link: str = Field("", max_length=300)              # where the button goes: a web page or a WhatsApp number
    product_image: Optional[str] = None                # base64 (PNG with transparent background works best)


normalize_link = brand.normalize_link


def _decode_image(b64: str) -> Image.Image:
    if "," in b64[:100]:
        b64 = b64.split(",", 1)[1]
    if len(b64) > MAX_UPLOAD * 4 // 3 + 16:
        raise HTTPException(413, "product image too large (max 8MB)")
    try:
        img = Image.open(io.BytesIO(base64.b64decode(b64, validate=True)))
        if img.width * img.height > 40_000_000:
            raise HTTPException(400, "image dimensions too large")
        img = img.convert("RGBA")
    except HTTPException:
        raise
    except (binascii.Error, UnidentifiedImageError, OSError, ValueError):
        raise HTTPException(400, "invalid product image")
    img.thumbnail((2000, 2000))
    return img


@router.get("/options")
def options(user: dict = Depends(current_user)):
    return {"formats": {p: {k: list(v) for k, v in f.items()} for p, f in FORMATS.items()},
            "themes": list(THEMES), "languages": LANGS, "scene_available": imagegen.available(creds.higgsfield_key(user["id"])),
            "scene_cost_cap_usd": _cap(), "product_scene_styles": list(productscene.STYLES),
            "product_scene_cap_usd": productscene.cap(), "allowance": plans.summary(user["id"])}


def _cap() -> float:
    try:
        return float(env("SCENE_MAX_USD") or 0.5)
    except ValueError:
        return 0.5


def make_scenes(body: "GenIn", ratios: set[str], key: str):
    """One scene per distinct aspect ratio (shared across platforms). Returns (scenes, cost_usd, warnings, prompt)."""
    warnings: list[str] = []
    prompt = ai.scene_prompt(body.product, body.description, body.audience, body.tone, theme_words(body.theme), body.scene_hint)
    est = [imagegen.estimate_usd(prompt, r, key) for r in sorted(ratios)]
    if all(e is not None for e in est):
        total = sum(est)
        if total > _cap():
            raise HTTPException(400, f"estimated scene cost ${total:.3f} exceeds SCENE_MAX_USD (${_cap():.2f})")
        per = dict(zip(sorted(ratios), est))
    else:
        per = {}
        warnings.append("Could not get a cost estimate from Higgsfield; proceeding (max 5 images + retries).")
    spent = 0.0

    def one(ratio):
        cost = 0.0
        for attempt in range(2):
            img = imagegen.generate(prompt if attempt == 0 else prompt + ", plain background, uncluttered", ratio, key)
            cost += per.get(ratio) or 0
            ok, why = ai.qa_scene(img)
            if ok:
                return ratio, img, cost, None
            warn = f"{ratio} scene rejected by quality check ({why})"
        return ratio, None, cost, warn

    scenes = {}
    with ThreadPoolExecutor(max_workers=min(5, len(ratios))) as ex:
        futs = {r: ex.submit(one, r) for r in ratios}
        for r, f in futs.items():
            try:
                _, img, cost, warn = f.result()
                spent += cost
                if img is not None:
                    scenes[r] = img
                if warn:
                    warnings.append(warn + " - used gradient background")
            except imagegen.ImageGenError as e:
                warnings.append(f"{r} scene failed: {e} - used gradient background")
    return scenes, round(spent, 4), warnings, prompt


@router.post("/generate", dependencies=[Depends(plans.require_active)])
def generate(body: GenIn, user: dict = Depends(current_user)):
    bad = [p for p in body.platforms if p not in FORMATS]
    if bad:
        raise HTTPException(400, f"unknown platform(s): {bad}")
    b = brand.fill(user["id"], body, kind="creative")
    if not valid_theme(body.theme):
        raise HTTPException(400, "unknown theme")
    if body.language not in LANGS:
        raise HTTPException(400, "unsupported language")
    link = normalize_link(body.link)
    product = _decode_image(body.product_image) if body.product_image else None
    CREATIVES_DIR.mkdir(parents=True, exist_ok=True)
    tests = [t for t in (x if isinstance(x, dict) else x.model_dump() for x in body.testimonials)
             if t["name"].strip() and t["text"].strip()]   # brand reviews arrive as plain dicts
    scenes, spent, warnings, sprompt = {}, 0.0, [], None
    if body.scene:
        key = creds.higgsfield_key(user["id"])
        if not imagegen.available(key):
            raise HTTPException(400, "Scene backgrounds need your Higgsfield API key (Connections page)")
        ratios = {imagegen.nearest_ratio(*size) for p in set(body.platforms) for size in FORMATS[p].values()}
        ref = f"bg:{uuid.uuid4().hex}"
        metered = plans.metered(user["id"])
        if metered:
            plans.reserve(user["id"], "bg", len(ratios), ref)
        try:
            scenes, spent, warnings, sprompt = make_scenes(body, ratios, key)
        except Exception:
            if metered:
                plans.refund(user["id"], "bg", ref)
            raise
        if metered:      # background images that failed fall back to a gradient and do not count
            plans.refund(user["id"], "bg", ref, len(ratios) - len(scenes))
    pscenes = {}
    if body.product_scene:
        if product is None:
            raise HTTPException(400, "Premium product scene needs your product photo")
        if body.product_scene_style not in productscene.STYLES:
            raise HTTPException(400, "unknown product scene style")
        pkey = creds.higgsfield_key(user["id"])
        if not imagegen.available(pkey):
            raise HTTPException(400, "Premium product scenes need your Higgsfield API key (Connections page)")
        # portrait and square formats only: a landscape layout puts the text in the left half, over the product
        pratios = {imagegen.nearest_ratio(*size) for p in set(body.platforms) for size in FORMATS[p].values()
                   if size[0] / size[1] <= 1.4}
        if pratios:
            pref = f"scene:{uuid.uuid4().hex}"
            pmetered = plans.metered(user["id"])
            if pmetered:
                plans.reserve(user["id"], "scene", len(pratios), pref)
            try:
                pscenes, pspent, pwarn = productscene.make(product, body.product, body.product_scene_style, pratios, pkey)
            except Exception:
                if pmetered:
                    plans.refund(user["id"], "scene", pref)
                raise
            if pmetered:
                plans.refund(user["id"], "scene", pref, len(pratios) - len(pscenes))
            spent = round(spent + pspent, 4)
            warnings += pwarn
    out = []
    for platform in dict.fromkeys(body.platforms):
        copy = ai.creative_copy(platform, body.product, body.description, body.audience, body.tone,
                                LANGS[body.language], body.language, brand.prompt_block(b))
        copy = {**copy, "product_name": body.product, "product_desc": body.description[:160]}
        for key, val in (("headline", body.headline), ("subheadline", body.subheadline), ("cta", body.cta)):
            if val.strip():
                copy[key] = val.strip()
        if body.headline.strip():
            copy["accent"] = ""
        if not link:
            copy = {**copy, "cta": ""}          # a button that goes nowhere is not drawn
        for fmt, size in FORMATS[platform].items():
            ratio = imagegen.nearest_ratio(*size)
            if size[0] / size[1] <= 1.4 and ratio in pscenes:       # the real product is already in this scene
                img = render(size, {**copy, "product_name": "", "product_desc": ""}, None, body.theme, body.price,
                             body.social_proof, testimonials=tests, scene=pscenes[ratio], product_in_scene=True)
            else:
                img = render(size, copy, product, body.theme, body.price, body.social_proof, testimonials=tests,
                             scene=scenes.get(ratio))
            fname = f"{uuid.uuid4().hex}.png"
            img.save(CREATIVES_DIR / fname, optimize=True)
            with session_scope() as session:
                creative = Creative(user_id=user["id"], platform=platform, format=fmt, width=size[0], height=size[1],
                                    file=fname, headline=copy["headline"], subheadline=copy.get("subheadline", ""),
                                    cta=copy.get("cta", ""), link=link, language=body.language)
                session.add(creative)
                session.flush()
                creative_id = creative.id
            out.append({"id": creative_id, "platform": platform, "format": fmt, "width": size[0],
                        "height": size[1], "headline": copy["headline"]})
    return {"creatives": out, "llm": ai.llm_available(), "scene_cost_usd": spent, "warnings": warnings,
            "scene_prompt": sprompt}


@router.get("")
def list_creatives(user: dict = Depends(current_user)):
    columns = [Creative.id, Creative.platform, Creative.format, Creative.width, Creative.height, Creative.headline,
               Creative.subheadline, Creative.cta, Creative.link, Creative.language, Creative.campaign_id, Creative.created_at]
    with session_scope() as session:
        return [dict(r) for r in session.execute(select(*columns).where(Creative.user_id == user["id"])
                                                 .order_by(Creative.id.desc()).limit(200)).mappings()]


@router.get("/{cid}/image")
def image(cid: int, download: bool = False, user: dict = Depends(current_user)):
    with session_scope() as session:
        r = session.execute(select(Creative.file, Creative.platform, Creative.format)
                            .where(Creative.id == cid, Creative.user_id == user["id"])).mappings().one_or_none()
    if not r or not (CREATIVES_DIR / r["file"]).is_file():
        raise HTTPException(404, "creative not found")
    return FileResponse(CREATIVES_DIR / r["file"], media_type="image/png",
                        filename=f"{r['platform']}-{r['format']}-{cid}.png" if download else None)


class AttachIn(BaseModel):
    campaign_id: int


@router.post("/{cid}/attach")
def attach(cid: int, body: AttachIn, user: dict = Depends(current_user)):
    """Link the creative to a campaign and copy its text onto the campaign."""
    with session_scope() as session:
        cr = session.execute(select(Creative.headline, Creative.subheadline, Creative.cta, Creative.link)
                             .where(Creative.id == cid, Creative.user_id == user["id"])).mappings().one_or_none()
        camp = session.scalar(select(Campaign.id).where(Campaign.id == body.campaign_id,
                                                         Campaign.user_id == user["id"]))
        if not cr or not camp:
            raise HTTPException(404, "creative or campaign not found")
        session.execute(update(Creative).where(Creative.id == cid, Creative.user_id == user["id"])
                        .values(campaign_id=body.campaign_id))
        session.execute(update(Campaign).where(Campaign.id == body.campaign_id, Campaign.user_id == user["id"])
                        .values(headline=cr["headline"], body=cr["subheadline"], cta=cr["cta"],
                                **({"landing_url": cr["link"]} if cr["link"] else {})))
    return {"ok": True}


@router.delete("/{cid}", status_code=204)
def delete(cid: int, user: dict = Depends(current_user)):
    with session_scope() as session:
        r = session.execute(select(Creative.file).where(Creative.id == cid, Creative.user_id == user["id"])).scalar_one_or_none()
        session.execute(sa_delete(Creative).where(Creative.id == cid, Creative.user_id == user["id"]))
    if r:
        (CREATIVES_DIR / r).unlink(missing_ok=True)
