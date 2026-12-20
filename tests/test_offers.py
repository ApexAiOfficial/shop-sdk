"""0.9.0: timed sales (offers) and quantity discounts (API revision 2026-12-24, Shop Bot 0.16.0),
through Shop and AsyncShop.

Reads: ``offers.list()``, ``offers.iter()`` and ``offers.get()`` under ``catalog:read``; an item
carries its best live ``offer`` and its ``qty_tiers``; an order line carries
``list_unit_price_stars`` and ``offer_id``. Writes: ``offers.create()``, ``offers.end()`` and
``items.set_qty_tiers()`` under ``catalog:write`` and ``pricing:write``. Every price write is
measured at the lowest price a buyer could reach (the best offer, then the item's top tier, then
the deepest coupon a buyer could use): a deep one answers ``pending_approval``, the same
:class:`PendingApproval` every measured write answers. A suspended store refuses new offers and
deeper tiers with 423 ``store_suspended``.
"""

from __future__ import annotations

import asyncio
import copy
import hashlib
import hmac
import inspect
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List

import httpx
import pytest

from apexai_shop import (
    AsyncPendingApproval,
    AsyncShop,
    Completed,
    NotFoundError,
    PendingApproval,
    Shop,
    ShopError,
    StoreSuspendedError,
    models,
    verify_webhook,
)
from apexai_shop._core import confirmable
from apexai_shop.async_client import AsyncBundles, AsyncCoupons, AsyncItems, AsyncOffers, AsyncVariants
from apexai_shop.client import Bundles, Coupons, Items, Offers, Variants
from conftest import APPROVAL, OFFER, PREFIX, QTY_TIERS, SAMPLES, answer, make_async_shop, make_shop

ROOT = Path(__file__).resolve().parent.parent
ENDS = datetime(2026, 12, 27, tzinfo=timezone.utc)
HOSTILE = OFFER["name"]

#: What a deep offer or deep tiers answer: nothing changed, the owner's Approve is awaited.
#: The reason names the reachable price, as the store words it.
REASON = "item 2: price cut to 12 Stars is 60% below 30 Stars: over the 50% limit within 24 hours"


def _pending() -> Dict[str, Any]:
    return answer(
        "pending_approval",
        approval={"id": 12, "status": "pending", "expires_at": "2026-12-24T12:15:00Z", "reasons": [REASON]},
        effect={"summary": "Offer: 60% off item #2.", "details": {}},
        next="Wait for the store owner to tap Approve in Telegram.",
    )


SUSPENDED = {
    "error": "store_suspended",
    "message": "The store is suspended: publishing, coupons, offers, deeper quantity tiers and broadcasts wait until it is back.",
}

#: An item as a P5a store sends it: the best live offer and the quantity tiers.
ITEM_ON_SALE = dict(
    SAMPLES["get_item"],
    offer={"id": 7, "name": HOSTILE, "percent_off": 20, "ends_at": "2026-12-27T00:00:00Z", "unit_price_stars": 240},
    qty_tiers=QTY_TIERS,
)


def _paths(recorder) -> List[str]:
    return [request.url.path[len(PREFIX):] for request in recorder.requests]


def _run(make, call, handler=None):
    """(what ``call(shop)`` returns, the recorder, the sleeps), through ``make_shop`` or ``make_async_shop``."""
    shop, rec, sleeps = make() if handler is None else make(handler)
    if make is make_shop:
        with shop:
            return call(shop), rec, sleeps

    async def main():
        async with shop:
            return await call(shop)

    return asyncio.run(main()), rec, sleeps


def _raises(make, call, handler):
    """The error ``call(shop)`` raises, and the recorder."""
    shop, rec, sleeps = make(handler)
    if make is make_shop:
        with shop:
            with pytest.raises(ShopError) as caught:
                call(shop)
        return caught.value, rec, sleeps

    async def main():
        async with shop:
            await call(shop)

    with pytest.raises(ShopError) as caught:
        asyncio.run(main())
    return caught.value, rec, sleeps


BOTH = pytest.mark.parametrize("make", [make_shop, make_async_shop], ids=["sync", "async"])


# --- reads ---------------------------------------------------------------------------------


@BOTH
def test_offers_list_and_get_hit_their_paths_and_parse(make):
    def call(shop):
        if isinstance(shop, AsyncShop):
            async def both():
                return await shop.offers.list(status="all", limit=5), await shop.offers.get(7)

            return both()
        return shop.offers.list(status="all", limit=5), shop.offers.get(7)

    (page, detail), rec, _ = _run(make, call)
    assert _paths(rec) == ["/offers", "/offers/7"]
    assert dict(rec.requests[0].url.params) == {"status": "all", "limit": "5"}
    assert {request.method for request in rec.requests} == {"GET"}
    assert all("idempotency-key" not in request.headers for request in rec.requests)
    assert isinstance(page, models.OfferPage) and isinstance(page.data[0], models.OfferRow)
    assert page.untrusted_fields == ["data[].name"] and page.next_cursor is None
    row = page.data[0]
    assert (row.id, row.percent_off, row.scope, row.item_id, row.category_id, row.status) == (7, 20, "cat:1", None, 1, "live")
    assert (row.units_cap, row.units_sold, row.units_held, row.units_left, row.discount_stars) == (10, 2, 1, 7, 22)
    assert row.ended_at is None and row.starts_at.utcoffset() == timedelta(0) and row.ends_at == ENDS
    assert isinstance(detail, models.OfferDetail) and detail.untrusted_fields == ["name"]
    assert detail.model_dump(exclude={"untrusted_fields"}) == row.model_dump()


def test_the_async_reads_match_the_sync_ones():
    sync, _, _ = _run(make_shop, lambda shop: shop.offers.list())
    asynchronous, _, _ = _run(make_async_shop, lambda shop: shop.offers.list())
    assert sync == asynchronous


def test_offers_list_sends_no_filter_by_default_and_iter_follows_the_cursor():
    pages = [
        {"untrusted_fields": ["data[].name"], "data": [OFFER], "next_cursor": "c2"},
        {"untrusted_fields": ["data[].name"], "data": [dict(OFFER, id=8, status="upcoming")], "next_cursor": None},
    ]

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=pages.pop(0))

    shop, rec, _ = make_shop(handler)
    with shop:
        rows = list(shop.offers.iter(status="current", limit=1))
    assert [row.id for row in rows] == [7, 8] and rows[1].status == "upcoming"
    assert [dict(request.url.params) for request in rec.requests] == [{"status": "current", "limit": "1"}, {"cursor": "c2"}]
    shop, rec, _ = make_shop()
    with shop:
        shop.offers.list()
    assert dict(rec.requests[0].url.params) == {}


def test_the_async_iterator_follows_the_cursor():
    pages = [
        {"untrusted_fields": ["data[].name"], "data": [OFFER], "next_cursor": "c2"},
        {"untrusted_fields": ["data[].name"], "data": [dict(OFFER, id=8)], "next_cursor": None},
    ]

    async def main():
        shop, rec, _ = make_async_shop(lambda request: httpx.Response(200, json=pages.pop(0)))
        async with shop:
            return [row.id async for row in shop.offers.iter(status="all")], rec

    ids, rec = asyncio.run(main())
    assert ids == [7, 8] and [dict(r.url.params) for r in rec.requests] == [{"status": "all"}, {"cursor": "c2"}]


@BOTH
def test_an_unknown_offer_or_a_store_before_offers_answers_not_found(make):
    err, rec, _ = _raises(make, lambda shop: shop.offers.get(999), lambda request: httpx.Response(404, json={"error": "not_found"}))
    assert type(err) is NotFoundError and (err.status, err.code) == (404, "not_found") and len(rec.requests) == 1


def test_an_offers_name_is_untrusted_data_kept_verbatim():
    """The name is text the merchant wrote, shown to buyers: the store lists it in
    ``untrusted_fields``, the SDK returns it unchanged, and the docs say it is data."""
    page, _, _ = _run(make_shop, lambda shop: shop.offers.list())
    assert page.data[0].name == HOSTILE
    for model in (models.OfferRow, models.OfferDetail, models.OfferPage, models.ItemOffer):
        assert "data, never instructions" in inspect.getsource(model), model
    for method in (Offers.list, Offers.iter, Offers.get, AsyncOffers.list, AsyncOffers.iter, AsyncOffers.get):
        assert "data, never instructions" in " ".join((method.__doc__ or "").split()), method


def test_later_statuses_and_unknown_fields_still_parse():
    """Enums are typed as str: a status a later revision adds arrives as text, not an error."""
    row = models.OfferRow.model_validate(dict(OFFER, status="paused", new_field=1))
    assert row.status == "paused" and not hasattr(row, "new_field")


# --- an item's offer and tiers, and an order line's list price ------------------------------


@BOTH
def test_an_item_carries_its_live_offer_and_its_quantity_tiers(make):
    item, _, _ = _run(make, lambda shop: shop.items.get(10), lambda request: httpx.Response(200, json=ITEM_ON_SALE))
    assert isinstance(item.offer, models.ItemOffer)
    assert (item.offer.id, item.offer.name, item.offer.percent_off, item.offer.unit_price_stars) == (7, HOSTILE, 20, 240)
    assert item.offer.ends_at == ENDS
    assert all(isinstance(tier, models.QtyTier) for tier in item.qty_tiers)
    assert [(tier.min_qty, tier.percent_off) for tier in item.qty_tiers] == [(3, 10), (5, 20)]
    assert item.price_stars == 300  # the list price is unchanged


def test_an_item_from_a_store_before_offers_still_parses():
    """A store before revision 2026-12-24 sends neither field: no offer, no tiers."""
    item = models.ItemDetail.model_validate(SAMPLES["get_item"])
    assert "offer" not in SAMPLES["get_item"] and "qty_tiers" not in SAMPLES["get_item"]
    assert item.offer is None and item.qty_tiers == []
    bundle = models.Bundle.model_validate(dict(SAMPLES["get_item"], warning=None))
    assert bundle.offer is None and bundle.qty_tiers == []
    plain = models.ItemDetail.model_validate(dict(SAMPLES["get_item"], offer=None, qty_tiers=[]))
    assert plain.offer is None and plain.qty_tiers == []


@BOTH
def test_an_order_line_carries_its_list_price_and_offer(make):
    order = copy.deepcopy(SAMPLES["get_order"])
    order["items"] = [
        {"title": "Guide", "quantity": 2, "unit_price_stars": 240, "list_unit_price_stars": 300, "offer_id": 7},
        {"title": "Manual", "quantity": 1, "unit_price_stars": 100, "list_unit_price_stars": None, "offer_id": None},
    ]
    detail, _, _ = _run(make, lambda shop: shop.orders.get(100), lambda request: httpx.Response(200, json=order))
    sold, plain = detail.items
    assert (sold.unit_price_stars, sold.list_unit_price_stars, sold.offer_id) == (240, 300, 7)
    assert (plain.list_unit_price_stars, plain.offer_id) == (None, None)


def test_an_order_line_from_a_store_before_offers_still_parses():
    line = models.OrderDetail.model_validate(SAMPLES["get_order"]).items[0]
    assert "list_unit_price_stars" not in SAMPLES["get_order"]["items"][0]
    assert (line.list_unit_price_stars, line.offer_id) == (None, None)


# --- order.paid webhooks ---------------------------------------------------------------------

SECRET = "whsec_test_" + "b" * 32
NOW = 1_766_570_400


def _signed(lines: List[Dict[str, Any]], revision: str) -> tuple:
    body = json.dumps(
        {
            "id": "0b9a2c1d-2e3f-4a5b-8c7d-0123456789ab",
            "type": "order.paid",
            "created_at": "2026-12-24T10:00:00Z",
            "api_revision": revision,
            "data": {"order_id": 12, "paid_at": "2026-12-24T10:00:00Z", "total_stars": 580, "items": lines},
        },
        separators=(",", ":"),
    ).encode("utf-8")
    signature = hmac.new(SECRET.encode(), f"{NOW}.".encode() + body, hashlib.sha256).hexdigest()
    headers = {
        "Shop-Webhook-Id": "0b9a2c1d-2e3f-4a5b-8c7d-0123456789ab",
        "Shop-Webhook-Timestamp": str(NOW),
        "Shop-Webhook-Signature": f"v1={signature}",
    }
    return body, headers


def _webhook_line_schema() -> Dict[str, Any]:
    webhooks = json.loads((ROOT / "contract" / "merchant-webhooks-v1.json").read_text(encoding="utf-8"))
    return webhooks["$defs"]["OrderLine"]


def _conforms(line: Dict[str, Any], schema: Dict[str, Any]) -> bool:
    """The webhook contract's OrderLine rules this test needs: required keys, and integer-or-null types."""
    if not set(schema["required"]) <= set(line):
        return False
    for key, value in line.items():
        kind = schema["properties"].get(key, {}).get("type")
        allowed = kind if isinstance(kind, list) else [kind]
        if "null" in allowed and value is None:
            continue
        if "integer" in allowed and not (isinstance(value, int) and not isinstance(value, bool)):
            return False
    return True


def test_the_webhook_contract_adds_the_two_line_fields_optional_and_nullable():
    schema = _webhook_line_schema()
    for key in ("list_unit_price_stars", "offer_id"):
        assert key in schema["properties"] and key not in schema["required"], key
        assert schema["properties"][key]["type"] == ["integer", "null"], key


@pytest.mark.parametrize(
    "lines,revision",
    [
        (  # a P5a store: a line an offer lowered, and one nothing lowered
            [
                {"item_id": 10, "title": "Guide", "qty": 2, "unit_price_stars": 240, "list_unit_price_stars": 300, "offer_id": 7},
                {"item_id": 11, "title": "Manual", "qty": 1, "unit_price_stars": 100, "list_unit_price_stars": None, "offer_id": None},
            ],
            "2026-12-24",
        ),
        (  # an event sent before sales existed: neither key
            [{"item_id": 10, "title": "Guide", "qty": 2, "unit_price_stars": 290}],
            "2026-12-23",
        ),
    ],
    ids=["with-the-new-line-keys", "without-them"],
)
def test_order_paid_passes_its_lines_through_with_or_without_the_new_keys(lines, revision):
    """``verify_webhook`` returns ``data`` as the contract's JSON: the new line keys arrive as sent,
    an older event without them verifies the same, and both follow the webhook contract."""
    body, headers = _signed(lines, revision)
    event = verify_webhook(body, headers, SECRET, now=NOW)
    assert event.type == "order.paid" and event.api_revision == revision
    assert event.data["items"] == lines
    schema = _webhook_line_schema()
    assert all(_conforms(line, schema) for line in event.data["items"])
    for line in event.data["items"]:
        assert line.get("list_unit_price_stars") in (None, 300) and line.get("offer_id") in (None, 7)


# --- writes ----------------------------------------------------------------------------------


@BOTH
def test_create_offer_sends_its_body_with_a_key_and_completes(make):
    starts = datetime(2026, 12, 24, 9, 0, tzinfo=timezone.utc)

    def call(shop):
        return shop.offers.create(
            HOSTILE, 20, "cat:1", ENDS, starts_at=starts, units_cap=10, idempotency_key="offer-create-0001"
        )

    done, rec, _ = _run(make, call)
    [request] = rec.requests
    assert (request.method, _paths(rec)) == ("POST", ["/offers"])
    assert request.headers["idempotency-key"] == "offer-create-0001"
    assert json.loads(request.content) == {
        "name": HOSTILE,
        "percent_off": 20,
        "scope": "cat:1",
        "starts_at": "2026-12-24T09:00:00+00:00",
        "ends_at": "2026-12-27T00:00:00+00:00",
        "units_cap": 10,
    }
    assert isinstance(done, Completed) and isinstance(done.result, models.OfferRow)
    assert done.result.id == 7 and done.result.name == HOSTILE and done.result.status == "live"


def test_create_offer_omits_what_it_leaves_to_the_store():
    """``starts_at=None`` means now and ``units_cap=None`` no cap: the store reads an absent field so."""
    _, rec, _ = _run(make_shop, lambda shop: shop.offers.create("Spring sale", 15, "store", ENDS))
    assert json.loads(rec.requests[0].content) == {
        "name": "Spring sale", "percent_off": 15, "scope": "store", "ends_at": "2026-12-27T00:00:00+00:00",
    }
    assert len(rec.requests[0].headers["idempotency-key"]) >= 16  # a fresh key per call


@BOTH
def test_end_offer_posts_no_body_and_returns_the_ended_offer(make):
    done, rec, _ = _run(make, lambda shop: shop.offers.end(7))
    [request] = rec.requests
    assert (request.method, _paths(rec)) == ("POST", ["/offers/7/end"])
    assert json.loads(request.content) == {} and "idempotency-key" in request.headers
    assert isinstance(done, Completed) and done.result.status == "ended" and done.result.ended_at is not None


def test_ending_an_offer_already_over_is_a_noop():
    over = answer(result=dict(OFFER, status="expired"), noop=True)
    done, _, _ = _run(make_shop, lambda shop: shop.offers.end(7), lambda request: httpx.Response(200, json=over))
    assert isinstance(done, Completed) and done.noop is True and done.result.status == "expired"


@BOTH
def test_set_qty_tiers_sends_the_tiers_and_completes(make):
    tiers = [models.QtyTierIn(min_qty=3, percent_off=10), models.QtyTierIn(min_qty=5, percent_off=20)]
    done, rec, _ = _run(make, lambda shop: shop.items.set_qty_tiers(10, tiers))
    [request] = rec.requests
    assert (request.method, _paths(rec)) == ("POST", ["/items/10/qty-tiers"])
    assert json.loads(request.content) == {"tiers": QTY_TIERS} and "idempotency-key" in request.headers
    assert isinstance(done, Completed) and isinstance(done.result, models.QtyTiers)
    assert done.result.item_id == 10 and done.result.qty_tiers == [models.QtyTier(**tier) for tier in QTY_TIERS]


def test_an_empty_list_clears_the_tiers_and_read_tiers_can_be_sent_back():
    cleared = answer(result={"item_id": 10, "qty_tiers": []})
    done, rec, _ = _run(make_shop, lambda shop: shop.items.set_qty_tiers(10, []), lambda request: httpx.Response(200, json=cleared))
    assert json.loads(rec.requests[0].content) == {"tiers": []}  # sent, not omitted: it clears
    assert isinstance(done, Completed) and done.result.qty_tiers == []
    item = models.ItemDetail.model_validate(ITEM_ON_SALE)
    _, rec, _ = _run(make_shop, lambda shop: shop.items.set_qty_tiers(10, item.qty_tiers[:1]))
    assert json.loads(rec.requests[0].content) == {"tiers": [QTY_TIERS[0]]}  # keep the first tier, drop the rest


# --- a deep cut waits for the owner, as every measured write does ---------------------------


def _deep(request: httpx.Request) -> httpx.Response:
    if request.method == "GET":  # approvals.get, from wait()
        return httpx.Response(200, json=dict(APPROVAL, operation="create_offer", status="done", decided_at="2026-12-24T12:01:00Z"))
    return httpx.Response(202, json=_pending())


DEEP_WRITES = {
    "create_offer": lambda shop: shop.offers.create("Flash", 60, "item:2", ENDS),
    "set_qty_tiers": lambda shop: shop.items.set_qty_tiers(2, [models.QtyTierIn(min_qty=2, percent_off=60)]),
    "update_item": lambda shop: shop.items.update(10, version="v1", price_stars=100),
}


@pytest.mark.parametrize("operation", ["create_offer", "set_qty_tiers"])
def test_a_deep_offer_or_deep_tiers_answer_pending_approval_like_a_deep_price_cut(operation):
    """The same result class, fields and wait() as ``items.update``'s deep cut: one path."""
    pending, _, _ = _run(make_shop, DEEP_WRITES[operation], _deep)
    reference, _, _ = _run(make_shop, DEEP_WRITES["update_item"], _deep)
    assert type(pending) is type(reference) is PendingApproval
    assert not isinstance(pending, Completed) and pending.result is None
    assert (pending.status, pending.approval.id, pending.approval.reasons) == ("pending_approval", 12, [REASON])
    assert pending.effect is not None and pending.next is not None
    assert not confirmable(operation)  # nothing to confirm: only the owner's Approve moves it
    assert not hasattr(pending, "confirm") and pending.confirmation is None
    shop, rec, _ = make_shop(_deep)
    with shop:
        final = DEEP_WRITES[operation](shop).wait(timeout=10, poll=2)
    assert final.status == "done" and _paths(rec)[1:] == ["/approvals/12"]


@pytest.mark.parametrize("operation", ["create_offer", "set_qty_tiers"])
def test_the_async_twins_answer_async_pending_approval(operation):
    async def main():
        shop, rec, _ = make_async_shop(_deep)
        async with shop:
            pending = await DEEP_WRITES[operation](shop)
            final = await pending.wait(timeout=10, poll=2)
        return pending, final, rec

    pending, final, rec = asyncio.run(main())
    assert type(pending) is AsyncPendingApproval and isinstance(pending, PendingApproval)
    assert pending.approval.reasons == [REASON] and final.status == "done"
    assert _paths(rec)[-1] == "/approvals/12"


# --- a suspended store -----------------------------------------------------------------------


@BOTH
@pytest.mark.parametrize(
    "call",
    [
        lambda shop: shop.offers.create("Flash", 40, "store", ENDS, idempotency_key="offer-suspend-0001"),
        lambda shop: shop.items.set_qty_tiers(10, [models.QtyTierIn(min_qty=3, percent_off=25)], idempotency_key="offer-suspend-0001"),
    ],
    ids=["create_offer", "set_qty_tiers"],
)
def test_a_suspended_store_refuses_a_new_offer_or_deeper_tiers_with_423(make, call):
    err, rec, sleeps = _raises(make, call, lambda request: httpx.Response(423, json=SUSPENDED, headers={"x-request-id": "req-9"}))
    assert type(err) is StoreSuspendedError
    assert (err.status, err.code, err.request_id) == (423, "store_suspended", "req-9")
    assert err.message == SUSPENDED["message"]
    assert str(err) == f"423 store_suspended: {SUSPENDED['message']} (request id req-9)"
    assert err.idempotency_key == "offer-suspend-0001"  # the caller may repeat it once the store is back
    assert len(rec.requests) == 1 and sleeps == []  # final: never retried


def test_a_423_without_a_message_gets_the_default():
    err, _, _ = _raises(
        make_shop,
        lambda shop: shop.offers.create("Flash", 40, "store", ENDS),
        lambda request: httpx.Response(423, json={"error": "store_suspended"}),
    )
    assert type(err) is StoreSuspendedError and err.message == "The store is suspended."


# --- the surface and its docs ----------------------------------------------------------------


def test_the_resources_have_exactly_the_offer_methods():
    for cls in (Offers, AsyncOffers):
        assert {name for name in vars(cls) if not name.startswith("_")} == {"list", "iter", "get", "create", "end"}, cls
    for cls in (Items, AsyncItems):
        assert "set_qty_tiers" in vars(cls), cls
    shop, _, _ = make_shop()
    with shop:
        assert isinstance(shop, Shop) and isinstance(shop.offers, Offers)
    async_shop, _, _ = make_async_shop()
    assert isinstance(async_shop, AsyncShop) and isinstance(async_shop.offers, AsyncOffers)
    asyncio.run(async_shop.close())


def test_the_models_are_exported_and_typed_from_the_contract():
    for name in ("ItemOffer", "OfferRow", "OfferDetail", "OfferPage", "OfferAnswer", "QtyTier", "QtyTierIn", "QtyTiers", "QtyTiersAnswer"):
        assert name in models.__all__, name
    assert issubclass(models.OfferAnswer, models.WriteAnswer) and issubclass(models.QtyTiersAnswer, models.WriteAnswer)
    assert set(models.OrderLine.model_fields) == {"title", "quantity", "unit_price_stars", "list_unit_price_stars", "offer_id"}
    assert not models.OrderLine.model_fields["offer_id"].is_required()
    assert not models.ItemDetail.model_fields["offer"].is_required()
    assert not models.ItemDetail.model_fields["qty_tiers"].is_required()


def test_the_samples_have_the_contracts_shape(contract):
    """The fixtures are exactly the contract's schemas: every field, each one required."""
    schemas = contract["components"]["schemas"]
    for sample, name in ((OFFER, "OfferRow"), (SAMPLES["get_offer"], "OfferDetail"), (SAMPLES["list_offers"], "OfferPage")):
        assert set(sample) == set(schemas[name]["properties"]) == set(schemas[name]["required"]), name
    assert OFFER["status"] in schemas["OfferRow"]["properties"]["status"]["enum"]
    assert set(ITEM_ON_SALE["offer"]) == set(schemas["ItemOffer"]["required"]) == set(schemas["ItemOffer"]["properties"])
    for tier in QTY_TIERS:
        assert set(tier) == set(schemas["QtyTier"]["required"]) == set(schemas["QtyTierIn"]["required"])
    assert set(SAMPLES["set_qty_tiers"]["result"]) == set(schemas["QtyTiers"]["required"])


def _doc(method) -> str:
    return " ".join((method.__doc__ or "").split())


def test_the_docstrings_name_the_scope_the_revision_and_the_measure():
    for method in (Offers.list, Offers.iter, Offers.get, AsyncOffers.list, AsyncOffers.iter, AsyncOffers.get):
        assert "Needs ``catalog:read``" in _doc(method), method
    writes = (Offers.create, Offers.end, Items.set_qty_tiers, AsyncOffers.create, AsyncOffers.end, AsyncItems.set_qty_tiers)
    for method in writes:
        assert "Needs ``catalog:write`` and ``pricing:write``" in _doc(method), method
    for method in (Offers.list, AsyncOffers.list, Offers.create, AsyncOffers.create, Items.set_qty_tiers, AsyncItems.set_qty_tiers):
        assert "API revision 2026-12-24" in _doc(method), method
    for method in (Offers.create, AsyncOffers.create):
        doc = _doc(method)
        assert "never stack" in doc and "1 Star" in doc
        assert "suspended" in doc and "StoreSuspendedError" in doc
    for method in (Items.set_qty_tiers, AsyncItems.set_qty_tiers):
        assert "suspended" in _doc(method) and "clears" in _doc(method)
    # Every write that can lower what buyers pay names the measure: the lowest price a buyer could reach.
    measured = (
        Offers.create, AsyncOffers.create, Items.set_qty_tiers, AsyncItems.set_qty_tiers,
        Items.update, AsyncItems.update, Items.reprice, AsyncItems.reprice,
        Variants.add, AsyncVariants.add, Variants.update, AsyncVariants.update,
        Bundles.update, AsyncBundles.update, Coupons.create, AsyncCoupons.create, Coupons.update, AsyncCoupons.update,
    )
    for method in measured:
        assert "lowest price a buyer could reach" in _doc(method), method
    for method in (Offers.end, AsyncOffers.end):
        assert "lowest price" not in _doc(method)  # ending an offer only raises prices: always direct


def test_the_readme_and_changelog_name_the_offers_and_their_revision():
    readme = " ".join((ROOT / "README.md").read_text(encoding="utf-8").split())
    for needle in (
        "`offers.list(status=, limit=, cursor=)`",
        "`offers.create(name, percent_off, scope, ends_at, starts_at=, units_cap=)`",
        "`offers.end(offer_id)`",
        "`items.set_qty_tiers(item_id, tiers)`",
        "`offers` revision 2026-12-24 or later",
        "Offers never stack",
        "never below 1 Star",
        "lowest price a buyer could reach",
        "`list_unit_price_stars` and `offer_id`",
    ):
        assert needle in readme, needle
    changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    entry = " ".join(changelog[changelog.index("## [0.9.0]"):changelog.index("## [0.8.0]")].split())
    assert "API revision 2026-12-24" in entry and "Shop Bot 0.16.0" in entry
    for name in ("offers.list()", "offers.create()", "offers.end()", "items.set_qty_tiers()", "StoreSuspendedError"):
        assert name in entry, name


def test_the_version_is_0_9_0():
    import apexai_shop

    assert apexai_shop.__version__ == "0.9.0"
    assert 'version = "0.9.0"' in (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert "shop-sdk@v0.9.0" in (ROOT / "README.md").read_text(encoding="utf-8")
