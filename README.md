# Amazon Deals → Instagram

Every morning this repo finds Amazon products that are **30%+ off** (Electronics and Home and Kitchen,
4+ stars), opens a GitHub issue so you can pick which ones to post, then publishes one post at each
time slot (9 AM, 1 PM, 6 PM Central) to your Instagram Business account. A link-in-bio page on
GitHub Pages lists the last 24 hours of posts with your affiliate links.

Everything runs on free GitHub Actions. No server, no database.

## Two modes

| Mode | When to use | Your daily work |
| --- | --- | --- |
| `manual` (current) | Until your Associates account has 10 sales in 30 days, the Creators API refuses requests (`AssociateNotEligible`) | Paste 3 links into the morning issue, about 5 minutes |
| `api` | Once Amazon allows API access | Tick boxes in the morning issue, about 1 minute |

**Switching to the API later:** Settings → Secrets and variables → Actions → **Variables** → New variable,
name `DEAL_SOURCE`, value `api`. Nothing else changes. (Or edit `deal_source` in `config.yml`.)

### Niche, daily mix and channels

- **Niche: unique tech finds.** Categories Gadgets and Home tech, stylized (not photo-realistic)
  AI illustrations, hashtags and captions to match. All of it lives in `config.yml`.
- **Daily mix:** up to 10 deals a day, 3 feed posts: 9 AM single post, 1 PM 7-second **Reel** (zooming illustration,
  popping % badge), and at 6 PM the rest as one **carousel** (cover + up to 9 deals). In gift seasons the
  cover becomes a gift guide ("Unique tech gift ideas" until Dec 24, Valentine's, Mother's/Father's Day,
  back to school). Then about once an hour (9 AM to 10 PM) one deal gets a **Story** and a Facebook /
  Threads post, so every deal is seen several times without crowding the feed.
- Every deal gets a permanent **deal number**: on the graphic, in the caption ("Link in bio, deal #12")
  and on the link page.
- **Captions:** `#ad`, % off and what the item is, deal number, a question to invite comments,
  the Associates disclosure and up to 5 hashtags.
- **Cross-posts** to your Facebook Page and Threads, where links are clickable (see SETUP.md).
- **Link page:** brand header, "jump to deal #", category chips, big images and buttons, 14-day archive.
- **Weekly results** issue every Monday: reach, saves and shares per post and per format, plus
  **auto-tuning**: each slot tries an hour earlier or later once a week and moves if it does 20%+
  better; the weakest hashtag is swapped for one from `hashtag_pool`.
- **Comment replies:** short, varied replies to questions and compliments on your recent posts.
- **Pinterest:** every deal is pinned with its affiliate link (once Pinterest secrets are added).
- **Search-friendly link page:** description, preview image, structured data, sitemap.
- **Drafts:** Reddit, Facebook group and collab DM drafts in the bot's comment each morning.
- Manual runs: Publish → Run workflow → force, plus **reel** or **carousel**.

### Manual mode routine

1. At **7 AM Central** every day an issue appears: **"☀️ Deals for … : your morning checklist"**.
   It @mentions you, so the GitHub mobile app sends a push notification (turn on notifications for
   this repo: Watch → All Activity, or at least Issues). The issue has every step and link you need:
   Amazon deals, the template, what is already queued, recent posts, and your bio page.
2. Find deals on [Amazon Today's Deals](https://www.amazon.com/deals). On each product page, use the
   **SiteStripe** bar at the top (Get Link → Text) to copy your affiliate link.
3. Easiest: in the Amazon app tap **Share → Copy** on a product and paste it into a comment on the
   issue. The product name is picked up from the share text. Or add one line per deal:
   `https://amzn.to/xxxxxxx | Ninja 4-Quart Air Fryer, crisps with little oil | 35% | Home`
   (description, % off and category are optional, in any order). The % off shows as a green
   badge and in the caption with a timestamp. Dollar prices are not supported in manual mode:
   Amazon only allows prices that come from its API.
4. Close the issue (Close as completed). Each deal gets a "Deal alert" graphic and posts at the next slot.

Manual posts can't show dollar prices or Amazon's product photos, because Amazon only allows
those when they come from its API. Captions point people to Amazon for today's price instead.
If you forget to close an issue, the next morning its links are queued automatically and it is
closed, then a fresh checklist opens. Change the hour with `morning_hour` in `config.yml`.

## Daily routine in API mode (about 1 minute)

1. Around 6:30 AM Central you get a GitHub notification: **"Deals for … : pick what to post"**.
2. Tick the deals you like and press **Close issue** (close as completed).
3. That's it. Posts go out at the next time slots. Untouched issues expire the next morning.

To skip approval entirely: **Settings → Secrets and variables → Actions → Variables → New variable**,
name `AUTO_PUBLISH`, value `true`. Delete it (or set `false`) to go back to approving.

## How it works

| Workflow | When | What it does |
| --- | --- | --- |
| `daily-deals.yml` | 12:30 UTC daily | Searches Amazon's Creators API, filters, opens the approval issue (or queues directly when auto-publish is on) |
| `approve.yml` | When an approval issue is closed | Queues the ticked deals |
| `publish.yml` | Hourly | If a time slot is due, re-checks the price, then posts the next queued deal |
| `deploy-site.yml` | After the above | Publishes `docs/index.html` (link-in-bio page) to GitHub Pages |

Settings live in [`config.yml`](config.yml): categories, keywords, discount, stars, time slots, hashtags.
State (queue, history, posted deals) lives in [`data/state.json`](data/state.json) and is committed by the workflows.

## Amazon policy built in

- Captions start with `#ad` and end with "As an Amazon Associate I earn from qualifying purchases."
- Every price carries a date/time stamp and a "subject to change" notice.
- Product images are used unedited, straight from Amazon's URL; nothing is stored.
- Price data is never older than 24 hours: queued deals expire, prices are re-checked before posting,
  and the bio page drops deals after 24 hours.

## Known limits

- Amazon's API does not return review counts, so "100+ reviews" can't be checked directly.
  `max_sales_rank` in `config.yml` filters out unpopular items instead, and you see every deal before it posts.
- The Creators API requires **10 qualifying sales in the past 30 days**. Below that, Amazon may cut
  API access; the daily job will fail and GitHub will email you.
- The `searchItems` URL (`https://creatorsapi.amazon/catalog/v1/searchItems`) follows the documented
  `getItems` pattern; confirm it on the first run.

## Setup

See [SETUP.md](SETUP.md).

## Development

```bash
pip install -r requirements.txt pytest
PYTHONPATH=src pytest -q
```
