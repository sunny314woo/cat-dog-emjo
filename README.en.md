# My Pet Stickers · Personalized Sticker Generator

[简体中文](README.md) · [English](README.en.md)

Create a set of nine stickers from 1–3 original photos of the same person or pet. The app first generates a personalized four-style preview. After the user chooses one style, it generates a nine-cell sheet using the original photos and that single style reference. Local image processing removes the background, separates subjects, arranges the stickers, adds optional captions, and exports the files.

- H5 website: [wisteriasoftware.uk/sticker/](https://wisteriasoftware.uk/sticker/)
- Production API: `https://api.wisteriasoftware.uk/sticker/api`
- Repository: [sunny314woo/cat-dog-emjo](https://github.com/sunny314woo/cat-dog-emjo), default branch `main`.
- This directory is an independent Git repository. Run its Git commands here, separately from the surrounding Wisteria Suite checkout.

## Contents

- [Current status](#current-status-documentation-updated-2026-10-26)
- [Product flow and entitlement rules](#product-flow-and-entitlement-rules)
- [Local development](#local-development)
- [Tests](#tests)
- [Architecture and repository map](#architecture-and-repository-map)
- [API overview](#api-overview)
- [Production configuration and deployment](#production-configuration-and-deployment)
- [Delivery formats and transparency acceptance](#delivery-formats-and-transparency-acceptance)
- [Troubleshooting](#troubleshooting)
- [Privacy and repository boundaries](#privacy-and-repository-boundaries)
- [Documentation](#documentation)

## Current status (documentation updated 2026-10-26)

The production status below comes from handoff records through **2026-10-20**. Production services were not rechecked for this documentation update.

The work/order changes passed local tests. The website frontend was published on 2026-10-20, and its three updated files matched the local files byte for byte at that time. The backend changes had been backed up and uploaded, but the last recorded check still required a service restart to load the new order workflow. The earlier v0.9 backend restart had already succeeded; these are separate releases.

On 2026-10-20, the public API still lacked `order_workflow`. The new frontend therefore blocked balance-based unlocks and purchases bound to a work. The implementation exists in this repository, but full production activation remains unconfirmed. A loaded backend must return `order_workflow=work_bound_packs_v1`. See the [work/order fulfillment handoff](docs/ai-handoff/order-work-fulfillment-2026-10-19.md).

| Area | Implemented behavior and acceptance boundary |
| --- | --- |
| Email and free trial | Production requires email verification before creation. Each normalized email has one free trial, with two chosen stickers available to download and share. |
| Two-stage generation | One personalized 2×2 style sheet, followed by one 3×3 sticker sheet using the selected style and original photos: two image-generation calls per completed set. |
| Existing-work unlock | Use one credit to unlock the same nine existing stickers. A new pack purchased from a work unlocks it and adds its unused credits to the account. Valid historical transactions with a full discount are supported. |
| Set credits | New packages grant 1, 2, or 3 set credits at USD base prices of $10.00, $18.99, and $19.99. One credit can unlock an existing work or fund a new set. A purchase bound to a work uses one credit for it and retains the rest. Purchase buttons require configured checkout and a verified price quote. |
| Works and orders | Each work has its own thumbnail, identifier, unlock state, and source order. Orders expose actual settlement amounts, credit usage, remaining credits, and related works. A zero balance does not remove access to unlocked works. |
| Delivery | The same nine stickers are exported as PNG, static GIF, and WebP at multiple sizes, with a ZIP and an email delivery queue. |
| Prompt adapter | `v0.9-human-silhouette` strengthens identity, pose variation, coordinated eyes, and complete clothing silhouettes. Deployment alone does not establish image-quality acceptance. |
| Asset retention | Generated works, including unpaid works, are currently retained with `EMJO_DEBUG_RETAIN_ASSETS=true`. A roughly 30-day cleanup policy is planned but not enabled. Original uploads follow separate privacy cleanup rules. |
| Known limitations | One historical paid set received an audited alpha-only repair that preserved all RGB pixels. General automatic matting, PNG display in ordinary Mac WeChat image messages, and the latest prompts' real output still require acceptance. |

The v0.9 service restart succeeded on **2026-10-19 at 17:04:39 China Standard Time (09:04:39 UTC)**. Subsequent loopback and public API checks confirmed the prompt version, email requirement, and retention settings for that release. See the [quality and repair handoff](docs/ai-handoff/quality-v09-matting-repair-2026-10-19.md).

The 3-set and 5-set payment mappings and public price quotes were checked. Successful price quotes do not establish that fresh real charges were tested for both products. Amounts, currency, and tax follow the Paddle checkout.

## Product flow and entitlement rules

1. Verify an email address and upload 1–3 original photos of the same subject. A group photo must identify a single subject; cropping is available when needed.
2. Generate one personalized 2×2 style sheet and crop it into four choices. All thirteen candidate styles remain in the catalog; the interface currently exposes four.
3. Generate one nine-cell sheet from the original photos and the selected single style reference. The second stage does not combine all four styles. There is no free-form user prompt or per-sticker AI repainting.
4. Process transparency locally, separate complete subjects, scale and arrange them, and optionally add fixed captions. Show protected previews before full access is granted.
5. An eligible first trial can claim any two stickers. The selection becomes fixed after confirmation. Using one existing credit or buying a pack from that work unlocks all nine stickers and queues delivery. The remaining credits stay in the account.
6. Later creation reserves one set credit, consumes it on success, and returns it after a technical failure. Accounts may purchase 1, 2, or 3 credits repeatedly. Free-trial eligibility follows the verified email across devices and sign-ins.

**One set means nine different expressions.** Different file formats and sizes do not count as extra sets. Each current creation produces one set; the project does not yet offer an existing library of 27 distinct expressions. Multi-set products are credits for separate uses, not a promise of 27 or 45 new images immediately after payment.

| Action | Delivered result | Effect on set credits |
| --- | --- | --- |
| First-work promotional unlock | The existing work's full set | No new creation credits; discount eligibility is separate. |
| Unlock with an existing credit | The existing work's full set | Uses one credit and records its source order. |
| Buy N credits bound to a locked work | Unlock that work first | Grants N, uses one, retains N−1. |
| Buy N credits without a work | Credits only; no new images yet | Adds N credits. |
| Create a new work with a credit | One new set after successful generation | Reserves one, consumes it on success, returns it after technical failure. |
| Download an unlocked work again | The same files | No further payment or credit consumption, subject to file availability and delivery policy. |

Payment authorization comes from signed notifications and server-side Paddle transaction verification. A browser checkout success event alone cannot grant access. A legitimate completed transaction with a full discount can unlock its associated work even when the payable amount is zero; missing or inconsistent discount evidence still requires review.

Repeated or concurrent unlocks of the same work must not consume extra credits. If another order has already unlocked the target when a purchase settles, all credits from the later purchase remain available. Refund handling follows the actual entitlement source and must not revoke a different valid order's access merely because both orders reference the same work.

The baseline is the [V2.3 overview](docs/PROJECT_OVERVIEW.md). Later explicit decisions override earlier conflicting descriptions: [two-stage generation](docs/product/IMPLEMENTATION_2026-10-03.md), [email and retention policy](docs/product/DECISIONS_2026-10-18.md), [quality requirements](docs/product/QUALITY_REVISION_2026-10-18.md), and [work/order relationships](docs/product/ORDER_WORKS_2026-10-19.md). Historical anonymous production flows, fixed style samples instead of personalized previews, and 24-hour deletion of unpaid works are superseded.

## Local development

Requirements: **Python 3.10+** and pip. The frontend has no npm installation or build step. Node.js is only needed for the JavaScript regression tests.

Clone the independent repository if needed:

```bash
git clone git@github.com:sunny314woo/cat-dog-emjo.git
cd cat-dog-emjo
```

From the repository root:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r server/requirements.txt
EMJO_DATA_DIR=.local-data EMJO_PUBLIC_URL=http://127.0.0.1:4173/sticker .venv/bin/python tools/run_local.py
```

Open [http://127.0.0.1:4173/sticker/](http://127.0.0.1:4173/sticker/). The local demo verification code is **`123456`**. Stop the process with `Ctrl+C`.

By default, `tools/run_local.py` runs the sample demo with fixed images. It stores private demo state in `.local-data/`.

The complete interface depends on FastAPI. Opening the HTML directly or serving only static files with `http.server` is insufficient. Keep the demo data directory separate from production data.

Chinese captions require a Chinese font even in the demo. macOS can use PingFang or STHeiti; Linux can use Noto CJK. Set `EMJO_FONT_PATH` to a suitable font file in other environments. Export fails when a usable font is missing rather than delivering images with missing glyphs.

To retain local generated assets while debugging, prefix the startup command with `EMJO_DEBUG_RETAIN_ASSETS=true`. This only changes that local process; it does not change server configuration.

Run `.venv/bin/python tools/run_local.py --test --provider openai` to use the real image API at [the local test page](http://127.0.0.1:4174/sticker/). The launcher reads `OPENAI_API_KEY` from the ignored `.env.image-test` file. The two image requests use API credits. A finished test work can be downloaded directly without signing in or checking out. See the [Chinese README](README.md#本机真实生图) for configuration and cost details.

## Tests

Install pytest as a development dependency. JavaScript tests use Node's built-in test runner and require no npm packages.

```bash
.venv/bin/python -m pip install pytest
EMJO_MODE=demo .venv/bin/python -m pytest tests -q
node --test tests/test_payment_monitor.cjs
```

The **2026-10-19 handoff** records 89 passing Python tests and 10 passing JavaScript tests. Coverage includes two-stage state transitions, claim permissions, durable and idempotent payment processing, work-bound unlocks, entitlement sources and refunds, retention, transparent exports, audited repairs, and failure recovery. This is a dated verification record; it does not imply that every documentation update reruns the entire suite.

That round also used public sample assets and the actual demo API to verify independent unlocks for two works, a balance change from 3 to 2, and order/work links. A simulated email status of `SENT` does not prove a production email was sent.

Most automated tests use demo storage and simulated providers. Passing them does not establish MySQL load capacity, real charging for every product, or acceptance of newly generated human or pet artwork.

For the 2026-10-26 documentation update, both READMEs were checked for local links, contents anchors, and shell example syntax. The actual local launcher was also checked with isolated temporary data: the page, four styles, catalog workflow flags, and documented inspection command passed. The full regression suite above was not rerun, and no real generation, payment, or email was triggered.

## Architecture and repository map

- **Frontend:** native HTML, CSS, and JavaScript.
- **Backend:** Python and FastAPI.
- **Production persistence:** an independent MySQL database accessed through pymysql and native SQL; no ORM.
- **Demo persistence:** private JSON snapshots.
- **External adapters:** Volcengine image generation, Paddle payments, and Resend email.
- **Image processing:** Pillow, subject separation, and local rembg/u2netp background removal in the recorded deployment. The image model is not advertised as producing native transparent output.

| Path | Responsibility |
| --- | --- |
| `index.html`, `styles.css`, `app.js`, `config.js` | H5 interface, client state, payment interaction, and public API routing. |
| `assets/` | Public sample and interface assets. |
| `config/catalog.json` | Thirteen styles, nine expression definitions, and product entitlements. |
| `PET_STICKER_PROMPTS.md`, `server/catalog.py` | Prompt specification and executable two-stage prompt adapter. |
| `server/main.py` | Routes, request checks, cookies, public file allowlist, and background task startup. |
| `server/service.py` | Accounts, jobs, claims, payments, credits, unlocks, retention, and delivery orchestration. |
| `server/providers.py` | Server-side image, Paddle, and Resend integrations. |
| `server/imaging.py`, `server/slicing.py`, `server/matting*.py` | Transparency processing, subject separation, layout, and multi-format export. |
| `server/store.py`, `server/schema.sql` | Demo storage and native-SQL MySQL persistence. |
| `deploy/` | Isolated service installation, configuration checks, routing support, and audited asset repair. |
| `tests/`, `tools/` | Regression tests, the local launcher, and catalog synchronization. |
| `docs/product/`, `docs/ai-handoff/`, `docs/research/` | Product decisions, deployment evidence, acceptance limits, and research. |

The low-concurrency MVP uses a short database mutex transaction for entitlements and notification state. External API calls and image processing run outside that transaction. Creation, payment/maintenance, and mail loops run within the independent backend service; the current implementation does not require Redis or Celery. Validate database and queue concurrency before adding workers.

The active prompt specification is **v0.5** in the first half of `PET_STICKER_PROMPTS.md`; the historical v0.1 appendix must not be injected into active templates. The current executable adapter identifies itself as `v0.9-human-silhouette`. Editing prompt text does not establish real-output acceptance. `tools/sync_catalog.py` rewrites the catalog, so inspect its changes before using its output.

## API overview

Production base: `https://api.wisteriasoftware.uk/sticker/api`.
Local base: `http://127.0.0.1:4173/sticker/api`.

Paths below are relative to that base. Identity uses an `HttpOnly` session cookie with `Secure` enabled in live mode. Work, order, and file access also enforce server-side ownership and entitlements. Swagger and OpenAPI pages are disabled.

| Method and path | Purpose |
| --- | --- |
| `GET /catalog` | Public styles, product availability, current identity, and workflow/version flags. |
| `GET /me`, `GET /account/history` | Entitlements, works, and orders. |
| `POST /auth/code`, `POST /auth/verify`, `POST /auth/logout` | Email verification and sign-out. |
| `POST /style-previews` | Multipart upload with `photos` (1–3 files), `request_id`, and optional caption, accessory, and calibration-consent fields. |
| `GET /generations/{jid}` | Poll creation state and available results. |
| `GET /style-previews/{jid}/{index}` | Read an owned style reference image. |
| `POST /generations/{jid}/style` | Select one style with JSON `{ "style": "<style ID from catalog>" }` and continue creation. |
| `DELETE /style-previews/{jid}` | Cancel a preview. |
| `POST /generations/{jid}/claim` | Lock an eligible free selection, for example `{ "cells": [1, 2] }`. |
| `POST /generations/{jid}/share` | Create a share link for an available sticker and format. |
| `POST /generations/{jid}/unlock` | Spend one available set credit to unlock a completed owned work. |
| `POST /checkout`, `GET /orders/{oid}` | Create or resume an order and read settlement status; checkout can bind `generation_id`. |
| `GET /files/{jid}/{name}` | Deliver an authorized preview, individual image, or ZIP using entitlement or signed-link checks. |
| `POST /webhooks/paddle` | Signed Paddle notification endpoint; real notifications are accepted only in live mode. |
| `POST /generations/{jid}/feedback` | Submit work feedback. |
| `DELETE /generations/{jid}/calibration` | Withdraw calibration consent and apply the associated cleanup. |

The legacy `POST /generations` route remains for compatibility. With `EMJO_REQUIRE_STYLE_PREVIEW=true` in production, it rejects attempts to bypass style selection. `POST /demo/unlock/{jid}` is demo-only and cannot replace production payment verification.

Inspect local workflow flags without signing in:

```bash
curl --fail --silent http://127.0.0.1:4173/sticker/api/catalog \
  | python3 -c 'import json,sys; d=json.load(sys.stdin); print({k:d.get(k) for k in ("workflow","order_workflow","pack_prompt_version","generation_requires_email","debug_retain_assets")})'
```

## Production configuration and deployment

Read [deploy/README.md](deploy/README.md), prioritizing its latest updates and linked handoffs. It retains installation history containing superseded paths and single-stage descriptions; do not copy those settings into the current service. The former `pet.wisteriasoftware.uk` site is historical.

The recorded backend is the independent `emjo.service`, bound to loopback port **8013**, with its own database and data directory. Do not modify or restart the account, voice, Outline, or other services on the same host.

Configuration names are documented in [.env.example](.env.example). Real values are injected into the service environment. The app does **not** automatically load a repository `.env`; systemd uses its `EnvironmentFile`, and manual startup must explicitly supply the required variables.

| Group | Main variables |
| --- | --- |
| Runtime and URLs | `EMJO_MODE`, `EMJO_PUBLIC_URL`, `EMJO_ASSET_URL`, `EMJO_DATA_DIR`, `EMJO_SESSION_SIGNING_SECRET` |
| Independent database | `EMJO_MYSQL_HOST`, `EMJO_MYSQL_PORT`, `EMJO_MYSQL_DATABASE`, `EMJO_MYSQL_USER`, `EMJO_MYSQL_PASSWORD` |
| Image generation | `EMJO_IMAGE_PROVIDER` (`volcengine` by default or `openai`), the selected provider's key and model settings, and `EMJO_REQUIRE_STYLE_PREVIEW` |
| Payments | `PADDLE_ENVIRONMENT`, `PADDLE_CLIENT_TOKEN`, `PADDLE_API_KEY`, `PADDLE_PRODUCT_ID`, product-specific `PADDLE_PRICE_*_ID` values, `PADDLE_WEBHOOK_SECRET` |
| Email | `RESEND_API_KEY`, `MAIL_FROM`; the sender domain must be verified in Resend. |
| Matting, captions, retention | `EMJO_BACKGROUND_REMOVAL_MODE`, `U2NET_HOME`, `EMJO_FONT_PATH`, `EMJO_DEBUG_RETAIN_ASSETS` |

Current public routing uses:

```text
EMJO_PUBLIC_URL=https://wisteriasoftware.uk/sticker
EMJO_ASSET_URL=https://api.wisteriasoftware.uk/sticker
Paddle webhook: https://api.wisteriasoftware.uk/sticker/api/webhooks/paddle
```

Production uses `EMJO_MODE=live` and `PADDLE_ENVIRONMENT=live`. Paddle.js supplies checkout, while the backend queues signed notifications and rereads the transaction to verify completion, order identity, price, product, quantity, and any discount before granting access and delivery. Do not unlock from a client-side success event alone.

For local rembg processing, install `server/requirements-matting.txt` into the backend environment and preconfigure the accepted local model weights through `U2NET_HOME`. The recorded implementation uses `u2netp`; do not rely on an unverified large-model download during a user request. The production startup check verifies required configuration and, when rembg is selected, the dependency and local weights. A successful startup check does not validate external services or image quality.

Only the frontend allowlist and public `assets/` belong on the website. Backend source, environment files, original uploads, and order assets do not. **Pushing this repository and publishing the website are separate operations; `git push` does not restart the backend.**

After an authorized backend update, execute these commands as separate lines in the server terminal:

```bash
sudo systemctl restart emjo.service
sudo systemctl is-active emjo.service
```

An `active` status only establishes that the process is running. Also inspect the production catalog's `pack_prompt_version`, `generation_requires_email`, `debug_retain_assets`, and `order_workflow` to confirm which code and settings actually loaded. For the current implementation, the order marker is `work_bound_packs_v1` and the prompt marker is `v0.9-human-silhouette`.

## Delivery formats and transparency acceptance

A complete ZIP has **47 entries**: 45 individual sticker images, one grid, and one usage guide. They all represent the same nine expressions.

| ZIP path | Format and dimensions |
| --- | --- |
| Root `sticker-1.png` through `sticker-9.png` | Nine 512×512 RGBA PNG masters with partially transparent edges preserved. |
| `PNG-256/` | Nine 256×256 PNG files. |
| `PNG-240/` | Nine 240×240 PNG files. |
| `GIF-240/` | Nine 240×240 static transparent GIF files; binary transparency, no animation. |
| `WebP-512/` | Nine 512×512 WebP files. |
| `grid.png`, `README.txt` | The nine-cell overview and usage instructions. |

Blue or dark backgrounds in share previews are inspection aids and are not baked into delivered files. An alpha channel alone cannot prove that clothing, hair, accessories, or subject silhouettes are correct. Acceptance must check internal opacity, residual background, complete subjects, and actual use in the target messaging application.

User testing found PNG transparency working in iMessage and GIF transparency working in WeChat, while PNG still showed a white background in the tested WeChat path. These findings apply only to the tested paths. A PNG saved back from Mac WeChat was byte-identical to the original and retained its alpha, so the visible white background does not establish permanent flattening of the source file. The PNG message preview/display issue remains unresolved; its exact thumbnail, message-container, or rendering mechanism has not been established. GIF success cannot substitute for PNG acceptance. See the [quality revision](docs/product/QUALITY_REVISION_2026-10-18.md).

Audited historical assets can use `deploy/repair_pack_assets.py` for alpha-only repair. The tool requires an exact reviewed mask hash, unchanged dimensions and all RGB pixels, a complete backup, regenerated exports, and an asset revision record. It does not generate images, spend credits, or send email. A manually reviewed mask for one historical set is not a general automatic rule for unknown images.

## Troubleshooting

| Symptom | What to check |
| --- | --- |
| The HTML opens but creation fails | Start the page and FastAPI together with `tools/run_local.py`; a static-only server is insufficient. |
| Caption export reports a missing font | Install a Chinese font or set `EMJO_FONT_PATH`, then restart the local process. |
| Uploads do not change the sample output | Demo mode intentionally uses fixed samples. Real generation requires separately configured live providers. |
| Changes to `.env` have no effect | Supply variables to the process environment. Production uses its own systemd `EnvironmentFile`. |
| A product is absent | Check product and price mappings, API credentials, webhook secret, public client token, and Paddle price preview. Incomplete or unquoted products are hidden. |
| Credits exist but an old work cannot unlock | Check ownership, READY state, real ZIP availability, the delivery window, and the backend's `order_workflow`. Do not directly flip database unlock fields. |
| Payment completed but no email arrived | Inspect settlement verification, work unlock state, and mail queue separately. Credit-only orders have no new image delivery until a work exists. |
| The service is active but the frontend reports an old backend | Inspect public catalog version fields; process liveness does not prove the new release loaded. |
| A PNG has a white background in WeChat | Compare source alpha and the actual send path. Retain PNG masters; GIF is usable in the tested WeChat path, while PNG acceptance remains open. |
| A new generation is needed after original photos were deleted | Upload the originals again. Do not reconstruct them from generated stickers or substitute sample photos. |

## Privacy and repository boundaries

- `doubao/` and `UI/` contain local experiments or design references and may contain credentials. Never commit, push, or publish either directory.
- Keep `.env`, `.env.production`, `.local-data/`, `.local-backups/`, real user images, generated assets, and model files private. `.env.example` must contain only empty values or placeholders.
- Generated works are currently retained. The future roughly 30-day cleanup requires separate implementation and a transition window for old works; simply disabling retention could immediately activate old expiration timestamps.
- Retaining generated works does not mean retaining original uploads indefinitely. Original photos are still removed under the existing privacy rules; withdrawing calibration consent continues to apply.
- Creation requires original photos. Previously generated stickers or fixed samples cannot replace originals that have been deleted.
- Account entitlements and payment/refund records are separate from image retention and download-link expiration.

## Documentation

The detailed product and handoff records below are maintained in Chinese.

- [Project overview and V2.3 baseline](docs/PROJECT_OVERVIEW.md)
- [Work/order fulfillment changes and deployment status](docs/ai-handoff/order-work-fulfillment-2026-10-19.md)
- [Quality repair, service restart evidence, and remaining limitations](docs/ai-handoff/quality-v09-matting-repair-2026-10-19.md)
- [Email, free trial, full discounts, and retention decisions](docs/product/DECISIONS_2026-10-18.md)
- [Works, orders, credits, and delivery relationships](docs/product/ORDER_WORKS_2026-10-19.md)
- [Transparency and nine-expression quality requirements](docs/product/QUALITY_REVISION_2026-10-18.md)
- [Subject separation and layout contract](docs/product/IMAGE_LAYOUT_CONTRACT.md)
- [Two-stage implementation contract](docs/product/IMPLEMENTATION_2026-10-03.md)
- [Prompt v0.5 library and execution notes](PET_STICKER_PROMPTS.md)
- [Thirteen candidate styles](docs/research/sticker-styles-2026-10-02.md)
- [Sticker integrity, export formats, and platform research](docs/research/sticker-quality-and-platform-formats-2026-10-17.md) — dated research with later user-test notes, not proof of successful import into every platform.
- [Independent service deployment](deploy/README.md)
