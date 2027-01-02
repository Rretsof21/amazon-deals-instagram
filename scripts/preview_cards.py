"""Render sample cards for the titles in previews/request.txt (one per line: title | NN% | category).
Writes previews/*.jpg. Used to preview the look without posting anything."""
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from dealbot import design, illustrate, reel  # noqa: E402
from dealbot.captions import build_manual_caption  # noqa: E402

out = Path("previews")
for old in list(out.glob("*.jpg")) + list(out.glob("*.mp4")):
    old.unlink()
design.render_cover("Unique tech gift ideas").save(out / "cover-preview.jpg", "JPEG", quality=92)
for n, line in enumerate(Path("previews/request.txt").read_text().splitlines(), 1):
    if not line.strip() or line.startswith("#"):
        continue
    if line.startswith("redo:"):
        # redo: ASIN -> regenerate the illustration and card of a deal already in the queue
        asin = line[5:].strip()
        from dealbot import manual, state as state_mod
        deal = next((d for d in state_mod.load_state().get("queue", []) if d.get("asin") == asin), None)
        if not deal:
            print(f"redo {asin}: not in the queue")
            continue
        try:
            photo = illustrate.generate(deal["title"], deal["category"])
        except Exception as exc:
            print(f"redo {asin}: illustration failed, card kept: {exc}")
            continue
        manual.save_photo(deal, photo)
        print(f"redo {asin}: new card", manual.make_photo_card(deal, photo))
        continue
    parts = [p.strip() for p in line.split("|")]
    title, pct, cat = (parts + ["", "", "Electronics"])[:3]
    deal = {"asin": f"preview{n}-" + re.sub(r"[^a-z0-9]+", "-", title.lower())[:30].strip("-"),
            "title": title, "category": cat or "Electronics"}
    if pct.rstrip("%").isdigit():
        deal["percent_off"] = int(pct.rstrip("%"))
    print(f"{title}: subject = {illustrate.generic_subject(title)!r}")
    try:
        photo = illustrate.generate(title, deal["category"])
    except Exception as exc:
        print(f"  illustration failed, text graphic used: {exc}")
        photo = None
    if photo is not None:
        try:
            q = illustrate.check_question(title)
            print("  product check answer:", illustrate.ask_vision(photo, q))
        except Exception as exc:
            print("  product check unavailable:", exc)
    deal["deal_no"] = 100 + n
    from dealbot import hooks
    hk = hooks.write(deal, "novelty")
    deal.update(hook=hk["hook"], beats=hk["beats"])
    print(f"  hook ({hk['source']}): {hk['hook']}  beats: {hk['beats']}")
    for pat in ("problem", "gift", "send", "contrast"):
        print(f"  {pat}: {hooks.write(deal, pat)['hook']}")
    print("  saved", design.save(deal, out, photo))
    print("  caption:\n    " + build_manual_caption(deal, ["#gadgets", "#techfinds"], brand={"caption_question": "Would you use this?"}).replace("\n", "\n    "))
    if not list(out.glob("*.mp4")):
        print("  reel", reel.make_reel(deal, out / f"{deal['asin']}.mp4", photo))
