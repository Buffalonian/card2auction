# card2auction

Watch a local inbox folder, identify hockey / baseball / basketball cards with a **local LLM** ([ToshLLM](https://toshllm.com/)), auto-list them as **$0.99 eBay auctions**, then move the photos into dated archive folders.

Python pipeline (not a free-form agent): `pending → identifying → identified → listing → listed`.

## Quick start

```bash
cd card2auction
python3.12 -m venv .venv
source .venv/bin/activate
pip install -e .
cp .env.example .env
# edit .env — at least ToshLLM + eBay fields when ready to list
card2auction
```

Open [http://127.0.0.1:8765](http://127.0.0.1:8765). Drop images into `data/inbox/`.

### Photo naming

- Preferred: `card_F.jpg` + `card_B.jpg`, or `foo_front.jpg` / `foo_back.jpg`
- Otherwise: consecutive files pair as front then back

Archive folder after list:

`data/listed/{Month}-{dd}-{yy}-{listingId}-{Lastname}-{sport}/`

## ToshLLM

1. Launch **ToshLLM.app** and start the local server (default `http://127.0.0.1:8080`).
2. Load a **vision-capable** GGUF (text-only models cannot read card photos).
3. Set `TOSHLLM_MODEL` in `.env` to the model id from `GET /v1/models` (or leave blank to use the first).
4. If API protection is on, put the key in `TOSHLLM_API_KEY`.

## eBay setup (what you do on eBay’s side)

card2auction uses **your** developer keyset and **your** seller account. Nothing is shared.

### 1. Join the developer program and create an app keyset

1. Go to [https://developer.ebay.com/](https://developer.ebay.com/) and sign in with your eBay account.
2. Open **Application Keys** (My Account → Application Keys).
3. Create a keyset:
   - Start with **Sandbox** to practice.
   - Create a **Production** keyset when you are ready for real auctions.
4. Copy these into `.env`:
   - `EBAY_APP_ID` (Client ID)
   - `EBAY_CERT_ID` (Client Secret)
5. Set `EBAY_SANDBOX=true` for sandbox, `false` for production.

### 2. Production keyset: Marketplace Account Deletion

For **Production** keys, eBay requires you either:

- Subscribe to **Marketplace Account Deletion** notifications, **or**
- Apply for an **exemption** (common for local desktop tools that do not store eBay user data on a server).

Do this from the keyset / Alerts & Notifications area in the developer portal. Sandbox can be used while that is pending.

### 3. Create an RuName (OAuth redirect / Accept URL)

1. In the same keyset, open **User Tokens** / **Get a Token from eBay via Your Application**.
2. Add a **Redirect URL name (RuName)**.
3. You can leave the “auth accepted” URL as eBay’s built-in success page (card2auction expects you to paste the `code` from the browser).
4. Put the RuName value in `.env` as `EBAY_RU_NAME`.

### 4. Connect your seller account (OAuth)

1. Run `card2auction` with App ID / Cert / RuName set.
2. Open **Connect eBay** in the monitor (or `/ebay/connect`).
3. Sign in and approve scopes (`sell.inventory`, `sell.account`, `commerce.identity.readonly`).
4. On the success page, copy the `code` query param (or the whole URL).
5. Open **paste eBay code** (`/ebay/callback`), submit it.
6. The app stores `EBAY_REFRESH_TOKEN` in `.env` (~18 months). Access tokens refresh automatically.

### 5. Seller Hub business policies (required to publish)

eBay Sell Inventory listings need existing business policies — card2auction does not invent shipping rates inline.

1. In [Seller Hub](https://www.ebay.com/sh/landing) ensure **Business policies** are enabled (Payment / Shipping / Returns).
2. Create (or reuse):
   - A **fulfillment / shipping** policy (e.g. cheap card mailer / first class)
   - A **payment** policy
   - A **return** policy
3. Create an **inventory location** (ship-from address) if you do not have one.
4. Copy the policy IDs and location key into `.env`:

```env
EBAY_FULFILLMENT_POLICY_ID=...
EBAY_PAYMENT_POLICY_ID=...
EBAY_RETURN_POLICY_ID=...
EBAY_LOCATION_KEY=...
```

Tips to find IDs:

- Seller Hub → Account → Business policies (open each policy; ID often appears in the URL or API).
- Or call eBay Account API once authenticated:
  - `GET /sell/account/v1/fulfillment_policy`
  - `GET /sell/account/v1/payment_policy`
  - `GET /sell/account/v1/return_policy`
  - `GET /sell/inventory/v1/location`

### 6. Auction defaults

```env
AUCTION_START_PRICE=0.99
AUCTION_DURATION=Days_7
EBAY_MARKETPLACE=EBAY_US
AUTO_LIST=true
```

Listings use category **261328** (Sports Trading Card Singles), format **AUCTION**.

### Checklist

| Step | Done when |
| --- | --- |
| Developer account + keyset | App ID + Cert ID in `.env` |
| RuName | `EBAY_RU_NAME` set |
| OAuth connect | `EBAY_REFRESH_TOKEN` saved |
| Business policies + location | four policy/location env vars set |
| ToshLLM vision model running | `/health` shows toshllm ok |
| Sandbox dry-run | `EBAY_SANDBOX=true` until you trust titles |

## Monitor (thin FastAPI ops UI)

Local only (`127.0.0.1:8765`) — not a product SPA.

### Onboarding (`/setup`)

1. **Keys** — App ID, Cert ID, RuName, sandbox/production → saved to `.env`
2. **Sign in** — Connect eBay OAuth → paste code/URL → refresh token saved
3. **Policies** — pick fulfillment / payment / return / location from Account API
4. **Verify** — publish a throwaway `$0.99` “DO NOT BUY” auction, then withdraw

Until setup is ready, `/` redirects to `/setup`. Use `/?skip_setup=1` to open the monitor anyway.

### Ops

- `/` — gallery + statuses (auto-refresh)
- `/health` — HTML health; `/health.json` for machines
- `/ebay/status` — policy/location dump
- `/ebay/fees.json?sold_price=10` — trading-card fee sketch
- `/ebay/orders.json` — recent orders
- Card page — comps, fee sketch, retries

Reconnect eBay after scope upgrades so consent covers Browse / Fulfillment.

## Layout

```text
src/card2auction/
  watcher/     inbox watch + stable-size wait
  pairing.py   front/back pairing
  identify/    LLM plugin (ToshLLM)
  ebay/        OAuth + AUCTION list
  pipeline.py  identify → list → move
  web/         FastAPI monitor
data/inbox/    drop photos here
data/listed/   archived after list
```

## Notes

- Inspired by domain ideas from [cardloader](https://github.com/Ximilar-com/cardloader) (Apache-2.0); this app is a separate Python codebase and lists **auctions**, not fixed-price drafts.
- Overnight / multi-hour runs are expected on local Intel + ToshLLM. SQLite status + SKU make listing idempotent across restarts.

## License

[MIT](LICENSE) — Copyright (c) 2026 John Waller. Use it, fork it, sell cards with it.
