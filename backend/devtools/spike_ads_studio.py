"""Spike: try Higgsfield's Ads Studio model (higgsfield/ads-studio/v1.0) before building anything on it.

  python -m devtools.spike_ads_studio --estimate-only            # price check only, nothing is generated or billed
  python -m devtools.spike_ads_studio                            # estimate, ask, then generate ONE image (billed)
  python -m devtools.spike_ads_studio --image-url https://...    # with a product photo (must be a public https URL)
  python -m devtools.spike_ads_studio --ratio 9:16 --batch 2 --yes

The key comes from the environment or backend/.env, never from the command line and it is never printed:
  HF_KEY=ID:SECRET        (or HIGGSFIELD_API_KEY=ID:SECRET, or HIGGSFIELD_API_KEY + HIGGSFIELD_API_SECRET)

It reports what we need to decide on the feature: the estimated and requested cost, how long it took, the real
pixel size of each result (Meta and TikTok want at least 1080 px on the short side), and saves the files so you can
judge text and product quality by eye (accents, the price, the product itself). Nothing here touches the database.

Safety: --max-usd (default 0.50) refuses to run when the estimate is higher; without --yes it asks before spending.
The default brief is made up (a fictional coffee brand) so no real customer data is sent.
Exit status: 0 ok, 1 failed, 2 no key.
"""
import argparse
import io
import sys
import time
from pathlib import Path

import httpx
from PIL import Image

from app import imagegen
from app.config import env

MODEL = "higgsfield/ads-studio/v1.0"
RATIOS = ("1:1", "4:5", "5:4", "16:9", "9:16", "4:3", "3:4", "21:9", "3:2", "2:3", "2:1", "1:2")
DEFAULT_PROMPT = ("Anuncio para 'Café Montaña', café de origen colombiano tostado artesanalmente. Oferta de lanzamiento: "
                  "bolsa de 340 g por $32.000 COP. Mostrar la bolsa de café con una taza humeante en una cocina cálida "
                  "por la mañana. Titular corto y un botón 'Pídelo hoy'.")


def key() -> str:
    k = env("HF_KEY") or env("HIGGSFIELD_API_KEY")
    if k and ":" not in k and env("HIGGSFIELD_API_SECRET"):
        k = f"{k}:{env('HIGGSFIELD_API_SECRET')}"
    return k or ""


def body(a) -> dict:
    return {"prompt": a.prompt, "niche": a.niche, "language": a.language, "target_audience": a.audience,
            "aspect_ratio": a.ratio, "batch_size": a.batch, "image_urls": a.image_url or []}


def estimate(b: dict, k: str):
    """Returns (usd or None, raw text). Higgsfield's estimate endpoint is prose for some models, so keep the raw."""
    r = httpx.post(f"{imagegen.BASE}/estimate/{MODEL}", json=b, timeout=30, headers={"Authorization": f"Key {k}"})
    raw = r.text[:400]
    if r.status_code >= 300:
        return None, f"HTTP {r.status_code}: {raw}"
    try:
        return float(r.json()["usd"]), raw
    except Exception:
        return None, raw


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--prompt", default=DEFAULT_PROMPT)
    p.add_argument("--niche", default="Café y bebidas")
    p.add_argument("--audience", default="Adultos de 25 a 45 años en Colombia que compran café de especialidad en línea")
    p.add_argument("--language", default="Spanish (Colombia)")
    p.add_argument("--ratio", default="4:5", choices=RATIOS)
    p.add_argument("--batch", type=int, default=1, choices=range(1, 9), metavar="1-8")
    p.add_argument("--image-url", action="append", help="public https URL of a product photo (repeatable, max 10)")
    p.add_argument("--max-usd", type=float, default=0.50)
    p.add_argument("--estimate-only", action="store_true")
    p.add_argument("--yes", action="store_true", help="do not ask before spending")
    p.add_argument("--timeout", type=int, default=300)
    p.add_argument("--out", default="spike_out", help="folder for the generated images")
    a = p.parse_args()

    k = key()
    if not imagegen.available(k):
        print("No Higgsfield key (expected ID:SECRET in HF_KEY or HIGGSFIELD_API_KEY, environment or backend/.env).")
        return 2
    for u in a.image_url or []:
        if not u.startswith("https://"):
            print(f"--image-url must be a public https URL: {u}")
            return 1
    b = body(a)

    usd, raw = estimate(b, k)
    print(f"estimate: {'$%.4f' % usd if usd is not None else 'not a number'}   (raw: {raw})")
    if a.estimate_only:
        return 0
    if usd is not None and usd > a.max_usd:
        print(f"Refusing: estimate ${usd:.4f} is above --max-usd ${a.max_usd:.2f}.")
        return 1
    if usd is None:
        print("No numeric estimate; the real charge is token-based. Pricing: image output $30 per 1M tokens, "
              "text input $5, image input $8.")
    if not a.yes and input(f"Generate {a.batch} image(s) at {a.ratio}? This is billed to your Higgsfield account [y/N] ").lower() != "y":
        print("Cancelled, nothing was billed.")
        return 0

    t0 = time.time()
    try:
        sub = imagegen.submit(MODEL, b, k)
        print(f"submitted {sub['request_id']}")
        d = imagegen.wait(sub["status_url"], a.timeout, k, interval=3, max_interval=10,
                          on_status=lambda s: print(f"  status: {s} ({time.time() - t0:.0f}s)"))
    except imagegen.ImageGenError as e:
        print(f"FAILED after {time.time() - t0:.0f}s: {e}")
        try:                                   # the app's poller drops Higgsfield's own explanation; show it here
            st = httpx.get(sub["status_url"], headers={"Authorization": f"Key {k}"}, timeout=30).json()
            print(f"  provider says: status={st.get('status')} error={str(st.get('error'))[:300]}")
        except Exception:
            pass
        return 1
    secs = time.time() - t0

    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    images = d.get("images") or []
    print(f"done in {secs:.0f}s, {len(images)} image(s)")
    bad = 0
    for i, im in enumerate(images, 1):
        try:
            r = httpx.get(imagegen._https(im["url"]), timeout=60, follow_redirects=True)
            r.raise_for_status()
            img = Image.open(io.BytesIO(r.content))
            w, h = img.size
            ext = (img.format or "png").lower()
            path = out / f"ads-studio-{sub['request_id'][:8]}-{i}.{ext}"
            path.write_bytes(r.content)
            ok = min(w, h) >= 1080
            bad += not ok
            print(f"  {path}: {w}x{h} {img.format} {len(r.content) // 1024} KB  "
                  f"{'ok for Meta/TikTok (>=1080 short side)' if ok else 'BELOW 1080 on the short side: would need upscaling'}")
        except Exception as e:                       # report and keep going; one bad download should not hide the rest
            bad += 1
            print(f"  image {i}: could not download or read ({e.__class__.__name__})")
    print("\nCheck by eye: accents (ñ, á, é), the price, the headline, whether the product looks right, and any text "
          "that was not in the brief. Check the real charge on your Higgsfield usage page.")
    return 0 if images and not bad else 1


if __name__ == "__main__":
    sys.exit(main())
