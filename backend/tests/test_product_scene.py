"""Premium product scene: the real product photo in a styled scene (Higgsfield Marketing Studio, preset mode).
Nothing here calls Higgsfield: its HTTP calls are replaced, so no money is spent. No database needed; the endpoint
tests are in test_product_scene_api.py."""
import base64
import io
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from PIL import Image

from app import imagegen, productscene
from app.render import FORMATS, render

MS_RATIOS = {"1:1", "3:2", "2:3", "4:3", "3:4", "16:9", "9:16", "21:9"}     # aspect_ratio enum of marketing-studio/image
BAD_GROUPS = {"Headline Wedge", "Stacked Shout", "Ghost Word", "Word Wallpaper", "Comparison", "Old Way New Way",
              "Problem → Solution", "Social proof", "Trust Stack", "Five-Star Handoff", "Bracketed Review",
              "Proof Portrait", "In-Hand Detail", "Mid-Air Pour", "Exploded Slices", "Fruit Orbit"}
KEY = "id:secret"


def scene_image(color=(10, 200, 30), size=(300, 400)):
    return Image.new("RGB", size, color)


class RequestBodyTests(unittest.TestCase):
    def test_only_product_only_presets_are_offered(self):
        self.assertIn(productscene.DEFAULT_STYLE, productscene.STYLES)
        self.assertEqual(len(set(productscene.STYLES)), len(productscene.STYLES))
        self.assertFalse(BAD_GROUPS & set(productscene.STYLES))

    def test_body_matches_the_model_schema(self):
        b = productscene.body("Café 500 g", "https://youradds.co/api/scene-inputs/x.jpg", "3:4", "pid")
        self.assertEqual(set(b), {"prompt", "enhance_prompt", "preset_id", "image_urls", "quality", "resolution", "aspect_ratio"})
        self.assertEqual((b["enhance_prompt"], b["quality"], b["resolution"], b["image_urls"]),
                         (True, "high", "2k", ["https://youradds.co/api/scene-inputs/x.jpg"]))      # enhance needs high + 1 image
        self.assertLessEqual(len(b["prompt"]), 5000)

    def test_every_format_maps_to_an_aspect_ratio_the_model_accepts(self):
        for platform, formats in FORMATS.items():
            for size in formats.values():
                self.assertIn(imagegen.nearest_ratio(*size), MS_RATIOS, (platform, size))

    def test_prompt_uses_only_the_product_name_and_forbids_text(self):
        p = productscene.prompt("  Café   'La Montaña'  ")
        self.assertIn("Café La Montaña", p)
        self.assertNotIn("'La", p)
        self.assertIn("No agregues ningún titular", p)
        self.assertIn("Do not add any headline", p)
        self.assertLessEqual(len(productscene.prompt("x" * 500)), 700)        # the name is cut at 80 characters


class StagingTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.patch = patch.object(productscene, "INPUT_DIR", Path(self.tmp.name) / "scene_inputs")
        self.patch.start()
        self.client = TestClient(self._app())

    def tearDown(self):
        self.patch.stop()
        self.tmp.cleanup()

    @staticmethod
    def _app():
        app = FastAPI()
        app.include_router(productscene.public)
        return app

    def test_transparent_photo_is_flattened_on_white_and_served_without_login(self):
        photo = Image.new("RGBA", (200, 100), (0, 0, 0, 0))
        photo.paste((200, 0, 0, 255), (50, 25, 150, 75))
        with patch.dict(os.environ, {"PUBLIC_BASE_URL": "https://example.test/"}):
            url, path = productscene.stage(photo)
        self.assertRegex(url, r"^https://example\.test/api/scene-inputs/[A-Za-z0-9_-]{20,64}\.jpg$")
        r = self.client.get(url.replace("https://example.test", ""))
        self.assertEqual((r.status_code, r.headers["content-type"], r.headers["cache-control"]), (200, "image/jpeg", "no-store"))
        img = Image.open(io.BytesIO(r.content)).convert("RGB")
        self.assertEqual(img.getpixel((5, 5)), (255, 255, 255))                   # transparent -> white
        self.assertGreater(img.getpixel((100, 50))[0], 150)                       # the product is still there
        path.unlink()
        self.assertEqual(self.client.get(url.replace("https://example.test", "")).status_code, 404)

    def test_large_photos_are_shrunk(self):
        _, path = productscene.stage(Image.new("RGB", (5000, 3000), "white"))
        self.assertLessEqual(max(Image.open(path).size), 2048)

    def test_unknown_malformed_and_expired_names_are_not_found(self):
        _, path = productscene.stage(Image.new("RGB", (10, 10), "white"))
        for name in ("nope.jpg", "a.jpg", "x" * 30 + ".png", "..%2f..%2fetc%2fpasswd", "%2e%2e%2fsecret.jpg", path.name + "x"):
            self.assertEqual(self.client.get(f"/api/scene-inputs/{name}").status_code, 404, name)
        self.assertEqual(self.client.get(f"/api/scene-inputs/{path.name}").status_code, 200)
        old = time.time() - productscene.TTL - 5
        os.utime(path, (old, old))
        self.assertEqual(self.client.get(f"/api/scene-inputs/{path.name}").status_code, 404)

    def test_sweep_removes_only_expired_files(self):
        _, fresh = productscene.stage(Image.new("RGB", (10, 10), "white"))
        _, stale = productscene.stage(Image.new("RGB", (10, 10), "white"))
        old = time.time() - productscene.TTL - 5
        os.utime(stale, (old, old))
        productscene.sweep()
        self.assertTrue(fresh.exists())
        self.assertFalse(stale.exists())
        productscene.sweep()                                                       # idempotent


class PresetTests(unittest.TestCase):
    def setUp(self):
        productscene._presets.update(at=0.0, ids={})

    def page(self, items, cursor=None):
        return MagicMock(status_code=200, **{"json.return_value": {"total": 99, "items": items, "cursor": cursor}})

    def test_resolves_by_name_across_pages_and_caches(self):
        pages = [self.page([{"id": "a", "name": "Headline Wedge", "type": "ads"}, {"id": "b", "name": "Sand Dune Plinth"}], "c1"),
                 self.page([{"id": "c", "name": "Purple Pedestal"}])]
        with patch("app.productscene.httpx.get", side_effect=pages) as get:
            self.assertEqual(productscene.preset_id("Sand Dune Plinth", KEY), "b")
            self.assertEqual(productscene.preset_id("Purple Pedestal", KEY), "c")
            self.assertEqual(get.call_count, 2)                                    # cached after the first lookup
            self.assertEqual(get.call_args_list[1].kwargs["params"]["cursor"], "c1")
        self.assertNotIn("Headline Wedge", productscene._presets["ids"])            # disallowed styles are never kept

    def test_a_style_that_is_gone_or_not_allowed_is_an_error(self):
        with patch("app.productscene.httpx.get", return_value=self.page([{"id": "b", "name": "Sand Dune Plinth"}])):
            with self.assertRaisesRegex(imagegen.ImageGenError, "not available"):
                productscene.preset_id("Push-Up Pedestal", KEY)
            with self.assertRaisesRegex(imagegen.ImageGenError, "unknown style"):
                productscene.preset_id("Social proof", KEY)

    def test_network_and_key_problems_become_image_gen_errors(self):
        import httpx
        with patch("app.productscene.httpx.get", side_effect=httpx.ConnectError("down")):
            with self.assertRaisesRegex(imagegen.ImageGenError, "style list"):
                productscene.preset_id("Sand Dune Plinth", KEY)
        with patch("app.productscene.httpx.get", return_value=MagicMock(status_code=401, text="")):
            with self.assertRaisesRegex(imagegen.ImageGenError, "rejected the API key"):
                productscene.preset_id("Sand Dune Plinth", KEY)


class MakeTests(unittest.TestCase):
    """productscene.make with Higgsfield replaced: cost, quality check, failures, cap and clean-up."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name) / "scene_inputs"
        self.sent = []
        patches = [patch.object(productscene, "INPUT_DIR", self.dir),
                   patch("app.productscene.preset_id", return_value="pid"),
                   patch("app.productscene.imagegen.estimate_body_usd", return_value=0.37),
                   patch("app.productscene.imagegen._submit_wait", side_effect=self.submit_wait),
                   patch("app.productscene.imagegen.download_image", side_effect=lambda d: scene_image()),
                   patch("app.productscene.ai.qa_product_scene", return_value=(True, ""))]
        self.mocks = [p.start() for p in patches]
        self.patches = patches
        self.fail_ratio = None

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.tmp.cleanup()

    def submit_wait(self, path, body, timeout, key, interval=2):
        self.sent.append((path, body["aspect_ratio"], body["image_urls"][0], key))
        if body["aspect_ratio"] == self.fail_ratio:
            raise imagegen.ImageGenError("generation nsfw (rejected by content moderation)")
        return {"images": [{"url": "https://x"}]}

    def photo(self):
        return Image.new("RGBA", (50, 50), (200, 0, 0, 255))

    def test_one_scene_per_ratio_and_the_photo_is_removed_afterwards(self):
        scenes, cost, warns = productscene.make(self.photo(), "Café", "Sand Dune Plinth", {"1:1", "9:16"}, KEY)
        self.assertEqual((sorted(scenes), cost, warns), (["1:1", "9:16"], 0.74, []))
        self.assertEqual({s[:2] for s in self.sent}, {(productscene.MODEL, "1:1"), (productscene.MODEL, "9:16")})
        self.assertTrue(all(s[2].startswith("https://youradds.co/api/scene-inputs/") and s[3] == KEY for s in self.sent))
        self.assertEqual(list(self.dir.iterdir()), [])

    def test_the_staged_photo_is_reachable_while_higgsfield_works(self):
        client = TestClient(StagingTests._app())
        seen = []
        original = self.submit_wait

        def check(path, body, timeout, key, interval=2):
            seen.append(client.get(body["image_urls"][0].replace("https://youradds.co", "")).status_code)
            return original(path, body, timeout, key, interval)
        self.mocks[3].side_effect = check
        productscene.make(self.photo(), "Café", "Sand Dune Plinth", {"1:1"}, KEY)
        self.assertEqual(seen, [200])

    def test_quality_check_rejection_drops_that_ratio_but_the_money_is_counted(self):
        self.mocks[5].side_effect = [(True, ""), (False, "added headline text")]
        scenes, cost, warns = productscene.make(self.photo(), "Café", "Sand Dune Plinth", {"1:1", "9:16"}, KEY)
        self.assertEqual(len(scenes), 1)
        self.assertEqual(cost, 0.74)
        self.assertEqual(len(warns), 1)
        self.assertIn("added headline text", warns[0])
        self.assertIn("normal background", warns[0])

    def test_a_failed_generation_is_a_warning_and_costs_nothing(self):
        self.fail_ratio = "9:16"
        scenes, cost, warns = productscene.make(self.photo(), "Café", "Sand Dune Plinth", {"1:1", "9:16"}, KEY)
        self.assertEqual((sorted(scenes), cost), (["1:1"], 0.37))
        self.assertRegex(warns[0], r"9:16 premium scene failed: .*moderation.*normal background")
        self.assertEqual(list(self.dir.iterdir()), [])

    def test_over_the_cap_refuses_before_spending_and_still_cleans_up(self):
        with self.assertRaises(HTTPException) as cm:
            productscene.make(self.photo(), "Café", "Sand Dune Plinth", {"1:1", "3:4", "9:16"}, KEY, limit=1.0)
        self.assertEqual(cm.exception.status_code, 400)
        self.assertIn("PRODUCT_SCENE_MAX_USD", cm.exception.detail)
        self.assertEqual(self.sent, [])
        self.assertEqual(list(self.dir.iterdir()), [])

    def test_no_estimate_assumes_a_price_and_says_so(self):
        self.mocks[2].return_value = None
        scenes, cost, warns = productscene.make(self.photo(), "Café", "Sand Dune Plinth", {"1:1"}, KEY)
        self.assertEqual((len(scenes), cost), (1, productscene.ASSUMED_USD))
        self.assertIn("Could not get a cost estimate", warns[0])
        self.mocks[2].return_value = None
        with self.assertRaises(HTTPException):                                     # the assumed price still respects the cap
            productscene.make(self.photo(), "Café", "Sand Dune Plinth", {"1:1"}, KEY, limit=0.1)

    def test_a_missing_style_falls_back_without_staging_or_spending(self):
        self.mocks[1].side_effect = imagegen.ImageGenError('style "Sand Dune Plinth" is not available right now')
        scenes, cost, warns = productscene.make(self.photo(), "Café", "Sand Dune Plinth", {"1:1"}, KEY)
        self.assertEqual((scenes, cost), ({}, 0.0))
        self.assertIn("normal background", warns[0])
        self.assertEqual(self.sent, [])
        self.assertFalse(self.dir.exists())

    def test_cap_defaults_and_overrides(self):
        with patch.dict(os.environ, {"PRODUCT_SCENE_MAX_USD": ""}):
            self.assertEqual(productscene.cap(), 2.0)
        with patch.dict(os.environ, {"PRODUCT_SCENE_MAX_USD": "0.8"}):
            self.assertEqual(productscene.cap(), 0.8)
        with patch.dict(os.environ, {"PRODUCT_SCENE_MAX_USD": "abc"}):
            self.assertEqual(productscene.cap(), 2.0)


class QualityCheckTests(unittest.TestCase):
    def test_check_is_skipped_without_an_llm_and_fails_open_on_errors(self):
        from app import ai
        with patch("app.ai.llm_available", return_value=False):
            self.assertEqual(ai.qa_product_scene(scene_image()), (True, ""))
        with patch("app.ai.llm_available", return_value=True), patch("anthropic.Anthropic", side_effect=RuntimeError("down")):
            self.assertEqual(ai.qa_product_scene(scene_image()), (True, ""))


class RenderTests(unittest.TestCase):
    COPY = {"headline": "El café que sí se siente", "accent": "café", "subheadline": "Tostado artesanal", "bullets": [],
            "cta": "Pídelo hoy", "product_name": "", "product_desc": ""}
    ACCENT = (214, 62, 42)             # 'light' theme accent: the price badge and the button

    def accent_pixels(self, img, box):
        x0, y0, x1, y1 = box
        return sum(1 for x in range(x0, x1, 3) for y in range(y0, y1, 3)
                   if all(abs(a - b) < 8 for a, b in zip(img.getpixel((x, y)), self.ACCENT)))

    def test_price_badge_stays_out_of_the_middle_where_the_product_is(self):
        scene = scene_image((40, 60, 200), (1080, 1350))
        img = render((1080, 1350), self.COPY, None, "light", "$32.000 COP", "", scene=scene, product_in_scene=True)
        self.assertEqual(img.size, (1080, 1350))
        self.assertEqual(self.accent_pixels(img, (200, 450, 880, 850)), 0)          # the middle: untouched scene
        self.assertGreater(self.accent_pixels(img, (540, 900, 1080, 1250)), 20)    # badge and button: low and right
        old = render((1080, 1350), self.COPY, None, "light", "$32.000 COP", "", scene=scene)
        self.assertGreater(self.accent_pixels(old, (200, 450, 880, 850)), 20)      # the old behaviour put it in the middle

    def test_scene_keeps_more_of_the_photo_than_a_plain_background_scene(self):
        scene = scene_image((250, 250, 250), (540, 960))
        lit = render((540, 960), self.COPY, None, "purple", "", "", scene=scene, product_in_scene=True)
        plain = render((540, 960), self.COPY, None, "purple", "", "", scene=scene)
        for img in (lit, plain):
            self.assertEqual(img.size, (540, 960))
        # the very top (behind the headline) is darker than the photo in both, but lighter with the lighter scrim
        self.assertGreater(sum(lit.getpixel((10, 5))), sum(plain.getpixel((10, 5))))
        self.assertEqual(lit.getpixel((270, 480)), plain.getpixel((270, 480)))     # the middle is the photo either way


if __name__ == "__main__":
    unittest.main()
