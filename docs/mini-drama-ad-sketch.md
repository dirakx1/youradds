# Mini-drama ad: sketch (no code written)

Date: 2026-11-26. Status: **sketch only. No youradds code has been changed for this.**

## Why this exists

Higgsfield's Short Drama Studio (script, cast, episodes) is web-app and MCP only. The REST API (`GET https://api.higgsfield.ai/models`, 105 models for our key) has no drama, series or episode model. The nearest is `higgsfield/cinema-studio/4.0` (a single clip up to 30 s with "automatic scene direction"). A mini-drama ad would therefore be assembled by us from API building blocks. See also `docs/higgsfield-ads-studio-findings.md` (Ads Studio was dropped).

## The product

A 15 to 30 second vertical story ad in Spanish for Reels and TikTok: hook, problem, the product as the turn, then payoff and CTA. The owner reviews a cheap draft before paying for the final render.

## Pipeline

1. **Script.** Our LLM (`ai.py`) takes the brand profile (product, audience, tone, price, link) and writes 3 to 4 beats: shot description, one short Spanish line, on-screen text. Only facts the owner supplied. No invented reviews or claims.
2. **Cast.** A character sheet from `higgsfield/ai-influencer` ($0.05 per sheet) or Soul 2. The owner approves the face. It is passed as `image_urls` to every clip, together with the real product photo.
3. **Clips.** `bytedance/seedance-2.5/reference-to-video`: up to 30 images, 4 to 30 s, 480p/720p/1080p, 9:16, native audio on by default. `draft: true` gives a cheap 480p preview; `bytedance/seedance-2.5/finalize-draft` re-renders that request at 1080p after approval.
4. **Compositing (ours).** Join the clips, burn in Spanish subtitles from our script (model-drawn text is unreliable), end on a packshot with the real product photo, exact price and CTA button.
5. **Review gate.** The owner watches the draft and approves before the final render. Nothing is auto-attached to a campaign.

### One clip or many

- One 15 s clip with a multi-beat prompt: consistent character inside the clip, cheapest, less control over cuts.
- One clip per beat, stitched: more control, but the face can drift between clips.
- Start with one or two clips and test. The docs do not explain how references are named in the prompt.

### Alternative: Cinema Studio 4.0

Parameters: `prompt`, `duration` 4 to 30, `resolution` 480p/720p only, `aspect_ratio`, `generate_audio`, `image_urls` (up to 30), `video_urls`, `audio_urls`, plus `genre` (including `drama`), `pacing`, `era`, `light`, camera lens/model/aperture/movement and `color_palette`. The docs say nothing about character consistency or dialogue. By its own token formula it costs roughly $0.46 per second at 720p (my calculation, to verify).

## Cost (documented rates, before any customer discount)

| Item | 15 s | 30 s |
|---|---|---|
| Seedance 2.5 reference, 480p draft ($0.1177/s) | about $1.77 | about $3.53 |
| Seedance 2.5 reference, 720p ($0.2647/s) | about $3.97 | about $7.94 |
| Seedance 2.5 finalize at 1080p ($0.6518/s) | about $9.78 | about $19.55 |
| Character sheet | $0.05 | $0.05 |

With video input the rates are higher (480p $0.1387, 720p $0.3264, 1080p $0.7858 per second). `VIDEO_MAX_USD` currently defaults to $3, so this feature needs its own cap. These are per-ad costs to the account that holds the Higgsfield key; for clients it needs credits or a price (ties to the fee-model decision).

## What matters in our code

- **Video cannot be published today.** `publish.py` and `platforms/meta.py` have no video upload. A mini-drama ad would be download-only until Meta and TikTok video upload exists. That is probably a bigger gap than generation.
- **Audio.** `videos._composite` strips audio (`-an`). Drama needs the model's voices kept.
- **Memory.** The production host has under 1 GB of RAM; 1080x1920 compositing was OOM-killed before. Concatenation plus subtitles must keep the one-thread, low-memory ffmpeg settings.
- **Reusable.** The job pattern in `videos.py` (stored `status_url`, cancel, resume after restart, estimate and cap) transfers directly. New tables would be `dramas` and `drama_clips` (one row per Higgsfield request).

## Rules to build in

- No fabricated testimonials, ratings or claims (Ads Studio produced them unprompted).
- Label the people as AI-generated. Meta and TikTok both ask for AI-content disclosure (not yet verified in detail).
- Handle `nsfw` and `failed` with clear Spanish messages. Note the status JSON may carry no `error` text for some models.
- Keep the cost estimate and cap before any spend.
- Reference photos sent to Higgsfield must be on short-lived, unguessable public URLs (Higgsfield could not fetch a Wikimedia URL).

## Open questions to test before any code

1. Is native Spanish speech good (accent, lip sync, no gibberish)?
2. Does one character sheet give a consistent face across clips?
3. Does the real product label survive (Ads Studio garbled it)?
4. Does one prompt give clean cuts inside a 15 s clip?
5. Does the draft then finalize flow work through the API?
6. Seedance 2.5 or Cinema Studio 4.0?

Doc inconsistencies seen: Seedance 2.5 lists `output_format` in its parameter table but not in its JSON schema (which lists `bitrate_mode` and forbids extra properties); video-extend says 480p/720p in one place and 1080p in another. Confirm against a real call before relying on either.

## Phases

- **P0, spikes:** three or four runs in the style of `backend/devtools/spike_ads_studio.py`, roughly $8 to $15 total, draft at 480p first.
- **P1:** script writer, character sheet and approval screen.
- **P2:** clips, stitching, captions and end card.
- **P3:** a Studio "Mini-drama" tab with a cost cap and approval.
- **P4:** Meta and TikTok video upload so it can be published.

## Catalog notes

- `GET /models` lists slug, title, description, operation type, output type and `is_workflow`; `base_credits` shows 0 and `input_schema` is null for every model. Parameters and prices must come from each model's docs page: `https://dash.higgsfield.ai/models/<slug>/llms.txt`.
- Character-related models: `soul-id` (custom references through `/v1/custom-references`, 1 to 100 photos; how a saved reference is used in other models is undocumented), `higgsfield/ai-influencer`, `higgsfield-ai/soul/v2/image-to-image`, and the `reference-to-video` models (Seedance 2.5 and 2.0, Kling O3 and 4.0, Wan 2.6, 2.7 and 3.0, MiniMax H3, Happy Horse).
- `kling-image/v4.0/text-to-image/series` makes 2 to 10 coordinated images, useful for storyboards.
