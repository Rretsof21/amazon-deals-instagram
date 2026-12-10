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
    repo = "Rretsof21/amazon-deals-instagram"

    def __init__(self):
        self.issues = {}
        self.comments = []
        self.user_comments = {}

    def list_comments(self, n):
        return self.user_comments.get(n, [])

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
        self.reels = []

    def publish_reel(self, path, caption):
        self.reels.append((path.stat().st_size, caption))
        return f"reel{len(self.reels)}"

    def publish_image(self, url, caption):
        self.posts.append((url, caption))
        return f"media{len(self.posts)}"

    def permalink(self, media_id):
        return f"https://instagram.com/p/{media_id}"


@pytest.fixture
def cfg(monkeypatch):
    monkeypatch.delenv("AUTO_PUBLISH", raising=False)
    monkeypatch.delenv("DEAL_SOURCE", raising=False)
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
    d["deal_no"] = 7
    cap = build_caption(d, NOW, cfg.timezone, ["#a", "#b", "#c", "#d", "#e", "#f", "#a"])
    assert cap.startswith("#ad 45% off")
    assert "Now $20.00 (was $40.00)" in cap
    assert "Dec 9, 2026 9:10 AM CST" in cap
    assert "subject to change" in cap
    assert DISCLOSURE in cap
    assert "Link in bio, deal #7" in cap
    assert cap.splitlines()[-1] == "#a #b #c #d #e"  # max 5 hashtags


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
    assert "44% off" in ig.posts[0][1] and "$22.00" in ig.posts[0][1]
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


# ------------------------------------------------------------ manual mode
from dealbot import manual
from dealbot.captions import build_manual_caption


def test_default_source_is_manual_and_env_switches(cfg, monkeypatch):
    assert cfg.deal_source == "manual"
    monkeypatch.setenv("DEAL_SOURCE", "api")
    assert load_config().deal_source == "api"


def test_parse_manual_lines():
    body = manual.render_manual_issue(3, ["Electronics", "Home"]) + """
https://amzn.to/3AbCdEf | Ninja 4-Quart Air Fryer | home
https://www.amazon.com/dp/B0ABCDEFGH | Anker Charger | Electronics
https://www.amazon.com/dp/B0ZZZZZZZZ?tag=mine-20 | Lamp
https://example.com/x | Not Amazon | Home
"""
    deals, problems = manual.parse_manual_lines([body], ["Electronics", "Home"], "mytag-20", limit=9)
    assert [d["title"] for d in deals] == ["Ninja 4-Quart Air Fryer", "Anker Charger", "Lamp"]
    assert deals[0]["category"] == "Home" and deals[0]["url"] == "https://amzn.to/3AbCdEf"
    assert "tag=mytag-20" in deals[1]["url"]
    assert deals[2]["url"].endswith("tag=mine-20") and deals[2]["category"] == "Deal"
    assert any("Not an Amazon link" in p for p in problems)
    # without a partner tag, an untagged full link is rejected
    deals, problems = manual.parse_manual_lines(["https://www.amazon.com/dp/B0ABCDEFGH | X | Home"],
                                                ["Home"], None, limit=9)
    assert deals == [] and "No affiliate tag" in problems[0]


def test_manual_caption_has_no_price(cfg):
    cap = build_manual_caption({"title": "Ninja Air Fryer", "category": "Home"}, ["#deals"])
    assert cap.startswith("#ad Deal alert: Ninja Air Fryer")
    assert "$" not in cap and "%" not in cap
    assert DISCLOSURE in cap


def test_make_card(tmp_path):
    from PIL import Image
    path = manual.make_card({"asin": "mabc", "title": "A very long product name " * 4, "category": "Electronics"},
                            tmp_path)
    with Image.open(path) as im:
        assert im.format == "JPEG" and im.size == (1080, 1350)


def test_manual_full_flow(cfg, state, tmp_path, monkeypatch):
    monkeypatch.setattr(manual, "CARDS_DIR", tmp_path)
    monkeypatch.setattr(manual.make_card, "__defaults__", (tmp_path,))
    monkeypatch.setattr(cli, "image_ready", lambda url: True)
    gh = FakeGitHub()
    cli.cmd_find_manual(cfg, state, gh, NOW, log=lambda *_: None)
    assert state["pending"]["manual"] and gh.issues[1]["title"].endswith("your morning checklist")
    body = gh.issues[1]["body"]
    assert "@Rretsof21" in body and "instagram.com/clicksnagsave" in body
    assert "rretsof21.github.io/amazon-deals-instagram" in body and "<!-- dealbot-manual -->" in body
    # next morning: issue was left open with a link in it, so the link carries over
    gh.issues[1]["body"] += "\nhttps://amzn.to/AAA111 | Air Fryer | Home\n"
    cli.cmd_find_manual(cfg, state, gh, NOW + timedelta(days=1), log=lambda *_: None)
    assert gh.issues[1]["state"] == "closed" and gh.issues[2]["state"] == "open"
    assert state["pending"]["issue_number"] == 2
    assert [d["title"] for d in state["queue"]] == ["Air Fryer"]
    assert "Air Fryer" in gh.issues[2]["body"]  # shown under queued deals

    gh.user_comments[2] = [
        {"body": "https://amzn.to/BBB222 | Earbuds | Electronics", "author_association": "OWNER"},
        {"body": "https://amzn.to/SPAM | Spam | Home", "author_association": "NONE"},
    ]
    gh.issues[2].update(state="closed", state_reason="completed")
    cli.cmd_approve(cfg, state, gh, 2, NOW + timedelta(days=1), log=lambda *_: None)
    assert [d["title"] for d in state["queue"]] == ["Air Fryer", "Earbuds"]
    assert state["queue"][0]["image_url"].startswith(
        "https://raw.githubusercontent.com/Rretsof21/amazon-deals-instagram/main/docs/cards/m")
    assert len(list(tmp_path.glob("*.jpg"))) == 2

    ig = FakeInstagram()
    rec = cli.cmd_publish(cfg, state, None, ig, NOW, log=lambda *_: None)  # no Amazon API needed
    assert rec["title"] == "Air Fryer" and "Deal alert" in ig.posts[0][1]
    assert ig.posts[0][0] == rec["image_url"]

    page = tmp_path / "index.html"
    assert build_site(state, NOW + timedelta(hours=30), cfg.timezone, page) == 1  # manual deals stay 3 days
    assert "See today's price on Amazon" in page.read_text()


def test_manual_waits_for_pages(cfg, state, monkeypatch):
    monkeypatch.setattr(cli, "image_ready", lambda url: False)
    deal = {"asin": "m1", "source": "manual", "title": "X", "url": "https://amzn.to/x", "category": "Home",
            "image_url": "https://x/cards/m1.jpg", "found_at": NOW.isoformat()}
    state["queue"] = [deal]
    ig = FakeInstagram()
    assert cli.cmd_publish(cfg, state, None, ig, NOW, log=lambda *_: None) is None
    assert state["queue"] == [deal] and ig.posts == [] and not state["slots_done"]


def test_link_amazon_short_links_without_names():
    text = "https://link.amazon/B07MkvQDq\nhttps://link.amazon/B08V9H7PO\nhttps://link.amazon/B0973BHPv | Echo Dot | Electronics"
    deals, problems = manual.parse_manual_lines([text], ["Electronics", "Home"], None, limit=9)
    assert problems == []
    assert [d["url"] for d in deals] == ["https://link.amazon/B07MkvQDq", "https://link.amazon/B08V9H7PO",
                                         "https://link.amazon/B0973BHPv"]
    assert deals[0]["title"] == manual.DEFAULT_TITLE and deals[0]["category"] == "Deal"
    assert deals[2]["title"] == "Echo Dot" and deals[2]["category"] == "Electronics"


def test_failed_publish_keeps_deal_in_queue(cfg, state, monkeypatch):
    monkeypatch.setattr(cli, "image_ready", lambda url: True)
    deal = {"asin": "m1", "source": "manual", "title": "X", "url": "https://amzn.to/x", "category": "Home",
            "image_url": "https://x/cards/m1.jpg", "found_at": NOW.isoformat()}
    state["queue"] = [deal]

    class BrokenIG(FakeInstagram):
        def publish_image(self, url, caption):
            raise RuntimeError("Unsupported post request")
    with pytest.raises(RuntimeError):
        cli.cmd_publish(cfg, state, None, BrokenIG(), NOW, log=lambda *_: None)
    assert state["queue"] == [deal]


def test_share_text_names():
    text = """### Your deals

Check out this deal on Amazon
Ninja AF101 Air Fryer that Crisps, Roasts, Reheats, 4 Quart, Grey
https://a.co/d/abc1234

Amazon.com: Apple AirPods Pro 2 Wireless Earbuds : Electronics https://a.co/d/def5678
- https://link.amazon/B0973BHPv | Echo Dot | Electronics
https://link.amazon/B07MkvQDq
"""
    deals, problems = manual.parse_manual_lines([text], ["Electronics", "Home"], None, limit=9)
    assert problems == []
    assert [d["title"] for d in deals] == [
        "Ninja AF101 Air Fryer that Crisps, Roasts, Reheats, 4 Quart, Grey",
        "Apple AirPods Pro 2 Wireless Earbuds",
        "Echo Dot",
        manual.DEFAULT_TITLE,
    ]
    assert deals[2]["category"] == "Electronics"


def test_ai_illustration_card(cfg, state, tmp_path, monkeypatch):
    from PIL import Image
    from dealbot import illustrate
    monkeypatch.setattr(manual.make_card, "__defaults__", (tmp_path,))
    monkeypatch.setattr(manual.make_photo_card, "__defaults__", (tmp_path,))
    monkeypatch.setattr(manual, "PHOTOS_DIR", tmp_path / "photos")
    monkeypatch.setattr(illustrate, "configured", lambda: True)
    prompts = []

    def fake_generate(title, category):
        prompts.append(illustrate.build_prompt(title, category))
        if "Broken" in title:
            raise illustrate.IllustrationError("quota")
        return Image.new("RGB", (1024, 1024), (200, 120, 80))
    monkeypatch.setattr(illustrate, "generate", fake_generate)
    gh = FakeGitHub()
    cli.cmd_find_manual(cfg, state, gh, NOW, log=lambda *_: None)
    gh.issues[1]["body"] += "\nhttps://amzn.to/A | Ninja Air Fryer | Home\nhttps://amzn.to/B | Broken Thing | Home\n"
    gh.issues[1].update(state="closed", state_reason="completed")
    cli.cmd_approve(cfg, state, gh, 1, NOW, log=lambda *_: None)
    assert len(state["queue"]) == 2 and len(list(tmp_path.glob("*.jpg"))) == 2
    assert "no text" in prompts[0].lower() and "A air fryer." in prompts[0] and "Ninja" not in prompts[0]
    assert "Illustration failed" in gh.comments[-1][1]
    with Image.open(tmp_path / f"{state['queue'][0]['asin']}.jpg") as im:
        assert im.size == (1080, 1350) and im.getpixel((300, 400))[0] > 150  # photo fills the frame


def test_cloudflare_request(monkeypatch):
    import base64, io
    from PIL import Image
    from dealbot import illustrate
    buf = io.BytesIO(); Image.new("RGB", (8, 8)).save(buf, "JPEG")
    calls = []

    class Resp:
        status_code = 200
        text = ""
        def json(self):
            return {"success": True, "result": {"image": base64.b64encode(buf.getvalue()).decode()}}

    class S:
        def post(self, url, headers=None, json=None, timeout=None):
            calls.append((url, headers, json)); return Resp()
    monkeypatch.setenv("CLOUDFLARE_ACCOUNT_ID", "acct")
    monkeypatch.setenv("CLOUDFLARE_API_TOKEN", "tok")
    img = illustrate.generate("Air Fryer", "Home", session=S())
    assert img.size == (8, 8)
    url, headers, body = calls[0]
    assert url.endswith("/accounts/acct/ai/run/@cf/black-forest-labs/flux-1-schnell")
    assert headers["Authorization"] == "Bearer tok" and body["steps"] == 6
    # product type known, so a vision check ran after the image
    assert calls[1][0].endswith("/ai/run/@cf/meta/llama-4-scout-17b-16e-instruct") and "air fryer" in str(calls[1][2]["messages"])


def test_product_type_from_titles():
    from dealbot import illustrate as il
    assert il.product_type("JBL Tune 730BT (2026): Wireless Over-Ear Headphones, Bluetooth 5.3") == "wireless over-ear headphones"
    assert "alarm clock" in il.product_type("Amazon Echo Spot, Smart alarm clock, Designed for sleep")
    assert "smart display" in il.product_type("Amazon Echo Show 8 Vibrant HD 8.7 display Graphite Amazon")
    assert il.product_type("Euphro 10.1'' Digital Picture Frame with 32GB Storage") == "digital picture frame"
    assert il.product_type("JBL Clip Ultra Portable Waterproof Integrated") .find("speaker") >= 0
    p = il.build_prompt("JBL Tune 730BT (2026): Wireless Over-Ear Headphones", "Electronics")
    assert "over-ear headphones" in p and "JBL" not in p


def test_redraws_when_product_missing(monkeypatch):
    import base64, io
    from PIL import Image
    from dealbot import illustrate
    buf = io.BytesIO(); Image.new("RGB", (8, 8)).save(buf, "JPEG")
    answers = iter(["No", "No", "Yes"]); seeds = []

    class Resp:
        status_code = 200; text = ""
        def __init__(self, b): self.b = b
        def json(self): return {"success": True, "result": self.b}

    class S:
        def post(self, url, headers=None, json=None, timeout=None):
            if "scout" in url:
                return Resp({"description": next(answers)})
            seeds.append(json["prompt"]); assert set(json) == {"prompt", "steps"}; return Resp({"image": base64.b64encode(buf.getvalue()).decode()})
    monkeypatch.setenv("CLOUDFLARE_ACCOUNT_ID", "a"); monkeypatch.setenv("CLOUDFLARE_API_TOKEN", "t")
    illustrate.generate("Wireless Headphones", "Electronics", session=S())
    assert len(seeds) == 3 and len(set(seeds)) == 3
    answers2 = iter(["no"] * 3)
    S.post_orig = S.post
    answers = answers2
    with pytest.raises(illustrate.IllustrationError):
        illustrate.generate("Wireless Headphones", "Electronics", session=S())


def test_name_from_full_amazon_url():
    text = ("https://www.amazon.com/JBL-Clip-Ultra-Portable-Waterproof-Integrated/dp/B0CTNX1VK2?pd_rd_w=QhZ73\n\n"
            "https://www.amazon.com/Amazon-Echo-Show-8-Vibrant-HD-8.7-display-Graphite-Amazon/dp/B0DC8ZMR1P?th=1&tag=rretsof21-20\n"
            "https://www.amazon.com/dp/B0CCT4LY39?tag=rretsof21-20")
    deals, problems = manual.parse_manual_lines([text], ["Electronics", "Home"], "rretsof21-20", limit=9)
    assert problems == []
    assert [d["title"] for d in deals] == ["JBL Clip Ultra Portable Waterproof Integrated",
                                           "Amazon Echo Show 8 Vibrant HD 8.7 display Graphite Amazon",
                                           manual.DEFAULT_TITLE]
    assert "tag=rretsof21-20" in deals[0]["url"]


def test_description_and_discount(cfg):
    text = ("https://amzn.to/abc | Ninja 4-Quart Air Fryer, crisps with little oil | 35% | Home\n"
            "https://amzn.to/def | 40% off | Electronics | JBL Clip 5 speaker\n"
            "https://amzn.to/ghi | Lamp | 150%\n")
    deals, problems = manual.parse_manual_lines([text], ["Electronics", "Home"], None, limit=9)
    assert [(d["title"], d.get("percent_off"), d["category"]) for d in deals] == [
        ("Ninja 4-Quart Air Fryer, crisps with little oil", 35, "Home"),
        ("JBL Clip 5 speaker", 40, "Electronics"),
        ("Lamp", None, "Deal"),
    ]
    assert "150%" in problems[0]
    cap = build_manual_caption(deals[0], ["#deals"], NOW, cfg.timezone)
    assert cap.startswith("#ad 35% off: Ninja 4-Quart Air Fryer") and "as of Dec 9, 2026 9:10 AM CST" in cap and "$" not in cap


def test_morning_guard_handles_daylight_saving(cfg, state):
    from datetime import datetime as dt, timezone as tzu
    winter_12, winter_13 = dt(2026, 12, 10, 12, tzinfo=tzu.utc), dt(2026, 12, 10, 13, tzinfo=tzu.utc)
    summer_12, summer_13 = dt(2026, 7, 10, 12, tzinfo=tzu.utc), dt(2026, 7, 10, 13, tzinfo=tzu.utc)
    assert not cli.morning_due(cfg, state, winter_12)  # 6 AM CST
    assert cli.morning_due(cfg, state, winter_13)       # 7 AM CST
    assert cli.morning_due(cfg, state, summer_12)       # 7 AM CDT
    state["pending"] = {"issue_number": 1, "created_at": summer_12.isoformat(), "manual": True}
    assert not cli.morning_due(cfg, state, summer_13)   # 8 AM CDT, already opened today


def test_already_posted_deal_is_not_reposted(cfg, state, monkeypatch):
    monkeypatch.setattr(cli, "image_ready", lambda url: True)
    deal = {"asin": "mabc", "title": "Frame", "category": "Home", "source": "manual",
            "url": "https://amzn.to/x", "image_url": "https://x/y.jpg", "found_at": NOW.isoformat()}
    state["queue"] = [dict(deal), dict(deal, asin="mdef", title="Spot")]
    state["posted"] = [dict(deal, posted_at=NOW.isoformat())]
    ig = FakeInstagram()
    rec = cli.cmd_publish(cfg, state, None, ig, NOW, log=lambda *_: None, force=True)
    assert rec["title"] == "Spot" and len(ig.posts) == 1 and state["queue"] == []


def test_deal_numbers_card_caption_site(cfg, state, tmp_path, monkeypatch):
    monkeypatch.setattr(manual, "CARDS_DIR", tmp_path)
    monkeypatch.setattr(manual.make_card, "__defaults__", (tmp_path,))
    monkeypatch.setattr(cli, "image_ready", lambda url: True)
    state["posted"] = [{"asin": "old", "title": "x", "posted_at": NOW.isoformat()}] * 4
    gh = FakeGitHub()
    cli.cmd_find_manual(cfg, state, gh, NOW, log=lambda *_: None)
    gh.issues[1]["body"] += "\nhttps://amzn.to/A1 | Ninja Air Fryer | 35% | Home\nhttps://amzn.to/B2 | Lamp | Home\n"
    gh.issues[1].update(state="closed", state_reason="completed")
    cli.cmd_approve(cfg, state, gh, 1, NOW, log=lambda *_: None)
    assert [d["deal_no"] for d in state["queue"]] == [5, 6]
    state["posted"] = []
    ig = FakeInstagram()
    rec = cli.cmd_publish(cfg, state, None, ig, NOW, log=lambda *_: None, force=True)
    assert "Link in bio, deal #5" in rec["caption"] and rec["caption"].startswith("#ad 35% off: Ninja Air Fryer")
    page = tmp_path / "index.html"
    build_site(state, NOW, cfg.timezone, page)
    assert "Deal #5" in page.read_text()


def test_reel_slot_posts_a_reel(cfg, state, tmp_path, monkeypatch):
    from PIL import Image
    from dealbot import reel
    monkeypatch.setattr(reel, "SECONDS", 1)
    monkeypatch.setattr(manual, "PHOTOS_DIR", tmp_path)
    monkeypatch.setattr(cli, "image_ready", lambda url: True)
    deal = {"asin": "mreel", "title": "Wireless Headphones", "category": "Electronics", "source": "manual",
            "percent_off": 40, "deal_no": 9, "url": "https://amzn.to/x", "image_url": "https://x/y.jpg",
            "found_at": NOW.isoformat()}
    manual.save_photo(deal, Image.new("RGB", (512, 512), (90, 120, 150)))
    state["queue"] = [deal]
    ig = FakeInstagram()
    rec = cli.cmd_publish(cfg, state, None, ig, NOW, log=lambda *_: None, force=True, reel=True)
    assert rec["media_type"] == "REELS" and ig.reels and not ig.posts and ig.reels[0][0] > 1000
    assert cfg.reel_slot == "13:00"


def test_reel_failure_falls_back_to_image(cfg, state, monkeypatch):
    monkeypatch.setattr(cli, "image_ready", lambda url: True)
    deal = {"asin": "mx", "title": "Lamp", "category": "Home", "source": "manual", "url": "u",
            "image_url": "https://x/y.jpg", "found_at": NOW.isoformat()}
    state["queue"] = [deal]
    ig = FakeInstagram()
    def boom(path, caption):
        raise RuntimeError("upload failed")
    ig.publish_reel = boom
    rec = cli.cmd_publish(cfg, state, None, ig, NOW, log=lambda *_: None, force=True, reel=True)
    assert rec["media_type"] == "IMAGE" and len(ig.posts) == 1


def test_caption_keyword_for_long_amazon_titles():
    from dealbot.captions import build_manual_caption as b
    cap = b({"title": "JBL Tune 730BT (2026): Wireless Over-Ear Headphones, Bluetooth 5.3, 76H Battery Life", "percent_off": 40}, [])
    assert cap.startswith("#ad 40% off: Wireless over-ear headphones")
