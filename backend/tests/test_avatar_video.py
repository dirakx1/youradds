"""Avatar videos: when the uploaded photo shows a person or an animal, the clip is made with reference-to-video so the
real subject appears. No database or Higgsfield calls."""
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from fastapi import HTTPException
from PIL import Image

from app import ai, imagegen, videos


def body(**kw):
    return videos.VidIn(**{"platforms": ["meta"], "product": "Shoes", "language": "en", "theme": "purple", **kw})


class RequestTests(unittest.TestCase):
    def test_body_has_image_reference_and_only_allowed_fields(self):
        b = imagegen._abody("p", "https://youradds.co/api/scene-inputs/x.jpg", "9:16", 5, "720p")
        self.assertEqual(b["image_urls"], ["https://youradds.co/api/scene-inputs/x.jpg"])
        self.assertEqual(imagegen.AVATAR_MODEL, "higgsfield/cinema-studio/4.0")
        self.assertLessEqual(set(b), {"prompt", "image_urls", "duration", "aspect_ratio", "resolution", "generate_audio",
                                      "camera_model", "camera_lens", "camera_aperture", "camera_movement", "pacing", "light"})
        self.assertFalse(b["generate_audio"])
        self.assertEqual(imagegen._abody("p", "u", "9:16", 5, "1080p")["resolution"], "720p")   # Cinema Studio has no 1080p

    def test_estimate_is_token_metered(self):
        self.assertAlmostEqual(imagegen.estimate_avatar_usd("9:16", 5, "480p"), 1.08, delta=0.05)      # live test: ~$1.03 + margin
        self.assertLess(imagegen.estimate_avatar_usd("9:16", 5, "480p"), imagegen.estimate_avatar_usd("9:16", 5, "720p"))


class SubjectTests(unittest.TestCase):
    def test_no_llm_means_normal_video(self):
        with patch.object(ai, "llm_available", return_value=False):
            self.assertEqual(ai.detect_subject(Image.new("RGB", (10, 10))), "none")
            self.assertIn("reference image", ai.avatar_prompt("animal", "warm", "purple", "", 5))

    def test_videos_subject_none_without_photo(self):
        self.assertEqual(videos._subject(None), "none")

    def test_manual_choice_wins_over_detection(self):
        img = Image.new("RGB", (10, 10))
        with patch.object(ai, "detect_subject", return_value="none") as det:
            self.assertEqual(videos._subject(img, "person"), "person")
            self.assertEqual(videos._subject(img, "animal"), "animal")
            det.assert_not_called()
        with patch.object(ai, "detect_subject", return_value="animal"):
            self.assertEqual(videos._subject(img, "none"), "none")      # forces the normal product video
            self.assertEqual(videos._subject(img, ""), "animal")        # empty = detect
            self.assertEqual(videos._subject(img, "bogus"), "animal")
        self.assertEqual(videos._subject(None, "person"), "none")       # no photo, nothing to feature

    def test_unknown_hint_is_rejected(self):
        with patch.object(videos.creds, "higgsfield_key", return_value="k"), patch.object(imagegen, "available", return_value=True):
            with self.assertRaises(HTTPException):
                videos._validate(body(subject_hint="dragon"), 1)

    def test_person_needs_consent(self):
        with self.assertRaises(HTTPException) as c:
            videos._check_consent("person", body())
        self.assertEqual(c.exception.status_code, 400)
        videos._check_consent("person", body(avatar_consent=True))
        videos._check_consent("animal", body())
        videos._check_consent("none", body())


class PlanTests(unittest.TestCase):
    def test_avatar_plan_prices_per_second_for_every_ratio(self):
        with patch.object(ai, "avatar_prompt", return_value="x") as ap:
            prompt, est, total = videos._plan(body(platforms=["meta", "google"]), "animal")
        ap.assert_called_once()
        self.assertEqual(set(est), {"9:16", "1:1", "16:9"})
        self.assertAlmostEqual(total, sum(imagegen.estimate_avatar_usd(r, 5, "720p") for r in est), places=3)

    def test_normal_plan_unchanged(self):
        with patch.object(ai, "video_prompt", return_value="x"):
            _, est, _ = videos._plan(body())
        self.assertAlmostEqual(est["9:16"], imagegen.estimate_video_usd("9:16", 5, "720p"))


class RunJobTests(unittest.TestCase):
    def test_avatar_submits_reference_model_stages_and_removes_photo(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            staged = d / "s.jpg"
            staged.write_bytes(b"x")
            (d / "job1.png").write_bytes(b"")
            Image.new("RGBA", (20, 20), (200, 10, 10, 255)).save(d / "job1.png")
            row = {"id": 1, "user_id": 1, "ratio": "9:16", "platform": "meta", "width": 1080, "height": 1920,
                   "status_url": None, "job": "job1",
                   "params": __import__("json").dumps({**body().model_dump(exclude={"product_image"}),
                                                       "prompt": "pp", "subject": "person"})}
            calls = {}

            def fake_submit(path, b, key):
                calls["path"], calls["body"] = path, b
                raise imagegen.ImageGenError("stop here")

            session = MagicMock()
            session.__enter__.return_value.scalars.return_value.all.return_value = []
            with patch.object(videos, "JOBS_DIR", d), patch.object(videos, "VIDEO_DIR", d), \
                    patch("app.videos.session_scope", return_value=session), \
                    patch.object(videos, "_video_dict", side_effect=lambda r: row), \
                    patch.object(videos, "_set"), patch.object(videos.creds, "higgsfield_key", return_value="k"), \
                    patch.object(videos.brand, "get", return_value={}), \
                    patch.object(videos.brand, "prompt_block", return_value=""), \
                    patch.object(videos, "_prepare_overlays", return_value=({}, {}, {})) as prep, \
                    patch.object(videos.productscene, "stage", return_value=("https://u/x.jpg", staged)), \
                    patch.object(imagegen, "submit", side_effect=fake_submit):
                session.__enter__.return_value.scalars.return_value.all.return_value = [object()]
                videos.run_job([1])
            self.assertEqual(calls["path"], imagegen.AVATAR_MODEL)
            self.assertEqual(calls["body"]["image_urls"], ["https://u/x.jpg"])
            self.assertFalse(staged.exists())            # staged photo is removed when the clip ends (here: failed)
            args = prep.call_args.args
            self.assertIsNone(args[2])                   # the photo is not pasted over the video
            self.assertTrue(args[5])                     # product_in_scene layout


if __name__ == "__main__":
    unittest.main()
