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
from zoneinfo import ZoneInfo

from . import deals as deals_mod
from .amazon import CreatorsApi
from .captions import build_caption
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


def slot_times(cfg: Config, now: datetime) -> list[tuple[str, datetime]]:
    tz = ZoneInfo(cfg.timezone)
    local = now.astimezone(tz)
    out = []
    for slot in cfg.post_slots:
        h, m = (int(x) for x in slot.split(":"))
        out.append((slot, local.replace(hour=h, minute=m, second=0, microsecond=0)))
    return out


def due_slot(cfg: Config, state: dict, now: datetime) -> str | None:
    """The earliest slot today that has started, isn't done, and is less than 3h old."""
    today = now.astimezone(ZoneInfo(cfg.timezone)).date().isoformat()
    done = set(state["slots_done"].get(today, []))
    for slot, at in slot_times(cfg, now):
        if slot not in done and at <= now < at + SLOT_GRACE:
            return slot
    return None


# ---------------------------------------------------------------- find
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
        picks = [d for d in deals_mod.pick_balanced(found, len(cfg.post_slots) * 2)
                 if d["asin"] not in queued_asins][: len(cfg.post_slots)]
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
    checked = parse_checked(issue.get("body", ""))
    by_asin = {d["asin"]: d for d in pending["deals"]}
    queued = {d["asin"] for d in state["queue"]}
    picks = [by_asin[a] for a in checked if a in by_asin and a not in queued]
    state["queue"].extend(picks)
    if picks:
        slots = ", ".join(cfg.post_slots)
        gh.comment(issue_number, f"Queued {len(picks)} deal(s). One posts at each slot ({slots}, {cfg.timezone}) "
                                 "until the queue is empty. Prices are re-checked right before posting.")
    else:
        gh.comment(issue_number, "No boxes were ticked, so nothing was queued.")
    log(f"Queued {len(picks)} deals from issue #{issue_number}")


# ---------------------------------------------------------------- publish
def cmd_publish(cfg: Config, state: dict, api, ig, now: datetime, log=print, force: bool = False) -> dict | None:
    slot = due_slot(cfg, state, now)
    if not slot and not force:
        log("No posting slot due right now.")
        return None
    # Drop deals whose price data is older than 24 hours.
    fresh = [d for d in state["queue"] if now - datetime.fromisoformat(d["found_at"]) < QUEUE_MAX_AGE]
    if len(fresh) != len(state["queue"]):
        log(f"Dropped {len(state['queue']) - len(fresh)} stale queued deals")
    state["queue"] = fresh
    while state["queue"]:
        deal = state["queue"].pop(0)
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
        cat = next((c for c in cfg.categories if c.name == refreshed["category"]), None)
        caption = build_caption(refreshed, now, cfg.timezone, (cat.hashtags if cat else []) + cfg.hashtags)
        media_id = ig.publish_image(refreshed["image_url"], caption)
        record = {**refreshed, "posted_at": now.isoformat(), "media_id": media_id,
                  "permalink": ig.permalink(media_id), "caption": caption}
        state["posted"].append(record)
        state["history"][refreshed["asin"]] = now.isoformat()
        if slot:
            today = now.astimezone(ZoneInfo(cfg.timezone)).date().isoformat()
            state["slots_done"].setdefault(today, []).append(slot)
        log(f"Posted {refreshed['asin']} ({refreshed['percent_off']}% off) as media {media_id}")
        return record
    log("Queue is empty; nothing to post.")
    return None


# ---------------------------------------------------------------- main
def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="dealbot")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("find")
    ap = sub.add_parser("approve")
    ap.add_argument("--issue", type=int, required=True)
    pp = sub.add_parser("publish")
    pp.add_argument("--force", action="store_true", help="post now even if no slot is due")
    sub.add_parser("site")
    args = parser.parse_args(argv)

    cfg = load_config()
    state = load_state()
    now = now_utc()
    try:
        if args.cmd == "find":
            cmd_find(cfg, state, amazon_from_env(cfg), GitHub(), now)
        elif args.cmd == "approve":
            cmd_approve(cfg, state, GitHub(), args.issue, now)
        elif args.cmd == "publish":
            cmd_publish(cfg, state, amazon_from_env(cfg), instagram_from_env(), now, force=args.force)
    finally:
        build_site(state, now, cfg.timezone)
        save_state(state)


if __name__ == "__main__":
    main()
