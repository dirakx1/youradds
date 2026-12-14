"""Finished-video storage: local disk by default, S3 (presigned links) when VIDEO_BUCKET is set. No AWS is called."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from fastapi import HTTPException
from fastapi.responses import FileResponse, RedirectResponse

from app import storage, videos


class FakeS3:
    def __init__(self):
        self.objects, self.deleted, self.fail_upload = {}, [], False

    def upload_file(self, path, bucket, key, ExtraArgs=None):
        if self.fail_upload:
            raise RuntimeError("denied")
        self.objects[(bucket, key)] = (Path(path).read_bytes(), ExtraArgs)

    def head_object(self, Bucket, Key):
        if (Bucket, Key) not in self.objects:
            err = Exception("404"); err.response = {"Error": {"Code": "404"}}; raise err
        return {}

    def generate_presigned_url(self, op, Params, ExpiresIn):
        return f"https://s3.example/{Params['Bucket']}/{Params['Key']}?exp={ExpiresIn}&cd={Params.get('ResponseContentDisposition', '')}"

    def delete_object(self, Bucket, Key):
        self.deleted.append((Bucket, Key)); self.objects.pop((Bucket, Key), None)


class StorageTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.d = Path(self.tmp.name)
        self.fake = FakeS3()
        self.patches = [patch.object(storage, "_client", return_value=self.fake),
                        patch.dict(os.environ, {"VIDEO_BUCKET": "", "VIDEO_PREFIX": "", "VIDEO_URL_SECONDS": ""})]
        for p in self.patches: p.start()

    def tearDown(self):
        for p in self.patches: p.stop()
        self.tmp.cleanup()

    def _src(self, data=b"mp4data"):
        f = self.d / "src.mp4"; f.write_bytes(data); return f

    def test_local_mode_moves_the_file_and_never_touches_s3(self):
        self.assertFalse(storage.enabled())
        storage.save(self._src(), "a.mp4", self.d / "videos")
        self.assertEqual((self.d / "videos" / "a.mp4").read_bytes(), b"mp4data")
        self.assertFalse(storage.in_s3("a.mp4"))
        self.assertEqual(self.fake.objects, {})

    def test_s3_mode_uploads_encrypted_and_drops_the_temporary_file(self):
        with patch.dict(os.environ, {"VIDEO_BUCKET": "bk"}):
            src = self._src()
            storage.save(src, "a.mp4", self.d / "videos")
            body, extra = self.fake.objects[("bk", "videos/a.mp4")]
            self.assertEqual(body, b"mp4data")
            self.assertEqual(extra["ServerSideEncryption"], "AES256")
            self.assertEqual(extra["ContentType"], "video/mp4")
            self.assertFalse(src.exists())
            self.assertFalse((self.d / "videos" / "a.mp4").exists())
            self.assertTrue(storage.in_s3("a.mp4"))
            self.assertFalse(storage.in_s3("missing.mp4"))

    def test_failed_upload_raises_and_keeps_nothing_half_done(self):
        self.fake.fail_upload = True
        with patch.dict(os.environ, {"VIDEO_BUCKET": "bk"}):
            with self.assertRaises(RuntimeError):
                storage.save(self._src(), "a.mp4", self.d / "videos")
        self.assertEqual(self.fake.objects, {})

    def test_presigned_link_expiry_is_bounded_and_filename_is_sanitised(self):
        with patch.dict(os.environ, {"VIDEO_BUCKET": "bk", "VIDEO_URL_SECONDS": "999999"}):
            u = storage.url("a.mp4", 'meta-story-1.mp4";x=')
            self.assertIn("exp=3600", u)
            self.assertNotIn('";x', u)
            self.assertIn("attachment", u)
        with patch.dict(os.environ, {"VIDEO_BUCKET": "bk", "VIDEO_URL_SECONDS": "abc"}):
            self.assertIn("exp=600", storage.url("a.mp4"))

    def test_delete_removes_local_and_s3_copies(self):
        with patch.dict(os.environ, {"VIDEO_BUCKET": "bk"}):
            storage.save(self._src(), "a.mp4", self.d / "videos")
            (self.d / "videos").mkdir(exist_ok=True); (self.d / "videos" / "a.mp4").write_bytes(b"old")
            storage.delete("a.mp4", self.d / "videos")
            self.assertFalse((self.d / "videos" / "a.mp4").exists())
            self.assertEqual(self.fake.deleted, [("bk", "videos/a.mp4")])

    def test_upload_existing_copies_and_removes_local_only_when_asked(self):
        vd = self.d / "videos"; vd.mkdir()
        (vd / "x.mp4").write_bytes(b"1"); (vd / "y.mp4").write_bytes(b"2")
        with patch.dict(os.environ, {"VIDEO_BUCKET": "bk"}):
            self.assertEqual(storage.upload_existing(vd), (2, 0))
            self.assertTrue((vd / "x.mp4").exists())
            self.assertEqual(storage.upload_existing(vd, remove_local=True), (2, 0))
            self.assertFalse((vd / "x.mp4").exists())
            self.assertIn(("bk", "videos/y.mp4"), self.fake.objects)


class ServeTest(unittest.TestCase):
    """videos.video_file: S3 link for stored videos, local file for older ones, 404 otherwise."""
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.d = Path(self.tmp.name)
        self.fake = FakeS3()
        row = {"file": "a.mp4", "platform": "meta", "format": "story"}
        scope = MagicMock(); scope.__enter__.return_value.execute.return_value.mappings.return_value.one_or_none.return_value = row
        self.patches = [patch.object(storage, "_client", return_value=self.fake), patch.object(videos, "VIDEO_DIR", self.d),
                        patch.object(videos, "session_scope", return_value=scope), patch.dict(os.environ, {"VIDEO_BUCKET": "bk"})]
        for p in self.patches: p.start()

    def tearDown(self):
        for p in self.patches: p.stop()
        self.tmp.cleanup()

    def test_stored_in_s3_redirects_with_private_no_store(self):
        self.fake.objects[("bk", "videos/a.mp4")] = (b"x", {})
        r = videos.video_file(1, False, {"id": 1})
        self.assertIsInstance(r, RedirectResponse)
        self.assertEqual(r.status_code, 302)
        self.assertIn("s3.example/bk/videos/a.mp4", r.headers["location"])
        self.assertIn("no-store", r.headers["cache-control"])

    def test_download_adds_a_filename(self):
        self.fake.objects[("bk", "videos/a.mp4")] = (b"x", {})
        r = videos.video_file(7, True, {"id": 1})
        self.assertIn("meta-story-7.mp4", r.headers["location"])

    def test_older_video_on_local_disk_is_still_served(self):
        (self.d / "a.mp4").write_bytes(b"old")
        self.assertIsInstance(videos.video_file(1, False, {"id": 1}), FileResponse)

    def test_missing_everywhere_is_404(self):
        with self.assertRaises(HTTPException) as c:
            videos.video_file(1, False, {"id": 1})
        self.assertEqual(c.exception.status_code, 404)


if __name__ == "__main__":
    unittest.main()
