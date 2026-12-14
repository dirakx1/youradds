"""Video ads: Seedance background clip (Higgsfield) + real product photo, headline, price and CTA composited
with FFmpeg. Runs as a background job because generation takes minutes."""
import json
import subprocess
import tempfile
import threading
import uuid
from datetime import datetime, timezone
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Optional

import imageio_ffmpeg
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from fastapi.responses import FileResponse, RedirectResponse
from pydantic import BaseModel, Field
from sqlalchemy import delete as sa_delete, select, update

from . import ai, brand, creds, imagegen, plans, productscene, storage
from .auth import current_user
from .config import CREATIVES_DIR, env
from .creatives import LANGS, _decode_image
from .db import session_scope
from .models import Video
from PIL import Image
from .render import render, theme_words, valid_theme

router = APIRouter(prefix="/api/videos", dependencies=[Depends(current_user)])
VIDEO_DIR = CREATIVES_DIR.parent / "videos"
JOBS_DIR = CREATIVES_DIR.parent / "jobs"
# platform -> format -> (width, height, seedance aspect ratio)
VIDEO_FORMATS = {
    "meta": {"reel": (1080, 1920, "9:16"), "feed_square": (1080, 1080, "1:1")},
    "tiktok": {"vertical": (1080, 1920, "9:16")},
    "google": {"youtube_landscape": (1920, 1080, "16:9")},
}


def _video_dict(row):
    return {column.name: getattr(row, column.name) for column in Video.__table__.columns}


class VidIn(BaseModel):
    platforms: list[str] = Field(min_length=1)
    product: str = Field("", max_length=80)
    description: str = Field("", max_length=500)
    audience: str = Field("", max_length=120)
    tone: str = Field("", max_length=60)
    language: str = ""
    theme: str = ""
    price: str = Field("", max_length=20)
    social_proof: str = Field("", max_length=50)
    scene_hint: str = Field("", max_length=200)
    duration: int = Field(5, ge=4, le=15)
    formats: Optional[list[str]] = None      # 'platform:format' entries, e.g. 'meta:reel'; None = every format of the chosen platforms
    resolution: str = "720p"                  # 480p = cheap draft, 720p = standard
    product_image: Optional[str] = None
    subject_hint: str = ""                   # '' = detect automatically; 'person' / 'animal' / 'none' = the advertiser says so
    avatar_consent: bool = False             # the advertiser confirms they may use the likeness of the person in the photo


def _cap(resolution: str = "720p") -> float:
    """Most one request may cost. HD (1080p) is about 5x dearer, so it has its own, higher cap."""
    name, default = ("VIDEO_HD_MAX_USD", 8.0) if resolution == "1080p" else ("VIDEO_MAX_USD", 3.0)
    try:
        return float(env(name) or default)
    except ValueError:
        return default


def _validate(body: VidIn, user_id: int) -> str:
    key = creds.higgsfield_key(user_id)
    if not imagegen.available(key):
        raise HTTPException(400, "Video needs your Higgsfield API key (Connections page)")
    if any(p not in VIDEO_FORMATS for p in body.platforms):
        raise HTTPException(400, "unknown platform")
    if body.formats is not None:
        valid = {f"{p}:{f}" for p in body.platforms for f in VIDEO_FORMATS[p]}
        if not body.formats or any(f not in valid for f in body.formats):
            raise HTTPException(400, "unknown video format for the selected platforms")
    if body.resolution not in ("480p", "720p", "1080p"):
        raise HTTPException(400, "resolution must be 480p, 720p or 1080p")
    if body.subject_hint not in ("", "person", "animal", "none"):
        raise HTTPException(400, "unknown photo subject")
    brand.fill(user_id, body, kind="video")
    if not valid_theme(body.theme) or body.language not in LANGS:
        raise HTTPException(400, "unknown theme or language")
    return key


def _selected(body: VidIn):
    """(platform, format, (w, h, ratio)) for every output the request asks for."""
    wanted = None if body.formats is None else set(body.formats)
    return [(p, f, spec) for p in dict.fromkeys(body.platforms) for f, spec in VIDEO_FORMATS[p].items()
            if wanted is None or f"{p}:{f}" in wanted]


def _subject(product, hint: str = "") -> str:
    """'person' / 'animal' when the uploaded photo shows one (the video then features that real subject), else 'none'.
    The advertiser's own choice (hint) wins over detection, which needs the Anthropic key."""
    if product is None:
        return "none"
    return hint if hint in ("person", "animal", "none") else ai.detect_subject(product)


def _plan(body: VidIn, subject: str = "none"):
    if subject != "none":
        prompt = ai.avatar_prompt(subject, body.tone, theme_words(body.theme), body.scene_hint, body.duration)
    else:
        prompt = ai.video_prompt(body.description, body.tone, theme_words(body.theme), body.scene_hint, body.duration)
    ratios = sorted({spec[2] for _, _, spec in _selected(body)})
    est = {r: (imagegen.estimate_avatar_usd(r, body.duration, body.resolution) if subject != "none"
               else imagegen.estimate_video_usd(r, body.duration, body.resolution)) for r in ratios}
    return prompt, est, round(sum(est.values()), 4)


def _check_consent(subject: str, body: VidIn):
    if subject == "person" and not body.avatar_consent:
        raise HTTPException(400, "The photo shows a person: confirm you have their permission to use their likeness")


@router.post("/estimate")
def estimate(body: VidIn, user: dict = Depends(current_user)):
    _validate(body, user["id"])
    subject = _subject(_decode_image(body.product_image) if body.product_image else None, body.subject_hint)
    _, est, total = _plan(body, subject)
    out = {"per_ratio": est, "total_usd": total, "cap_usd": _cap(body.resolution), "subject": subject,
           "hd_as_720p": body.resolution == "1080p" and subject != "none", "metered": plans.metered(user["id"])}
    if out["metered"]:
        s = plans.summary(user["id"])
        out["allowance"] = {"plan": s["plan"], "needed": sum(plans.video_units(v) for v in est.values()),
                            "remaining": s["available"]["video_s"], "limit": s["limits"]["video_s"]}
    return out


class SubjectIn(BaseModel):
    product_image: str


@router.post("/subject")
def subject_of(body: SubjectIn, user: dict = Depends(current_user)):
    """Which kind of subject (person / animal / none) the uploaded photo shows, so the form can ask for consent."""
    return {"subject": _subject(_decode_image(body.product_image) if body.product_image else None)}


@router.post("/generate", status_code=202, dependencies=[Depends(plans.require_active)])
def generate(body: VidIn, bg: BackgroundTasks, user: dict = Depends(current_user)):
    _validate(body, user["id"])
    product = _decode_image(body.product_image) if body.product_image else None
    subject = _subject(product, body.subject_hint)
    _check_consent(subject, body)
    prompt, est, total = _plan(body, subject)
    if total > _cap(body.resolution):
        raise HTTPException(400, f"estimated cost ${total:.2f} exceeds the per-video limit (${_cap(body.resolution):.2f})")
    job = uuid.uuid4().hex
    reserved, metered = [], plans.metered(user["id"])
    if metered:      # youradds' Higgsfield account pays: take the clips from the plan's monthly allowance
        try:
            for ratio, usd in est.items():
                plans.reserve(user["id"], "video_s", plans.video_units(usd), f"{job}:{ratio}")
                reserved.append(ratio)
        except Exception:
            for ratio in reserved:
                plans.refund(user["id"], "video_s", f"{job}:{ratio}")
            raise
    JOBS_DIR.mkdir(parents=True, exist_ok=True)
    if product is not None:
        product.save(JOBS_DIR / f"{job}.png")
    params = json.dumps({**body.model_dump(exclude={"product_image"}), "prompt": prompt, "subject": subject,
                         "metered": metered})
    ids = []
    with session_scope() as session:
        outputs = _selected(body)
        for p, fmt, (w, h, ratio) in outputs:
            share = est[ratio] / sum(1 for _, _, spec in outputs if spec[2] == ratio)
            video = Video(user_id=user["id"], platform=p, format=fmt, width=w, height=h, ratio=ratio,
                          duration=body.duration, cost_usd=round(share, 4), job=job, params=params,
                          started_at=datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S"))
            session.add(video)
            session.flush()
            ids.append(video.id)
    bg.add_task(run_job, ids)
    return {"videos": ids, "estimated_usd": total, "subject": subject}


def _set(ids, **kw):
    allowed = set(Video.__table__.columns.keys()) - {"id"}
    if set(kw) - allowed:
        raise ValueError("unsupported video update field")
    if not ids:
        return
    with session_scope() as session:
        session.execute(update(Video).where(Video.id.in_(ids)).values(**kw))


def _composite(clip: Path, overlay_png: Path, out: Path, w: int, h: int, dur: int):
    """Cover-fit the clip to WxH, fade the overlay in, encode H.264 without audio.
    veryfast + one thread: about 40% faster than preset medium and, more importantly, ~2x less peak memory
    (the production host has <1 GB of RAM, where 1080x1920 at preset medium was OOM-killed)."""
    fc = (f"[0:v]scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},setsar=1[v];"
          "[1:v]format=rgba,fade=t=in:st=0.3:d=0.7:alpha=1[o];[v][o]overlay=0:0:shortest=1[out]")
    cmd = [imageio_ffmpeg.get_ffmpeg_exe(), "-y", "-loglevel", "error", "-i", str(clip), "-loop", "1",
           "-t", str(dur), "-i", str(overlay_png), "-filter_complex", fc, "-map", "[out]", "-an",
           "-threads", "1", "-filter_threads", "1", "-filter_complex_threads", "1",
           "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "21", "-preset", "veryfast",
           "-movflags", "+faststart", "-t", str(dur), str(out)]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
    if r.returncode != 0 or not out.exists():
        raise RuntimeError("ffmpeg failed: " + r.stderr[-200:])


def _prepare_overlays(rows, body, product, tmp: Path, brand_text: str = "", product_in_scene: bool = False):
    """Ad copy + overlay PNG for every output row. Needs nothing from the generated clip, so run_job does this while
    Higgsfield is still rendering. Returns (copies by platform, overlay path by row id, error text by row id)."""
    copies, overlays, errors = {}, {}, {}
    for r in rows:
        try:
            if r["platform"] not in copies:
                copies[r["platform"]] = ai.creative_copy(r["platform"], body.product, body.description,
                                                         body.audience, body.tone, LANGS[body.language], body.language, brand_text)
            png = tmp / f"ov_{r['id']}.png"
            render((r["width"], r["height"]), copies[r["platform"]], product, body.theme, body.price,
                   body.social_proof, overlay=True, product_in_scene=product_in_scene).save(png)
            overlays[r["id"]] = png
        except Exception as e:
            errors[r["id"]] = str(e)[:200]
    return copies, overlays, errors


def _run_clips(ratios, gen, prepare):
    """Start one generation per aspect ratio, run `prepare` in this thread while they render, then wait for all."""
    with ThreadPoolExecutor(max_workers=len(ratios)) as ex:
        futures = [ex.submit(gen, r) for r in ratios]
        try:
            prepare()
        finally:
            for f in futures:
                f.result()     # gen() records its own errors; this only waits


GEN_TIMEOUT = 2400          # seconds to wait for Higgsfield before giving up (request keeps its id, can be resumed)
TERMINAL_BAD = ("failed", "nsfw", "canceled")


def run_job(ids):
    """Generate (or resume waiting for) the clips for these rows, then composite each one. Safe to call again
    for rows whose Higgsfield request is still pending: it re-attaches via the stored status_url."""
    if not ids:
        return
    with session_scope() as session:
        rows = [_video_dict(r) for r in session.scalars(select(Video).where(Video.id.in_(ids))).all()]
    if not rows:
        return
    params = json.loads(rows[0]["params"])
    key = creds.higgsfield_key(rows[0]["user_id"])
    body = VidIn(**{k: v for k, v in params.items() if k not in ("prompt", "subject", "metered")})
    subject = params.get("subject", "none")
    prompt = params["prompt"]
    brand_text = brand.prompt_block(brand.get(rows[0]["user_id"]))
    pimg = JOBS_DIR / f"{rows[0]['job']}.png"
    product = Image.open(pimg).convert("RGBA") if pimg.exists() else None
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        results, errors, pending, delivered = {}, {}, set(), set()

        def gen(ratio):
            grp = [r["id"] for r in rows if r["ratio"] == ratio]
            spath = None
            try:
                url = next((r["status_url"] for r in rows if r["ratio"] == ratio and r["status_url"]), None)
                if not url:   # not submitted yet
                    _set(grp, status="generating")
                    if subject != "none" and product is not None:
                        # Higgsfield fetches the photo from this URL, possibly while queued: kept until the clip ends
                        staged, spath = productscene.stage(product)
                        sub = imagegen.submit(imagegen.AVATAR_MODEL, imagegen._abody(
                            prompt, staged, ratio, body.duration, body.resolution), key)
                    else:
                        sub = imagegen.submit(imagegen.VIDEO_MODEL, imagegen._vbody(prompt, ratio, body.duration,
                                                                                   body.resolution), key)
                    _set(grp, request_id=sub["request_id"], status_url=sub["status_url"],
                         cancel_url=sub["cancel_url"], provider_status="queued")
                    url = sub["status_url"]
                else:
                    _set(grp, status="generating", error=None)
                d = imagegen.wait(url, GEN_TIMEOUT, key, interval=2, max_interval=10, on_status=lambda st: _set(grp, provider_status=st))
                dest = tmp / f"{ratio.replace(':', 'x')}.mp4"
                imagegen.download_video(d, dest)
                results[ratio] = dest
            except Exception as e:
                msg = str(e)[:200]
                if msg == "timed out":
                    pending.add(ratio)     # may still finish: keeps its allowance until it ends for good
                    msg = "still processing at Higgsfield after 40 min - use 'Check again' later"
                errors[ratio] = msg
            finally:
                if spath is not None:
                    spath.unlink(missing_ok=True)

        prepared = {}
        _run_clips(sorted({r["ratio"] for r in rows}), gen,
                   lambda: prepared.update(zip(("copies", "overlays", "errors"), _prepare_overlays(
                       rows, body, None if subject != "none" else product, tmp, brand_text, subject != "none"))))
        copies, overlays, prep_errors = prepared["copies"], prepared["overlays"], prepared["errors"]
        for r in rows:
            if r["ratio"] not in results:
                _set([r["id"]], status="failed", error=errors.get(r["ratio"], "generation failed"))
                continue
            try:
                if r["id"] in prep_errors:
                    raise RuntimeError(prep_errors[r["id"]])
                _set([r["id"]], status="compositing")
                copy = copies[r["platform"]]
                fname = f"{uuid.uuid4().hex}.mp4"
                out = tmp / fname
                _composite(results[r["ratio"]], overlays[r["id"]], out, r["width"], r["height"], body.duration)
                storage.save(out, fname, VIDEO_DIR)      # S3 when VIDEO_BUCKET is set, else the local disk
                _set([r["id"]], status="done", file=fname, headline=copy["headline"], cta=copy.get("cta", ""),
                     error=None)
                delivered.add(r["ratio"])
            except Exception as e:
                _set([r["id"]], status="failed", error=str(e)[:200])
        for ratio in ({r["ratio"] for r in rows} - delivered - pending) if params.get("metered") else ():      # nothing delivered for this clip: give back its allowance
            plans.refund(rows[0]["user_id"], "video_s", f"{rows[0]['job']}:{ratio}")


def recover():
    """After a restart: re-attach to clips already submitted to Higgsfield; fail rows that never were."""
    with session_scope() as session:
        session.execute(update(Video).where(Video.status.in_(("queued", "generating", "compositing")),
                                            (Video.status_url.is_(None)) | (Video.status_url == ""))
                        .values(status="failed", error="interrupted by server restart before submission"))
        pending = list(session.scalars(select(Video.id).where(Video.status.in_(("generating", "compositing")),
                                                              Video.status_url.is_not(None))))
    if pending:
        threading.Thread(target=run_job, args=(pending,), daemon=True).start()


def _resumable(r) -> bool:
    return bool(r["status"] == "failed" and r["status_url"] and r["provider_status"] not in TERMINAL_BAD
                and not r["file"])


@router.post("/{vid}/resume", status_code=202)
def resume(vid: int, bg: BackgroundTasks, user: dict = Depends(current_user)):
    """Re-check a request that timed out locally; if Higgsfield finished it, the video gets downloaded and composited."""
    with session_scope() as session:
        record = session.scalar(select(Video).where(Video.id == vid, Video.user_id == user["id"]))
        r = _video_dict(record) if record else None
        if not r or not _resumable(r):
            raise HTTPException(400, "this video cannot be resumed")
        ids = list(session.scalars(select(Video.id).where(Video.job == r["job"], Video.request_id == r["request_id"],
                                                          Video.status == "failed")))
        session.execute(update(Video).where(Video.id.in_(ids)).values(status="generating", error=None))
    bg.add_task(run_job, ids)
    return {"resumed": ids}


@router.post("/{vid}/cancel")
def cancel(vid: int, user: dict = Depends(current_user)):
    """Cancel while still queued at Higgsfield (they refund it). Too late once rendering has started."""
    with session_scope() as session:
        record = session.scalar(select(Video).where(Video.id == vid, Video.user_id == user["id"]))
        r = _video_dict(record) if record else None
    if not r or not r["cancel_url"]:
        raise HTTPException(400, "nothing to cancel")
    if not imagegen.cancel(r["cancel_url"], creds.higgsfield_key(user["id"])):
        raise HTTPException(409, "cannot cancel: Higgsfield already started rendering this clip")
    with session_scope() as session:
        session.execute(update(Video).where(Video.job == r["job"], Video.request_id == r["request_id"])
                        .values(status="failed", error="canceled (refunded)", provider_status="canceled", cost_usd=0))
    if json.loads(r["params"] or "{}").get("metered"):
        plans.refund(user["id"], "video_s", f"{r['job']}:{r['ratio']}")
    return {"ok": True}


@router.get("")
def list_videos(user: dict = Depends(current_user)):
    columns = [Video.id, Video.platform, Video.format, Video.width, Video.height, Video.ratio, Video.duration,
               Video.status, Video.error, Video.headline, Video.cta, Video.cost_usd, Video.created_at,
               Video.request_id, Video.provider_status, Video.status_url, Video.file, Video.started_at]
    with session_scope() as session:
        rows = [dict(r) for r in session.execute(select(*columns).where(Video.user_id == user["id"])
                                                 .order_by(Video.id.desc()).limit(100)).mappings()]
    now = datetime.now(timezone.utc)
    for r in rows:
        started = r["started_at"]
        try:
            parsed = datetime.fromisoformat(started.replace(" ", "T")).replace(tzinfo=timezone.utc) if started else None
            r["elapsed_s"] = int((now - parsed).total_seconds()) if parsed else None
        except (ValueError, TypeError):
            r["elapsed_s"] = None
    for r in rows:
        r["resumable"] = _resumable(r)
        r.pop("status_url"), r.pop("file")
    return rows


@router.get("/{vid}/file")
def video_file(vid: int, download: bool = False, user: dict = Depends(current_user)):
    with session_scope() as session:
        r = session.execute(select(Video.file, Video.platform, Video.format)
                            .where(Video.id == vid, Video.user_id == user["id"], Video.status == "done")).mappings().one_or_none()
    if not r:
        raise HTTPException(404, "video not found")
    label = f"{r['platform']}-{r['format']}-{vid}.mp4" if download else None
    if storage.in_s3(r["file"]):       # private bucket: the owner gets a short-lived link, the bytes come from S3
        return RedirectResponse(storage.url(r["file"], label), status_code=302,
                                headers={"Cache-Control": "private, no-store"})
    if not (VIDEO_DIR / r["file"]).is_file():      # not in S3: videos made before the move are still on the local disk
        raise HTTPException(404, "video not found")
    return FileResponse(VIDEO_DIR / r["file"], media_type="video/mp4", filename=label)


@router.delete("/{vid}", status_code=204)
def delete(vid: int, user: dict = Depends(current_user)):
    with session_scope() as session:
        r = session.execute(select(Video.file).where(Video.id == vid, Video.user_id == user["id"])).scalar_one_or_none()
        session.execute(sa_delete(Video).where(Video.id == vid, Video.user_id == user["id"]))
    if r:
        storage.delete(r, VIDEO_DIR)
