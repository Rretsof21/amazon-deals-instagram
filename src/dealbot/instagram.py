"""Publishes image posts and Reels through the Instagram Graph API (Facebook Login)."""
from __future__ import annotations

import os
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

    def _wait(self, container: str, tries: int, label: str) -> None:
        for _ in range(tries):
            status = self._call("GET", container, fields="status_code").get("status_code")
            if status == "FINISHED":
                return
            if status in ("ERROR", "EXPIRED"):
                detail = self._call("GET", container, fields="status").get("status", "")
                raise InstagramError(f"{label} container {container} failed: {status} {detail}".strip())
            time.sleep(self.poll_seconds)
        raise InstagramError(f"{label} container {container} not ready after waiting")

    def publish_reel(self, video_path, caption: str, trial: bool = False) -> str:
        """Uploads the MP4 directly (resumable upload), so no public video URL is needed.

        trial=True makes it a Trial Reel: shown to non-followers first and moved to the main feed
        automatically if it performs well. Falls back to a normal Reel if the account can't use trials.
        """
        container = None
        if trial:
            try:
                container = self._upload_video(video_path, media_type="REELS", caption=caption,
                                               trial_params='{"graduation_strategy":"SS_PERFORMANCE"}')
            except InstagramError:
                container = None
        if container is None:
            container = self._upload_video(video_path, media_type="REELS", caption=caption, share_to_feed="true")
        self._wait(container, tries=60, label="Reel")  # video processing can take a few minutes
        return self._call("POST", f"{self.ig_user_id}/media_publish", creation_id=container)["id"]

    def publish_carousel(self, image_urls: list[str], caption: str) -> str:
        children = []
        for url in image_urls[:10]:
            child = self._call("POST", f"{self.ig_user_id}/media", image_url=url, is_carousel_item="true")["id"]
            self._wait(child, tries=20, label="Carousel slide")
            children.append(child)
        parent = self._call("POST", f"{self.ig_user_id}/media", media_type="CAROUSEL",
                            children=",".join(children), caption=caption)["id"]
        self._wait(parent, tries=20, label="Carousel")
        return self._call("POST", f"{self.ig_user_id}/media_publish", creation_id=parent)["id"]

    def _upload_video(self, video_path, **params) -> str:
        data = open(video_path, "rb").read()
        made = self._call("POST", f"{self.ig_user_id}/media", upload_type="resumable", **params)
        container = made["id"]
        upload_uri = made.get("uri") or f"https://rupload.facebook.com/ig-api-upload/v26.0/{container}"
        resp = self.http.post(upload_uri, data=data, timeout=300, headers={
            "Authorization": f"OAuth {self.token}", "offset": "0", "file_size": str(len(data))})
        if resp.status_code >= 400:
            raise InstagramError(f"Video upload failed ({resp.status_code}): {resp.text[:300]}")
        return container

    def publish_story_video(self, video_path) -> str:
        """Stories can't carry captions or (through the API) link stickers."""
        container = self._upload_video(video_path, media_type="STORIES")
        self._wait(container, tries=60, label="Story")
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


def diagnose(ig_user_id: str, token: str, log=print) -> bool:
    """Prints what the token and ID can see, without printing either value."""
    http = requests.Session()

    def get(path: str, **params):
        params["access_token"] = token
        body = http.get(f"{GRAPH}/{path}", params=params, timeout=30).json()
        return body

    ok = True
    me = get("me", fields="id,name")
    if "error" in me:
        log(f"[token] INVALID: {me['error'].get('message')}")
        return False
    is_page = "error" not in get("me", fields="category")  # only Pages have a category
    log(f"[token] belongs to: {me.get('name')} (looks like a {'Page' if is_page else 'User'} token)")
    perms = get("me/permissions")
    if "data" in perms:
        granted = sorted(p["permission"] for p in perms["data"] if p.get("status") == "granted")
        log(f"[token] granted permissions: {', '.join(granted) or 'none listed'}")
    page_link = get("me", fields="instagram_business_account")
    linked = (page_link.get("instagram_business_account") or {}).get("id")
    if linked:
        same = linked == ig_user_id.strip()
        log(f"[ig] this Page's linked Instagram account ID ends in ...{linked[-4:]}; "
            f"IG_USER_ID secret ends in ...{ig_user_id.strip()[-4:]} -> {'MATCH' if same else 'MISMATCH'}")
        ok &= same
    else:
        log("[ig] the token's account has no linked instagram_business_account "
            "(either it is a User token, or the Page has no Instagram account linked)")
    target = get(ig_user_id.strip(), fields="username")
    if "error" in target:
        log(f"[ig] IG_USER_ID lookup FAILED: {target['error'].get('message')}")
        ok = False
    else:
        log(f"[ig] IG_USER_ID is Instagram account @{target.get('username')}")
    limit = get(f"{ig_user_id.strip()}/content_publishing_limit", fields="quota_usage")
    if "error" in limit:
        log(f"[ig] publishing check FAILED: {limit['error'].get('message')}")
        ok = False
    else:
        log(f"[ig] publishing allowed; posts used in last 24h: {(limit.get('data') or [{}])[0].get('quota_usage')}")
    ins = get(f"{ig_user_id.strip()}/insights", metric="reach", period="day")
    log("[ig] insights (weekly results): " + ("OK" if "error" not in ins else
        f"not available, add the instagram_manage_insights permission ({ins['error'].get('message', '')[:100]})"))
    media = get(f"{ig_user_id.strip()}/media", fields="id", limit=1).get("data") or []
    if media:
        cm = get(f"{media[0]['id']}/comments", fields="id")
        log("[ig] comment replies: " + ("OK" if "error" not in cm else
            f"not available, add the instagram_manage_comments permission ({cm['error'].get('message', '')[:100]})"))
    if all(os.environ.get(k) for k in ("PINTEREST_APP_ID", "PINTEREST_APP_SECRET", "PINTEREST_REFRESH_TOKEN")):
        try:
            from .pinterest import Pinterest
            pin = Pinterest(os.environ["PINTEREST_APP_ID"].strip(), os.environ["PINTEREST_APP_SECRET"].strip(),
                            os.environ["PINTEREST_REFRESH_TOKEN"].strip(), "Unique Tech Finds")
            pin._auth()
            log("[pinterest] OK, token works")
        except Exception as exc:
            log(f"[pinterest] FAILED: {str(exc)[:150]}")
    else:
        log("[pinterest] not set up (optional): add secrets PINTEREST_APP_ID, PINTEREST_APP_SECRET, PINTEREST_REFRESH_TOKEN")
    from . import youtube
    yt = youtube.from_env()
    if yt:
        try:
            yt.token()
            ch = yt.http.get("https://www.googleapis.com/youtube/v3/channels", params={"part": "snippet", "mine": "true"},
                             headers={"Authorization": f"Bearer {yt.token()}"}, timeout=30).json()
            items = ch.get("items") or []
            log("[youtube] OK, token works" + (f", channel: {items[0]['snippet']['title']}" if items else
                " (channels.list needs youtube.readonly; uploads only need youtube.upload)"))
        except Exception as exc:
            log(f"[youtube] FAILED: {str(exc)[:150]}")
    else:
        log("[youtube] not set up (optional): add secrets YOUTUBE_CLIENT_ID, YOUTUBE_CLIENT_SECRET, YOUTUBE_REFRESH_TOKEN")
    tt = os.environ.get("THREADS_ACCESS_TOKEN", "").strip()
    tu = os.environ.get("THREADS_USER_ID", "").strip() or ("me" if tt else "")  # the API accepts "me"
    if tu and tt:
        th = http.get(f"https://graph.threads.net/v1.0/{tu}", params={"fields": "username", "access_token": tt},
                      timeout=30).json()
        log("[threads] " + (f"OK, posting as @{th.get('username')}" if "error" not in th
                            else f"FAILED: {th['error'].get('message', '')[:120]}"))
    else:
        log("[threads] not set up (optional): add secrets THREADS_USER_ID and THREADS_ACCESS_TOKEN")
    log("RESULT: " + ("all checks passed" if ok else "something is wrong, see above"))
    return ok
