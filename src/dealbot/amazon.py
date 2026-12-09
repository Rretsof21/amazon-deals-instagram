"""Minimal client for the Amazon Creators API (replacement for PA-API 5).

Docs: https://affiliate-program.amazon.com/creatorsapi/docs/en-us/get-started/using-curl
"""
from __future__ import annotations

import time

import requests

API_BASE = "https://creatorsapi.amazon/catalog/v1"
# Token endpoint depends on the credential version shown in Associates Central.
TOKEN_URLS = {
    "3.1": "https://api.amazon.com/auth/o2/token",     # NA (US, CA, MX, BR)
    "3.2": "https://api.amazon.co.uk/auth/o2/token",   # EU
    "3.3": "https://api.amazon.co.jp/auth/o2/token",   # FE
}

RESOURCES = [
    "itemInfo.title",
    "images.primary.large",
    "offersV2.listings.price",
    "offersV2.listings.availability",
    "offersV2.listings.isBuyBoxWinner",
    "offersV2.listings.merchantInfo",
    "browseNodeInfo.websiteSalesRank",
]


class AmazonError(RuntimeError):
    pass


class CreatorsApi:
    def __init__(self, credential_id: str, credential_secret: str, partner_tag: str,
                 marketplace: str = "www.amazon.com", version: str = "3.1",
                 session: requests.Session | None = None, pause: float = 1.1):
        if version not in TOKEN_URLS:
            raise AmazonError(f"Unknown credential version {version!r}; expected one of {list(TOKEN_URLS)}")
        self.credential_id = credential_id
        self.credential_secret = credential_secret
        self.partner_tag = partner_tag
        self.marketplace = marketplace
        self.token_url = TOKEN_URLS[version]
        self.http = session or requests.Session()
        self.pause = pause
        self._token: str | None = None
        self._token_expires = 0.0

    def _access_token(self) -> str:
        if self._token and time.time() < self._token_expires - 60:
            return self._token
        resp = self.http.post(self.token_url, json={
            "grant_type": "client_credentials",
            "client_id": self.credential_id,
            "client_secret": self.credential_secret,
            "scope": "creatorsapi::default",
        }, timeout=30)
        if resp.status_code != 200:
            raise AmazonError(f"Token request failed ({resp.status_code}): {resp.text[:300]}")
        body = resp.json()
        self._token = body["access_token"]
        self._token_expires = time.time() + int(body.get("expires_in", 3600))
        return self._token

    def _post(self, operation: str, payload: dict) -> dict:
        payload = {"partnerTag": self.partner_tag, "marketplace": self.marketplace, **payload}
        resp = self.http.post(f"{API_BASE}/{operation}", json=payload, headers={
            "Authorization": f"Bearer {self._access_token()}",
            "Content-Type": "application/json",
            "x-marketplace": self.marketplace,
        }, timeout=30)
        time.sleep(self.pause)  # stay well under the request rate limit
        if resp.status_code == 429:
            raise AmazonError("Rate limited by Amazon (429). Try fewer keywords in config.yml.")
        if resp.status_code != 200:
            raise AmazonError(f"{operation} failed ({resp.status_code}): {resp.text[:500]}")
        return resp.json()

    def search_items(self, keywords: str, search_index: str, min_saving_percent: int,
                     min_stars: int, item_page: int = 1) -> list[dict]:
        body = self._post("searchItems", {
            "keywords": keywords,
            "searchIndex": search_index,
            # Amazon filters "above" this value, so ask one lower and re-check locally.
            "minSavingPercent": max(1, min_saving_percent - 1),
            "minReviewsRating": min_stars,
            "condition": "New",
            "availability": "Available",
            "itemCount": 10,
            "itemPage": item_page,
            "resources": RESOURCES,
        })
        return (body.get("searchResult") or {}).get("items") or []

    def get_items(self, asins: list[str]) -> list[dict]:
        if not asins:
            return []
        body = self._post("getItems", {
            "itemIds": asins[:10],
            "itemIdType": "ASIN",
            "resources": RESOURCES,
        })
        return (body.get("itemsResult") or {}).get("items") or body.get("items") or []
