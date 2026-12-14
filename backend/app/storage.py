"""Where finished videos are kept.

With VIDEO_BUCKET set they live in S3 (private bucket, server-side encrypted, served to the browser through short-lived
presigned URLs after the usual ownership check), so the server's disk only ever holds temporary files. Without it they
stay on the local disk exactly as before, which keeps local development and the tests free of AWS.

Credentials come from boto3's normal chain: on EC2, the instance's IAM role (no keys in the code or the .env).
Settings: VIDEO_BUCKET, VIDEO_PREFIX (default "videos/"), AWS_REGION (default: the instance's region), VIDEO_URL_SECONDS.
"""
import shutil
import sys
from pathlib import Path

from .config import env

DEFAULT_PREFIX = "videos/"
_client_cache = None


def enabled() -> bool:
    return bool(env("VIDEO_BUCKET").strip())


def _bucket() -> str:
    return env("VIDEO_BUCKET").strip()


def _key(name: str) -> str:
    prefix = env("VIDEO_PREFIX") or DEFAULT_PREFIX
    return prefix + name.replace("\\", "/").lstrip("/")


def _client():
    global _client_cache
    if _client_cache is None:
        import boto3
        from botocore.config import Config
        region = env("AWS_REGION").strip() or None
        _client_cache = boto3.client("s3", region_name=region, config=Config(signature_version="s3v4", retries={"max_attempts": 4}))
    return _client_cache


def save(local: Path, name: str, local_dir: Path, content_type: str = "video/mp4") -> str:
    """Keep the finished file `local` under `name`: upload to S3 (and drop the temporary file) or move it into
    `local_dir`. Raises if it could not be stored, so the caller can mark the video as failed."""
    if enabled():
        _client().upload_file(str(local), _bucket(), _key(name),
                              ExtraArgs={"ContentType": content_type, "ServerSideEncryption": "AES256"})
        Path(local).unlink(missing_ok=True)
    else:
        local_dir.mkdir(parents=True, exist_ok=True)
        shutil.move(str(local), str(local_dir / name))
    return name


def in_s3(name: str) -> bool:
    if not enabled():
        return False
    try:
        _client().head_object(Bucket=_bucket(), Key=_key(name))
        return True
    except Exception as e:          # 404 (not there) or any S3 error: treat as not available from S3
        code = getattr(e, "response", {}).get("Error", {}).get("Code", "")
        if code not in ("404", "NoSuchKey", "NotFound"):
            import logging
            logging.getLogger("yourads.storage").warning("S3 head failed for %s: %s", name, e)
        return False


def url(name: str, download_name: str | None = None) -> str:
    """A presigned GET link, valid for VIDEO_URL_SECONDS (default 10 minutes). Playback needs no further auth."""
    try:
        seconds = max(60, min(int(env("VIDEO_URL_SECONDS") or 600), 3600))
    except ValueError:
        seconds = 600
    params = {"Bucket": _bucket(), "Key": _key(name), "ResponseContentType": "video/mp4"}
    if download_name:
        safe = "".join(c for c in download_name if c.isalnum() or c in "-_. ")
        params["ResponseContentDisposition"] = f'attachment; filename="{safe}"'
    return _client().generate_presigned_url("get_object", Params=params, ExpiresIn=seconds)


def delete(name: str, local_dir: Path) -> None:
    (local_dir / name).unlink(missing_ok=True)
    if enabled():
        try:
            _client().delete_object(Bucket=_bucket(), Key=_key(name))
        except Exception:
            import logging
            logging.getLogger("yourads.storage").exception("could not delete %s from S3", name)


def upload_existing(local_dir: Path, remove_local: bool = False) -> tuple[int, int]:
    """One-off: copy videos already on the local disk into the bucket. Returns (uploaded, failed). Local copies are
    only removed with remove_local=True, and only after the object is confirmed to be in S3."""
    done = failed = 0
    for f in sorted(local_dir.glob("*.mp4")):
        try:
            if not in_s3(f.name):
                _client().upload_file(str(f), _bucket(), _key(f.name),
                                      ExtraArgs={"ContentType": "video/mp4", "ServerSideEncryption": "AES256"})
            if remove_local and in_s3(f.name):
                f.unlink()
            done += 1
        except Exception as e:
            failed += 1
            print(f"failed {f.name}: {e}", file=sys.stderr)
    return done, failed


if __name__ == "__main__":      # python -m app.storage upload-existing [--remove-local]
    from .videos import VIDEO_DIR
    if len(sys.argv) < 2 or sys.argv[1] != "upload-existing" or not enabled():
        sys.exit("usage: VIDEO_BUCKET=<bucket> python -m app.storage upload-existing [--remove-local]")
    ok, bad = upload_existing(VIDEO_DIR, "--remove-local" in sys.argv)
    print(f"uploaded {ok}, failed {bad}")
