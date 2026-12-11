# One-time setup (about 30–45 minutes)

Never paste keys into chat or commit them. Every key goes into
**Settings → Secrets and variables → Actions** in this repo.

## 1. Turn on GitHub Pages

Free GitHub Pages (your link-in-bio page) needs the repo to stay public. Your secrets stay encrypted and hidden.

**Settings → Pages → Build and deployment → Source: GitHub Actions.**

## 2. Amazon Creators API credentials

PA-API 5 keys no longer work; Amazon replaced it with the Creators API.

1. Sign in to Associates Central and open **https://affiliate-program.amazon.com/creatorsapi**.
2. Register for the Creators API, create an application, then create a credential.
3. Note the **Credential ID**, **Credential Secret** and **Version** (3.1 for the US store).
4. Add repository **secrets**:
   - `AMAZON_CREDENTIAL_ID`
   - `AMAZON_CREDENTIAL_SECRET`
   - `AMAZON_PARTNER_TAG` – your tracking ID, e.g. `yourname-20`
5. Only if your version is not 3.1: add a repository **variable** `AMAZON_CREDENTIAL_VERSION` with that version.

## 3. Instagram publishing token

You need a Facebook Page access token that never expires, made from your own account.

1. Go to **https://developers.facebook.com/apps** → **Create app**. Name it anything, e.g. "Deals poster",
   and pick the use case **Manage messaging and content on Instagram**.
2. In the app, open **Use cases** → **Manage messaging and content on Instagram** → **Customize**.
   Choose **API setup with Facebook Login** (not Instagram Login), then under content management click
   **Add all required permissions**. Until you do this, Graph API Explorer's permission list is empty.
3. Open **Tools → Graph API Explorer**. In the **Meta App** dropdown pick your app, set **User or Page** to
   **Get User Access Token**, and add these permissions:
   `instagram_basic`, `instagram_content_publish`, `pages_show_list`, `pages_read_engagement`,
   `business_management`, `pages_manage_posts` (Facebook cross-posts),
   `instagram_manage_insights` (weekly results) and `instagram_manage_comments` (comment replies). Click **Generate Access Token** and approve for your Page and Instagram account.
4. Open **Tools → Access Token Debugger**, paste that token, and click **Extend Access Token**.
   Copy the long-lived token.
5. Back in Graph API Explorer, paste the long-lived token and run `GET me/accounts`.
   Find your Page and copy its `access_token` and `id`.
6. Paste that Page token into the Access Token Debugger. **Expires** should say **Never**.
7. In Graph API Explorer run `GET <page id>?fields=instagram_business_account` with the Page token.
   The `id` inside `instagram_business_account` is your Instagram user ID.
8. Add repository **secrets**:
   - `IG_ACCESS_TOKEN` – the Page token from step 5
   - `IG_USER_ID` – the ID from step 7

If you later change your Facebook password or remove the app, repeat steps 3–8.

## 4. First run

1. **Actions → Daily deals → Run workflow.** In a minute an issue appears with today's deals.
2. Tick one or two and **Close issue**. The issue gets a comment saying they're queued.
3. **Actions → Publish to Instagram → Run workflow**, tick **force**, run. Check Instagram.
4. **Settings → Pages** shows your site URL (like `https://<you>.github.io/<repo>/`).
   Put it in your Instagram bio.

## 5. Notifications

Install the GitHub mobile app and make sure you're watching this repo (**Watch → All activity**
or **Participating and @mentions** plus Issues). Failed runs email you automatically.

## Optional: go fully automatic

Add a repository **variable** `AUTO_PUBLISH` = `true`.

## Optional: AI illustrations for manual posts (free)

Until the Amazon API is on, manual posts can show an AI-generated scene of the product
(with "Illustration, not the actual product" in the footer) instead of a text-only graphic. Uses Cloudflare Workers AI's free
daily allowance (10,000 Neurons/day; each image is about 60).

1. Sign up free at **https://dash.cloudflare.com/sign-up**.
2. Copy your **Account ID**: Dashboard → **Workers & Pages** (or any domain overview), right side
   under "Account details" → Account ID.
3. Create a token: **https://dash.cloudflare.com/profile/api-tokens** → **Create Token** →
   **Workers AI** template (or Custom token with permission *Account → Workers AI → Read*) →
   Continue → Create. Copy the token.
4. Add repository **secrets** `CLOUDFLARE_ACCOUNT_ID` and `CLOUDFLARE_API_TOKEN`.
5. Run **Actions → Check setup**. The last step should say "Cloudflare illustration OK".

If the secrets are missing or Cloudflare fails, posts fall back to the text graphic and the
issue comment says so.

### More accurate pictures from a reference photo (free)

With a Brave Search API key, the pipeline looks up a web photo of the exact model (brand and model
name must match; Amazon photos are skipped), has AI describe it in words, and draws the picture from
that description. The photo itself is never saved or posted. If no matching photo is found, it uses
the title-only method above.

1. Sign up at **https://api-dashboard.search.brave.com** and choose the **Search** plan. It includes
   $5 of free credit each month (about 1,000 searches; this pipeline uses about 10 a day). Brave asks
   for a card to prevent abuse. At about 300 searches a month you stay inside the free credit.
2. **API Keys → Add API key**, copy it.
3. Add the repository **secret** `BRAVE_API_KEY`.

## Growth features: one-time steps

Everything below is optional; the pipeline works without it and switches each part on when it's ready.
Run **Actions → Check setup** after each step to confirm.

1. **Facebook cross-posts and weekly results.** Redo section 3, steps 3 to 8, adding the two extra
   permissions `pages_manage_posts` and `instagram_manage_insights`, and replace the `IG_ACCESS_TOKEN`
   secret. Check setup should then say "insights (weekly results): OK". To turn Facebook posts off,
   add repository variable `FACEBOOK_CROSSPOST` = `false`.
2. **Threads cross-posts.** In your Meta app: **Use cases → Add use case → Access the Threads API**,
   add `threads_basic` and `threads_content_publish`. Under **App roles → Roles** add your Threads
   account as a **Threads Tester**, then accept it in the Threads app (Settings → Account →
   Website permissions → Invites). In the Threads use case settings, generate a token for your
   account (the User Token Generator), and add repository secret `THREADS_ACCESS_TOKEN` (that token).
   `THREADS_USER_ID` is optional; without it the token's own account is used. The weekly job refreshes it; its issue will
   tell you if you ever need to paste a new one.
3. **Tracking IDs per channel.** In Associates Central → Account settings → **Manage tracking IDs**,
   add e.g. `yourname-fb-20` and `yourname-th-20`. Put them under `tracking_ids` in `config.yml`.
   Reports → Tracking ID summary then shows which channel earned each click.
4. **Comment to Message.** On a computer, Meta Business Suite → Inbox → Automations →
   **Comment to Message**: keyword `LINK`, reply with your link page URL. Then set
   `brand.comment_keyword: LINK` in `config.yml` so captions say "Comment LINK and I'll send you the link".
5. **Profile.** Name field: `Clicksnagsave | Unique Tech Finds`. Bio: "Unique tech finds on Amazon,
   30%+ off. New picks daily." plus the link page URL. Pin a "How to shop our deals" post.
6. **Story link stickers (optional, 1 minute).** Stories are posted automatically, but the API can't add
   link stickers. To add one, repost the day's Story from the Instagram app with a Link sticker
   pointing at the link page, and save it to a "Deals" Highlight.
7. **Influencer Program.** Reapply in 30 to 60 days, once the weekly results show steady engagement.

## More growth automations: one-time steps

8. **Comment auto-replies.** Your Instagram token also needs `instagram_manage_comments`. Make a new
   token as in section 3 with that permission added, and replace `IG_ACCESS_TOKEN`. Check setup should
   say "comment replies: OK". Replies are short, varied, only on your own posts from the last 3 days,
   never to LINK comments (Comment to Message handles those), links, tags or negative comments.
9. **Pinterest.** Switch your Pinterest account to a free **business account** (Settings → Account
   management → Convert to business). Go to **developers.pinterest.com → My apps → Connect app**, fill in
   the form (redirect URI `https://localhost/`), and request **Standard access** (with Trial access,
   pins are only visible to you). In the app, generate a token with `boards:read`, `boards:write`,
   `pins:read`, `pins:write` (the token generator also gives a refresh token). Add repository secrets
   `PINTEREST_APP_ID`, `PINTEREST_APP_SECRET` and `PINTEREST_REFRESH_TOKEN`. A board called
   "Unique Tech Finds" is created automatically. Optional: a Pinterest tracking ID in `config.yml`.
10. **Search engines (optional).** In Google Search Console add the property
    `https://rretsof21.github.io/amazon-deals-instagram/` and submit `sitemap.xml`.
11. **Drafts.** After you close the morning checklist, the bot's comment has ready-to-paste Reddit,
    Facebook group and collab DM drafts. Posting those stays manual on purpose.

## YouTube Shorts (free, optional)

The 1 PM Reel is also uploaded to YouTube as a Short, with #ad, the Associates disclosure, the
deal number and a link to the deals page in the description (YouTube descriptions can hold links).
It is marked as containing AI-generated imagery. Without these secrets nothing happens.

1. Make sure your Google account has a YouTube channel (youtube.com → profile → Create a channel).
   A brand channel named ClickSnagSave works well.
2. **https://console.cloud.google.com** → create a project (e.g. "ClickSnagSave") →
   **APIs & Services → Library** → enable **YouTube Data API v3**.
3. **Google Auth Platform → Branding/Audience** (OAuth consent screen): User type **External**,
   app name "ClickSnagSave uploader", your email. Under **Audience**, click **Publish app**
   (In production). Otherwise Google expires the login after 7 days. Google doesn't need to verify the app for your own use.
4. **Clients → Create client** → type **Web application** → under *Authorized redirect URIs* add
   `https://developers.google.com/oauthplayground` → Create. Copy the **Client ID** and **Client secret**.
5. Open **https://developers.google.com/oauthplayground** → gear icon (top right) → tick
   **Use your own OAuth credentials** → paste the Client ID and secret.
   In *Step 1*, type `https://www.googleapis.com/auth/youtube.upload https://www.googleapis.com/auth/youtube.readonly`
   in the box → **Authorize APIs** → pick the account/channel → on "Google hasn't verified this app"
   click **Advanced → Go to ClickSnagSave uploader** → Allow.
   In *Step 2* click **Exchange authorization code for tokens** and copy the **Refresh token**.
6. Add repository **secrets** `YOUTUBE_CLIENT_ID`, `YOUTUBE_CLIENT_SECRET`, `YOUTUBE_REFRESH_TOKEN`.
7. Run **Actions → Check setup**: it should say `[youtube] OK`.
8. **Make the Shorts public:** Google keeps videos uploaded through a new, unaudited API project
   private until the project passes YouTube's free API compliance audit. Submit
   https://support.google.com/youtube/contact/yt_api_form (choose the audit/quota form, describe
   "uploads my own daily product Short to my own channel"). Until it's approved, Shorts upload as
   private and you can't make them public in YouTube Studio.
