"""
Photo upload storage -- local disk by default, Cloudflare R2 (an
S3-compatible object store, same boto3 client as AWS S3) when R2
credentials are configured via env vars. Every caller gets back a URL
string either way and never knows which backend served it, so adding R2
credentials to .env is a pure drop-in -- no caller code changes.

Local disk (UPLOADS_DIR, served via /static) is fine for a single demo
instance, but doesn't survive a redeploy on most hosts and has no
per-session storage quota -- see "Production-readiness notes" in
README.md. R2 was chosen over AWS S3 for the free tier: 10GB storage, no
egress fees, and the same boto3 S3 client works against it by pointing
at R2's own endpoint URL instead of AWS's.

Setup (see README.md "Free demo hosting" for the full walkthrough):
create a Cloudflare account, an R2 bucket, an R2 API token, and either
enable the bucket's own r2.dev public URL or map a custom domain to it --
then set R2_ACCOUNT_ID / R2_ACCESS_KEY_ID / R2_SECRET_ACCESS_KEY /
R2_BUCKET / R2_PUBLIC_BASE_URL. Leave any of them unset and this falls
back to local disk exactly like before R2 support existed.
"""

import logging
import os

logger = logging.getLogger(__name__)

UPLOADS_DIR = "app/static/uploads"

R2_ACCOUNT_ID = os.environ.get("R2_ACCOUNT_ID")
R2_ACCESS_KEY_ID = os.environ.get("R2_ACCESS_KEY_ID")
R2_SECRET_ACCESS_KEY = os.environ.get("R2_SECRET_ACCESS_KEY")
R2_BUCKET = os.environ.get("R2_BUCKET")
# The bucket's public URL base (R2's own r2.dev URL, or a custom domain
# mapped to it) -- needed because, unlike AWS S3, R2 has no universal
# public-URL pattern derivable from just the bucket name and region.
R2_PUBLIC_BASE_URL = os.environ.get("R2_PUBLIC_BASE_URL")

R2_CONFIGURED = bool(R2_ACCOUNT_ID and R2_ACCESS_KEY_ID and R2_SECRET_ACCESS_KEY and R2_BUCKET and R2_PUBLIC_BASE_URL)

_r2_client = None


def _get_r2_client():
    global _r2_client
    if _r2_client is None:
        import boto3  # lazy import -- only touched on this path, so a deploy that never sets R2_* never needs it importable

        _r2_client = boto3.client(
            "s3",
            endpoint_url=f"https://{R2_ACCOUNT_ID}.r2.cloudflarestorage.com",
            aws_access_key_id=R2_ACCESS_KEY_ID,
            aws_secret_access_key=R2_SECRET_ACCESS_KEY,
            region_name="auto",
        )
    return _r2_client


def save_upload(contents: bytes, safe_name: str, content_type: str) -> str:
    """Saves an already-validated upload (see main.py's _save_photo_upload
    for the extension/size checks -- safe_name is already a collision-safe,
    path-traversal-safe filename by the time it gets here) and returns its
    public URL. Uses R2 when configured, local disk otherwise. Never raises
    on the R2 path specifically -- a failed R2 call falls back to local
    disk and logs a warning, so a misconfigured bucket degrades to "works
    like before R2 existed" rather than breaking photo uploads outright."""
    if R2_CONFIGURED:
        try:
            client = _get_r2_client()
            client.put_object(Bucket=R2_BUCKET, Key=safe_name, Body=contents, ContentType=content_type)
            return f"{R2_PUBLIC_BASE_URL.rstrip('/')}/{safe_name}"
        except Exception as exc:
            logger.warning(
                "save_upload: R2 upload failed (%s), falling back to local disk: %s", type(exc).__name__, exc
            )

    with open(os.path.join(UPLOADS_DIR, safe_name), "wb") as fh:
        fh.write(contents)
    return f"/static/uploads/{safe_name}"


def delete_upload(url: str) -> None:
    """Best-effort delete, mirroring save_upload's backend choice by
    inspecting the URL shape rather than needing a separate "which
    backend" flag threaded through every caller. Never raises -- only
    used by cleanup paths (e.g. a test replacing a photo), where a failed
    delete just means one orphaned file, not a broken feature."""
    if R2_CONFIGURED and url.startswith(R2_PUBLIC_BASE_URL.rstrip("/") + "/"):
        key = url[len(R2_PUBLIC_BASE_URL.rstrip("/")) + 1 :]
        try:
            _get_r2_client().delete_object(Bucket=R2_BUCKET, Key=key)
        except Exception as exc:
            logger.warning("delete_upload: R2 delete failed (%s): %s", type(exc).__name__, exc)
        return
    if url.startswith("/static/uploads/"):
        path = url.replace("/static/", "app/static/", 1)
        if os.path.exists(path):
            os.remove(path)
