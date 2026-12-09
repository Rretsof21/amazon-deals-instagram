from datetime import datetime, timedelta, timezone

import pytest

from dealbot import cli, deals
from dealbot.captions import DISCLOSURE, build_caption
from dealbot.config import load_config
from dealbot.github_issues import parse_checked, render_issue_body
from dealbot.site import build_site
from dealbot.state import EMPTY

import json

NOW = datetime(2026, 12, 9, 15, 10, tzinfo=timezone.utc)  # 9:10 AM Central


def item(asin, pct, price=20.0, was=40.0, w=500, h=500, rank=1000, tag=True):
    return {
        "asin": asin,
        "detailPageURL": f"https://www.amazon.com/dp/{asin}?tag=mytag-20&linkCode=osi" if tag else f"https://www.amazon.com/dp/{asin}",
        "itemInfo": {"title": {"displayValue": f"Product {asin} with a fairly long descriptive name"}},
        "images": {"primary": {"large": {"url": f"https://m.media-amazon.com/images/I/{asin}.jpg", "width": w, "height": h}}},
        "browseNodeInfo": {"websiteSalesRank": {"salesRank": rank}},
        "offersV2": {"listings": [{
            "isBuyBoxWinner": True,
            "availability": {"type": "IN_STOCK"},
            "price": {
                "money": {"amount": price, "currency": "USD", "displayAmount": f"${price:.2f}"},
                "savingBasis": {"money": {"amount": was, "currency": "USD", "displayAmount": f"${was:.2f}"}},
                "savings": {"money": {"amount": was - price}, "percentage": pct},
            },
        }]},
    }


class FakeAmazon:
    def __init__(self, results, refresh=None):
        self.results = results
        self.refresh = refresh or {}
        self.searches = []

    def search_items(self, keywords, search_index, min_saving_percent, min_stars):
        self.searches.append((keywords, search_index, min_saving_percent, min_stars))
        return self.results.get(search_index, [])

    def get_items(self, asins):
        return [self.refresh[a] for a in asins if a in self.refresh]


class FakeGitHub:
    def __init__(self):
        self.issues = {}
        self.comments = []

    def create_issue(self, title, body):
        n = len(self.issues) + 1
        self.issues[n] = {"number": n, "title": title, "body": body, "state": "open",
                          "labels": [{"name": "deal-approval"}], "state_reason": None}
        return n

    def get_issue(self, n):
        return self.issues[n]

    def comment(self, n, text):
        self.comments.append((n, text))

    def close_not_planned(self, n):
        self.issues[n].update(state="closed", state_reason="not_planned")


class FakeInstagram:
    def __init__(self):
        self.posts = []

    def publish_image(self, url, caption):
        self.posts.append((url, caption))
        return f"media{len(self.posts)}"

    def permalink(self, media_id):
        return f"https://instagram.com/p/{media_id}"


@pytest.fixture
def cfg(monkeypatch):
    monkeypatch.delenv("AUTO_PUBLISH", raising=False)
    return load_config()


@pytest.fixture
def state():
    return json.loads(json.dumps(EMPTY))


def test_config_matches_user_choices(cfg):
    assert cfg.min_saving_percent == 30
    assert cfg.min_stars == 4
    assert [c.search_index for c in cfg.categories] == ["Electronics", "HomeAndKitchen"]
    assert cfg.post_slots == ["09:00", "13:00", "18:00"]
    assert cfg.timezone == "America/Chicago"
    assert cfg.auto_publish is False


def test_auto_publish_env_override(monkeypatch):
    monkeypatch.setenv("AUTO_PUBLISH", "true")
    assert load_config().auto_publish is True


def test_filters(cfg):
    api = FakeAmazon({"Electronics": [
        item("B000000001", 45),
        item("B000000002", 25),                 # below 30%
        item("B000000003", 50, w=400, h=900),   # too tall for Instagram
        item("B000000004", 40, rank=900000),    # unpopular
        item("B000000005", 35, tag=False),      # no affiliate tag
    ], "HomeAndKitchen": [item("B000000006", 60)]})
    found = deals.find_deals(api, cfg, {}, NOW, log=lambda *_: None)
    assert [d["asin"] for d in found] == ["B000000006", "B000000001"]
    assert api.searches[0][2:] == (30, 4)


def test_cooldown_skips_recent_posts(cfg):
    api = FakeAmazon({"Electronics": [item("B000000001", 45)]})
    history = {"B000000001": (NOW - timedelta(days=3)).isoformat()}
    assert deals.find_deals(api, cfg, history, NOW, log=lambda *_: None) == []


def test_caption_has_required_parts(cfg):
    d = deals.parse_item(item("B000000001", 45), "Electronics")
    cap = build_caption(d, NOW, cfg.timezone, ["#deals"])
    assert cap.startswith("#ad 45% OFF")
    assert "Now $20.00 (was $40.00)" in cap
    assert "Dec 9, 2026 9:10 AM CST" in cap
    assert "subject to change" in cap
    assert DISCLOSURE in cap
    assert "link in our bio" in cap


def test_issue_round_trip():
    ds = [deals.parse_item(item(f"B00000000{i}", 40), "Home") for i in (1, 2, 3)]
    body = render_issue_body(ds, "tomorrow")
    ticked = body.replace("- [ ] **1.", "- [x] **1.").replace("- [ ] **3.", "- [X] **3.")
    assert parse_checked(ticked) == ["B000000001", "B000000003"]


def test_full_flow_with_approval(cfg, state, tmp_path):
    api = FakeAmazon(
        {"Electronics": [item("B000000001", 45)], "HomeAndKitchen": [item("B000000002", 55)]},
        refresh={"B000000001": item("B000000001", 44, price=22.0), "B000000002": item("B000000002", 20)},
    )
    gh = FakeGitHub()
    cli.cmd_find(cfg, state, api, gh, NOW, log=lambda *_: None)
    assert state["pending"]["issue_number"] == 1

    # user ticks both and closes as completed
    issue = gh.issues[1]
    issue["body"] = issue["body"].replace("- [ ]", "- [x]")
    issue.update(state="closed", state_reason="completed")
    cli.cmd_approve(cfg, state, gh, 1, NOW, log=lambda *_: None)
    assert [d["asin"] for d in state["queue"]] == ["B000000002", "B000000001"]
    assert state["pending"] is None

    ig = FakeInstagram()
    # 9:10 AM: slot due. First queued deal dropped below 30% on re-check, so the next one posts.
    rec = cli.cmd_publish(cfg, state, api, ig, NOW, log=lambda *_: None)
    assert rec["asin"] == "B000000001"
    assert "44% OFF" in ig.posts[0][1] and "$22.00" in ig.posts[0][1]
    assert state["slots_done"]["2026-12-09"] == ["09:00"]
    # Same hour again: nothing due.
    assert cli.cmd_publish(cfg, state, api, ig, NOW + timedelta(minutes=50), log=lambda *_: None) is None

    page = tmp_path / "index.html"
    assert build_site(state, NOW, cfg.timezone, page) == 1
    html = page.read_text()
    assert "tag=mytag-20" in html and 'rel="sponsored' in html and DISCLOSURE in html
    # After 24h the deal drops off the bio page.
    assert build_site(state, NOW + timedelta(hours=25), cfg.timezone, page) == 0


def test_not_planned_queues_nothing(cfg, state):
    api = FakeAmazon({"Electronics": [item("B000000001", 45)]})
    gh = FakeGitHub()
    cli.cmd_find(cfg, state, api, gh, NOW, log=lambda *_: None)
    gh.issues[1]["body"] = gh.issues[1]["body"].replace("- [ ]", "- [x]")
    gh.close_not_planned(1)
    cli.cmd_approve(cfg, state, gh, 1, NOW, log=lambda *_: None)
    assert state["queue"] == []


def test_next_morning_expires_old_issue(cfg, state):
    api = FakeAmazon({"Electronics": [item("B000000001", 45)]})
    gh = FakeGitHub()
    cli.cmd_find(cfg, state, api, gh, NOW, log=lambda *_: None)
    cli.cmd_find(cfg, state, api, gh, NOW + timedelta(days=1), log=lambda *_: None)
    assert gh.issues[1]["state_reason"] == "not_planned"
    assert state["pending"]["issue_number"] == 2


def test_auto_publish_queues_directly(monkeypatch, state):
    monkeypatch.setenv("AUTO_PUBLISH", "true")
    cfg = load_config()
    api = FakeAmazon({"Electronics": [item(f"B00000000{i}", 40 + i) for i in range(1, 6)]})
    cli.cmd_find(cfg, state, api, None, NOW, log=lambda *_: None)
    assert len(state["queue"]) == 3 and state["pending"] is None


def test_stale_queue_dropped(cfg, state):
    d = deals.parse_item(item("B000000001", 45), "Electronics")
    d["found_at"] = (NOW - timedelta(hours=30)).isoformat()
    state["queue"] = [d]
    assert cli.cmd_publish(cfg, state, FakeAmazon({}), FakeInstagram(), NOW, log=lambda *_: None) is None
    assert state["queue"] == []


def test_slots_follow_central_time(cfg, state):
    # 6:30 PM Central in summer (CDT, UTC-5) = 23:30 UTC
    summer = datetime(2026, 7, 1, 23, 30, tzinfo=timezone.utc)
    assert cli.due_slot(cfg, state, summer) == "18:00"
    # 8:59 AM Central: nothing yet
    assert cli.due_slot(cfg, state, datetime(2026, 12, 9, 14, 59, tzinfo=timezone.utc)) is None


def test_all_searches_failing_raises(cfg):
    class Broken(FakeAmazon):
        def search_items(self, *a):
            raise RuntimeError("403 Forbidden")
    with pytest.raises(RuntimeError, match="Every Amazon search failed"):
        deals.find_deals(Broken({}), cfg, {}, NOW, log=lambda *_: None)


def test_creators_api_request_shape():
    from dealbot.amazon import CreatorsApi

    class Resp:
        def __init__(self, body, code=200):
            self._b, self.status_code, self.text = body, code, ""
        def json(self):
            return self._b

    class Session:
        def __init__(self):
            self.calls = []
        def post(self, url, json=None, headers=None, timeout=None):
            self.calls.append((url, json, headers))
            if url.endswith("/auth/o2/token"):
                return Resp({"access_token": "tok", "expires_in": 3600})
            return Resp({"searchResult": {"items": [{"asin": "B000000001"}]}})

    s = Session()
    api = CreatorsApi("id", "secret", "mytag-20", session=s, pause=0)
    assert api.search_items("headphones", "Electronics", 30, 4) == [{"asin": "B000000001"}]
    token_call, search_call = s.calls
    assert token_call[0] == "https://api.amazon.com/auth/o2/token"
    assert token_call[1]["scope"] == "creatorsapi::default"
    url, body, headers = search_call
    assert url == "https://creatorsapi.amazon/catalog/v1/searchItems"
    assert headers["Authorization"] == "Bearer tok" and headers["x-marketplace"] == "www.amazon.com"
    assert body["partnerTag"] == "mytag-20" and body["minSavingPercent"] == 29 and body["minReviewsRating"] == 4
    api.search_items("speaker", "Electronics", 30, 4)
    assert len(s.calls) == 3  # token reused
