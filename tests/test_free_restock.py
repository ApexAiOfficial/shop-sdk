"""0.10.0: free items and back-in-stock alerts (API revision 2026-12-25, Shop Bot 0.17.0), through Shop and
AsyncShop.

A price of 0 makes an item free: buyers claim it in the store's bot with Get it free, once each, and it is never
sold. ``items.create()`` and ``items.update()`` take ``price_stars=0`` and ``free_requires_news``; an item that
cannot be free (a bundle, an item with variants, one that admits to a paid chat, a members-only one) answers 400
``not_free``, raised as :class:`BadRequestError`. A cut to 0 is a price cut like any other, so a deep one waits for
the owner's Approve. Items carry ``free`` and ``free_requires_news``; orders and the ``order.paid`` webhook carry
``free``. ``stock.alerts(item_id)`` reads how many buyers wait for a back-in-stock notice (``inventory:read``):
a count, never who.
"""

from __future__ import annotations

import asyncio
import copy
import hashlib
import hmac
import inspect
import json
from pathlib import Path
from typing import Any, Dict

import httpx
import pytest

from apexai_shop import (
    AsyncPendingApproval,
    AsyncShop,
    BadRequestError,
    Completed,
    NotFoundError,
    PendingApproval,
    PermissionDeniedError,
    Shop,
    ShopError,
    models,
    verify_webhook,
)
from apexai_shop.async_client import AsyncItems, AsyncStock
from apexai_shop.client import Items, Stock
from conftest import PREFIX, SAMPLES, STOCK_ALERTS, answer, make_async_shop, make_shop

ROOT = Path(__file__).resolve().parent.parent

#: An item as a store on revision 2026-12-25 sends a free one: price 0, claimed with Get it free.
FREE_ITEM = dict(SAMPLES["get_item"], price_stars=0, free=True, free_requires_news=True)

#: The store's refusal of a price of 0 on an item that cannot be free, in its own words.
NOT_FREE = {
    "error": "not_free",
    "message": "Item #11 is a bundle: a bundle keeps a price of at least 1 Star. Give its items away one by one instead.",
}


def _paths(recorder) -> list:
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
    """The error ``call(shop)`` raises, the recorder and the sleeps."""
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


# --- the back-in-stock count -----------------------------------------------------------------


@BOTH
def test_stock_alerts_reads_the_count_and_parses(make):
    count, rec, _ = _run(make, lambda shop: shop.stock.alerts(10))
    [request] = rec.requests
    assert (request.method, _paths(rec)) == ("GET", ["/items/10/stock-alerts"])
    assert dict(request.url.params) == {} and "idempotency-key" not in request.headers
    assert isinstance(count, models.StockAlertCount)
    assert (count.item_id, count.title, count.waiting, count.out_of_stock) == (10, "Guide", 3, True)


def test_the_async_read_matches_the_sync_one():
    sync, _, _ = _run(make_shop, lambda shop: shop.stock.alerts(10))
    asynchronous, _, _ = _run(make_async_shop, lambda shop: shop.stock.alerts(10))
    assert sync == asynchronous


@BOTH
def test_an_unknown_item_or_a_store_before_alerts_answers_not_found(make):
    err, rec, sleeps = _raises(
        make, lambda shop: shop.stock.alerts(999), lambda request: httpx.Response(404, json={"error": "not_found"})
    )
    assert type(err) is NotFoundError and (err.status, err.code) == (404, "not_found")
    assert len(rec.requests) == 1 and sleeps == []


@BOTH
def test_a_token_without_inventory_read_is_refused(make):
    refused = {"error": "insufficient_scope", "message": "This token lacks inventory:read."}
    err, rec, _ = _raises(make, lambda shop: shop.stock.alerts(10), lambda request: httpx.Response(403, json=refused))
    assert type(err) is PermissionDeniedError and (err.status, err.code) == (403, "insufficient_scope")
    assert err.message == refused["message"] and len(rec.requests) == 1


def test_the_count_names_no_buyer(contract):
    """A count only: the schema has no field that could name or list a buyer."""
    schema = contract["components"]["schemas"]["StockAlertCount"]
    assert set(schema["properties"]) == set(schema["required"]) == {"item_id", "title", "waiting", "out_of_stock"}
    assert set(models.StockAlertCount.model_fields) == set(schema["properties"])
    assert set(STOCK_ALERTS) == set(schema["properties"])
    assert "never who" in schema["properties"]["waiting"]["description"]


# --- free items: reads -----------------------------------------------------------------------


@BOTH
def test_an_item_carries_free_and_free_requires_news(make):
    item, _, _ = _run(make, lambda shop: shop.items.get(10), lambda request: httpx.Response(200, json=FREE_ITEM))
    assert (item.price_stars, item.free, item.free_requires_news) == (0, True, True)


def test_an_item_from_a_store_before_free_items_still_parses():
    """A store before revision 2026-12-25 sends neither field: the item is not free and asks for no news."""
    assert "free" not in SAMPLES["get_item"] and "free_requires_news" not in SAMPLES["get_item"]
    item = models.ItemDetail.model_validate(SAMPLES["get_item"])
    assert (item.free, item.free_requires_news) == (False, False)
    bundle = models.Bundle.model_validate(dict(SAMPLES["get_item"], warning=None))
    assert (bundle.free, bundle.free_requires_news) == (False, False)
    free_bundle_row = models.Bundle.model_validate(dict(FREE_ITEM, warning=None))
    assert free_bundle_row.free is True  # the Bundle schema carries the fields too


@BOTH
def test_orders_carry_free(make):
    page = copy.deepcopy(SAMPLES["list_orders"])
    page["data"][0].update(total_stars=0, free=True)
    order = dict(SAMPLES["get_order"], subtotal_stars=0, total_stars=0, refundable=False, free=True)
    order["items"] = [{"title": "Starter guide", "quantity": 1, "unit_price_stars": 0}]
    order["receipts"] = []

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=page if request.url.path.endswith("/orders") else order)

    def call(shop):
        if isinstance(shop, AsyncShop):
            async def both():
                return await shop.orders.list(), await shop.orders.get(100)

            return both()
        return shop.orders.list(), shop.orders.get(100)

    (listed, detail), _, _ = _run(make, call, handler)
    row = listed.data[0]
    assert (row.free, row.total_stars) == (True, 0)
    assert (detail.free, detail.total_stars, detail.refundable) == (True, 0, False)


def test_an_order_from_a_store_before_free_items_still_parses():
    assert "free" not in SAMPLES["get_order"] and "free" not in SAMPLES["list_orders"]["data"][0]
    assert models.OrderDetail.model_validate(SAMPLES["get_order"]).free is False
    assert models.OrderPage.model_validate(SAMPLES["list_orders"]).data[0].free is False


def test_the_free_fields_are_typed_from_the_contract(contract):
    schemas = contract["components"]["schemas"]
    for name, fields in (("ItemDetail", ("free", "free_requires_news")), ("Bundle", ("free", "free_requires_news")),
                         ("OrderSummary", ("free",)), ("OrderDetail", ("free",))):
        model = getattr(models, name)
        for field in fields:
            prop = schemas[name]["properties"][field]
            assert (prop["type"], prop["default"]) == ("boolean", False), (name, field)
            assert field not in schemas[name].get("required", []), (name, field)
            assert not model.model_fields[field].is_required(), (name, field)
            assert model.model_fields[field].default is False, (name, field)
    # The contract gives list rows no `free`: a free item's row reads price_stars 0.
    assert "free" not in schemas["ItemSummary"]["properties"]
    assert "free" not in models.ItemSummary.model_fields


# --- free items: writes ----------------------------------------------------------------------


@BOTH
def test_create_item_at_0_sends_the_price_and_free_requires_news(make):
    created = answer(result=dict(FREE_ITEM, status="hidden"))

    def call(shop):
        return shop.items.create(1, "Starter guide", 0, free_requires_news=True, idempotency_key="free-create-0001")

    done, rec, _ = _run(make, call, lambda request: httpx.Response(200, json=created))
    [request] = rec.requests
    assert (request.method, _paths(rec)) == ("POST", ["/items"])
    assert request.headers["idempotency-key"] == "free-create-0001"
    # 0 is a price, never "leave it out": the store reads an absent price as a missing field.
    assert json.loads(request.content) == {
        "category_id": 1, "title": "Starter guide", "price_stars": 0, "free_requires_news": True,
    }
    assert isinstance(done, Completed) and isinstance(done.result, models.ItemDetail)
    assert (done.result.free, done.result.free_requires_news, done.result.price_stars) == (True, True, 0)


def test_create_item_leaves_free_requires_news_out_unless_asked():
    """The store's default is false, and a store before revision 2026-12-25 refuses a field it does not know:
    the client sends it only when it is true."""
    _, rec, _ = _run(make_shop, lambda shop: shop.items.create(1, "Guide", 300))
    assert json.loads(rec.requests[0].content) == {"category_id": 1, "title": "Guide", "price_stars": 300}
    _, rec, _ = _run(make_shop, lambda shop: shop.items.create(1, "Guide", 0, free_requires_news=False))
    assert json.loads(rec.requests[0].content) == {"category_id": 1, "title": "Guide", "price_stars": 0}


@BOTH
def test_update_item_to_0_and_free_requires_news_on_its_own(make):
    def call(shop):
        if isinstance(shop, AsyncShop):
            async def both():
                return (await shop.items.update(10, version="v1", price_stars=0),
                        await shop.items.update(10, free_requires_news=False))

            return both()
        return shop.items.update(10, version="v1", price_stars=0), shop.items.update(10, free_requires_news=False)

    (priced, switched), rec, _ = _run(make, call)
    assert [request.method for request in rec.requests] == ["PATCH", "PATCH"]
    assert _paths(rec) == ["/items/10", "/items/10"]
    assert json.loads(rec.requests[0].content) == {"version": "v1", "price_stars": 0}
    # free_requires_news needs no version on its own, and false is sent: it switches the request off.
    assert json.loads(rec.requests[1].content) == {"free_requires_news": False}
    assert isinstance(priced, Completed) and isinstance(switched, Completed)


@BOTH
@pytest.mark.parametrize(
    "call",
    [
        lambda shop: shop.items.update(11, version="v1", price_stars=0, idempotency_key="free-refused-0001"),
        lambda shop: shop.items.create(1, "Members' guide", 0, idempotency_key="free-refused-0001"),
    ],
    ids=["update_item", "create_item"],
)
def test_an_item_that_cannot_be_free_answers_not_free(make, call):
    err, rec, sleeps = _raises(make, call, lambda request: httpx.Response(400, json=NOT_FREE, headers={"x-request-id": "req-7"}))
    assert type(err) is BadRequestError
    assert (err.status, err.code, err.request_id) == (400, "not_free", "req-7")
    assert err.message == NOT_FREE["message"] and err.fields == []
    assert str(err) == f"400 not_free: {NOT_FREE['message']} (request id req-7)"
    assert err.idempotency_key == "free-refused-0001"
    assert len(rec.requests) == 1 and sleeps == []  # a refusal is final: never retried


def _deep(request: httpx.Request) -> httpx.Response:
    if request.method == "GET":  # approvals.get, from wait()
        return httpx.Response(200, json=dict(SAMPLES["get_approval"], status="done", decided_at="2026-12-25T12:01:00Z"))
    return httpx.Response(
        202,
        json=answer(
            "pending_approval",
            approval={"id": 12, "status": "pending", "expires_at": "2026-12-25T12:15:00Z",
                      "reasons": ["item 10: price cut to 0 Stars is 100% below 300 Stars: over the 50% limit within 24 hours"]},
            effect={"summary": "Make Guide free (300 -> 0 Stars).", "details": {}},
            next="Wait for the store owner to tap Approve in Telegram.",
        ),
    )


def test_a_cut_to_0_is_measured_like_any_price_cut():
    """A cut to 0 within 24 hours of a price is deep: the same PendingApproval as any deep cut, and wait()."""
    shop, rec, _ = make_shop(_deep)
    with shop:
        pending = shop.items.update(10, version="v1", price_stars=0)
        assert type(pending) is PendingApproval and not isinstance(pending, Completed)
        assert pending.result is None and pending.approval.id == 12
        assert "0 Stars" in pending.approval.reasons[0]
        final = pending.wait(timeout=10, poll=2)
    assert final.status == "done" and _paths(rec) == ["/items/10", "/approvals/12"]


def test_the_async_cut_to_0_answers_async_pending_approval():
    async def main():
        shop, rec, _ = make_async_shop(_deep)
        async with shop:
            pending = await shop.items.update(10, version="v1", price_stars=0)
            final = await pending.wait(timeout=10, poll=2)
        return pending, final, rec

    pending, final, rec = asyncio.run(main())
    assert type(pending) is AsyncPendingApproval and isinstance(pending, PendingApproval)
    assert final.status == "done" and _paths(rec)[-1] == "/approvals/12"


# --- order.paid of a free claim --------------------------------------------------------------

SECRET = "whsec_test_" + "c" * 32
NOW = 1_766_656_800


def _signed(data: Dict[str, Any], revision: str, kind: str = "order.paid") -> tuple:
    body = json.dumps(
        {
            "id": "1c9b3d2e-3f4a-4b5c-9d8e-123456789abc",
            "type": kind,
            "created_at": "2026-12-25T10:00:00Z",
            "api_revision": revision,
            "data": data,
        },
        separators=(",", ":"),
    ).encode("utf-8")
    signature = hmac.new(SECRET.encode(), f"{NOW}.".encode() + body, hashlib.sha256).hexdigest()
    headers = {
        "Shop-Webhook-Id": "1c9b3d2e-3f4a-4b5c-9d8e-123456789abc",
        "Shop-Webhook-Timestamp": str(NOW),
        "Shop-Webhook-Signature": f"v1={signature}",
    }
    return body, headers


def _webhooks() -> Dict[str, Any]:
    return json.loads((ROOT / "contract" / "merchant-webhooks-v1.json").read_text(encoding="utf-8"))


def _conforms(data: Dict[str, Any], schema: Dict[str, Any]) -> bool:
    """The rules of the webhook contract's event data this test needs: required keys, and declared types."""
    if not set(schema["required"]) <= set(data):
        return False
    kinds = {"integer": int, "boolean": bool, "string": str, "array": list}
    for key, value in data.items():
        kind = schema["properties"].get(key, {}).get("type")
        if kind is None:
            continue
        if kind == "integer" and isinstance(value, bool):
            return False
        if not isinstance(value, kinds[kind]):
            return False
    return True


def test_the_webhook_contract_adds_free_to_order_paid_only():
    """``free`` is optional on order.paid; order.refunded has none, since a free claim is never refundable."""
    definitions = _webhooks()["$defs"]
    paid = definitions["OrderPaidData"]
    assert paid["properties"]["free"]["type"] == "boolean" and "free" not in paid["required"]
    assert paid["properties"]["total_stars"]["minimum"] == 0
    assert "free" not in definitions["OrderRefundedData"]["properties"]
    assert "free" not in definitions["OrderLine"]["properties"]  # a property of the order, not of a line


@pytest.mark.parametrize(
    "data,revision",
    [
        (  # a free claim: no Stars were paid, and it is no sale
            {"order_id": 13, "paid_at": "2026-12-25T10:00:00Z", "total_stars": 0, "free": True,
             "items": [{"item_id": 12, "title": "Starter guide", "qty": 1, "unit_price_stars": 0}]},
            "2026-12-25",
        ),
        (  # a paid order on the same revision
            {"order_id": 14, "paid_at": "2026-12-25T10:05:00Z", "total_stars": 300, "free": False,
             "items": [{"item_id": 10, "title": "Guide", "qty": 1, "unit_price_stars": 300}]},
            "2026-12-25",
        ),
        (  # an event sent before free items existed: no key
            {"order_id": 12, "paid_at": "2026-12-24T10:00:00Z", "total_stars": 300,
             "items": [{"item_id": 10, "title": "Guide", "qty": 1, "unit_price_stars": 300}]},
            "2026-12-24",
        ),
    ],
    ids=["free-claim", "paid", "before-free-items"],
)
def test_order_paid_passes_free_through(data, revision):
    """``verify_webhook`` returns ``data`` as the contract's JSON: read the claim with ``data.get("free")``."""
    body, headers = _signed(data, revision)
    event = verify_webhook(body, headers, SECRET, now=NOW)
    assert event.type == "order.paid" and event.api_revision == revision and event.data == data
    assert _conforms(event.data, _webhooks()["$defs"]["OrderPaidData"])
    assert event.data.get("free", False) is (data["total_stars"] == 0)


# --- the surface and its docs ----------------------------------------------------------------


def test_the_stock_resources_gain_exactly_alerts():
    for cls in (Stock, AsyncStock):
        assert {name for name in vars(cls) if not name.startswith("_")} == {
            "list", "iter", "item", "alerts", "stage", "commit", "void", "release", "import_keys",
        }, cls
    assert inspect.iscoroutinefunction(AsyncStock.alerts) and not inspect.iscoroutinefunction(Stock.alerts)
    assert "StockAlertCount" in models.__all__
    assert inspect.signature(Stock.alerts).return_annotation in ("StockAlertCount", models.StockAlertCount)


def test_the_item_writes_take_free_requires_news_as_a_typed_parameter():
    for method in (Items.create, AsyncItems.create):
        parameter = inspect.signature(method).parameters["free_requires_news"]
        assert parameter.kind is inspect.Parameter.KEYWORD_ONLY and parameter.default is False, method
        assert parameter.annotation in ("bool", bool), method
    for method in (Items.update, AsyncItems.update):
        parameter = inspect.signature(method).parameters["free_requires_news"]
        assert parameter.kind is inspect.Parameter.KEYWORD_ONLY and parameter.default is None, method
        assert parameter.annotation in ("Optional[bool]", "bool | None"), method


def _doc(method) -> str:
    return " ".join((method.__doc__ or "").split())


def test_the_docstrings_name_the_scope_the_revision_and_the_rules():
    for method in (Stock.alerts, AsyncStock.alerts):
        doc = _doc(method)
        for needle in ("Needs ``inventory:read``", "API revision 2026-12-25", "never who", "NotFoundError"):
            assert needle in doc, (method, needle)
    for method in (Items.create, AsyncItems.create, Items.update, AsyncItems.update):
        doc = _doc(method)
        for needle in ("A price of 0 makes", "Get it free", "once each", "never sold", "``not_free``",
                       "BadRequestError", "``free_requires_news``", "API revision 2026-12-25"):
            assert needle in doc, (method, needle)
    for method in (Items.update, AsyncItems.update):
        doc = _doc(method)
        assert "a cut to 0 is a price cut like any other" in doc
        assert "lowest price a buyer could reach" in doc  # still measured as every price write
        for reason in ("a bundle", "variants", "paid chat", "members-only"):  # why an item cannot be free
            assert reason in doc.lower(), reason


def test_the_readme_and_changelog_name_the_free_items_and_the_alerts():
    readme = " ".join((ROOT / "README.md").read_text(encoding="utf-8").split())
    for needle in (
        "`stock.alerts(item_id)`",
        "`items.create(category_id, title, price_stars, description=, free_requires_news=)`",
        "`items.update(item_id, version=, title=, description=, price_stars=, active=, free_requires_news=)`",
        "### Free items and back-in-stock alerts",
        "revision 2026-12-25",
        "Shop Bot 0.17.0",
        "`not_free`",
        "Get it free",
        "a count, never who",
        "event.data.get(\"free\")",
    ):
        assert needle in readme, needle
    changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    entry = " ".join(changelog[changelog.index("## [0.10.0]"):changelog.index("## [0.9.0]")].split())
    assert "API revision 2026-12-25" in entry and "Shop Bot 0.17.0" in entry
    for name in ("stock.alerts()", "StockAlertCount", "free_requires_news", "not_free", "BadRequestError",
                 "OrderSummary.free", "OrderDetail.free", "ItemDetail.free"):
        assert name in entry, name


def test_the_version_is_0_10_0():
    import apexai_shop

    assert apexai_shop.__version__ == "0.10.0"
    assert 'version = "0.10.0"' in (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert "shop-sdk@v0.10.0" in (ROOT / "README.md").read_text(encoding="utf-8")
