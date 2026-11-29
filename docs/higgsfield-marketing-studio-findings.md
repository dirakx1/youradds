# Higgsfield Marketing Studio (image): spike findings

Date: 2026-11-28. Model: `marketing-studio/image` (also `marketing-studio/image/flare` and `/sunburst` in the catalog, not tested). Related: `docs/higgsfield-ads-studio-findings.md` (dropped) and `docs/mini-drama-ad-sketch.md`.

## Decision

**Use it, as an optional "premium product scene".** The real product photo goes in, preset mode returns the product inside a scene with no person, we ask it to add no text, and our compositor adds the Spanish headline, price and CTA. Ads Studio failed on text, invented reviews and garbled labels; this model kept the product faithful.

## What was tested

Two billed generations on production with the owner's stored key, same product photo (a real packaging shot, CC BY-SA 4.0, Wikimedia Commons), preset **Sand Dune Plinth**, `enhance_prompt: true`, `quality: high`, `resolution: 2k`, `aspect_ratio: 3:4`.

| Run | Prompt | Result |
|---|---|---|
| 1 | Brand name and "keep the bag exactly as in the photo" | Good product scene (beach dune, coffee cherries, lifebuoy), 111 s, 1744x2336. It added its own big English headline taken from the label ("the coffee. BRAZILIAN SPECIALTY") plus a smaller repeat. |
| 2 | Same, plus an explicit instruction (Spanish and English) to add no headline, slogan, price, button or text beyond what is printed on the bag | 122 s, 1744x2336. No added text, clean sky at the top, product intact. |

## Facts

- **Price:** the estimate endpoint returned a number: **$0.373 (5.965 credits)** per 2K image. Check the Higgsfield usage page for real charges.
- **Output:** 1744x2336 PNG, about 5 MB, 2 minutes. Retention is 7 days, so download immediately.
- **Aspect ratios:** `auto`, 1:1, 3:2, 2:3, 4:3, 3:4, 16:9, 9:16, 21:9. There is no 4:5.
- **Presets:** `GET https://api.higgsfield.ai/marketing-studio/image/presets?size=50` (free) returned 75, all type `ads`. Fields: `id`, `name`, `type`, `format_slugs`, `cover_image`, `metadata` (`aspect_ratio`, `group_name`). Presets are managed in a CMS and can change, so never hardcode ids; look them up by name at run time.
- **Preset mode needs** `preset_id`, 1 to 2 `image_urls` (the product, optionally a model reference), `quality: high`. Without a second image it does not add a person.
- **Image URLs** must be fetchable by Higgsfield (a Wikimedia link failed in earlier tests, a youradds.co link worked).
- **No language parameter.**

## Preset groups (by name only)

- **Product-only scenes (use these):** Sand Dune Plinth, Push-Up Pedestal, Purple Pedestal, Giant Pack Stage, Pink Flat Lay, Fruit Orbit, Ingredient Halo, Mid-Air Pour, White Archway, Clay Dreamscape, Torn Kraft Window, Exploded Slices, Capsule Ring, In-Hand Detail.
- **Headline and spec layouts (the model draws text, avoid):** Headline Wedge, Stacked Shout, Ghost Word, Word Wallpaper, Benefit Ladder, Pill Callouts, Weightless Spec Grid, Callout Fan, Annotated Tilt, Quiet Numbers, Lime Percent.
- **Comparisons and claims (avoid):** Old Way New Way, Comparison, Problem → Solution, Dueling Timers, Accept or Decline.
- **Social proof and reviews (never):** Social proof, Trust Stack, Five-Star Handoff, Bracketed Review, Proof Portrait.
- **UI mockups and other:** Pickup Screen, Search Bar Answer, Toggle On, Frosted Toggles, Reminder Toggles, Cyan Chat Halo, Mascot Lean, Plush Paw, and others.

## Known limits

1. Small fine print on the packaging drifts slightly (a few words in the paragraph and side panel changed). The brand name, main text, QR code and weight survive. Tell owners, and always show a preview.
2. The preset sets the style, not the story (Sand Dune Plinth is a beach for any product).
3. Without the explicit "no text" instruction the model adds a headline of its own.
4. Only two samples, one product; consistency across products and presets is untested.
5. Higgsfield's terms on reselling output to clients are unconfirmed.

## Implementation (2026-11-28, local only: not committed, pushed or deployed)

The "premium product scene" option in the manual creative form (Studio, shown only with a Higgsfield key connected).

- `backend/app/productscene.py` (new): the allowed styles (product-only presets, resolved by name at run time, catalog cached an hour), the fixed prompt, request body, and `make()` which generates one scene per distinct aspect ratio. A staged copy of the product photo is served for up to 15 minutes at `GET /api/scene-inputs/<random token>.jpg` (no login, `no-store`) and deleted when generation ends; a sweep at startup and before each staging removes leftovers.
- `backend/app/creatives.py`: `product_scene` and `product_scene_style` on the generate request. It needs the product photo and a Higgsfield key. Portrait and square formats only (landscape layouts put text over the product). A format whose scene fails, is rejected, or is landscape keeps the normal composite, with a warning. `/api/creatives/options` lists the styles and the cap.
- `backend/app/render.py`: `product_in_scene` layout. No product photo is pasted, scrims are lighter (0.55), and the price badge sits low and to the right, away from the product.
- `backend/app/ai.py`: `qa_product_scene` (Claude vision check, fails open): rejects added headline, price, button, reviews, people or hands, a distorted product, or a cluttered top.
- `backend/app/imagegen.py`: `estimate_body_usd` (any model path) and `download_image` (split out of `generate`).
- Cost: the estimate is read before spending; over `PRODUCT_SCENE_MAX_USD` (default 2.0 per run) it refuses with a 400. About $0.37 per image, one per distinct aspect ratio (a Meta run is usually 3: 1:1, 3:4 and 9:16). A finished generation that the quality check rejects is still billed.
- Frontend: checkbox, style select and Spanish strings (cache version `brand-30`).
- Tests: `tests/test_product_scene.py` (22, no database) and `tests/test_product_scene_api.py` (6, needs the test database). Run them in separate processes.

Not yet done: a live end-to-end run on production (it needs the deploy, because Higgsfield must fetch the staged photo from `https://youradds.co`), more presets and products, and Higgsfield's terms on reselling.
