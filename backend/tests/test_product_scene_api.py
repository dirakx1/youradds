"""POST /api/creatives/generate with product_scene, Higgsfield replaced (no money spent). Needs the test database.
`app` is imported inside the tests because tests.support configures the environment in setUpClass."""
import base64
import io
import unittest
from unittest.mock import patch

from fastapi import HTTPException
from PIL import Image

from tests.support import ApiTestCase

KEY = "id:secret"


def scene_image(color=(10, 200, 30), size=(300, 400)):
    return Image.new("RGB", size, color)


def png_b64(size=(240, 320), color=(200, 0, 0, 255)):
    buf = io.BytesIO()
    Image.new("RGBA", size, color).save(buf, "PNG")
    return base64.b64encode(buf.getvalue()).decode()


class ProductSceneApiTests(ApiTestCase):
    BASE = {"product": "Café 500 g", "language": "es", "headline": "Mi anuncio", "subheadline": "Texto", "cta": "Pídelo"}

    def post(self, **kw):
        return self.client.post("/api/creatives/generate", json={**self.BASE, **kw})

    def center(self, creative_id):
        r = self.client.get(f"/api/creatives/{creative_id}/image")
        img = Image.open(io.BytesIO(r.content)).convert("RGB")
        return img.getpixel((img.width // 2, img.height // 2))

    def test_options_list_the_styles_and_the_cap(self):
        from app import productscene
        o = self.client.get("/api/creatives/options").json()
        self.assertEqual(o["product_scene_styles"], list(productscene.STYLES))
        self.assertEqual(o["product_scene_cap_usd"], productscene.cap())

    def test_it_needs_a_photo_a_known_style_and_a_higgsfield_key(self):
        r = self.post(platforms=["meta"], product_scene=True)
        self.assertEqual((r.status_code, r.json()["detail"]), (400, "Premium product scene needs your product photo"))
        r = self.post(platforms=["meta"], product_scene=True, product_image=png_b64(), product_scene_style="Social proof")
        self.assertEqual((r.status_code, r.json()["detail"]), (400, "unknown product scene style"))
        r = self.post(platforms=["meta"], product_scene=True, product_image=png_b64())
        self.assertEqual(r.status_code, 400)
        self.assertIn("Higgsfield API key", r.json()["detail"])
        self.assertEqual(self.client.get("/api/creatives").json(), [])              # nothing was created

    def test_scene_formats_use_the_scene_and_the_others_fall_back(self):
        scene = scene_image((10, 200, 30), (1080, 1080))
        with patch("app.creatives.creds.higgsfield_key", return_value=KEY), \
                patch("app.creatives.productscene.make", return_value=({"1:1": scene}, 0.37, ["9:16 premium scene failed: x"])) as make:
            r = self.post(platforms=["meta"], product_scene=True, product_scene_style="Purple Pedestal", product_image=png_b64())
        self.assertEqual(r.status_code, 200, r.text)
        args = make.call_args.args
        self.assertEqual((args[1], args[2], args[3], args[4]), ("Café 500 g", "Purple Pedestal", {"1:1", "3:4", "9:16"}, KEY))
        body = r.json()
        self.assertEqual(body["scene_cost_usd"], 0.37)
        self.assertEqual(body["warnings"], ["9:16 premium scene failed: x"])
        by = {c["format"]: c["id"] for c in body["creatives"]}
        self.assertEqual(set(by), {"feed_square", "feed_portrait", "story_reel"})
        self.assertEqual(self.center(by["feed_square"]), (10, 200, 30))             # the scene, with no product pasted over it
        self.assertNotEqual(self.center(by["story_reel"]), (10, 200, 30))           # no scene for 9:16: the normal layout

    def test_landscape_formats_never_ask_for_a_premium_scene(self):
        with patch("app.creatives.creds.higgsfield_key", return_value=KEY), \
                patch("app.creatives.productscene.make", return_value=({}, 0.0, [])) as make:
            r = self.post(platforms=["google"], product_scene=True, product_image=png_b64())
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(make.call_args.args[3], {"1:1", "4:3"})                    # 1200x628 (landscape) is not among them
        with patch("app.creatives.creds.higgsfield_key", return_value=KEY), \
                patch("app.creatives.productscene.make", return_value=({}, 0.0, [])) as make:
            self.assertEqual(self.post(platforms=["tiktok"], product_scene=True, product_image=png_b64()).status_code, 200)
            self.assertEqual(make.call_args.args[3], {"9:16"})

    def test_the_cap_error_reaches_the_owner_and_creates_nothing(self):
        boom = HTTPException(400, "estimated premium scene cost $3.00 exceeds PRODUCT_SCENE_MAX_USD ($2.00)")
        with patch("app.creatives.creds.higgsfield_key", return_value=KEY), patch("app.creatives.productscene.make", side_effect=boom):
            r = self.post(platforms=["meta"], product_scene=True, product_image=png_b64())
        self.assertEqual(r.status_code, 400)
        self.assertIn("PRODUCT_SCENE_MAX_USD", r.json()["detail"])
        self.assertEqual(self.client.get("/api/creatives").json(), [])

    def test_the_default_flow_is_unchanged(self):
        r = self.post(platforms=["meta"])
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["scene_cost_usd"], 0.0)
        self.assertEqual(len(r.json()["creatives"]), 3)



if __name__ == "__main__":
    unittest.main()
