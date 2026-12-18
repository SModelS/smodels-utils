#!/usr/bin/env python3
"""Upload a file to a Zenodo deposition bucket, robustly.

- streams the file with a correct Content-Length and Content-Type (the
  bucket endpoint rejects or mangles some other encodings), while computing
  the local MD5 and SHA-1 checksums on the fly;
- retries with backoff on connection drops (BrokenPipeError & friends) and on
  retryable HTTP statuses, since a dropped upload must be restarted;
- verifies the server-reported size and MD5 checksum before declaring success,
  and prints the local SHA-1 checksum alongside the server's.

Requires ZENODO_TOKEN in the environment.
"""

import argparse
import hashlib
import os
import sys
import time
from pathlib import Path

import requests
from tqdm import tqdm

DEPOSITION_ID = "25379074"
API = "https://zenodo.org/api/deposit/depositions"
USER_AGENT = "ZenodoUploader/1.1"

READ_CHUNK = 1024 * 1024  # bytes per read() while streaming
ATTEMPTS = 5
BACKOFF_START = 10  # seconds; doubled after each failed attempt, capped
BACKOFF_MAX = 120
RETRYABLE_STATUS = {408, 429, 500, 502, 503, 504}


def log(msg: str):
    tqdm.write(msg, file=sys.stderr)


def new_session(token: str) -> requests.Session:
    """Fresh session per attempt: a reset kills pooled connections."""
    s = requests.Session()
    s.headers.update(
        {
            "Authorization": f"Bearer {token}",
            "User-Agent": USER_AGENT,
            "Content-Type": "application/octet-stream",
        }
    )
    return s


def get_bucket_url(token: str, deposition_id: str) -> str:
    r = new_session(token).get(
        f"{API}/{deposition_id}",
        timeout=30,
    )
    r.raise_for_status()
    return r.json()["links"]["bucket"]


def delete_file(sess: requests.Session, bucket: str, key: str):
    """Remove a partial/failed upload so the retry starts clean (404 is fine)."""
    try:
        sess.delete(f"{bucket}/{key}", timeout=30)
    except requests.RequestException:
        pass


class UploadBody:
    """Streams the file, feeds the progress bar and computes MD5 and SHA-1 as we go."""

    def __init__(self, fp, size: int, progress: tqdm):
        self._fp = fp
        self._size = size
        self._progress = progress
        self.md5 = hashlib.md5()
        self.sha1 = hashlib.sha1()

    def __len__(self) -> int:
        # needed so requests sends Content-Length instead of chunked encoding
        # (Zenodo's edge mangles or drops chunked request bodies)
        return self._size

    def read(self, n: int = READ_CHUNK) -> bytes:
        if n is None or n <= 0:
            n = READ_CHUNK
        data = self._fp.read(n)
        if data:
            self.md5.update(data)
            self.sha1.update(data)
            self._progress.update(len(data))
        return data


def upload_once(
    sess: requests.Session, url: str, filepath: Path, size: int
) -> tuple[requests.Response, str]:
    with filepath.open("rb") as f, tqdm(
        total=size,
        unit="B",
        unit_scale=True,
        unit_divisor=1024,
        desc=f"Upload {filepath.name}",
    ) as progress:
        body = UploadBody(f, size, progress)
        resp = sess.put(url, data=body, timeout=(30, 300))
    return resp, body.md5.hexdigest(), body.sha1.hexdigest()


def upload(token: str, bucket: str, filepath: Path) -> tuple[dict, str]:
    size = filepath.stat().st_size
    url = f"{bucket}/{filepath.name}"
    backoff = BACKOFF_START

    for attempt in range(1, ATTEMPTS + 1):
        if attempt > 1:
            log(f"Retry {attempt}/{ATTEMPTS} in {backoff}s ...")
            time.sleep(backoff)
            backoff = min(backoff * 2, BACKOFF_MAX)

        sess = new_session(token)
        delete_file(sess, bucket, filepath.name)

        started = time.monotonic()
        try:
            resp, md5, sha1 = upload_once(sess, url, filepath, size)
        except (requests.ConnectionError, requests.Timeout) as e:
            elapsed = time.monotonic() - started
            cause = getattr(e, "args", [None])[0]
            reason = getattr(cause, "reason", None) or cause
            log(f"Attempt {attempt}: connection failed after "
                f"{elapsed:.0f}s: {reason}")
            if attempt == ATTEMPTS:
                raise RuntimeError(
                    f"Upload to {url} kept failing with connection errors. "
                    "If this happens consistently, Zenodo's side is likely "
                    "rejecting large uploads (e.g. proxy/WAF limits) - retry "
                    "later or contact Zenodo support."
                ) from e
            continue

        if resp.status_code in (200, 201):
            result = resp.json()
            server_md5 = (result.get("checksum") or "").removeprefix("md5:")
            if result.get("size") != size:
                log(f"Attempt {attempt}: size mismatch "
                    f"(server {result.get('size')}, local {size}) - retrying")
                continue
            if server_md5 and server_md5 != md5:
                log(f"Attempt {attempt}: checksum mismatch - retrying")
                continue
            return result, sha1

        if resp.status_code in RETRYABLE_STATUS and attempt < ATTEMPTS:
            log(f"Attempt {attempt}: HTTP {resp.status_code} - retrying")
            continue

        # Permanent client/server error: don't hammer.
        detail = resp.text[:300]
        raise RuntimeError(
            f"Upload to {url} failed: HTTP {resp.status_code}: {detail}"
        )

    raise RuntimeError(
        f"Upload to {url} failed after {ATTEMPTS} attempts. Zenodo may be "
        "temporarily unable to accept large uploads - retry later or contact "
        "Zenodo support."
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path)
    parser.add_argument("--deposition-id", default=DEPOSITION_ID)
    args = parser.parse_args()

    token = os.environ.get("ZENODO_TOKEN")
    if not token:
        raise RuntimeError("Please set ZENODO_TOKEN")

    filepath = args.file.expanduser().resolve()
    if not filepath.is_file():
        raise RuntimeError(f"No such file: {filepath}")

    size = filepath.stat().st_size
    print(f"Uploading {filepath.name} ({size / 1e9:.2f} GB) to deposition "
          f"{args.deposition_id}", flush=True)

    bucket = get_bucket_url(token, args.deposition_id)
    result, sha1 = upload(token, bucket, filepath)

    print("\nUpload successful!")
    print(f"  key:      {result.get('key')}")
    print(f"  size:     {result.get('size')} bytes")
    print(f"  checksum: {result.get('checksum')}")
    print(f"  sha1:     {sha1}")


if __name__ == "__main__":
    main()
