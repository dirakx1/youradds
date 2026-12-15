# youradds subscription plans: draft with cost model

**Status: draft, 2026-12-08. Not published, not in the product.** Prices are proposals. Everything marked **[ASSUMED]** is an estimate that must be replaced with a measured number before launch.

## 1. Main decisions

1. **Video and scenes are included in the plans and paid by youradds (owner decision, 2026-12-08).** The customer does not need a Higgsfield account or key. Monthly quotas per plan (section 5) are enforced in code, and extra clips are sold as top-up packs. Margin at full use is 55 to 73%, at typical use 84 to 91%. Open items: Higgsfield's terms on commercial use and resale are unconfirmed (see `docs/higgsfield-marketing-studio-findings.md`), our account needs a prepaid balance, and the app currently only uses the user's own key (the server key, `config.py` line 57, must be enabled in code).
2. **Two Claude models.** Sonnet 5.5 for copy, the Copiloto, the Optimizador and plans. Haiku 5.5 for the small checks (image quality check, person/animal detection) and WhatsApp replies, after a quality test. This cuts Claude cost 40 to 60% on the heavy plans.
3. **Hard monthly limits per plan**, shown in the app. Without limits the WhatsApp bot (the biggest Claude cost) has no ceiling.
4. **Prices in COP, quoted with IVA included.** All margins below are after 19% IVA and about 4% payment fees. **[CONFIRM with the accountant: IVA treatment, Kube.ai LLC invoicing, gateway fees.]**

## 2. Unit costs

### Claude (Anthropic API list prices, from the model table in the API skill)
| Model | Input $/1M tokens | Output $/1M tokens |
|---|---|---|
| Sonnet 5.5 (`AI_MODEL` today) | 2.00 | 10.00 |
| Haiku 5.5 | 0.10 | 0.50 |

Cost per action. **[ASSUMED: token sizes are my estimates from reading `ai.py`. Production has no `ANTHROPIC_API_KEY` yet, so nothing has been measured. Log `response.usage` and replace these.]**

| Action | Tokens in / out | Sonnet 5.5 | Haiku 5.5 |
|---|---|---|---|
| Ad copy for one creative | 2,500 / 700 | $0.0120 | |
| Image quality check (vision) | 2,000 / 150 | $0.0055 | $0.0003 |
| Copiloto message | 3,500 / 500 | $0.0120 | |
| Optimizador run | 3,000 / 800 | $0.0140 | |
| Campaign plan | 2,500 / 1,500 | $0.0200 | |
| Video prompt | 1,500 / 400 | $0.0070 | |
| WhatsApp reply | 3,000 / 200 | $0.0080 | $0.0004 |

Prompt caching (a stable system prompt and business knowledge base first) can cut WhatsApp and Copiloto input cost further. Not counted here.

### Higgsfield (paid by the customer under the recommended model; numbers are from our tests and the app's estimator)
| Item | Cost |
|---|---|
| Premium product scene, 2K, one aspect ratio | $0.373 (a Meta run is usually 3 ratios, about $1.12) |
| Avatar video, Cinema Studio 4.0, 5 s, 480p, 9:16 | about $1.08 |
| Text-to-video, Seedance 2.5, 5 s, 720p, 9:16 | about $2.43 (`$0.46`/s) |
| Standard creative background image | **[ASSUMED: under $0.10, price not checked]** |

### Infrastructure (monthly) **[ASSUMED: confirm each against the real invoices]**
| Item | Today | At about 100 users |
|---|---|---|
| EC2 server | the box has 908 MB RAM; cutout and video renders already run out of memory | 2 GB or more: about $17 to $35 |
| Database (Supabase) | | possibly the paid tier: about $25 |
| Login (Clerk) | | free to a few thousand active users, then paid |
| Email (SES), domain, backups, monitoring | | about $10 to $20 |
| **Total fixed** | about $20 to $60 | **about $60 to $120** |

## 3. Proposed plans

Prices include IVA. USD at an assumed 4,000 COP per dollar **[ASSUMED]**.

| | **Prueba** (14 days) | **Arranque** | **Crece** | **Pro** |
|---|---|---|---|---|
| Price per month | free | COP 79.000 (about $20) | COP 149.000 (about $37) | COP 349.000 (about $87) |
| Ad platforms connected | 1 | 1 | 3 | 3, up to 5 ad accounts |
| Creatives per month | 10 | 40 | 150 | 500 |
| Copiloto messages | 10 | 30 | 100 | 300 |
| Optimizador | once | weekly | daily | daily, per account |
| Campaign plans | 1 | 2 | 10 | 30 |
| **Video clips per month (5 s, standard 480p)** | 0 | **3** | **5** | **10** |
| **Video seconds per month** | 0 | **15 s** | **25 s** | **50 s** |
| Premium product scenes per month | 0 | 0 | 10 | 20 |
| WhatsApp bot replies | no | no | 500 | 2,000 |
| Approvals / client mode | no | no | no | yes |
| Support | email | email | email | priority |

The managed service (we run the client's ads, `docs/managed-service-terms-draft.md`) is separate. Fee model still open: flat fee, percentage of ad spend, or both.

## 4. Margin per plan (Claude only, Higgsfield on the customer's key)

Net revenue = price / 1.19 minus 4% fees. "Full use" is every limit used every month. "Typical" is 35% of the limits **[ASSUMED]**. "Sonnet only" uses Sonnet 5.5 everywhere. "With Haiku" moves the quality check and WhatsApp replies to Haiku 5.5.

| Plan | Net revenue | Claude, full use (Sonnet / with Haiku) | Margin at full use | Claude, typical (Sonnet / with Haiku) | Margin at typical use |
|---|---|---|---|---|---|
| Arranque | $15.93 | $1.19 / $0.98 | 92% / 94% | $0.42 / $0.34 | 97% / 98% |
| Crece | $30.05 | $8.59 / $4.00 | 71% / 87% | $3.00 / $1.40 | 90% / 95% |
| Pro | $70.39 | $31.05 / $13.24 | 56% / 81% | $10.87 / $4.63 | 85% / 93% |

Reading it: the WhatsApp bot is what drives Claude cost (500 and 2,000 replies). On Sonnet only, Pro at full use falls to 56%. With Haiku for those replies it is 81%. So the WhatsApp reply model decision matters most. Test Haiku 5.5 on real Spanish sales conversations before committing.

## 5. Videos and scenes included per month (youradds' Higgsfield account)

Clip = avatar video, Cinema Studio 4.0, 5 s, 480p, 9:16, $1.08. Scene = premium product scene, one ratio, $0.373. Seconds can be split any way (one 10 s clip = two 5 s clips). HD (1080p) counts 5x against the seconds **[ASSUMED from the skit test: 10 s cost $1.18 at 480p and about $6.5 at 1080p]**. Unused clips do not roll over.

| Plan | Clips (5 s) | Seconds | Scenes | Higgsfield cost | Claude + Higgsfield, full use | Margin, full use | Margin, typical (35%) |
|---|---|---|---|---|---|---|---|
| Arranque | 3 | 15 s | 0 | $3.24 | $4.22 | 73% | 91% |
| Crece | 5 | 25 s | 10 | $9.13 | $13.13 | 56% | 85% |
| Pro | 10 | 50 s | 20 | $18.26 | $31.50 | 55% | 84% |

Claude cost uses the Haiku mix from section 4. Prueba gets no clips (trial abuse would cost $1.08 each).

**Top-up pack:** 5 clips of 5 s (25 s) for COP 59.000, cost about $5.40, margin about 55%.

**Risks of spending from our own account:** a hard per-user counter checked before every generation (otherwise one user can spend more than the plan price); Higgsfield rate limits or moderation affect all users at once; prepaid balance in USD; resale and commercial-use terms unconfirmed.

## 6. Fixed costs and break-even

Assumed mix at launch: 50% Arranque, 35% Crece, 15% Pro, typical use, Haiku for light tasks.
- Average gross price about $36 per user per month, contribution about $25 per user (Claude and Higgsfield included).
- Fixed costs of $60 to $120 are covered by **3 to 5 paying users**.
- At 100 paying users: about $3,600 gross per month, about $2,500 contribution, about $2,400 after infrastructure.

## 7. Risks and what to do before launch

1. **Measure Claude usage.** Add the `ANTHROPIC_API_KEY` (owner task), log `response.usage` per user and action, and recompute section 2. The model assumes my token estimates are within 2x.
2. **Enforce limits in code.** Counters per user per month for creatives, Copiloto, plans, WhatsApp replies. Trial abuse: one trial per phone or ad account.
3. **Test Haiku 5.5** on WhatsApp replies and the quality check. Keep Sonnet for the first reply of a lead if quality drops.
4. **Higgsfield terms:** confirm whether customers may use the output commercially and whether we may resell credits.
5. **Server size:** move to 2 GB or more before selling the plans that include video and cutout, or those features crash the app.
6. **Currency:** Claude and Higgsfield bill in USD, plans in COP. A 10% move in the exchange rate removes about 1 to 3 margin points on the heavier plans; review prices twice a year.
7. **Taxes and invoicing:** confirm with the accountant before publishing prices.

## 8. How the allowances work in the app (built 2026-12-08, not deployed)

- **Server key:** set `SHARED_HIGGSFIELD=true` and `HIGGSFIELD_API_KEY` (id:secret) in the server environment. Without both, nothing changes: users still need their own key. A user who connects their own Higgsfield key is never limited (their balance, their money).
- **Plan per account:** new column `users.plan` (default `prueba`). Set it with `python -m app.plans set <user id or email> <prueba|arranque|crece|pro>` or, as staff, `POST /api/staff/accounts/{id}/plan`. There is no billing yet, so plans are assigned by hand.
- **Allowances** (`backend/app/plans.py`, same numbers as section 5): video seconds 0 / 15 / 25 / 50, premium product scenes 0 / 0 / 10 / 20, standard scene backgrounds 10 / 40 / 150 / 500 **[ASSUMED: background image cost not measured]**. They reset on the 1st of each month (UTC). A video uses seconds in proportion to its Higgsfield price, so a 5 s 480p avatar clip is 5 seconds and a dearer clip (720p, or text-to-video) uses more.
- **Reserve and refund:** the allowance is taken before generation (a request that does not fit gets HTTP 402 with a clear message) and given back when a clip fails, is canceled, or a scene is rejected. A clip that timed out locally keeps its seconds until it ends for good.
- **Ledger:** table `usage_events` (reservations positive, refunds negative). `GET /api/plan` returns plan, limits, used and remaining; the video and Studio forms show what is left.
- **14-day trial:** `users.trial_ends_at` is set to sign-up + 14 days (existing accounts got 14 days from the migration, so nobody is cut off on release). After it, an account with no paid plan is `vencida`: no allowance on the server key. With `BILLING_ENFORCED=true`, `vencida` accounts also cannot use Claude or Higgsfield features (creatives, video, Copiloto, campaign plans, AI copy); the Plan page stays open and accounts managed by youradds are exempt. Not enforced: one trial per phone or ad account.
- **Payments (Stripe Checkout, hosted by Stripe):** `STRIPE_SECRET_KEY` and `STRIPE_WEBHOOK_SECRET` in the server environment; webhook URL `https://youradds.co/api/billing/webhook` with events `checkout.session.completed`, `customer.subscription.created`, `customer.subscription.updated`, `customer.subscription.deleted`, `invoice.paid`, `invoice.payment_failed`. Prices are COP, created inline at checkout (no dashboard products). Only the signed webhook changes a plan or credits a pack; each event is processed once. Failed payment: plan kept (`past_due`) while Stripe retries, the customer gets an email and a banner. Cancel: back to `prueba` (trial over, so `vencida`). In the Stripe customer portal enable only "cancel subscription" and "update payment method" (plan switching cannot work with inline prices: to change plan, cancel and choose again).
- **Top-up pack:** 25 video seconds for COP 59.000, credited by the webhook, valid with any plan and an expired trial, no monthly reset. The monthly allowance is used first, then the pack. Refunds go back to the pack first.
- **HD (1080p):** selectable on the video form, billed by the real Higgsfield price so it uses about 5 times the seconds (28 instead of 5 for a 5 s clip), with its own per-video cap `VIDEO_HD_MAX_USD` (default $8). Photos with a person or animal are made at 720p (Cinema Studio has no 1080p) and priced as 720p.
- **Low-balance alert:** active only on the server key. Three signals: Higgsfield refuses a generation for balance, an hourly probe says the balance is empty, or the estimated balance (the number staff enter on the Staff page minus what the usage ledger has spent since) falls below `HIGGSFIELD_LOW_USD` (default $25). One email per day to `STAFF_EMAILS` while it lasts and a banner for staff. Higgsfield has no balance API, so enter the real balance after each top-up. Scene rejections by our quality check are refunded to the customer but still billed by Higgsfield, so the estimate runs slightly high.
- **Still not built:** tax invoices (DIAN e-invoicing), a self-service plan change in the app, enforcement of the non-Higgsfield plan limits (creatives, Copiloto, campaign plans, WhatsApp replies per plan), one trial per person, a refund flow.
