"""Cross-posts each Instagram post to the Facebook Page and Threads, where links ARE clickable.

Facebook uses the same Page token as Instagram (needs the pages_manage_posts permission).
Threads needs its own token: secrets THREADS_USER_ID and THREADS_ACCESS_TOKEN (skipped if unset).
Each channel can use its own Amazon tracking ID (config.yml `tracking_ids`) so you can see in
Associates reports which channel earned the click.
"""
from __future__ import annotations

import os
import re
import time
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import requests

from .captions import DISCLOSURE, _keyword

GRAPH = "https://graph.facebook.com/v26.0"
THREADS = "https://graph.threads.net/v1.0"


def with_tag(url: str, tag: str | None) -> str:
    """Swap the Associates tag for a channel-specific tracking ID. Short links are left alone."""
    if not tag:
        return url
    parts = urlsplit(url)
    if "amazon." not in parts.netloc:
        return url
    q = [(k, v) for k, v in parse_qsl(parts.query) if k != "tag"] + [("tag", tag)]
    return urlunsplit(parts._replace(query=urlencode(q)))


def _line(d: dict, tag: str | None) -> str:
    pct = f"{d['percent_off']}% off: " if d.get("percent_off") else ""
    no = f"#{d['deal_no']} " if d.get("deal_no") else ""
    return f"{no}{pct}{_keyword(d)}\n{with_tag(d['url'], tag)}"


def message(records: list[dict], tag: str | None, title: str = "", limit: int = 5000) -> str:
    head = f"#ad {title}" if title and len(records) > 1 else "#ad Today's tech find"
    body = "\n\n".join(_line(d, tag) for d in records)
    text = f"{head}\n\n{body}\n\nDeals can end anytime, check Amazon for the current price.\n{DISCLOSURE}"
    return text[:limit]


class Facebook:
    name = "Facebook"

    def __init__(self, token: str, tag: str | None = None, session=None):
        self.token, self.tag = token, tag
        self.http = session or requests.Session()
        self.page_id = None

    def _call(self, method, path, **params):
        params["access_token"] = self.token
        r = self.http.request(method, f"{GRAPH}/{path}", data=params if method == "POST" else None,
                              params=params if method == "GET" else None, timeout=60)
        body = r.json() if r.content else {}
        if r.status_code >= 400 or "error" in body:
            raise RuntimeError(body.get("error", {}).get("message", r.text[:200]))
        return body

    def post(self, records: list[dict], log=print, title: str = "") -> None:
        if not records:
            return
        self.page_id = self.page_id or self._call("GET", "me", fields="id")["id"]
        img = next((d.get("image_url") for d in records if d.get("source") == "manual" and d.get("image_url")), None)
        text = message(records, self.tag, title)
        if img:
            self._call("POST", f"{self.page_id}/photos", url=img, message=text)
        else:
            self._call("POST", f"{self.page_id}/feed", message=text)
        log(f"Facebook Page post made ({len(records)} deal(s))")


class Threads:
    name = "Threads"

    def __init__(self, user_id: str, token: str, tag: str | None = None, session=None, poll_seconds: float = 3):
        self.user_id, self.token, self.tag = user_id, token, tag
        self.http = session or requests.Session()
        self.poll_seconds = poll_seconds

    def _call(self, method, path, **params):
        params["access_token"] = self.token
        r = self.http.request(method, f"{THREADS}/{path}", data=params if method == "POST" else None,
                              params=params if method == "GET" else None, timeout=60)
        body = r.json() if r.content else {}
        if r.status_code >= 400 or "error" in body:
            raise RuntimeError(body.get("error", {}).get("message", r.text[:200]))
        return body

    def post(self, records: list[dict], log=print, title: str = "") -> None:
        if not records:
            return
        text = message(records[:3], self.tag, title, limit=500)  # Threads: 500 characters, 5 links
        img = next((d.get("image_url") for d in records if d.get("source") == "manual" and d.get("image_url")), None)
        params = {"media_type": "IMAGE", "image_url": img, "text": text} if img else {"media_type": "TEXT", "text": text}
        container = self._call("POST", f"{self.user_id}/threads", **params)["id"]
        for _ in range(20):
            status = self._call("GET", container, fields="status").get("status")
            if status in (None, "FINISHED"):
                break
            if status == "ERROR":
                raise RuntimeError(f"Threads container {container} failed")
            time.sleep(self.poll_seconds)
        self._call("POST", f"{self.user_id}/threads_publish", creation_id=container)
        log(f"Threads post made ({len(records)} deal(s))")


def from_env(cfg) -> list:
    """Cross-posters that are switched on and have credentials."""
    on = cfg.crosspost or {}
    tags = cfg.tracking_ids or {}
    out = []
    page_token = os.environ.get("IG_ACCESS_TOKEN", "").strip()
    if on.get("facebook") and page_token and os.environ.get("FACEBOOK_CROSSPOST", "true").lower() != "false":
        out.append(Facebook(page_token, tags.get("facebook") or None))
    tt = os.environ.get("THREADS_ACCESS_TOKEN", "").strip()
    tu = os.environ.get("THREADS_USER_ID", "").strip() or ("me" if tt else "")  # the API accepts "me"
    if on.get("threads") and tu and tt:
        out.append(Threads(tu, tt, tags.get("threads") or None))
    return out
