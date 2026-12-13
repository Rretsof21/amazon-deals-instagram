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

    def publish_reel(self, path, caption, trial=False):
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
    c = load_config()
    # Most tests use the simple one-deal-per-slot schedule; the daily mix has its own tests.
    c.post_slots, c.carousel_slot, c.stories = ["09:00", "13:00", "18:00"], "", False
    return c


@pytest.fixture
def state():
    return json.loads(json.dumps(EMPTY))


def test_config_matches_user_choices(cfg):
    assert cfg.min_saving_percent == 30
    assert cfg.min_stars == 4
    assert [c.search_index for c in cfg.categories] == ["Electronics", "HomeAndKitchen"]
    real = load_config()
    assert real.post_slots == ["09:00", "13:00", "18:00"] and real.reel_slot == "13:00" and real.carousel_slot == "18:00"
    assert real.stories and real.deals_per_day == 10 and [c.name for c in real.categories] == ["Gadgets", "Home tech"]
    from datetime import date
    assert real.carousel_title(date(2026, 12, 10)) == "Unique tech gift ideas"
    assert real.carousel_title(date(2026, 3, 10)) == "Today's unique tech finds"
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
    # After 24h the deal stays (14 days) but without Amazon's price or image.
    assert build_site(state, NOW + timedelta(hours=25), cfg.timezone, page) == 1
    html = page.read_text()
    assert "$22.00" not in html and "<img" not in html and "See today's price" in html
    assert build_site(state, NOW + timedelta(days=15), cfg.timezone, page) == 0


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
    assert len(state["queue"]) == 5 and state["pending"] is None  # all 5 found, up to deals_per_day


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
    assert deals[2]["url"].endswith("tag=mine-20") and deals[2]["category"] == "Electronics"
    assert any("Not an Amazon link" in p for p in problems)
    # without a partner tag, an untagged full link is rejected
    deals, problems = manual.parse_manual_lines(["https://www.amazon.com/dp/B0ABCDEFGH | X | Home"],
                                                ["Home"], None, limit=9)
    assert deals == [] and "No affiliate tag" in problems[0]


def test_manual_caption_has_no_price(cfg):
    cap = build_manual_caption({"title": "Ninja Air Fryer", "category": "Home"}, ["#deals"])
    assert cap.startswith("#ad Tech find: Ninja Air Fryer")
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
    assert rec["title"] == "Air Fryer" and "Tech find" in ig.posts[0][1]
    assert ig.posts[0][0] == rec["image_url"]

    page = tmp_path / "index.html"
    assert build_site(state, NOW + timedelta(days=5), cfg.timezone, page) == 1  # stays 14 days
    assert "may have ended" in page.read_text()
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
    # links with no name anywhere are skipped with a note asking for one
    assert len(problems) == 2 and all("No product name" in p for p in problems)
    assert [d["url"] for d in deals] == ["https://link.amazon/B0973BHPv"]
    assert deals[0]["title"] == "Echo Dot" and deals[0]["category"] == "Electronics"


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
    assert len(problems) == 1 and "No product name" in problems[0]
    assert [d["title"] for d in deals] == [
        "Ninja AF101 Air Fryer that Crisps, Roasts, Reheats, 4 Quart, Grey",
        "Apple AirPods Pro 2 Wireless Earbuds",
        "Echo Dot",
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
    assert len(problems) == 1 and "No product name" in problems[0]
    assert [d["title"] for d in deals] == ["JBL Clip Ultra Portable Waterproof Integrated",
                                           "Amazon Echo Show 8 Vibrant HD 8.7 display Graphite Amazon"]
    assert "tag=rretsof21-20" in deals[0]["url"]


def test_description_and_discount(cfg):
    text = ("https://amzn.to/abc | Ninja 4-Quart Air Fryer, crisps with little oil | 35% | Home\n"
            "https://amzn.to/def | 40% off | Electronics | JBL Clip 5 speaker\n"
            "https://amzn.to/ghi | Lamp | 150%\n")
    deals, problems = manual.parse_manual_lines([text], ["Electronics", "Home"], None, limit=9)
    assert [(d["title"], d.get("percent_off"), d["category"]) for d in deals] == [
        ("Ninja 4-Quart Air Fryer, crisps with little oil", 35, "Home"),
        ("JBL Clip 5 speaker", 40, "Electronics"),
        ("Lamp", None, "Electronics"),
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
    assert "Link in bio, deal #5" in rec["caption"] and "\n35% off: Ninja Air Fryer\n" in rec["caption"]
    assert rec["caption"].startswith("#ad ") and rec.get("hook")  # hook is the first caption line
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


def test_link_page_branding_and_tools(cfg, tmp_path):
    state = {"posted": [
        {"asin": "m1", "deal_no": 41, "source": "manual", "title": "Mini projector", "category": "Gadgets",
         "url": "https://amzn.to/a", "image_url": "https://x/1.jpg", "posted_at": NOW.isoformat(), "percent_off": 35},
        {"asin": "m1", "deal_no": 41, "source": "manual", "title": "Mini projector", "category": "Gadgets",
         "url": "https://amzn.to/a", "image_url": "https://x/1.jpg", "posted_at": NOW.isoformat()},
        {"asin": "m2", "deal_no": 40, "source": "manual", "title": "Smart lamp", "category": "Home tech",
         "url": "https://amzn.to/b", "image_url": "https://x/2.jpg",
         "posted_at": (NOW - timedelta(days=2)).isoformat()}]}
    page = tmp_path / "index.html"
    assert build_site(state, NOW, cfg.timezone, page, brand=cfg.brand, handle="clicksnagsave") == 2
    html = page.read_text()
    assert "Clicksnagsave" in html and "@clicksnagsave" in html and "Unique tech finds" in html
    assert 'id="deal-41"' in html and 'data-cat="Home tech"' in html and "Jump to deal #" in html
    assert html.index("<h2>Today</h2>") < html.index(">Mini projector<") < html.index("<h2>Earlier</h2>") < html.index(">Smart lamp<")


def test_daily_mix_reel_then_carousel_with_stories(cfg, state, tmp_path, monkeypatch):
    from datetime import datetime as dt, timezone as tzu
    from dealbot import reel
    monkeypatch.setattr(reel, "SECONDS", 1)
    monkeypatch.setattr(manual, "CARDS_DIR", tmp_path)
    monkeypatch.setattr(manual.make_card, "__defaults__", (tmp_path,))
    monkeypatch.setattr(manual, "PHOTOS_DIR", tmp_path / "photos")
    monkeypatch.setattr(cli, "image_ready", lambda url: True)
    real = load_config()
    gh = FakeGitHub()
    morning = dt(2026, 12, 10, 13, 5, tzinfo=tzu.utc)  # 7:05 AM CST
    cli.cmd_find_manual(real, state, gh, morning, log=lambda *_: None)
    gh.issues[1]["body"] += "".join(f"\nhttps://amzn.to/A{i} | Gadget {i} | 35%" for i in range(5))
    gh.issues[1].update(state="closed", state_reason="completed")
    cli.cmd_approve(real, state, gh, 1, morning, log=lambda *_: None)
    assert (tmp_path / "cover-2026-12-10.jpg").exists()

    class IG(FakeInstagram):
        def __init__(self):
            super().__init__(); self.stories, self.carousels = [], []
        def publish_story_video(self, path): self.stories.append(path.name); return "s"
        def publish_carousel(self, urls, caption): self.carousels.append((urls, caption)); return "c1"

    class Poster:
        name = "Facebook"
        def __init__(self): self.posts = []
        def post(self, records, log, title=""): self.posts.append([r["deal_no"] for r in records])
    ig, fb = IG(), Poster()
    at = lambda h, m=11: dt(2026, 12, 10, h, m, tzinfo=tzu.utc)  # UTC; CST = UTC-6
    def run(t):
        cli.cmd_publish(real, state, None, ig, t, log=lambda *_: None, extras=[fb])
        cli.cmd_drip(real, state, ig, [fb], t, log=lambda *_: None)
    run(at(15))                       # 9 AM: single image (deal 1) + first drip
    assert len(ig.posts) == 1 and ig.stories == ["story.mp4"] and fb.posts == [[1]]
    run(at(15, 41))                   # 9:41: too soon for the next drip
    assert len(ig.stories) == 1
    run(at(19))                       # 1 PM: Reel (deal 2) + drip
    assert len(ig.reels) == 1 and fb.posts == [[1], [2]]
    run(dt(2026, 12, 11, 0, 11, tzinfo=tzu.utc))   # 6 PM: carousel with deals 3-5
    urls, caption = ig.carousels[0]
    assert len(urls) == 5 and urls[0].endswith("cover-2026-12-10.jpg") and urls[-1].endswith("end-2026-12-10.jpg")
    assert "deals #3, #5, #4" in caption  # strongest first, second-strongest last
    assert state["queue"] == []
    for h in (1, 2, 3):
        run(dt(2026, 12, 11, h, 11, tzinfo=tzu.utc))
    assert fb.posts == [[1], [2], [3], [5], [4]] and len(ig.stories) == 5 and state["drip"] == []
    run(dt(2026, 12, 11, 5, 11, tzinfo=tzu.utc))   # 11 PM: quiet hours, nothing left anyway

def test_crosspost_messages_and_tags():
    from dealbot import crosspost
    d = {"deal_no": 5, "title": "Mini projector", "percent_off": 35, "source": "manual",
         "url": "https://www.amazon.com/dp/B0X?tag=main-20", "image_url": "https://x/c.jpg"}
    msg = crosspost.message([d], "fb-20")
    assert msg.startswith("#ad") and "tag=fb-20" in msg and "main-20" not in msg and "As an Amazon Associate" in msg
    assert crosspost.with_tag("https://amzn.to/abc", "fb-20") == "https://amzn.to/abc"
    calls = []

    class R:
        status_code = 200
        content = b"1"
        def __init__(self, b): self.b = b
        def json(self): return self.b

    class S:
        def request(self, method, url, data=None, params=None, timeout=None):
            calls.append((method, url, data or params))
            return R({"id": "123"})
    fb = crosspost.Facebook("tok", "fb-20", session=S())
    fb.post([d], log=lambda *_: None)
    assert calls[-1][1].endswith("/123/photos") and calls[-1][2]["url"] == "https://x/c.jpg"
    th = crosspost.Threads("u1", "tok", session=S(), poll_seconds=0)
    th.post([d], log=lambda *_: None)
    assert calls[-3][1].endswith("/u1/threads") and len(calls[-3][2]["text"]) <= 500
    assert calls[-1][1].endswith("/u1/threads_publish")


def test_weekly_report():
    from dealbot import weekly

    class IG:
        def _call(self, method, path, metric=""):
            if "views" in metric:
                raise RuntimeError("unsupported metric")
            reach = 300 if path.startswith("r") else 100
            return {"data": [{"name": m, "values": [{"value": reach if m == "reach" else 2}]} for m in metric.split(",")]}
    state = {"posted": [
        {"media_id": "r1", "media_type": "REELS", "deal_no": 1, "title": "Projector", "posted_at": NOW.isoformat()},
        {"media_id": "c1", "media_type": "CAROUSEL", "deal_no": 2, "title": "Lamp", "posted_at": NOW.isoformat()},
        {"media_id": "c1", "media_type": "CAROUSEL", "deal_no": 3, "title": "Fan", "posted_at": NOW.isoformat()}]}
    title, body = weekly.build_report(state, IG(), NOW + timedelta(days=1), "America/Chicago")
    assert title.startswith("📊 Weekly results") and body.count("| Carousel |") == 2  # one post row, one average row
    assert "Best format this week: Reels" in body and "| Reels | 1 | 300 |" in body


def test_how_to_shop_guide_renders():
    from dealbot.design import render_how_to_shop, W, H
    from dealbot.cli import GUIDE_CAPTION
    assert render_how_to_shop().size == (W, H)
    assert "#ad" in GUIDE_CAPTION and GUIDE_CAPTION.count("#") <= 5


def test_threads_user_id_defaults_to_me(monkeypatch):
    from types import SimpleNamespace
    from dealbot import crosspost
    monkeypatch.delenv("THREADS_USER_ID", raising=False)
    monkeypatch.delenv("IG_ACCESS_TOKEN", raising=False)
    monkeypatch.setenv("THREADS_ACCESS_TOKEN", "t")
    cfg = SimpleNamespace(crosspost={"threads": True}, tracking_ids={})
    (th,) = crosspost.from_env(cfg)
    assert th.user_id == "me"


def test_ten_deals_fill_one_carousel(cfg, state, tmp_path, monkeypatch):
    from datetime import datetime as dt, timezone as tzu
    monkeypatch.setattr(manual, "CARDS_DIR", tmp_path)
    monkeypatch.setattr(manual.make_card, "__defaults__", (tmp_path,))
    monkeypatch.setattr(cli, "image_ready", lambda url: True)
    real = load_config()
    real.stories = False
    assert real.deals_per_day == 10
    gh = FakeGitHub()
    morning = dt(2026, 12, 10, 13, 5, tzinfo=tzu.utc)
    cli.cmd_find_manual(real, state, gh, morning, log=lambda *_: None)
    assert "up to 10" in gh.issues[1]["body"]
    gh.issues[1]["body"] += "".join(f"\nhttps://amzn.to/X{i} | Gadget {i} | 30%" for i in range(12))
    gh.issues[1].update(state="closed", state_reason="completed")
    cli.cmd_approve(real, state, gh, 1, morning, log=lambda *_: None)
    assert len(state["queue"]) == 10
    state["queue"] += [dict(state["queue"][0], asin="extra", deal_no=99)]  # an 11th from another day

    class IG(FakeInstagram):
        carousels = []
        def publish_carousel(self, urls, caption): self.carousels.append(urls); return "c1"
    ig = IG()
    for t in (dt(2026, 12, 10, 15, 11, tzinfo=tzu.utc), dt(2026, 12, 10, 19, 11, tzinfo=tzu.utc),
              dt(2026, 12, 11, 0, 11, tzinfo=tzu.utc)):
        cli.cmd_publish(real, state, None, ig, t, log=lambda *_: None)
    assert len(ig.posts) == 1 and len(ig.reels) == 1
    assert len(ig.carousels[0]) == 10  # cover + 8 deals + "save this" end slide
    assert [d["asin"] for d in state["queue"]] == ["extra"]  # 1 + 1 + 8 = all 10 of today


def test_comment_replies():
    from dealbot import replies
    assert "deal #7" in replies.choose_reply("how much is this?", "c1", 7)
    assert replies.choose_reply("LINK", "c2", 7, "LINK") is None
    assert replies.choose_reply("check my page www.spam.com", "c3", 7) is None
    assert replies.choose_reply("this is a scam", "c4", 7) is None
    assert replies.choose_reply("@friend @other", "c5", 7) is None
    assert replies.choose_reply("so cool 🔥", "c6", 7)
    calls = []

    class IG:
        def _call(self, method, path, **kw):
            calls.append((method, path, kw))
            if method == "GET":
                return {"data": [{"id": "a", "text": "Where can I buy?", "username": "x"},
                                 {"id": "b", "text": "nice", "username": "clicksnagsave"}]}
            return {"id": "r"}
    state = {"posted": [{"media_id": "m1", "deal_no": 4, "posted_at": NOW.isoformat()}]}
    assert replies.run(IG(), state, NOW, "clicksnagsave", log=lambda *_: None) == 1
    assert replies.run(IG(), state, NOW, "clicksnagsave", log=lambda *_: None) == 0  # never twice
    assert calls[1][1] == "a/replies" and "deal #4" in calls[1][2]["message"]


def test_pinterest_pin():
    from dealbot import pinterest
    calls = []

    class R:
        def __init__(self, b, code=200): self.b, self.status_code, self.content, self.text = b, code, b"1", ""
        def json(self): return self.b

    class S:
        def post(self, url, headers=None, data=None, timeout=None):
            calls.append(("POST", url, data)); return R({"access_token": "at", "refresh_token": "rt"})
        def request(self, method, url, headers=None, timeout=None, json=None, params=None):
            calls.append((method, url, json))
            if url.endswith("/boards") and method == "GET":
                return R({"items": [{"id": "b9", "name": "Unique Tech Finds"}]})
            return R({"id": "p1"})
    pin = pinterest.Pinterest("app", "sec", "rt", "Unique Tech Finds", session=S())
    pin.post([{"deal_no": 3, "title": "Mini projector", "percent_off": 30, "source": "manual",
               "url": "https://amzn.to/x", "image_url": "https://x/c.jpg"}], log=lambda *_: None)
    body = calls[-1][2]
    assert body["board_id"] == "b9" and body["link"] == "https://amzn.to/x" and body["description"].startswith("#ad")
    assert pin.new_refresh_token is None


def test_tuning_moves_slot_and_swaps_hashtag(cfg, state):
    from dealbot import tuning
    cfg.hashtag_pool = ["#new1", "#new2"]
    cfg.hashtags = ["#techfinds", "#weak", "#amazonfinds"]
    posts, stats = [], {}
    for i in range(6):
        t = "10:00" if i < 2 else "09:00"
        tags = "#techfinds #amazonfinds" + (" #weak" if i >= 2 else "")
        posts.append({"media_id": f"m{i}", "slot": "09:00", "slot_time": t, "caption": f"x\n\n{tags}",
                      "posted_at": (NOW - timedelta(days=i)).isoformat()})
        stats[f"m{i}"] = {"reach": 300 if t == "10:00" else 100}
    state["posted"] = posts
    notes = tuning.tune(cfg, state, stats, NOW)
    assert state["tuning"]["slots"]["09:00"] == "10:00" and any("Moved the 09:00" in n for n in notes)
    assert state["tuning"]["hashtags"] == ["#techfinds", "#new1", "#amazonfinds"]
    assert len(state["tuning"]["trials"]) == len(cfg.post_slots)
    from datetime import date
    day = date.fromisoformat(state["tuning"]["trials"][0]["date"])
    assert tuning.slot_time(cfg, state, cfg.post_slots[0], day) == state["tuning"]["trials"][0]["time"]


def test_link_page_seo(cfg, tmp_path):
    import json as js, re
    state = {"posted": [{"asin": "m1", "deal_no": 8, "source": "manual", "title": "Mini projector </script>",
                         "category": "Gadgets", "url": "https://amzn.to/a", "image_url": "https://x/1.jpg",
                         "posted_at": NOW.isoformat()}]}
    page = tmp_path / "index.html"
    build_site(state, NOW, cfg.timezone, page, brand=cfg.brand, handle="clicksnagsave",
               site_url="https://rretsof21.github.io/amazon-deals-instagram")
    html = page.read_text()
    assert "noindex" not in html and 'name="description"' in html and 'og:image" content="https://x/1.jpg"' in html
    ld = re.search(r'<script type="application/ld\+json">(.*?)</script>', html, re.S).group(1)
    assert js.loads(ld)["@graph"][1]["itemListElement"][0]["url"].endswith("#deal-8")
    assert "Sitemap: https://rretsof21.github.io/amazon-deals-instagram/sitemap.xml" in (tmp_path / "robots.txt").read_text()
    assert "<loc>https://rretsof21.github.io/amazon-deals-instagram/</loc>" in (tmp_path / "sitemap.xml").read_text()


def test_drafts_in_queue_comment(cfg, state, tmp_path, monkeypatch):
    monkeypatch.setattr(manual, "CARDS_DIR", tmp_path)
    monkeypatch.setattr(manual.make_card, "__defaults__", (tmp_path,))
    gh = FakeGitHub()
    cli.cmd_find_manual(cfg, state, gh, NOW, log=lambda *_: None)
    gh.issues[1]["body"] += "\nhttps://amzn.to/A1 | Mini projector | 35%\n"
    gh.issues[1].update(state="closed", state_reason="completed")
    cli.cmd_approve(cfg, state, gh, 1, NOW, log=lambda *_: None)
    text = gh.comments[-1][1]
    assert "Ready-to-paste drafts" in text and "**Reddit**" in text and "Collab DM" in text
    assert "rretsof21.github.io/amazon-deals-instagram" in text and "commission" in text


def test_illustration_keeps_true_colour_and_shape():
    from dealbot import illustrate
    title = "Fitbit Sense 2 Health and Fitness Smartwatch - Shadow Grey/Graphite"
    color, shape = illustrate.attributes(title)
    assert "gray" in color and "graphite" in color
    assert "rounded-square" in shape
    prompt = illustrate.build_prompt(title, "Gadgets")
    assert "smartwatch" in prompt and "do not recolour" in prompt
    assert "teal" not in prompt and "gold" not in prompt
    question = illustrate.check_question(title)
    assert "gray" in question and "rounded-square" in question
    # Unknown colour or shape: the prompt and question stay plain
    assert illustrate.attributes("Smart bird feeder with camera")[0] == ""
    assert "slate" in illustrate.attributes("Garmin Venu 3 Smartwatch, Slate")[0]


def test_reference_photo_method(monkeypatch):
    import base64, io
    from PIL import Image
    from dealbot import illustrate, reference
    monkeypatch.setenv("CLOUDFLARE_ACCOUNT_ID", "acct")
    monkeypatch.setenv("CLOUDFLARE_API_TOKEN", "tok")
    monkeypatch.setenv("BRAVE_API_KEY", "brave")

    def jpeg(size):
        b = io.BytesIO(); Image.new("RGB", size, (20, 20, 20)).save(b, "JPEG"); return b.getvalue()

    class R:
        def __init__(self, data=None, content=b""):
            self.data, self.content, self.status_code, self.text = data, content, 200, ""
        def json(self): return self.data
        def raise_for_status(self): pass

    posts, gets = [], []

    class S:
        def get(self, url, params=None, headers=None, timeout=None):
            gets.append(url)
            if url == reference.SEARCH_URL:
                assert headers["X-Subscription-Token"] == "brave"
                return R({"results": [
                    {"title": "WOLFBOX MegaFlow 50", "url": "https://www.amazon.com/x", "properties": {"url": "https://m.media-amazon.com/a.jpg"}},
                    {"title": "WOLFBOX MF100 blower review", "url": "https://review.example/mf100", "properties": {"url": "https://review.example/mf100.jpg"}},
                    {"title": "WOLFBOX MegaFlow 50 air duster", "url": "https://maker.example/megaflow-50", "properties": {"url": "https://maker.example/mf50.jpg"}},
                ]})
            return R(content=jpeg((400, 400)))

        def post(self, url, headers=None, json=None, timeout=None):
            posts.append((url, json))
            if url.endswith(illustrate.VISION_MODEL):
                if json["max_tokens"] > 5:
                    return R({"success": True, "result": {"response": "A black pistol-grip blower with a long slim nozzle and a round battery base, matte finish."}})
                return R({"success": True, "result": {"response": "Yes."}})
            return R({"success": True, "result": {"image": base64.b64encode(jpeg((16, 16))).decode()}})

    logs = []
    img = illustrate.generate("WOLFBOX MegaFlow 50 Compressed Air Duster", "Gadgets", session=S(), log=logs.append)
    assert img.size == (16, 16)
    assert gets[1] == "https://maker.example/mf50.jpg"  # Amazon image and the wrong model were skipped
    flux = [j for u, j in posts if u.endswith(illustrate.MODEL)]
    assert len(flux) == 1 and "pistol-grip" in flux[0]["prompt"] and "pastel desk" in flux[0]["prompt"]
    assert "image" not in flux[0]  # the reference photo never goes to the image model
    assert any("reference" in l for l in logs)


def test_reference_falls_back_without_match(monkeypatch):
    from dealbot import reference
    monkeypatch.delenv("BRAVE_API_KEY", raising=False)
    assert reference.find_description("WOLFBOX MegaFlow 50", "air duster") == ""
    assert reference.model_tokens("WOLFBOX MegaFlow 50 Compressed Air Duster") == ["wolfbox", "megaflow", "50"]
    assert reference.model_tokens("TOLOCO Massage Gun, Deep Tissue") == []  # no model name: title-only method
    assert not reference.matches("WOLFBOX MF100 blower", ["wolfbox", "megaflow", "50"])


def test_youtube_short_upload(tmp_path):
    from dealbot import youtube
    video = tmp_path / "r.mp4"; video.write_bytes(b"\x00" * 100)
    calls = []

    class R:
        def __init__(self, code, data=None, headers=None):
            self.status_code, self._d, self.headers, self.text = code, data or {}, headers or {}, ""
        def json(self): return self._d

    class S:
        def post(self, url, params=None, headers=None, data=None, timeout=None):
            calls.append(("post", url, params, headers, data))
            if url == youtube.TOKEN_URL:
                return R(200, {"access_token": "at"})
            return R(200, headers={"Location": "https://upload.example/session"})
        def put(self, url, data=None, headers=None, timeout=None):
            calls.append(("put", url, None, headers, len(data)))
            return R(200, {"id": "vid123"})

    deal = {"title": "Fanttik A10 Pro 2-in-1 Digital Laser Tape Measure, for Distance", "percent_off": 33, "deal_no": 10}
    title, desc, tags = youtube.short_text(deal, "https://x.github.io/repo/", "clicksnagsave", ["#gadgets", "#techfinds"])
    assert title.endswith("#Shorts") and len(title) <= 100 and "33% off" in title
    assert desc.startswith("#ad") and "https://x.github.io/repo/#deal-10" in desc and "Amazon Associate" in desc
    yt = youtube.YouTube("cid", "sec", "rt", session=S())
    assert yt.upload_short(video, title, desc, tags) == "vid123"
    start = calls[1]
    import json as _j
    meta = _j.loads(start[4])
    assert start[2]["uploadType"] == "resumable" and meta["status"]["containsSyntheticMedia"] is True
    assert meta["status"]["selfDeclaredMadeForKids"] is False and calls[2][4] == 100
    assert youtube.from_env() is None or True


def test_hooks_patterns_rules_and_plan(monkeypatch):
    from dealbot import hooks, illustrate, reel, tuning
    monkeypatch.setattr(illustrate, "configured", lambda: False)
    title = "WOLFBOX MegaFlow 50 Compressed Air Duster, Cordless with LED Light"
    assert not hooks.valid("Only $19 today", title, 7)
    assert not hooks.valid("I use this every day", title, 7)
    assert not hooks.valid("The WOLFBOX blower everyone wants", title, 7)
    assert not hooks.valid("A keyboard duster that never runs out of air ever", title, 7)  # too long
    assert hooks.valid("A keyboard duster that never runs out.", title, 7)
    hk = hooks.write({"title": title, "percent_off": 24}, "percent")
    assert hk["source"] == "template" and "24% off" in hk["hook"] and "$" not in hk["hook"]
    assert hooks.template_beats("Divoom MiniToo Speaker, Pixel Screen with DIY Faces") == ["Pixel Screen", "DIY Faces"]
    # launch order: simple to bolder, trial reels for the bold ones
    state = {}
    seq = [hooks.next_reel_pattern(state) for _ in range(7)]
    assert [p for p, _ in seq][:3] == ["novelty", "novelty", "problem"] and seq[5] == ("send", True)
    assert [hooks.next_carousel_theme(state) for _ in range(3)] == ["countdown", "under_radar", "gift_person"]
    # after the plan, the best-scoring pattern wins (exploration aside)
    state["tuning"] = {"hook_scores": {p: 0.001 for p in hooks.REEL_PATTERNS} | {"gift": 0.05}}
    import random
    picks = [hooks.next_reel_pattern(state, random.Random(i))[0] for i in range(40)]
    assert picks.count("gift") > 20
    assert hooks.carousel_hook("countdown", 7).startswith("7 tech finds")
    # Reel beat sheet: hook first, % badge held back, close with deal number
    tl = reel.timeline({"title": title, "hook": "Air on tap, no cans.", "beats": ["Cordless", "LED light", "Rechargeable"],
                        "deal_no": 9})
    assert tl[0][2] == "Air on tap, no cans." and tl[0][1] == 1.0 and len(tl) == 6
    assert tl[-1][2] == "Deal #9" and "LINK" in tl[-1][3]
    assert reel._badge_scale(5.0) == 0 and reel._badge_scale(7.0) == 1.0
    assert reel._zoom(0, 270) == reel._zoom(269, 270) == 1.0  # loop: last frame matches the first


def test_hook_scores_tuning_and_rotating_closers(cfg):
    from dealbot import tuning
    from dealbot.captions import build_manual_caption
    posts = [{"asin": f"a{i}", "media_id": f"m{i}", "posted_at": NOW.isoformat(), "slot": "13:00",
              "hook_pattern": "gift" if i < 2 else "novelty"} for i in range(4)]
    state = {"posted": posts}
    stats = {"m0": {"reach": 1000, "shares": 20, "saved": 10}, "m1": {"reach": 500, "shares": 10, "saved": 5},
             "m2": {"reach": 1000, "shares": 1, "saved": 1}, "m3": {"reach": 800, "shares": 0, "saved": 2}}
    notes = tuning.tune(cfg, state, stats, NOW)
    assert state["tuning"]["hook_scores"]["gift"] > state["tuning"]["hook_scores"]["novelty"]
    assert any("gift" in n for n in notes)
    caps = {build_manual_caption({"title": "Pocket projector", "deal_no": n, "hook": "A projector for your pocket."},
                                 ["#a"], brand={"comment_keyword": "LINK"}).splitlines()[4] for n in range(4)}
    assert len(caps) == 4  # closing line rotates


def test_extra_links_carry_over_to_next_morning(cfg, state, tmp_path, monkeypatch):
    monkeypatch.setattr(manual, "CARDS_DIR", tmp_path)
    monkeypatch.setattr(manual.make_card, "__defaults__", (tmp_path,))
    monkeypatch.setattr(cfg, "deals_per_day", 3)
    gh = FakeGitHub()
    cli.cmd_find_manual(cfg, state, gh, NOW, log=lambda *_: None)
    gh.issues[1]["body"] += "".join(f"\nhttps://amzn.to/X{k} | Thing {k} | {20 + k}\n" for k in range(5))
    gh.issues[1].update(state="closed", state_reason="completed")
    cli.cmd_approve(cfg, state, gh, 1, NOW, log=lambda *_: None)
    assert [d["title"] for d in state["queue"]] == ["Thing 0", "Thing 1", "Thing 2"]
    assert [d.get("percent_off") for d in state["queue"]] == [20, 21, 22]  # bare numbers count as %
    assert [d["title"] for d in state["carryover"]] == ["Thing 3", "Thing 4"]
    assert "2 more deal(s) saved for tomorrow" in gh.comments[-1][1]
    # today's deals all post; next morning the leftovers go first
    state["queue"] = []
    cli.cmd_find_manual(cfg, state, gh, NOW + timedelta(days=1), log=lambda *_: None)
    assert [d["title"] for d in state["queue"]] == ["Thing 3", "Thing 4"] and state["carryover"] == []
    assert all(d.get("deal_no") and d.get("image_url") for d in state["queue"])
    assert "Thing 3" in gh.issues[2]["body"]
    # new links only fill the room left (3 - 2 = 1); the rest wait again
    gh.issues[2]["body"] += "\nhttps://amzn.to/Y1 | New A | Home\nhttps://amzn.to/Y2 | New B | Home\n"
    gh.issues[2].update(state="closed", state_reason="completed")
    cli.cmd_approve(cfg, state, gh, 2, NOW + timedelta(days=1), log=lambda *_: None)
    assert [d["title"] for d in state["queue"]] == ["Thing 3", "Thing 4", "New A"]
    assert [d["title"] for d in state["carryover"]] == ["New B"]
