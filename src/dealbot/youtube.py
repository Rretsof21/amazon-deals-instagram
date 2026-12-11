"""Upload the daily Reel to YouTube as a Short (YouTube Data API v3, free quota).

Needs repo secrets YOUTUBE_CLIENT_ID, YOUTUBE_CLIENT_SECRET and YOUTUBE_REFRESH_TOKEN
(scope https://www.googleapis.com/auth/youtube.upload). Without them nothing happens.

Note: Google keeps uploads from unaudited API projects private until the project passes
YouTube's (free) API audit, so videos may stay private at first. See SETUP.md.
"""
from __future__ import annotations

import json
import os
import re

import requests

TOKEN_URL = "https://oauth2.googleapis.com/token"
UPLOAD_URL = "https://www.googleapis.com/upload/youtube/v3/videos"
SCIENCE_TECH = "28"


class YouTube:
    def __init__(self, client_id: str, client_secret: str, refresh_token: str, session=None):
        self.client_id, self.client_secret, self.refresh_token = client_id, client_secret, refresh_token
        self.http = session or requests.Session()
        self._token = None

    def token(self) -> str:
        if not self._token:
            resp = self.http.post(TOKEN_URL, data={
                "client_id": self.client_id, "client_secret": self.client_secret,
                "refresh_token": self.refresh_token, "grant_type": "refresh_token"}, timeout=30)
            if resp.status_code != 200:
                raise RuntimeError(f"YouTube token refresh failed {resp.status_code}: {resp.text[:200]}")
            self._token = resp.json()["access_token"]
        return self._token

    def upload_short(self, path, title: str, description: str, tags: list[str]) -> str:
        meta = {
            "snippet": {"title": title, "description": description, "tags": tags, "categoryId": SCIENCE_TECH},
            "status": {"privacyStatus": "public", "selfDeclaredMadeForKids": False,
                       "containsSyntheticMedia": True},  # AI illustration
        }
        size = os.path.getsize(path)
        auth = {"Authorization": f"Bearer {self.token()}"}
        start = self.http.post(UPLOAD_URL, params={"uploadType": "resumable", "part": "snippet,status"},
                               headers={**auth, "Content-Type": "application/json; charset=UTF-8",
                                        "X-Upload-Content-Type": "video/mp4",
                                        "X-Upload-Content-Length": str(size)},
                               data=json.dumps(meta), timeout=60)
        if start.status_code != 200 or "Location" not in start.headers:
            raise RuntimeError(f"YouTube upload start failed {start.status_code}: {start.text[:300]}")
        with open(path, "rb") as fh:
            done = self.http.put(start.headers["Location"], data=fh.read(),
                                 headers={**auth, "Content-Type": "video/mp4"}, timeout=300)
        if done.status_code not in (200, 201):
            raise RuntimeError(f"YouTube upload failed {done.status_code}: {done.text[:300]}")
        return done.json()["id"]


def short_text(deal: dict, site_url: str, handle: str, hashtags: list[str]) -> tuple[str, str, list[str]]:
    """Title (<=100 chars, ends with #Shorts) and description with #ad and the deals page link."""
    name = re.split(r",|\s[-–|]\s|\s\(", deal.get("title", ""))[0].strip() or "Tech find"
    pct = deal.get("percent_off")
    head = f"{pct}% off: {name}" if pct else f"Tech find: {name}"
    suffix = " #Shorts"
    title = (head[:100 - len(suffix) - 1].rstrip() + "…" if len(head) + len(suffix) > 100 else head) + suffix
    title = title.replace("<", "").replace(">", "")
    no = deal.get("deal_no")
    lines = [
        f"#ad {head}",
        "",
        f"Get it here: {site_url}" + (f"#deal-{no}" if no else ""),
        f"Look for deal #{no} on the page." if no else "",
        "",
        "As an Amazon Associate we earn from qualifying purchases. Prices and discounts change fast, "
        "so check Amazon for the current price. Picture is an illustration, not the actual product.",
        "",
        f"More finds on Instagram: @{handle}" if handle else "",
        " ".join(["#Shorts"] + [h for h in hashtags if h.startswith("#")][:4]),
    ]
    description = "\n".join(l for l in lines if l is not None).replace("<", "").replace(">", "")
    tags = [h.lstrip("#") for h in hashtags][:10] + ["tech deals", "gadgets"]
    return title, re.sub(r"\n{3,}", "\n\n", description), tags


def from_env(session=None) -> YouTube | None:
    vals = [os.environ.get(k, "").strip() for k in ("YOUTUBE_CLIENT_ID", "YOUTUBE_CLIENT_SECRET", "YOUTUBE_REFRESH_TOKEN")]
    return YouTube(*vals, session=session) if all(vals) else None
