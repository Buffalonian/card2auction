from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import parse_qs, quote, urlparse

from fastapi import FastAPI, Form, HTTPException, Query, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from card2auction.config import Settings, get_settings
from card2auction.db.repo import Repo
from card2auction.envutil import apply_to_runtime, setup_state
from card2auction.ebay.auction import EbayAuctionClient
from card2auction.ebay.auth import EbayAuth
from card2auction.ebay.browse import EbayBrowse
from card2auction.ebay.fees import estimate_trading_card_fees
from card2auction.ebay.orders import EbayOrders
from card2auction.ebay.policies import EbayPolicies
from card2auction.ebay.verify import end_verify_auction, publish_verify_auction
from card2auction.identify.plugin import get_plugin
from card2auction.models import CardIdentity, CardStatus
from card2auction.pipeline import Pipeline
from card2auction.watcher.inbox import InboxWatcher

log = logging.getLogger(__name__)
TEMPLATES_DIR = Path(__file__).parent / "templates"
STATIC_DIR = Path(__file__).parent / "static"


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    repo = Repo(settings.database_path)
    auth = EbayAuth(settings)
    identifier = get_plugin(settings)
    ebay = EbayAuctionClient(settings, auth)
    browse = EbayBrowse(auth)
    policies = EbayPolicies(auth)
    orders = EbayOrders(auth)
    pipeline = Pipeline(settings, repo, identifier, ebay, auth)
    watcher = InboxWatcher(
        settings.inbox_dir,
        repo,
        stable_seconds=settings.stable_seconds,
    )
    templates = Jinja2Templates(directory=str(TEMPLATES_DIR))
    templates.env.filters["urlencode"] = lambda v: quote(str(v), safe="")

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        logging.basicConfig(
            level=logging.INFO,
            format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        )
        await repo.connect()
        await watcher.start()
        await pipeline.start()
        yield
        await pipeline.stop()
        await watcher.stop()
        await repo.close()

    app = FastAPI(title="card2auction", lifespan=lifespan)
    app.state.settings = settings  # type: ignore[attr-defined]
    app.state.repo = repo  # type: ignore[attr-defined]
    app.state.auth = auth  # type: ignore[attr-defined]
    app.state.ebay = ebay  # type: ignore[attr-defined]
    app.state.browse = browse  # type: ignore[attr-defined]
    app.state.policies = policies  # type: ignore[attr-defined]
    app.state.orders = orders  # type: ignore[attr-defined]
    app.state.identifier = identifier  # type: ignore[attr-defined]

    if STATIC_DIR.exists():
        app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    async def _health_payload() -> dict:
        tosh_ok, tosh_msg = await identifier.health()
        ebay_ok, ebay_msg = await auth.health()
        return {
            "ok": tosh_ok and (ebay_ok or not settings.auto_list),
            "toshllm": {"ok": tosh_ok, "detail": tosh_msg},
            "ebay": {"ok": ebay_ok, "detail": ebay_msg},
            "policies_ok": auth.policies_ok(),
            "counts": await repo.status_counts(),
        }

    @app.get("/", response_class=HTMLResponse)
    async def home(request: Request):
        state = setup_state(settings, auth)
        if not state["ready"] and request.query_params.get("skip_setup") != "1":
            return RedirectResponse(f"/setup?step={state['step']}", status_code=303)

        cards = await repo.list_cards()
        counts = await repo.status_counts()
        events = await repo.recent_events(30)
        ebay_ok, ebay_msg = await auth.health()
        for card in cards:
            images = await repo.get_images(int(card["id"]))
            card["images"] = images
            listing = await repo.get_listing(int(card["id"]))
            card["listing"] = listing
            if listing and listing.get("listing_id"):
                card["listing_url"] = ebay.listing_url(listing["listing_id"])
        return templates.TemplateResponse(
            request,
            "index.html",
            {
                "cards": cards,
                "counts": counts,
                "events": events,
                "inbox": str(settings.inbox_dir),
                "listed": str(settings.listed_dir),
                "sandbox": settings.ebay_sandbox,
                "auto_list": settings.auto_list,
                "ebay_ok": ebay_ok,
                "ebay_msg": ebay_msg,
                "policies_ok": auth.policies_ok(),
                "connected": request.query_params.get("ebay") == "connected",
                "setup_ready": state["ready"],
            },
        )

    @app.get("/health", response_class=HTMLResponse)
    async def health_page(request: Request):
        health = await _health_payload()
        return templates.TemplateResponse(request, "health.html", {"health": health})

    @app.get("/health.json")
    async def health_json():
        return await _health_payload()

    # Back-compat for earlier /health JSON consumers
    @app.get("/api/health")
    async def health_api():
        return await _health_payload()

    @app.get("/cards/{card_id}", response_class=HTMLResponse)
    async def card_detail(request: Request, card_id: int):
        card = await repo.get_card(card_id)
        if not card:
            raise HTTPException(404)
        images = await repo.get_images(card_id)
        listing = await repo.get_listing(card_id)
        listing_url = (
            ebay.listing_url(listing["listing_id"])
            if listing and listing.get("listing_id")
            else None
        )

        comps = None
        comps_error = None
        fee = None
        if card.get("identity_json"):
            try:
                identity = CardIdentity.model_validate_json(card["identity_json"])
                if auth.settings.ebay_refresh_token:
                    try:
                        summary = await browse.comps_for_identity(identity)
                        comps = summary
                    except Exception as exc:  # noqa: BLE001
                        comps_error = str(exc)
                # Fee sketch at start price and at median comp (if any)
                start = settings.auction_start_price
                fee = {
                    "at_start": estimate_trading_card_fees(sold_price=start),
                    "at_median": None,
                }
                if comps and comps.median_price:
                    fee["at_median"] = estimate_trading_card_fees(
                        sold_price=comps.median_price
                    )
            except Exception as exc:  # noqa: BLE001
                comps_error = comps_error or str(exc)

        return templates.TemplateResponse(
            request,
            "card.html",
            {
                "card": card,
                "images": images,
                "listing": listing,
                "listing_url": listing_url,
                "comps": comps,
                "comps_error": comps_error,
                "fee": fee,
            },
        )

    @app.get("/cards/{card_id}/comps.json")
    async def card_comps_json(card_id: int):
        card = await repo.get_card(card_id)
        if not card or not card.get("identity_json"):
            raise HTTPException(404, "card not identified")
        identity = CardIdentity.model_validate_json(card["identity_json"])
        summary = await browse.comps_for_identity(identity)
        return {
            "query": summary.query,
            "count": summary.count,
            "min_price": summary.min_price,
            "median_price": summary.median_price,
            "max_price": summary.max_price,
            "items": summary.items,
        }

    @app.get("/media")
    async def media(path: str = Query(...)):
        target = Path(path).resolve()
        allowed = [
            settings.inbox_dir.resolve(),
            settings.listed_dir.resolve(),
        ]
        if not any(str(target).startswith(str(root)) for root in allowed):
            raise HTTPException(403, "path not allowed")
        if not target.is_file():
            raise HTTPException(404)
        return FileResponse(target)

    @app.post("/cards/{card_id}/retry-identify")
    async def retry_identify(card_id: int):
        card = await repo.get_card(card_id)
        if not card:
            raise HTTPException(404)
        await repo.reset_for_retry(card_id, CardStatus.PENDING)
        return RedirectResponse(f"/cards/{card_id}", status_code=303)

    @app.post("/cards/{card_id}/retry-list")
    async def retry_list(card_id: int):
        card = await repo.get_card(card_id)
        if not card:
            raise HTTPException(404)
        await repo.reset_for_retry(card_id, CardStatus.IDENTIFIED)
        return RedirectResponse(f"/cards/{card_id}", status_code=303)

    def _extract_oauth_code(code: str, redirect_url: str) -> str:
        raw = code.strip()
        if not raw and redirect_url.strip():
            parsed = urlparse(redirect_url.strip())
            qs = parse_qs(parsed.query)
            raw = (qs.get("code") or [""])[0]
        return raw

    @app.get("/setup", response_class=HTMLResponse)
    async def setup_page(request: Request, step: int | None = None):
        state = setup_state(settings, auth)
        current = step or state["step"]
        current = max(1, min(4, current))
        summary = {
            "fulfillment": [],
            "payment": [],
            "return": [],
            "locations": [],
        }
        policy_error = None
        if current == 3 and state["connected"]:
            try:
                summary = await policies.summary()
                policy_error = summary.get("error")
            except Exception as exc:  # noqa: BLE001
                policy_error = str(exc)
        return templates.TemplateResponse(
            request,
            "setup.html",
            {
                "step": current,
                "state": state,
                "settings": settings,
                "summary": summary,
                "policy_error": policy_error,
                "verify": None,
                "message": request.query_params.get("msg"),
                "error": request.query_params.get("err"),
            },
        )

    @app.post("/setup/keys")
    async def setup_keys(
        ebay_app_id: str = Form(...),
        ebay_cert_id: str = Form(...),
        ebay_ru_name: str = Form(...),
        ebay_sandbox: str = Form("true"),
    ):
        apply_to_runtime(
            settings,
            auth,
            {
                "EBAY_APP_ID": ebay_app_id.strip(),
                "EBAY_CERT_ID": ebay_cert_id.strip(),
                "EBAY_RU_NAME": ebay_ru_name.strip(),
                "EBAY_SANDBOX": ebay_sandbox.strip().lower() in {"1", "true", "yes", "on"},
            },
        )
        return RedirectResponse("/setup?step=2&msg=Keys+saved", status_code=303)

    @app.post("/setup/oauth")
    async def setup_oauth(code: str = Form(""), redirect_url: str = Form("")):
        raw = _extract_oauth_code(code, redirect_url)
        if not raw:
            return RedirectResponse(
                "/setup?step=2&err=Paste+the+authorization+code+or+URL",
                status_code=303,
            )
        try:
            refresh = await auth.exchange_code(raw)
            apply_to_runtime(settings, auth, {"EBAY_REFRESH_TOKEN": refresh})
        except Exception as exc:  # noqa: BLE001
            return RedirectResponse(
                f"/setup?step=2&err={quote(str(exc)[:200])}",
                status_code=303,
            )
        return RedirectResponse("/setup?step=3&msg=Connected", status_code=303)

    @app.post("/setup/policies")
    async def setup_policies(
        fulfillment_policy_id: str = Form(...),
        payment_policy_id: str = Form(...),
        return_policy_id: str = Form(...),
        location_key: str = Form(...),
    ):
        apply_to_runtime(
            settings,
            auth,
            {
                "EBAY_FULFILLMENT_POLICY_ID": fulfillment_policy_id.strip(),
                "EBAY_PAYMENT_POLICY_ID": payment_policy_id.strip(),
                "EBAY_RETURN_POLICY_ID": return_policy_id.strip(),
                "EBAY_LOCATION_KEY": location_key.strip(),
            },
        )
        return RedirectResponse("/setup?step=4&msg=Policies+saved", status_code=303)

    @app.post("/setup/verify")
    async def setup_verify(request: Request):
        state = setup_state(settings, auth)
        if not state["ready"]:
            return RedirectResponse(
                "/setup?step=4&err=Finish+earlier+steps+first",
                status_code=303,
            )
        result = await publish_verify_auction(ebay)
        # Stash on app.state for the follow-up GET (simple, no session middleware)
        app.state.last_verify = result  # type: ignore[attr-defined]
        if result.ok:
            return RedirectResponse("/setup/verify/result", status_code=303)
        return RedirectResponse(
            f"/setup?step=4&err={quote((result.error or 'verify failed')[:240])}",
            status_code=303,
        )

    @app.get("/setup/verify/result", response_class=HTMLResponse)
    async def setup_verify_result(request: Request):
        result = getattr(app.state, "last_verify", None)
        state = setup_state(settings, auth)
        summary = await policies.summary() if state["connected"] else {
            "fulfillment": [],
            "payment": [],
            "return": [],
            "locations": [],
        }
        return templates.TemplateResponse(
            request,
            "setup.html",
            {
                "step": 4,
                "state": state,
                "settings": settings,
                "summary": summary,
                "policy_error": None,
                "verify": result.as_dict() if result else None,
                "message": "Verify listing published" if result and result.ok else None,
                "error": None if result and result.ok else (result.error if result else "No verify result"),
            },
        )

    @app.post("/setup/verify/end")
    async def setup_verify_end(offer_id: str = Form(...), sku: str = Form("c2a-verify")):
        await end_verify_auction(ebay, offer_id=offer_id, sku=sku)
        app.state.last_verify = None  # type: ignore[attr-defined]
        return RedirectResponse(
            "/setup?step=4&msg=Verify+listing+withdrawn",
            status_code=303,
        )

    @app.get("/ebay/connect")
    async def ebay_connect(next: str = "/setup?step=2"):
        if not auth.keyset_ok():
            return RedirectResponse("/setup?step=1&err=Save+keys+first", status_code=303)
        # next is unused by eBay itself; we always land users back on setup step 2 form
        _ = next
        return RedirectResponse(auth.authorize_url())

    @app.get("/ebay/callback", response_class=HTMLResponse)
    async def ebay_callback_form(request: Request):
        return RedirectResponse("/setup?step=2", status_code=303)

    @app.post("/ebay/callback")
    async def ebay_callback_submit(code: str = Form(""), redirect_url: str = Form("")):
        raw = _extract_oauth_code(code, redirect_url)
        if not raw:
            return RedirectResponse(
                "/setup?step=2&err=Paste+the+authorization+code+or+URL",
                status_code=303,
            )
        try:
            refresh = await auth.exchange_code(raw)
            apply_to_runtime(settings, auth, {"EBAY_REFRESH_TOKEN": refresh})
        except Exception as exc:  # noqa: BLE001
            return RedirectResponse(
                f"/setup?step=2&err={quote(str(exc)[:200])}",
                status_code=303,
            )
        return RedirectResponse("/setup?step=3&msg=Connected", status_code=303)

    @app.get("/ebay/status", response_class=HTMLResponse)
    async def ebay_status_page(request: Request):
        summary = await policies.summary()
        return templates.TemplateResponse(
            request, "ebay_status.html", {"summary": summary}
        )

    @app.get("/ebay/status.json")
    async def ebay_status_json():
        return await policies.summary()

    @app.get("/ebay/orders.json")
    async def ebay_orders_json(limit: int = 25):
        try:
            return await orders.get_orders(limit=limit)
        except Exception as exc:  # noqa: BLE001
            return JSONResponse({"error": str(exc)}, status_code=502)

    @app.get("/ebay/fees.json")
    async def ebay_fees_json(
        sold_price: float = Query(0.99),
        shipping: float = Query(0.0),
        item_cost: float = Query(0.0),
        store_basic: bool = Query(False),
    ):
        est = estimate_trading_card_fees(
            sold_price=sold_price,
            shipping_buyer_paid=shipping,
            item_cost=item_cost,
            store_basic_or_higher=store_basic,
        )
        return est.__dict__

    return app
