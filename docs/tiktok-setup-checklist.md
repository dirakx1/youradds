# TikTok setup checklist (owner steps)

Menu names on TikTok's portals change from time to time. Where a step says "look for", match the idea, not the exact wording. Never paste tokens in chat or commit them; they go only in the Connections page or the server env file.

## A. Your advertiser account (needed for everything)

- [ ] Create or sign in to **TikTok For Business** (ads.tiktok.com) with the email you want to own the account.
- [ ] Create an **Ads Manager advertiser account**. Choose the business country (Colombia) and the **currency**. The currency cannot be changed later, so decide now and check that it matches the currency youradds uses for budgets (`COP` by default).
- [ ] Fill in the business info (company name, website, industry). Ads are not approved without a website or a landing page.
- [ ] Add a **payment method** (Billing / Payments). Without it, activation is refused. Paused campaigns can still be created.
- [ ] Note the **Advertiser ID** (the long number at the top of Ads Manager or under Account settings).
- [ ] Optional but recommended: create a **TikTok Business Center** (business-center.tiktok.com) and add the advertiser account to it. This is what the managed model will use later (partner sharing).

## B. Developer app (Marketing API)

- [ ] Go to the Marketing API portal (business-api.tiktok.com/portal) and sign in with the same TikTok For Business login.
- [ ] Register as a **developer** (name, email, company) if asked.
- [ ] Choose **My Apps, Create an app**:
  - App name: `youradds`
  - Description: AI ads manager that helps small businesses create, publish and review ad campaigns
  - Website: `https://youradds.co`
  - Privacy policy: `https://youradds.co/en/privacy/`; terms: `https://youradds.co/en/terms/`
  - Redirect URL: `https://youradds.co/api/oauth/tiktok/callback` (reserved for the OAuth step we build later; you can add it now or edit it later)
- [ ] Request these permission groups (look for the equivalents): **Ad Account Management**, **Ads Management** (campaigns, ad groups, ads), **Reporting**, **Creative Management** (video and image upload), **Audience** only if offered by default.
- [ ] Save the **App ID** and **Secret**. The secret goes only in the server env file, later.
- [ ] Submit the app for **review**. For your own advertiser account you can often test before approval; multi-user and managed use need the approved app. Prepare a short **screencast** of the flow (connect, create paused campaign, review).

## C. Get an access token for your own account (first test)

Two options. Use the sandbox first, because it spends nothing.

**Option 1: Sandbox (recommended first)**
- [ ] In the portal, open the app's **Sandbox** section and create a sandbox advertiser.
- [ ] Copy the **sandbox Advertiser ID** and the **sandbox access token** it shows.
- [ ] Sandbox calls use a different base URL (the portal shows it). Tell me the host only, not the token, and I'll point `TIKTOK_API_URL` at it.

**Option 2: Your real advertiser**
- [ ] Open the app's **Authorization URL** (portal, your app, Advertiser authorization), sign in, and approve your advertiser account.
- [ ] You are redirected with an `auth_code`. Exchange it for an access token (portal "Get access token" tool, or `POST /open_api/v1.3/oauth2/access_token/` with App ID, Secret and the code). Marketing API tokens are long-lived, but they are revoked if you remove the authorization.
- [ ] Keep the token private. Paste it only into **Connections, TikTok Ads**.

## D. What you give me for phase 1

- [ ] Confirmation that the advertiser account exists and which currency it uses
- [ ] Whether you are using the sandbox or the real advertiser (and the sandbox base URL if sandbox)
- [ ] The token entered in Connections (not in chat), plus the Advertiser ID entered next to it
- [ ] Then: "Test & import campaigns", and I'll watch the logs

## E. Needed later (multi-user and managed)

- [ ] App review approved for the Marketing API
- [ ] Business Center verified (business documents)
- [ ] For managed mode: clients share their advertiser account with your Business Center as a partner, and you use a long-lived token for the Business Center. We will mirror the Meta partner flow.
- [ ] A TikTok **identity** (custom identity or a linked TikTok account) to publish ads, and video assets (9:16 MP4, within TikTok's size and length limits)
