"""Pins every deal to a Pinterest board (Pinterest allows clickable affiliate links with disclosure).

Secrets: PINTEREST_APP_ID, PINTEREST_APP_SECRET, PINTEREST_REFRESH_TOKEN (365-day refresh token).
A fresh 30-day access token is fetched on each run. Optional repo variable PINTEREST_BOARD_ID;
otherwise a board named after `pinterest_board` in config.yml is found or created.
"""
from __future__ import annotations

import base64
import os

import requests

from .captions import DISCLOSURE, _keyword
from .crosspost import with_tag

API = "https://api.pinterest.com/v5"


class Pinterest:
    name = "Pinterest"

    def __init__(self, app_id: str, secret: str, refresh_token: str, board_name: str, board_id: str = "",
                 tag: str | None = None, session=None):
        self.app_id, self.secret, self.refresh = app_id, secret, refresh_token
        self.board_name, self.board_id, self.tag = board_name, board_id, tag
        self.http = session or requests.Session()
        self.token = None
        self.new_refresh_token = None

    def _auth(self) -> None:
        if self.token:
            return
        basic = base64.b64encode(f"{self.app_id}:{self.secret}".encode()).decode()
        r = self.http.post(f"{API}/oauth/token", headers={"Authorization": f"Basic {basic}"},
                           data={"grant_type": "refresh_token", "refresh_token": self.refresh}, timeout=30)
        body = r.json()
        if r.status_code >= 400 or "access_token" not in body:
            raise RuntimeError(f"token refresh failed: {body.get('message', r.text[:200])}")
        self.token = body["access_token"]
        if body.get("refresh_token") and body["refresh_token"] != self.refresh:
            self.new_refresh_token = body["refresh_token"]

    def _call(self, method: str, path: str, **kw) -> dict:
        self._auth()
        r = self.http.request(method, f"{API}/{path}", headers={"Authorization": f"Bearer {self.token}"},
                              timeout=60, **kw)
        body = r.json() if r.content else {}
        if r.status_code >= 400:
            raise RuntimeError(body.get("message", r.text[:200]))
        return body

    def board(self) -> str:
        if self.board_id:
            return self.board_id
        for b in self._call("GET", "boards", params={"page_size": 100}).get("items", []):
            if b.get("name", "").lower() == self.board_name.lower():
                self.board_id = b["id"]
                return self.board_id
        self.board_id = self._call("POST", "boards", json={
            "name": self.board_name, "description": "Unique tech finds on Amazon, 30%+ off. #ad"})["id"]
        return self.board_id

    def post(self, records: list[dict], log=print, title: str = "") -> None:
        for d in records:
            if not d.get("image_url") or d.get("source") != "manual":
                continue  # Amazon API images can't be re-hosted on other sites
            pct = f"{d['percent_off']}% off: " if d.get("percent_off") else ""
            self._call("POST", "pins", json={
                "board_id": self.board(),
                "title": f"{pct}{_keyword(d)}"[:100],
                "description": (f"#ad Deal #{d.get('deal_no', '')}: {d['title']}. Deals can end anytime, check "
                                f"Amazon for the current price. {DISCLOSURE} #techfinds #gadgets")[:500],
                "link": with_tag(d["url"], self.tag),
                "alt_text": d["title"][:500],
                "media_source": {"source_type": "image_url", "url": d["image_url"]},
            })
            log(f"Pinned deal #{d.get('deal_no')}")


def from_env(cfg) -> Pinterest | None:
    app, secret, refresh = (os.environ.get(k, "").strip() for k in
                            ("PINTEREST_APP_ID", "PINTEREST_APP_SECRET", "PINTEREST_REFRESH_TOKEN"))
    if not (app and secret and refresh) or not (cfg.crosspost or {}).get("pinterest", True):
        return None
    return Pinterest(app, secret, refresh, cfg.brand.get("pinterest_board", "Unique Tech Finds"),
                     os.environ.get("PINTEREST_BOARD_ID", "").strip(), (cfg.tracking_ids or {}).get("pinterest") or None)
