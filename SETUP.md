# One-time setup (about 30–45 minutes)

Never paste keys into chat or commit them. Every key goes into
**Settings → Secrets and variables → Actions** in this repo.

## 1. Make the repo public and turn on Pages

Free GitHub Pages (your link-in-bio page) needs a public repo. Your secrets stay encrypted and hidden.

1. **Settings → General → Danger Zone → Change visibility → Public.**
2. **Settings → Pages → Build and deployment → Source: GitHub Actions.**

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

1. Go to **https://developers.facebook.com/apps** → **Create app**. Pick the use case for managing
   content on Instagram (or "Other" → "Business"). Name it anything, e.g. "Deals poster".
2. Open **Tools → Graph API Explorer**. Pick your app, choose **User Token**, and add these permissions:
   `instagram_basic`, `instagram_content_publish`, `pages_show_list`, `pages_read_engagement`,
   `business_management`. Click **Generate Access Token** and approve for your Page and Instagram account.
3. Open **Tools → Access Token Debugger**, paste that token, and click **Extend Access Token**.
   Copy the long-lived token.
4. Back in Graph API Explorer, paste the long-lived token and run `GET me/accounts`.
   Find your Page and copy its `access_token` and `id`.
5. Paste that Page token into the Access Token Debugger. **Expires** should say **Never**.
6. In Graph API Explorer run `GET <page id>?fields=instagram_business_account` with the Page token.
   The `id` inside `instagram_business_account` is your Instagram user ID.
7. Add repository **secrets**:
   - `IG_ACCESS_TOKEN` – the Page token from step 4
   - `IG_USER_ID` – the ID from step 6

If you later change your Facebook password or remove the app, repeat steps 2–7.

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
