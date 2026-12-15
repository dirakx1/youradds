# Meta App Review: permission justifications and screencast scripts (draft, 2026-12-15)

App: youradds (App ID 2255921884952906). Operator: see "Legal name" below before filling anything in.
Permissions requested at login: `ads_management`, `ads_read`, `business_management`, `pages_show_list`,
`pages_read_engagement`, `pages_manage_ads`, `instagram_basic` (see `SCOPES` in `backend/app/oauth_meta.py`).
Not requested now: any WhatsApp permission (the WhatsApp agent uses the customer's own WhatsApp credentials).

## 0. Legal name: fix this before Business Verification

The documents say three different things:

| Where | Name |
|---|---|
| Articles of Organization (New Mexico SOS, file 3058262, filed 2025-05-03) | **Kube.ai LLC** |
| IRS EIN letter CP 575 G (EIN 32-0811809, 2025-05-14) | **KUBE AI LLC** (sole member Rafael Ortiz) |
| youradds about / terms / privacy pages | **KubeAI LLC** |

Meta compares the name on the website, in the portfolio and on the documents. The legal name is the one on the
Articles: **Kube.ai LLC**, a New Mexico LLC (not Florida), with principal place of business 8325 NE 2nd Ave, Ste 349,
Miami, FL 33138. The EIN letter's "KUBE AI LLC" is the IRS's capitalised rendering of the same name, which is normal.
Use "Kube.ai LLC" in the Meta portfolio, in Business Verification and on the legal pages, and describe the
Articles as the proof of legal existence and the EIN letter as tax proof. The Articles list the manager's address in
Bogotá and a registered agent in Albuquerque, which is fine; the business address is the Miami one.

## 1. Text for the "How will your app use this permission" boxes

Use the same short description of the app in every box:

> youradds is a web app for small businesses in Latin America. The business owner connects their own Facebook
> account, chooses their ad account and Facebook Page, and youradds helps them create, launch, monitor and optimize
> Meta ads. Every campaign is created paused. Nothing is spent until the owner (or, for accounts managed by our staff,
> the owner through an approval request) presses Activate. Data is used only for the connected owner's own account.

### ads_management
> youradds creates and manages ads in the ad account the user selects: it creates a campaign, ad set, ad image and
> ad creative, and an ad, all in PAUSED status, and later lets the user pause or resume a campaign and change its daily
> budget. These are the Marketing API calls `POST /act_{id}/campaigns`, `/adsets`, `/adimages`, `/adcreatives`, `/ads`
> and `POST /{campaign_id}` (status, daily_budget). Without this permission the user could not publish or control the
> ads they design in youradds. We never spend without an explicit user action, and budget increases need the account
> owner's approval when staff operate the account.

### ads_read
> youradds reads the user's campaigns and their results (impressions, clicks, spend, conversions) with
> `GET /act_{id}/campaigns` and `GET /act_{id}/insights`, and the account currency and minimum budgets. It shows them on
> the dashboard, imports existing campaigns so the user does not start from zero, and uses the last days of results to
> recommend budget changes the user can accept or ignore. Data is shown only to the account that connected it.

### business_management
> Many of our users run their ads from a Business portfolio. youradds needs this permission to list the ad accounts
> the user can access through their portfolio (`GET /me/adaccounts`) so they can choose which one to connect, and to
> operate an ad account that the user has deliberately shared with the youradds business portfolio when they ask our
> team to manage their ads (partner sharing). We read only the accounts the user selects.

### pages_show_list
> An ad must be published from a Facebook Page. youradds lists the Pages the user manages (`GET /me/accounts`) so they
> choose which Page their ads run as. Nothing is posted to the Page.

### pages_read_engagement
> Used together with `pages_show_list` to read the basic details of the chosen Page, its name and the Instagram
> business account linked to it, so the ad can be shown with the right Page and Instagram identity. We do not read
> posts, comments or audience data. (Before submitting, test whether the flow still works without this permission;
> if it does, remove it from the login configuration and from this list.)

### pages_manage_ads
> To create an ad creative that runs as the user's Page, the Marketing API requires permission on the Page
> (`POST /act_{id}/adcreatives` with `object_story_spec.page_id`). youradds uses it only to run the ads the user
> created, as that Page, with the user's link and call to action. It never publishes organic posts.

### instagram_basic
> After the user chooses a Page, youradds reads the Instagram business account linked to it (id and username) so the
> user's ads can also run from their Instagram profile. We do not read Instagram media or messages.

## 2. Data handling answers (the form asks these)
- Why we need the data: to publish and report on the user's own ads; no other purpose; never sold or used for ads about
  other businesses.
- Storage: access tokens are stored encrypted on the server; Meta data is kept while the account is connected.
- Deletion: the user can disconnect on the Connections page; Meta's data-deletion callback
  (`https://youradds.co/api/oauth/meta/data-deletion`) and deauthorize callback
  (`https://youradds.co/api/oauth/meta/deauthorize`) remove the saved connection; instructions at
  `https://youradds.co/en/data-deletion/`.
- Privacy policy: `https://youradds.co/en/privacy/`. Terms: `https://youradds.co/en/terms/`.

## 3. Reviewer instructions (paste in "Notes for reviewer")
> 1. Open https://youradds.co/en/ and sign in with the test account below (email + password, no Meta login needed).
> 2. Go to Connections, press "Connect with Facebook" and approve the permissions. Choose the test ad account and Page.
> 3. Open Studio, create a plan and creatives, and press "Publish as paused". The campaign appears in your ad account
>    in PAUSED status.
> 4. Open Campaigns to see imported campaigns and the Dashboard for results.
>
> Test account: `<email>` / `<password>` (create it with the account type the reviewers will use, and keep it free of
> real data). The test ad account has no payment method, so nothing can be spent.

Prepare for the reviewers: a youradds test account, a Facebook test user or a real one with a role on the app
(Developer or Tester), a Page, an ad account (a sandbox ad account is best), and a brand saved in the account.

## 4. Screencast scripts (one video can serve several permissions if the review form lets you attach it to each; make
## the cuts clear and add captions naming the permission)

Rules for all videos: 1080p, English UI (use /en/), no cursor jumping, captions, narrate or caption in English, show the
browser URL bar (youradds.co) and the Facebook permission dialog, do not show tokens or personal data.

### Video A: login, permissions and account choice (pages_show_list, pages_read_engagement, instagram_basic, business_management, ads_read)
1. (0:00) Caption "youradds, Connections page". Show https://youradds.co/en/ signed in, open Connections.
2. Press "Connect with Facebook". Show the Facebook dialog slowly and read the requested permissions aloud or caption them.
3. Approve. Back in youradds, show the chooser: the list of ad accounts (business_management / ads_read) and Pages
   (pages_show_list), caption "pages_show_list: choose the Page the ads run as".
4. Select an ad account and Page. Show the connected state with the Page name and the linked Instagram account
   (pages_read_engagement, instagram_basic).
5. Open Campaigns and press "Test & import campaigns": existing campaigns appear (ads_read). Open the Dashboard and show
   spend / clicks (ads_read, insights).

### Video B: create and publish paused ads (ads_management, pages_manage_ads)
1. Open Studio. Show the saved brand (or fill a product by hand), pick a goal and press the plan button.
2. Show the generated campaign and creatives, then press Publish / create creatives.
3. Switch to Meta Ads Manager (browser tab, real facebook.com) and show the new campaign, ad set and ad in PAUSED
   status, with the ad shown as the chosen Page (pages_manage_ads) and with the Instagram account.
4. Back in youradds, press Activate on the campaign. Show the confirmation, then in Ads Manager show it Active.
   Pause it again from youradds and show it Paused (ads_management: status).
5. Change the daily budget in youradds and show the new budget in Ads Manager (ads_management: budget).

### Video C: disconnect and data deletion
1. Connections, press Disconnect, show the connection is removed.
2. Open https://youradds.co/en/data-deletion/ and show the instructions. Mention the deauthorize and data deletion
   callbacks are registered in the app settings (show the Meta app dashboard, Settings, Advanced).

## 5. Before you submit
- Business Verification shows Verified; the app is linked to that portfolio; the legal name is consistent (section 0).
- Fix the privacy page's vague retention text and use the legal name.
- Run Videos A and B once as a tester first. Anything that fails on camera will fail in review.
- Every permission you list must be visible in at least one video. Remove permissions you cannot demonstrate.
- Reviewers often reject for: the test login not working, the screencast not showing the Facebook dialog, or a permission
  not visibly used. Re-check these three.
