"""Approval issues: one checkbox per candidate deal."""
from __future__ import annotations

import os
import re

import requests

LABEL = "deal-approval"
MANUAL_MARK = "<!-- dealbot-manual -->"
ASIN_RE = re.compile(r"^\s*[-*]\s*\[([ xX])\].*?<!--\s*asin:([A-Z0-9]{10})\s*-->", re.M)


def render_issue_body(deals: list[dict], expires_text: str, auto: bool = False) -> str:
    lines = [
        "Tick the deals you want posted, then **close this issue** (Close as completed).",
        "Closing as *not planned* posts nothing.",
        f"Prices go stale, so this issue expires {expires_text}.",
        "",
    ]
    for i, d in enumerate(deals, 1):
        was = f" ~~{d['was']}~~" if d.get("was") else ""
        lines += [
            f"- [ ] **{i}. {d['percent_off']}% off: {d['price']}**{was} · {d['category']} <!-- asin:{d['asin']} -->",
            f"  [{d['title'][:120]}]({d['url']})",
            f"  <img src=\"{d['image_url']}\" width=\"220\">",
            "",
        ]
    lines.append("<!-- dealbot -->")
    return "\n".join(lines)


def parse_checked(body: str) -> list[str]:
    return [asin for mark, asin in ASIN_RE.findall(body or "") if mark.lower() == "x"]


class GitHub:
    def __init__(self, repo: str | None = None, token: str | None = None):
        self.repo = repo or os.environ["GITHUB_REPOSITORY"]
        self.http = requests.Session()
        self.http.headers.update({
            "Authorization": f"Bearer {token or os.environ['GITHUB_TOKEN']}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        })
        self.base = f"https://api.github.com/repos/{self.repo}"

    def _req(self, method: str, path: str, **kw) -> dict:
        resp = self.http.request(method, self.base + path, timeout=30, **kw)
        if resp.status_code >= 400 and not (method == "POST" and path == "/labels" and resp.status_code == 422):
            raise RuntimeError(f"GitHub {method} {path} -> {resp.status_code}: {resp.text[:300]}")
        return resp.json() if resp.content else {}

    def ensure_label(self) -> None:
        self._req("POST", "/labels", json={"name": LABEL, "color": "f9a825",
                                           "description": "Daily deals waiting for approval"})

    def create_issue(self, title: str, body: str) -> int:
        self.ensure_label()
        return self._req("POST", "/issues", json={"title": title, "body": body, "labels": [LABEL]})["number"]

    def get_issue(self, number: int) -> dict:
        return self._req("GET", f"/issues/{number}")

    def comment(self, number: int, text: str) -> None:
        self._req("POST", f"/issues/{number}/comments", json={"body": text})

    def list_comments(self, number: int) -> list[dict]:
        return self._req("GET", f"/issues/{number}/comments?per_page=100")

    def close_not_planned(self, number: int) -> None:
        self._req("PATCH", f"/issues/{number}", json={"state": "closed", "state_reason": "not_planned"})

    def open_issue(self, title: str, body: str) -> int:
        return self._req("POST", "/issues", json={"title": title, "body": body})["number"]
