"""Entry points used by the GitHub Actions workflows.

  python -m dealbot find               # morning: search Amazon, open approval issue (or auto-queue)
  python -m dealbot approve --issue N  # when an approval issue is closed
  python -m dealbot publish            # hourly: post the next queued deal if a time slot is due
  python -m dealbot site               # rebuild the link-in-bio page
"""
from __future__ import annotations

import argparse
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import requests

from . import deals as deals_mod
from . import illustrate, manual, tuning
from .amazon import CreatorsApi
from .captions import build_caption, build_carousel_caption, build_manual_caption
from .config import Config, load_config, require_env
from .github_issues import LABEL, GitHub, parse_checked, render_issue_body
from .instagram import Instagram
from .site import build_site
from .state import load_state, prune, save_state

QUEUE_MAX_AGE = timedelta(hours=24)
SLOT_GRACE = timedelta(hours=3)


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def amazon_from_env(cfg: Config) -> CreatorsApi:
    return CreatorsApi(
        credential_id=require_env("AMAZON_CREDENTIAL_ID"),
        credential_secret=require_env("AMAZON_CREDENTIAL_SECRET"),
        partner_tag=require_env("AMAZON_PARTNER_TAG"),
        marketplace=cfg.marketplace,
        version=os.environ.get("AMAZON_CREDENTIAL_VERSION", "").strip() or "3.1",
    )


def instagram_from_env() -> Instagram:
    return Instagram(require_env("IG_USER_ID"), require_env("IG_ACCESS_TOKEN"))


def slot_times(cfg: Config, now: datetime, state: dict | None = None) -> list[tuple[str, datetime]]:
    from . import tuning
    tz = ZoneInfo(cfg.timezone)
    local = now.astimezone(tz)
    out = []
    for slot in cfg.post_slots:
        h, m = (int(x) for x in tuning.slot_time(cfg, state, slot, local.date()).split(":"))
        out.append((slot, local.replace(hour=h, minute=m, second=0, microsecond=0)))
    return out


def due_slot(cfg: Config, state: dict, now: datetime) -> str | None:
    """The earliest slot today that has started, isn't done, and is less than 3h old."""
    today = now.astimezone(ZoneInfo(cfg.timezone)).date().isoformat()
    done = set(state["slots_done"].get(today, []))
    for slot, at in slot_times(cfg, now, state):
        if slot not in done and at <= now < at + SLOT_GRACE:
            return slot
    return None


# ---------------------------------------------------------------- find
def morning_due(cfg: Config, state: dict, now: datetime) -> bool:
    """Scheduled runs fire at two UTC times to cover daylight saving; only one should act.

    Due when it is morning_hour or up to 3 hours later locally (GitHub crons can run late)
    and no issue has been opened yet today.
    """
    tz = ZoneInfo(cfg.timezone)
    local = now.astimezone(tz)
    if not cfg.morning_hour <= local.hour < cfg.morning_hour + 3:
        return False
    pending = state.get("pending")
    if pending and pending.get("created_at"):
        if datetime.fromisoformat(pending["created_at"]).astimezone(tz).date() == local.date():
            return False
    return True


def number_deals(state: dict, deals: list[dict]) -> None:
    """Give each newly queued deal a permanent number shown on the card, caption and bio page."""
    if "deal_counter" not in state:
        seen = [d.get("deal_no") or 0 for d in state.get("posted", []) + state.get("queue", [])]
        state["deal_counter"] = max(seen + [len(state.get("posted", []))])
    for d in deals:
        if not d.get("deal_no"):
            state["deal_counter"] += 1
            d["deal_no"] = state["deal_counter"]


def cmd_find_manual(cfg: Config, state: dict, gh, now: datetime, log=print) -> None:
    """Open the morning checklist issue. Links left in yesterday's open issue are queued first."""
    prune(state, now)
    pending = state.get("pending")
    if pending:
        number = pending["issue_number"]
        try:
            issue = gh.get_issue(number)
            if issue.get("state") == "open":
                queued = _queue_manual(cfg, state, gh, issue, number, now, log) if pending.get("manual") else 0
                gh.comment(number, f"Carried over to today's checklist ({queued} deal(s) queued from here).")
                gh.close_not_planned(number)
        except Exception as exc:
            log(f"Could not wrap up issue #{number}: {exc}")
        state["pending"] = None
    _queue_carryover(cfg, state, gh, now, log)
    local = now.astimezone(ZoneInfo(cfg.timezone))
    title = f"☀️ Deals for {local.strftime('%a %b %-d')}: your morning checklist"
    cutoff = now - timedelta(hours=24)
    recent = [p for p in state["posted"] if datetime.fromisoformat(p["posted_at"]) >= cutoff]
    stale = [p for p in state["posted"] if p.get("percent_off")
             and now - timedelta(days=7) <= datetime.fromisoformat(p["posted_at"]) < now - timedelta(days=2)]
    owner = gh.repo.split("/")[0]
    body = manual.render_manual_issue(
        cfg.deals_per_day, [c.name for c in cfg.categories], owner=owner, repo=gh.repo,
        instagram=cfg.instagram_handle, queue=state["queue"], recent_posts=recent,
        stale_discount_posts=stale, slots=cfg.post_slots, tz_label=local.strftime("%Z"))
    number = gh.create_issue(title, body)
    state["pending"] = {"issue_number": number, "created_at": now.isoformat(), "manual": True, "deals": []}
    log(f"Opened link issue #{number}")


def cmd_find(cfg: Config, state: dict, api, gh, now: datetime, log=print) -> None:
    prune(state, now)
    if state.get("pending") and gh is not None:
        number = state["pending"]["issue_number"]
        try:
            if gh.get_issue(number).get("state") == "open":
                gh.comment(number, "Expired: these prices are now more than a day old. A fresh list is in today's issue.")
                gh.close_not_planned(number)
        except Exception as exc:
            log(f"Could not close old issue #{number}: {exc}")
        state["pending"] = None

    log(f"Searching Amazon ({len(cfg.categories)} categories)…")
    found = deals_mod.find_deals(api, cfg, state["history"], now, log=log)
    log(f"{len(found)} eligible deals found")
    if not found:
        return

    if cfg.auto_publish:
        queued_asins = {d["asin"] for d in state["queue"]}
        picks = [d for d in deals_mod.pick_balanced(found, cfg.deals_per_day * 2)
                 if d["asin"] not in queued_asins][: cfg.deals_per_day]
        number_deals(state, picks)
        state["queue"].extend(picks)
        log(f"Auto-publish on: queued {len(picks)} deals")
        return

    picks = deals_mod.pick_balanced(found, cfg.candidates_per_day)
    local = now.astimezone(ZoneInfo(cfg.timezone))
    expires = (local + timedelta(hours=24)).strftime("%a %b %-d, %-I:%M %p %Z")
    title = f"Deals for {local.strftime('%a %b %-d')}: pick what to post"
    body = render_issue_body(picks, f"at {expires}")
    number = gh.create_issue(title, body)
    state["pending"] = {"issue_number": number, "created_at": now.isoformat(), "deals": picks}
    log(f"Opened approval issue #{number} with {len(picks)} deals")


# ---------------------------------------------------------------- approve
def cmd_approve(cfg: Config, state: dict, gh, issue_number: int, now: datetime, log=print) -> None:
    pending = state.get("pending")
    if not pending or pending["issue_number"] != issue_number:
        log(f"Issue #{issue_number} is not the current approval issue; ignoring.")
        return
    issue = gh.get_issue(issue_number)
    labels = {l["name"] for l in issue.get("labels", [])}
    if LABEL not in labels:
        log("Not an approval issue; ignoring.")
        return
    state["pending"] = None
    if issue.get("state_reason") != "completed":
        log("Closed as not planned; nothing queued.")
        return
    if pending.get("manual"):
        _queue_manual(cfg, state, gh, issue, issue_number, now, log)
        return
    checked = parse_checked(issue.get("body", ""))
    by_asin = {d["asin"]: d for d in pending["deals"]}
    queued = {d["asin"] for d in state["queue"]}
    picks = [by_asin[a] for a in checked if a in by_asin and a not in queued]
    number_deals(state, picks)
    state["queue"].extend(picks)
    if picks:
        slots = ", ".join(cfg.post_slots)
        gh.comment(issue_number, f"Queued {len(picks)} deal(s). One posts at each slot ({slots}, {cfg.timezone}) "
                                 "until the queue is empty. Prices are re-checked right before posting.")
    else:
        gh.comment(issue_number, "No boxes were ticked, so nothing was queued.")
    log(f"Queued {len(picks)} deals from issue #{issue_number}")


def _prepare_manual(state: dict, gh, picks: list[dict], now: datetime, problems: list[str]) -> None:
    """Number the deals and draw each one's picture and card."""
    use_ai = illustrate.configured()
    number_deals(state, picks)
    from . import hooks
    for d in picks:
        made = False
        if d["title"] != manual.DEFAULT_TITLE:
            hk = hooks.write(d, "novelty")
            d.update(hook=hk["hook"], beats=hk["beats"], hook_pattern="novelty")
        if use_ai and d["title"] != manual.DEFAULT_TITLE:
            try:
                photo = illustrate.generate(d["title"], d["category"])
                manual.make_photo_card(d, photo)
                manual.save_photo(d, photo)
                made = True
            except Exception as exc:
                problems.append(f"Illustration failed for '{d['title'][:40]}', used a text graphic: {exc}")
        if not made:
            manual.make_card(d)
        d["image_url"] = manual.card_url(gh.repo, d["asin"])
        d["found_at"] = now.isoformat()


def _queue_carryover(cfg: Config, state: dict, gh, now: datetime, log) -> int:
    """Move deals left over from an earlier day's checklist into today's queue (up to the daily limit)."""
    waiting = state.get("carryover") or []
    room = max(0, cfg.deals_per_day - len(state["queue"]))
    if not waiting or not room:
        return 0
    picks, state["carryover"] = waiting[:room], waiting[room:]
    problems: list[str] = []
    _prepare_manual(state, gh, picks, now, problems)
    state["queue"].extend(picks)
    for p in problems:
        log(p)
    log(f"Queued {len(picks)} deal(s) carried over from yesterday")
    return len(picks)


def _queue_manual(cfg: Config, state: dict, gh, issue: dict, issue_number: int, now: datetime, log) -> int:
    """Queue the links pasted in a manual issue (body + trusted comments). Returns how many."""
    texts = [issue.get("body", "")] + [c["body"] for c in gh.list_comments(issue_number)
                                       if c.get("author_association") in manual.TRUSTED]
    partner = os.environ.get("AMAZON_PARTNER_TAG", "").strip() or None
    picks, problems = manual.parse_manual_lines(
        texts, [c.name for c in cfg.categories], partner, limit=None)
    known = {d["asin"] for d in state["queue"] + state.get("carryover", [])}
    picks = [d for d in picks if d["asin"] not in known]
    room = max(0, cfg.deals_per_day - len(state["queue"]))
    picks, extra = picks[:room], picks[room:]
    if extra:
        state.setdefault("carryover", []).extend(extra)
        problems.append(f"{len(extra)} more deal(s) saved for tomorrow (today holds {cfg.deals_per_day}). "
                        "They go first in tomorrow's queue, before any links you paste then.")
    _prepare_manual(state, gh, picks, now, problems)
    state["queue"].extend(picks)
    if picks and cfg.carousel_slot:
        _prepare_carousel(cfg, state, now)
    notes = "".join(f"\n- {p}" for p in problems)
    if picks:
        def clock(hhmm: str) -> str:
            h, m = map(int, hhmm.split(":"))
            return f"{h % 12 or 12}:{m:02d} {'AM' if h < 12 else 'PM'}"
        plan, n = [], 0
        for slot in sorted(cfg.post_slots):
            if n >= len(picks):
                break
            if slot == cfg.carousel_slot:
                plan.append(f"the rest as a carousel at {clock(slot)}")
                break
            kind = "Reel" if slot == cfg.reel_slot else "post"
            plan.append(f"deal #{picks[n]['deal_no']} as a {kind} at {clock(slot)}")
            n += 1
        plan = "; ".join(plan)
        from . import drafts
        extra = drafts.render(picks, manual.site_base_url(gh.repo), cfg.instagram_handle,
                              now.astimezone(ZoneInfo(cfg.timezone)).strftime("%b %-d"))
        gh.comment(issue_number, f"Queued {len(picks)} deal(s): {plan} ({cfg.timezone}).{notes}"
                                 + (f"\n\n{extra}" if extra else ""))
    else:
        gh.comment(issue_number, "No links found, so nothing was queued. Use one line per deal: "
                                 f"`link | product name | category`.{notes}")
    log(f"Queued {len(picks)} manual deals from issue #{issue_number}")
    return len(picks)


# ---------------------------------------------------------------- publish
MAX_SLIDES = 10  # Instagram carousel limit, cover included


def _carousel_plan(cfg: Config, state: dict, now: datetime) -> list[dict]:
    """Today's carousel deals in posting order: strongest first, second-strongest last (growth plan)."""
    today = now.astimezone(ZoneInfo(cfg.timezone)).date().isoformat()
    done = set(state.get("slots_done", {}).get(today, []))
    before = [s for s in cfg.post_slots if s < cfg.carousel_slot and s not in done]
    deals = [d for d in state["queue"] if d.get("source") == "manual"][len(before):][:MAX_SLIDES - 2]
    if len(deals) >= 3:
        deals = [deals[0]] + deals[2:] + [deals[1]]
    return deals


def _prepare_carousel(cfg: Config, state: dict, now: datetime) -> None:
    """Cover (hook over the best item) and end slide for today's carousel, saved with the cards."""
    from . import design, hooks
    deals = _carousel_plan(cfg, state, now)
    if len(deals) < 2:
        return
    today = now.astimezone(ZoneInfo(cfg.timezone)).date().isoformat()
    plan = state.get("carousel_today") or {}
    if plan.get("date") != today:
        plan = {"date": today, "theme": hooks.next_carousel_theme(state)}
    plan["hook"] = hooks.carousel_hook(plan["theme"], len(deals))
    plan["deal_nos"] = [d.get("deal_no") for d in deals]
    state["carousel_today"] = plan
    manual.CARDS_DIR.mkdir(parents=True, exist_ok=True)
    design.render_hook_cover(plan["hook"], manual.load_photo(deals[0])).save(
        manual.CARDS_DIR / f"{_cover_id(cfg, now)}.jpg", "JPEG", quality=92, optimize=True)
    design.render_end_slide(plan["deal_nos"], cfg.brand.get("comment_keyword", "LINK")).save(
        manual.CARDS_DIR / f"{_end_id(cfg, now)}.jpg", "JPEG", quality=92, optimize=True)


def _end_id(cfg: Config, now: datetime) -> str:
    return f"end-{now.astimezone(ZoneInfo(cfg.timezone)).date().isoformat()}"


def _cover_id(cfg: Config, now: datetime) -> str:
    return f"cover-{now.astimezone(ZoneInfo(cfg.timezone)).date().isoformat()}"


def _hashtags(cfg: Config, category: str | None, state: dict | None = None) -> list[str]:
    from . import tuning
    cat = next((c for c in cfg.categories if c.name == category), None)
    return (cat.hashtags if cat else []) + tuning.hashtags(cfg, state)


def cmd_publish(cfg: Config, state: dict, api, ig, now: datetime, log=print, force: bool = False,
                reel: bool | None = None, carousel: bool | None = None, extras=None) -> dict | None:
    slot = due_slot(cfg, state, now)
    as_reel = reel if reel is not None else bool(slot and slot == cfg.reel_slot)
    as_carousel = carousel if carousel is not None else bool(slot and slot == cfg.carousel_slot)
    if not slot and not force:
        log("No posting slot due right now.")
        return None
    if as_carousel and not as_reel:
        rec = _publish_carousel(cfg, state, ig, slot, now, log, extras)
        if rec:
            return rec
    # Drop API deals with price data older than 24 hours; manual deals last longer.
    def fresh_enough(d: dict) -> bool:
        limit = timedelta(hours=cfg.manual_max_age_hours) if d.get("source") == "manual" else QUEUE_MAX_AGE
        return now - datetime.fromisoformat(d["found_at"]) < limit
    fresh = [d for d in state["queue"] if fresh_enough(d)]
    if len(fresh) != len(state["queue"]):
        log(f"Dropped {len(state['queue']) - len(fresh)} stale queued deals")
    state["queue"] = fresh
    posted_ids = {p["asin"] for p in state["posted"]}
    while state["queue"]:
        deal = state["queue"].pop(0)
        if deal["asin"] in posted_ids:
            log(f"Skipping {deal['asin']}: already posted")
            continue
        if deal.get("source") == "manual":
            if not image_ready(deal["image_url"]):
                state["queue"].insert(0, deal)
                log(f"Graphic not reachable yet ({deal['image_url']}); will retry next hour.")
                return None
            caption = build_manual_caption(deal, _hashtags(cfg, deal["category"], state), now, cfg.timezone, cfg.brand)
            try:
                rec = None
                if as_reel:
                    try:
                        rec = _record_reel(cfg, state, ig, deal, caption, slot, now, log)
                    except Exception as exc:
                        log(f"Reel failed ({exc}); posting the image instead.")
                rec = rec or _record_post(cfg, state, ig, deal, caption, slot, now, log)
            except Exception:
                state["queue"].insert(0, deal)  # keep it for the next try
                raise
            _after_post(cfg, state, [rec])
            return rec
        if api is None:
            log(f"Skipping {deal['asin']}: API deal but the Amazon API is not configured")
            continue
        # Re-check price right before posting so the caption is accurate.
        refreshed = None
        try:
            items = api.get_items([deal["asin"]])
            if items:
                refreshed = deals_mod.parse_item(items[0], deal["category"])
        except Exception as exc:
            log(f"Price re-check failed for {deal['asin']}: {exc}")
        if not refreshed:
            log(f"Skipping {deal['asin']}: no current offer")
            continue
        ok, why = deals_mod.is_eligible(refreshed, cfg)
        if not ok:
            log(f"Skipping {deal['asin']}: {why}")
            continue
        refreshed["found_at"] = deal["found_at"]
        caption = build_caption(refreshed, now, cfg.timezone, _hashtags(cfg, refreshed["category"], state), cfg.brand)
        try:
            rec = _record_post(cfg, state, ig, refreshed, caption, slot, now, log)
        except Exception:
            state["queue"].insert(0, deal)
            raise
        _after_post(cfg, state, [rec])
        return rec
    log("Queue is empty; nothing to post.")
    return None


def image_ready(url: str) -> bool:
    try:
        resp = requests.head(url, timeout=20, allow_redirects=True)
        return resp.status_code == 200 and resp.headers.get("content-type", "").startswith("image/")
    except requests.RequestException:
        return False


def _publish_carousel(cfg: Config, state: dict, ig, slot: str | None, now: datetime, log, extras) -> dict | None:
    """The rest of the day's queued manual deals as one carousel with a cover slide.
    Returns None (so a single post is made instead) when there are fewer than 2 deals."""
    tz = ZoneInfo(cfg.timezone)
    today = now.astimezone(tz).date()
    posted_ids = {p["asin"] for p in state["posted"]}
    queued = [d for d in state["queue"] if d.get("source") == "manual" and d["asin"] not in posted_ids
              and now - datetime.fromisoformat(d["found_at"]) < timedelta(hours=cfg.manual_max_age_hours)]
    # Instagram allows 10 slides: cover + up to 8 deals + the "save this" end slide.
    deals = queued[:MAX_SLIDES - 2]
    if len(deals) >= 3:  # strongest first, second-strongest last
        deals = [deals[0]] + deals[2:] + [deals[1]]
    queued = deals
    if len(deals) < 2:
        return None
    if not all(image_ready(d["image_url"]) for d in deals):
        log("A carousel graphic isn't reachable yet; posting a single deal instead.")
        return None
    repo = state.get("repo") or os.environ.get("GITHUB_REPOSITORY", "")
    plan = state.get("carousel_today") or {}
    if plan.get("date") != today.isoformat():
        plan = {}
    cover = manual.card_url(repo, _cover_id(cfg, now))
    end = manual.card_url(repo, _end_id(cfg, now))
    use_end = bool(plan) and plan.get("deal_nos") == [d.get("deal_no") for d in deals] and image_ready(end)
    slides = ([cover] if image_ready(cover) else []) + [d["image_url"] for d in deals] + ([end] if use_end else [])
    title = plan.get("hook") or cfg.carousel_title(today)
    tags = _hashtags(cfg, queued[0]["category"], state)
    caption = build_carousel_caption(title, deals, tags, now, cfg.timezone, cfg.brand)
    media_id = ig.publish_carousel(slides, caption)
    link = ig.permalink(media_id)
    records = []
    for d in queued:
        state["queue"] = [q for q in state["queue"] if q["asin"] != d["asin"]]
        rec = {**d, "posted_at": now.isoformat(), "media_id": media_id, "media_type": "CAROUSEL", "slot": slot,
               "hook_pattern": plan.get("theme") or "carousel",
               "slot_time": tuning.slot_time(cfg, state, slot, today) if slot else None,
               "permalink": link, "caption": caption}
        state["posted"].append(rec)
        state["history"][d["asin"]] = now.isoformat()
        records.append(rec)
    if slot:
        state["slots_done"].setdefault(today.isoformat(), []).append(slot)
    log(f"Posted carousel '{title}' with {len(deals)} deals as media {media_id}")
    _after_post(cfg, state, records)
    return records[0]


def _after_post(cfg: Config, state: dict, records: list[dict]) -> None:
    """Queue each posted deal for the hourly drip (Story + Facebook + Threads)."""
    drip = state.setdefault("drip", [])
    known = {d["asin"] for d in drip}
    drip.extend(r for r in records if r["asin"] not in known)


DRIP_HOURS = (9, 22)          # local hours when drip posts go out
DRIP_GAP = timedelta(minutes=50)


def cmd_drip(cfg: Config, state: dict, ig, extras, now: datetime, log=print, force: bool = False) -> dict | None:
    """One deal per hour through the day: its Story (manual deals) and its Facebook/Threads post.
    Never fails the run."""
    import tempfile
    from . import reel as reel_mod
    drip = state.setdefault("drip", [])
    if not drip:
        return None
    local = now.astimezone(ZoneInfo(cfg.timezone))
    last = state.get("last_drip")
    if not force:
        if not DRIP_HOURS[0] <= local.hour < DRIP_HOURS[1]:
            return None
        if last and now - datetime.fromisoformat(last) < DRIP_GAP:
            return None
    rec = drip.pop(0)
    state["last_drip"] = now.isoformat()
    if ig is not None and cfg.stories and rec.get("source") == "manual":
        try:
            with tempfile.TemporaryDirectory() as tmp:
                path = reel_mod.make_reel(rec, Path(tmp) / "story.mp4", manual.load_photo(rec),
                                          cfg.brand.get("comment_keyword", "LINK"))
                ig.publish_story_video(path)
            log(f"Story posted for deal #{rec.get('deal_no')}")
        except Exception as exc:
            log(f"Story failed for deal #{rec.get('deal_no')}: {exc}")
    for poster in (extras or []):
        try:
            poster.post([rec], log)
        except Exception as exc:
            log(f"{poster.name} cross-post failed for deal #{rec.get('deal_no')}: {exc}")
    return rec


def _record_reel(cfg: Config, state: dict, ig, deal: dict, caption: str, slot: str | None,
                 now: datetime, log) -> dict:
    import tempfile
    from . import reel as reel_mod
    from . import hooks
    pattern, trial = hooks.next_reel_pattern(state)
    hk = hooks.write(deal, pattern)
    deal.update(hook=hk["hook"], beats=hk["beats"] or deal.get("beats") or [], hook_pattern=pattern,
                trial=trial)
    caption = build_manual_caption(deal, _hashtags(cfg, deal["category"], state), now, cfg.timezone, cfg.brand) \
        if deal.get("source") == "manual" else caption
    log(f"Reel hook ({pattern}{', trial' if trial else ''}): {hk['hook']}")
    with tempfile.TemporaryDirectory() as tmp:
        path = reel_mod.make_reel(deal, Path(tmp) / f"{deal['asin']}.mp4", manual.load_photo(deal),
                                  cfg.brand.get("comment_keyword", "LINK"))
        log(f"Rendered Reel ({path.stat().st_size // 1024} KB)")
        media_id = ig.publish_reel(path, caption, trial=trial)
        yt_id = _youtube_short(cfg, state, deal, path, log)
    rec = _record_post(cfg, state, ig, deal, caption, slot, now, log, media_id=media_id, media_type="REELS")
    if yt_id:
        rec["youtube_id"] = yt_id
    return rec


def _youtube_short(cfg: Config, state: dict, deal: dict, path, log) -> str | None:
    """Same video as a YouTube Short. Never blocks the Instagram post."""
    from . import youtube
    yt = youtube.from_env()
    if yt is None:
        return None
    try:
        repo = os.environ.get("GITHUB_REPOSITORY", "")
        site = manual.site_base_url(repo) if repo else ""
        title, desc, tags = youtube.short_text(deal, site, cfg.instagram_handle,
                                               _hashtags(cfg, deal["category"], state))
        vid = yt.upload_short(path, title, desc, tags)
        log(f"YouTube Short uploaded: https://youtube.com/shorts/{vid}")
        return vid
    except Exception as exc:
        log(f"YouTube Short skipped: {exc}")
        return None


def _record_post(cfg: Config, state: dict, ig, deal: dict, caption: str, slot: str | None,
                 now: datetime, log, media_id: str | None = None, media_type: str = "IMAGE") -> dict:
    if media_id is None:
        media_id = ig.publish_image(deal["image_url"], caption)
    from . import tuning
    local_day = now.astimezone(ZoneInfo(cfg.timezone)).date()
    record = {**deal, "posted_at": now.isoformat(), "media_id": media_id, "media_type": media_type,
              "slot": slot, "slot_time": tuning.slot_time(cfg, state, slot, local_day) if slot else None,
              "permalink": ig.permalink(media_id), "caption": caption}
    state["posted"].append(record)
    state["history"][deal["asin"]] = now.isoformat()
    if slot:
        today = now.astimezone(ZoneInfo(cfg.timezone)).date().isoformat()
        state["slots_done"].setdefault(today, []).append(slot)
    log(f"Posted {deal['asin']} ({deal['title'][:50]}) as media {media_id}")
    return record


GUIDE_CAPTION = (
    "How to shop our deals 👇\n\n"
    "1. Find the deal number on the post\n"
    "2. Tap the link in our bio\n"
    "3. Tap that deal number to open it on Amazon\n\n"
    "Or comment LINK on any post and we'll DM you the link.\n\n"
    "#ad As an Amazon Associate we earn from qualifying purchases. "
    "Prices and discounts change fast, so check Amazon for the current price.\n\n"
    "#techfinds #amazonfinds #gadgets #dealsoftheday"
)


# ---------------------------------------------------------------- main
def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="dealbot")
    sub = parser.add_subparsers(dest="cmd", required=True)
    fp = sub.add_parser("find")
    fp.add_argument("--morning-only", action="store_true",
                    help="exit unless it is the 7 o'clock hour locally (handles daylight saving)")
    ap = sub.add_parser("approve")
    ap.add_argument("--issue", type=int, required=True)
    pp = sub.add_parser("publish")
    pp.add_argument("--force", action="store_true", help="post now even if no slot is due")
    pp.add_argument("--count", type=int, default=1, help="with --force: post this many queued deals")
    pp.add_argument("--reel", action="store_true", help="with --force: post the first deal as a Reel")
    pp.add_argument("--carousel", action="store_true", help="with --force: post queued deals as a carousel")
    sub.add_parser("site")
    sub.add_parser("weekly")
    sub.add_parser("check-instagram")
    sub.add_parser("check-illustration")
    sub.add_parser("post-guide", help="publish the pinned 'How to shop' post (docs/guide/how-to-shop.jpg)")
    args = parser.parse_args(argv)

    if args.cmd == "post-guide":
        from .instagram import Instagram
        repo = os.environ.get("GITHUB_REPOSITORY", "")
        url = f"https://raw.githubusercontent.com/{repo}/main/docs/guide/how-to-shop.jpg"
        ig = Instagram(require_env("IG_USER_ID"), require_env("IG_ACCESS_TOKEN"))
        media_id = ig.publish_image(url, GUIDE_CAPTION)
        print(f"Posted How to shop guide: {ig.permalink(media_id) or media_id}")
        print("Pin it: open the post in the Instagram app, tap ... then Pin to your profile.")
        raise SystemExit(0)

    if args.cmd == "check-instagram":
        from .instagram import diagnose
        raise SystemExit(0 if diagnose(require_env("IG_USER_ID"), require_env("IG_ACCESS_TOKEN")) else 1)

    if args.cmd == "check-illustration":
        if not illustrate.configured():
            print("[ai] Cloudflare secrets not set; posts will use text graphics.")
            raise SystemExit(0)
        try:
            img = illustrate.generate("air fryer", "Home")
            print(f"[ai] Cloudflare illustration OK ({img.size[0]}x{img.size[1]})")
            try:
                answer = illustrate.ask_vision(img, "Is there an air fryer in this image? Answer yes or no.")
                print(f"[ai] Product check OK (model answered: {answer!r})")
            except Exception as exc:
                print(f"[ai] Product check unavailable, images won't be checked: {exc}")
        except Exception as exc:
            print(f"[ai] Cloudflare illustration FAILED: {exc}")
            raise SystemExit(1)
        raise SystemExit(0)

    cfg = load_config()
    state = load_state()
    now = now_utc()
    try:
        if args.cmd == "find":
            if args.morning_only and not morning_due(cfg, state, now):
                print("Not morning yet in local time, or today's checklist is already open; skipping.")
                return
            print(f"Deal source: {cfg.deal_source}")
            if cfg.deal_source == "manual":
                cmd_find_manual(cfg, state, GitHub(), now)
            else:
                cmd_find(cfg, state, amazon_from_env(cfg), GitHub(), now)
        elif args.cmd == "approve":
            cmd_approve(cfg, state, GitHub(), args.issue, now)
        elif args.cmd == "weekly":
            from . import weekly
            ig = instagram_from_env() if os.environ.get("IG_ACCESS_TOKEN") else None
            stats: dict = {}
            title, body = weekly.build_report(state, ig, now, cfg.timezone, stats)
            # older posts too, so tuning sees 4 weeks of results
            for p in state["posted"]:
                if ig and p.get("media_id") and p["media_id"] not in stats and p.get("slot"):
                    s = weekly.media_insights(ig, p["media_id"])
                    if "error" not in s:
                        stats[p["media_id"]] = s
            notes = tuning.tune(cfg, state, stats, now)
            trials = ", ".join(f"{t['slot']} → {t['time']} on {t['date']}" for t in state["tuning"]["trials"])
            body += "\n\n### Auto-tuning\n" + ("\n".join(f"- {n}" for n in notes) or "- No changes this week.")
            body += f"\n- Trying new times this week: {trials}." if trials else ""
            body += f"\n- Hashtags in use: {' '.join(tuning.hashtags(cfg, state))}"
            tt = os.environ.get("THREADS_ACCESS_TOKEN", "").strip()
            if tt:  # Threads long-lived tokens last 60 days; refreshing weekly keeps them alive
                r = requests.get("https://graph.threads.net/refresh_access_token",
                                 params={"grant_type": "th_refresh_token", "access_token": tt}, timeout=30).json()
                if "error" in r:
                    body += f"\n\n⚠️ Threads token refresh failed: {r['error'].get('message', '')[:150]}"
                elif r.get("access_token") and r["access_token"] != tt:
                    body += ("\n\n⚠️ Threads issued a new token. Replace the THREADS_ACCESS_TOKEN secret "
                             "(Meta app → Threads use case → token generator) to keep cross-posting.")
            print(f"Opened issue #{GitHub().open_issue(title, body)}: {title}")
        elif args.cmd == "publish":
            needs_api = any(d.get("source", "api") == "api" for d in state["queue"])
            api = amazon_from_env(cfg) if needs_api else None
            ig = instagram_from_env()
            from . import crosspost, pinterest, replies
            extras = crosspost.from_env(cfg)
            pin = pinterest.from_env(cfg)
            if pin:
                extras.append(pin)
            for n in range(max(1, args.count) if args.force else 1):
                reel = True if (args.force and args.reel and n == 0) else None
                carousel = True if (args.force and args.carousel and n == 0) else None
                if not cmd_publish(cfg, state, api, ig, now, force=args.force, reel=reel,
                                   carousel=carousel, extras=extras):
                    break
            cmd_drip(cfg, state, ig, extras, now)
            try:
                replies.run(ig, state, now, cfg.instagram_handle, cfg.brand.get("comment_keyword", ""))
            except Exception as exc:
                print(f"Comment replies skipped: {exc}")
            if pin and pin.new_refresh_token:
                print("::warning::Pinterest issued a new refresh token; update the PINTEREST_REFRESH_TOKEN secret.")
    finally:
        manual.cleanup_cards(state)
        repo = os.environ.get("GITHUB_REPOSITORY", "")
        build_site(state, now, cfg.timezone, brand=cfg.brand, handle=cfg.instagram_handle,
                   site_url=manual.site_base_url(repo) if repo else "")
        save_state(state)


if __name__ == "__main__":
    main()
