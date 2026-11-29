# Higgsfield Ads Studio: spike findings and decision

Date: 2026-11-25. Model: `higgsfield/ads-studio/v1.0` (text-to-image, `https://api.higgsfield.ai/higgsfield/ads-studio/v1.0`).

## Decision

**Dropped. We will not build Ads Studio into youradds.** It is not safe to use for final ads, and it cannot be used as a text-free scene generator under our compositor. Our current pipeline (a Z-Image Turbo scene, with the real product photo, headline, price and CTA composited by `render.py`) stays as it is.

Revisit only if Higgsfield adds a way to turn text off, or if we want an explicitly labelled "inspiration drafts" feature that never feeds campaigns.

## What was tested

Script: `backend/devtools/spike_ads_studio.py` (reads the key from the environment, estimates, asks before spending, saves the images and reports pixel size). Run on production as the app user with the owner's stored key held in memory only. Two billed generations, one image each, 4:5.

| Test | Input | Result |
|---|---|---|
| 1. Brief only | Spanish brief for a fictional coffee brand, price and button requested, no photo | 68 s, 1792x2240. Spanish text and accents correct. The price and the button were left out. It added unrequested copy, including an unverified product claim ("grano entero"). The product was invented. |
| 2. With a real product photo | Real packaging photo via `image_urls`, prompt said keep the bag unchanged, add no text, price or button, and leave the bottom third clear | 68 s, 1792x2240. The bag shape, brand name and main label text were kept. It ignored "no text": it added headlines, callouts and a button, and invented two fake customer reviews with star ratings and names (one was 2 stars). The small paragraph on the bag was garbled. The bottom third was not left clear. |

## Why it fails for us

1. It adds its own copy and cannot be told not to. We need exact price, CTA and claims.
2. It fabricates testimonials. That is a platform-policy and consumer-protection risk. Our pipeline only shows reviews the owner supplies and confirms are real.
3. Small packaging text degrades, which may be flagged as altered packaging.
4. Prompts cannot reserve blank space for our own price and button.

## Facts worth keeping

- Output is 1792x2240 at 4:5, above the 1080 px short-side minimum for Meta and TikTok.
- Latency was about 68 s for one image.
- The estimate endpoint returns only pricing text for this model (no number): $30 per 1M image-output tokens, $5 text input, $8 image input. The real charge must be read from the Higgsfield usage page.
- `image_urls` must be fetchable by Higgsfield. A Wikimedia Commons URL failed in 4 s with no error text (they block automated fetchers); the same photo served from youradds.co worked. Any future feature that sends product photos to Higgsfield needs short-lived, unguessable public URLs.
- On failure the status JSON has no `error` text for this model. `imagegen.wait()` reports only "generation failed".

## Production notes from the spike

- Higgsfield keys live encrypted in the database per user, not in the server environment. Running one-off code as the app user needs `YOURADS_SECRET_KEY_FILE=/var/lib/yourads/.secret_key` (set by the unit with `Environment=`, not in `meta.env`). Without it the code falls back to `backend/data/.secret_key` and cannot decrypt anything.
- A stale `/opt/yourads/backend/data/.secret_key` (dated 2026-11-14, not the live key) exists on the server. It is harmless and unused by the service.
- The temporary public photo and `/tmp` files from the test were removed.
