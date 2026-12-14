# Finished videos in S3

Videos made by youradds are stored in a private S3 bucket instead of the server's disk (EBS). The server only holds a
temporary file while it composes a video. With `VIDEO_BUCKET` empty nothing changes: videos stay on the local disk.

How it works (`backend/app/storage.py`, `backend/app/videos.py`):
- After compositing, the file is uploaded to `s3://<VIDEO_BUCKET>/<VIDEO_PREFIX><name>.mp4` (server-side encrypted, AES256)
  and the temporary file is deleted. If the upload fails the video is marked failed and its plan allowance is refunded.
- `GET /api/videos/{id}/file` still checks that the video belongs to the signed-in user, then answers with a 302 to a
  presigned S3 link (valid `VIDEO_URL_SECONDS`, default 10 minutes, max 1 hour). The browser streams from S3 directly.
- Videos made before the move that are still on the disk keep working (served from disk if they are not in S3).
- Deleting a video removes the S3 object and any local copy.

## One-time setup (AWS console)
1. **Bucket**: create a private bucket in the same region as the server (e.g. `youradds-videos-<suffix>`), keep
   "Block all public access" ON. Default encryption SSE-S3 is fine.
2. **IAM role for the EC2 instance** (no access keys anywhere): create a policy and attach it to the instance's role
   (EC2, Actions, Security, Modify IAM role):
```json
{
  "Version": "2012-10-17",
  "Statement": [
    {"Effect": "Allow", "Action": ["s3:PutObject", "s3:GetObject", "s3:DeleteObject"],
     "Resource": "arn:aws:s3:::BUCKET/videos/*"},
    {"Effect": "Allow", "Action": "s3:ListBucket", "Resource": "arn:aws:s3:::BUCKET"}
  ]
}
```
   (`ListBucket` makes a missing object answer 404 instead of 403.)
3. **Server environment** (the same place the other settings live): `VIDEO_BUCKET=<bucket>`, `AWS_REGION=<region>`.
   Install boto3 once: `/opt/yourads/backend/.venv/bin/pip install -r requirements.txt`. Restart `yourads`.
4. **Existing videos** (optional): `python -m app.storage upload-existing` copies what is on the disk into the bucket;
   add `--remove-local` to free the disk after each object is confirmed in S3.

## Notes
- Costs are small: storage about $0.023 per GB-month, and downloads go from S3 to the viewer (first 100 GB/month out of AWS is free).
- Optional later: a lifecycle rule on the bucket to expire old videos, and CloudFront in front for faster playback.
- The temporary product photos used while a video is generated (`JOBS_DIR`) and generated creative images
  (`CREATIVES_DIR`) are still on the disk; only finished videos moved.
