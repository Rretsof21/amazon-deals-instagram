"""Publishes a single image post through the Instagram Graph API (Facebook Login)."""
from __future__ import annotations

import time

import requests

GRAPH = "https://graph.facebook.com/v26.0"


class InstagramError(RuntimeError):
    pass


class Instagram:
    def __init__(self, ig_user_id: str, access_token: str, session: requests.Session | None = None,
                 poll_seconds: float = 3.0):
        self.ig_user_id = ig_user_id
        self.token = access_token
        self.http = session or requests.Session()
        self.poll_seconds = poll_seconds

    def _call(self, method: str, path: str, **params) -> dict:
        params["access_token"] = self.token
        resp = self.http.request(method, f"{GRAPH}/{path}", data=params if method == "POST" else None,
                                 params=params if method == "GET" else None, timeout=60)
        body = resp.json() if resp.content else {}
        if resp.status_code >= 400 or "error" in body:
            err = body.get("error", {})
            raise InstagramError(f"{path}: {err.get('message', resp.text[:300])}")
        return body

    def publish_image(self, image_url: str, caption: str) -> str:
        container = self._call("POST", f"{self.ig_user_id}/media", image_url=image_url, caption=caption)["id"]
        for _ in range(20):  # wait up to ~1 minute for Meta to fetch the image
            status = self._call("GET", container, fields="status_code").get("status_code")
            if status == "FINISHED":
                break
            if status in ("ERROR", "EXPIRED"):
                raise InstagramError(f"Media container {container} failed with status {status}")
            time.sleep(self.poll_seconds)
        else:
            raise InstagramError(f"Media container {container} not ready after waiting")
        return self._call("POST", f"{self.ig_user_id}/media_publish", creation_id=container)["id"]

    def permalink(self, media_id: str) -> str | None:
        try:
            return self._call("GET", media_id, fields="permalink").get("permalink")
        except InstagramError:
            return None

    def publishing_quota_used(self) -> int:
        data = self._call("GET", f"{self.ig_user_id}/content_publishing_limit", fields="quota_usage")
        rows = data.get("data") or [{}]
        return int(rows[0].get("quota_usage", 0))
