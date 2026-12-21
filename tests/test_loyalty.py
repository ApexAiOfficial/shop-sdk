"""0.11.0: loyalty points (API revision 2026-12-26, Shop Bot 0.18.0), through Shop and AsyncShop.

``shop.loyalty.update(enabled=, rate=, max_order_pct=, hold_days=)`` changes the store's loyalty-points terms
(``catalog:write`` and ``pricing:write``). A change that gives more away (switching on; while on, a higher rate, a
larger share of an order or a shorter hold) waits for the owner's Approve: ``PendingApproval``. A less generous one
applies at once: ``Completed`` with the terms. A suspended store refuses the generous ones (423,
``StoreSuspendedError``). ``store().store.loyalty`` reads the terms, ``OrderDetail.loyalty_points`` the points an
order spent, and the ``order.paid`` and ``order.refunded`` webhooks carry ``loyalty_points``.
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
    PendingApproval,
    Shop,
    ShopError,
    StoreSuspendedError,
    models,
    verify_webhook,
)
from apexai_shop.async_client import AsyncLoyalty
from apexai_shop.client import Loyalty
from conftest import LOYALTY, PREFIX, SAMPLES, answer, make_async_shop, make_shop

ROOT = Path(__file__).resolve().parent.parent

#: The store's answer to a change that gives more away: nothing changed yet, the owner decides.
PENDING = answer(
    "pending_approval",
    approval={
        "id": 31,
        "status": "pending",
        "expires_at": "2026-12-26T12:15:00Z",
        "reasons": [
            "switching loyalty points on: 5 points per 100 Stars, up to 20% of an order, spendable 14 days after the order"
        ],
    },
    effect={"summary": "Switch loyalty points on.",
            "details": {"before": dict(LOYALTY, enabled=False), "after": LOYALTY, "lowers_prices": True}},
    next="Wait for the store owner to tap Approve in Telegram.",
)

#: The store's answer to a less generous change: applied at once, with the terms now.
DONE = answer(result=dict(LOYALTY, rate=2), effect={"summary": "Loyalty points: 2 per 100 Stars.", "details": {}})

SUSPENDED = {"error": "store_suspended", "message": "The store is suspended: more generous points wait until it is back."}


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


# --- update_loyalty: approval or completed ------------------------------------------------------------------------


@BOTH
def test_switching_on_waits_for_the_owner(make):
    pending, rec, _ = _run(
        make,
        lambda shop: shop.loyalty.update(enabled=True, idempotency_key="loyalty-on-000001"),
        lambda request: httpx.Response(202, json=PENDING),
    )
    [request] = rec.requests
    assert (request.method, _paths(rec)) == ("PATCH", ["/loyalty"])
    assert json.loads(request.content) == {"enabled": True}
    assert request.headers["idempotency-key"] == "loyalty-on-000001"
    assert isinstance(pending, PendingApproval) and not isinstance(pending, Completed)
    expected = AsyncPendingApproval if make is make_async_shop else PendingApproval
    assert type(pending) is expected
    assert pending.result is None and pending.approval.id == 31 and pending.approval.status == "pending"
    assert pending.effect is not None and pending.effect.summary == "Switch loyalty points on."


@BOTH
def test_a_less_generous_change_is_completed_with_the_terms(make):
    done, rec, _ = _run(make, lambda shop: shop.loyalty.update(rate=2), lambda request: httpx.Response(200, json=DONE))
    assert json.loads(rec.requests[0].content) == {"rate": 2}
    assert "idempotency-key" in rec.requests[0].headers  # every write carries one
    assert isinstance(done, Completed) and not isinstance(done, PendingApproval)
    assert isinstance(done.result, models.LoyaltyTerms)
    assert (done.result.enabled, done.result.rate, done.result.max_order_pct, done.result.hold_days) == (True, 2, 20, 14)
    assert done.result.model_dump() == dict(LOYALTY, rate=2)


@BOTH
def test_the_terms_as_they_are_answer_noop(make):
    same = answer(result=LOYALTY, noop=True)
    done, _, _ = _run(make, lambda shop: shop.loyalty.update(rate=5, enabled=True),
                      lambda request: httpx.Response(200, json=same))
    assert isinstance(done, Completed) and done.noop is True and done.result.model_dump() == LOYALTY


def test_the_sync_and_async_answers_agree():
    sync, _, _ = _run(make_shop, lambda shop: shop.loyalty.update(rate=2), lambda r: httpx.Response(200, json=DONE))
    asynchronous, _, _ = _run(make_async_shop, lambda shop: shop.loyalty.update(rate=2),
                              lambda r: httpx.Response(200, json=DONE))
    assert sync.result == asynchronous.result and sync.status == asynchronous.status == "done"


def test_the_pending_change_waits_through_get_approval():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return httpx.Response(200, json=dict(SAMPLES["get_approval"], id=31, status="done",
                                                 decided_at="2026-12-26T12:01:00Z"))
        return httpx.Response(202, json=PENDING)

    shop, rec, _ = make_shop(handler)
    with shop:
        final = shop.loyalty.update(enabled=True).wait(timeout=10, poll=2)
    assert final.status == "done" and _paths(rec) == ["/loyalty", "/approvals/31"]

    async def main():
        ashop, arec, _ = make_async_shop(handler)
        async with ashop:
            pending = await ashop.loyalty.update(enabled=True)
            return await pending.wait(timeout=10, poll=2), arec

    final, arec = asyncio.run(main())
    assert final.status == "done" and _paths(arec) == ["/loyalty", "/approvals/31"]


@BOTH
def test_only_the_terms_given_are_sent_and_0_and_false_are_terms(make):
    """``None`` leaves a term as it is, so it is never sent; 0 days and switching off are real terms."""
    def call(shop):
        if isinstance(shop, AsyncShop):
            async def both():
                return (await shop.loyalty.update(enabled=False),
                        await shop.loyalty.update(hold_days=0, max_order_pct=50, rate=None))

            return both()
        return shop.loyalty.update(enabled=False), shop.loyalty.update(hold_days=0, max_order_pct=50, rate=None)

    _, rec, _ = _run(make, call, lambda request: httpx.Response(200, json=DONE))
    assert [json.loads(r.content) for r in rec.requests] == [{"enabled": False}, {"max_order_pct": 50, "hold_days": 0}]


@BOTH
def test_no_term_is_the_stores_nothing_to_change(make):
    """The SDK checks no term itself, as it checks no range anywhere: the store answers, and the SDK raises."""
    refused = {"error": "nothing_to_change", "message": "Set at least one term."}
    err, rec, sleeps = _raises(make, lambda shop: shop.loyalty.update(), lambda r: httpx.Response(400, json=refused))
    assert json.loads(rec.requests[0].content) == {}
    assert type(err) is BadRequestError and (err.status, err.code) == (400, "nothing_to_change")
    assert len(rec.requests) == 1 and sleeps == []


@BOTH
def test_a_term_out_of_range_is_the_stores_to_refuse(make):
    refused = {"error": "invalid_request", "fields": ["body.rate"]}  # the store's answer names the field, no message
    err, rec, _ = _raises(make, lambda shop: shop.loyalty.update(rate=21), lambda r: httpx.Response(422, json=refused))
    assert json.loads(rec.requests[0].content) == {"rate": 21}  # sent as given: the store holds the ranges
    assert type(err) is BadRequestError and (err.status, err.code) == (422, "invalid_request")
    assert err.fields == ["body.rate"] and err.message  # the SDK's default message for a 422


@BOTH
def test_a_suspended_store_refuses_a_more_generous_change(make):
    err, rec, sleeps = _raises(
        make,
        lambda shop: shop.loyalty.update(rate=10, idempotency_key="loyalty-rate-0001"),
        lambda request: httpx.Response(423, json=SUSPENDED, headers={"x-request-id": "req-9"}),
    )
    assert type(err) is StoreSuspendedError
    assert (err.status, err.code, err.request_id) == (423, "store_suspended", "req-9")
    assert err.message == SUSPENDED["message"] and err.idempotency_key == "loyalty-rate-0001"
    assert len(rec.requests) == 1 and sleeps == []  # never retried


# --- reads: the store's terms, an order's points ------------------------------------------------------------------


@BOTH
def test_the_store_carries_its_loyalty_terms(make):
    response, _, _ = _run(make, lambda shop: shop.store())
    assert isinstance(response.store.loyalty, models.LoyaltyTerms)
    assert response.store.loyalty.model_dump() == LOYALTY


def test_a_store_before_loyalty_points_still_parses():
    older = copy.deepcopy(SAMPLES["get_store"])
    del older["store"]["loyalty"]
    older["api_revision"] = "2026-12-25"
    assert models.StoreResponse.model_validate(older).store.loyalty is None
    assert models.StoreInfo.model_validate({"name": "Demo", "tier": "starter", "currency": "XTR"}).loyalty is None


@BOTH
def test_an_order_carries_the_points_it_spent(make):
    order = dict(SAMPLES["get_order"], subtotal_stars=300, total_stars=240, loyalty_points=60)
    detail, _, _ = _run(make, lambda shop: shop.orders.get(100), lambda request: httpx.Response(200, json=order))
    assert (detail.loyalty_points, detail.total_stars) == (60, 240)


def test_an_order_from_a_store_before_loyalty_points_reads_0():
    assert "loyalty_points" not in SAMPLES["get_order"]
    assert models.OrderDetail.model_validate(SAMPLES["get_order"]).loyalty_points == 0
    assert "loyalty_points" not in models.OrderSummary.model_fields  # list rows carry none, as in the contract


def test_the_loyalty_models_are_typed_from_the_contract(contract):
    schemas = contract["components"]["schemas"]
    terms = models.LoyaltyTerms.model_fields
    assert set(terms) == set(schemas["LoyaltyTerms"]["properties"])
    assert all(field.is_required() for field in terms.values())
    assert terms["enabled"].annotation is bool
    assert {name: terms[name].annotation for name in ("rate", "max_order_pct", "hold_days")} == {
        "rate": int, "max_order_pct": int, "hold_days": int,
    }
    assert not models.StoreInfo.model_fields["loyalty"].is_required()
    assert models.OrderDetail.model_fields["loyalty_points"].default == 0
    assert {"LoyaltyTerms", "LoyaltyAnswer"} <= set(models.__all__)
    assert "UpdateLoyalty" not in models.__all__  # a request body: the method's keyword arguments


# --- webhooks: order.paid and order.refunded ----------------------------------------------------------------------

SECRET = "whsec_test_" + "d" * 32
NOW = 1_766_743_200


def _signed(kind: str, data: Dict[str, Any], revision: str) -> tuple:
    body = json.dumps(
        {"id": "2d8c4e3f-4a5b-4c6d-8e9f-23456789abcd", "type": kind, "created_at": "2026-12-26T10:00:00Z",
         "api_revision": revision, "data": data},
        separators=(",", ":"),
    ).encode("utf-8")
    signature = hmac.new(SECRET.encode(), f"{NOW}.".encode() + body, hashlib.sha256).hexdigest()
    headers = {"Shop-Webhook-Id": "2d8c4e3f-4a5b-4c6d-8e9f-23456789abcd", "Shop-Webhook-Timestamp": str(NOW),
               "Shop-Webhook-Signature": f"v1={signature}"}
    return body, headers


def _webhooks() -> Dict[str, Any]:
    return json.loads((ROOT / "contract" / "merchant-webhooks-v1.json").read_text(encoding="utf-8"))


def _conforms(data: Dict[str, Any], schema: Dict[str, Any]) -> bool:
    """The rules of the webhook contract's event data this test needs: required keys, and declared types."""
    if not set(schema["required"]) <= set(data):
        return False
    kinds = {"integer": int, "boolean": bool, "string": str, "array": list, "object": dict}
    for key, value in data.items():
        prop = schema["properties"].get(key, {})
        kind = prop.get("type")
        if kind is None:
            continue
        if kind == "integer" and (isinstance(value, bool) or value < prop.get("minimum", value)):
            return False
        if not isinstance(value, kinds[kind]):
            return False
    return True


def test_the_webhook_contract_adds_loyalty_points_to_both_order_events():
    definitions = _webhooks()["$defs"]
    for name in ("OrderPaidData", "OrderRefundedData"):
        prop = definitions[name]["properties"]["loyalty_points"]
        assert (prop["type"], prop["minimum"]) == ("integer", 0), name
        assert "loyalty_points" not in definitions[name]["required"], name
        assert "absent from events sent before loyalty points existed" in prop["description"], name


PAID = {"order_id": 15, "paid_at": "2026-12-26T10:00:00Z", "total_stars": 240,
        "items": [{"item_id": 10, "title": "Guide", "qty": 1, "unit_price_stars": 300}]}
REFUNDED = {"order_id": 15, "refunded_at": "2026-12-27T09:00:00Z", "refunded_stars": 240}


@pytest.mark.parametrize(
    "kind,data,revision,points",
    [
        ("order.paid", dict(PAID, loyalty_points=60), "2026-12-26", 60),
        ("order.paid", dict(PAID, total_stars=300, loyalty_points=0), "2026-12-26", 0),
        ("order.paid", dict(PAID, total_stars=300), "2026-12-25", None),
        ("order.refunded", dict(REFUNDED, loyalty_points=60), "2026-12-26", 60),
        ("order.refunded", dict(REFUNDED), "2026-12-25", None),
    ],
    ids=["paid-spent", "paid-none", "paid-before", "refunded-gave-back", "refunded-before"],
)
def test_order_events_pass_loyalty_points_through(kind, data, revision, points):
    """``event.data`` is the contract's JSON: read the points with ``data.get("loyalty_points", 0)``."""
    body, headers = _signed(kind, data, revision)
    event = verify_webhook(body, headers, SECRET, now=NOW)
    assert (event.type, event.api_revision, event.data) == (kind, revision, data)
    schema = "OrderPaidData" if kind == "order.paid" else "OrderRefundedData"
    assert _conforms(event.data, _webhooks()["$defs"][schema])
    assert event.data.get("loyalty_points") == points
    assert event.data.get("loyalty_points", 0) == (points or 0)


def test_a_negative_points_value_breaks_the_contract():
    assert not _conforms(dict(PAID, loyalty_points=-1), _webhooks()["$defs"]["OrderPaidData"])


# --- the surface and its docs -------------------------------------------------------------------------------------


def test_the_loyalty_resource_has_exactly_update():
    for cls in (Loyalty, AsyncLoyalty):
        assert {name for name in vars(cls) if not name.startswith("_")} == {"update"}, cls
    assert inspect.iscoroutinefunction(AsyncLoyalty.update) and not inspect.iscoroutinefunction(Loyalty.update)
    shop, _, _ = make_shop()
    with shop:
        assert isinstance(shop, Shop) and type(shop.loyalty) is Loyalty

    async def main():
        ashop, _, _ = make_async_shop()
        async with ashop:
            return type(ashop.loyalty)

    assert asyncio.run(main()) is AsyncLoyalty


def test_the_terms_are_typed_keyword_parameters():
    expected = {"enabled": ("Optional[bool]", "bool | None"), "rate": ("Optional[int]", "int | None"),
                "max_order_pct": ("Optional[int]", "int | None"), "hold_days": ("Optional[int]", "int | None")}
    for method in (Loyalty.update, AsyncLoyalty.update):
        parameters = inspect.signature(method).parameters
        assert list(parameters) == ["self", "enabled", "rate", "max_order_pct", "hold_days", "idempotency_key"]
        for name, annotations in expected.items():
            assert parameters[name].kind is inspect.Parameter.KEYWORD_ONLY, (method, name)
            assert parameters[name].default is None, (method, name)
            assert parameters[name].annotation in annotations, (method, name)


def _doc(method) -> str:
    return " ".join((method.__doc__ or "").split())


def test_the_docstrings_name_the_scopes_the_revision_and_the_rules():
    for method in (Loyalty.update, AsyncLoyalty.update):
        doc = _doc(method)
        for needle in ("Needs ``catalog:write`` and ``pricing:write``", "API revision 2026-12-26",
                       "One point is one Star off a later order", "no cash value", "1 to 20", "1 to 50", "0 to 60",
                       "after every other discount", "never below 1 Star", "PendingApproval",
                       "switching on; while on, a higher rate, a larger share or a shorter hold",
                       "StoreSuspendedError", "``None`` leaves a term as it is", "NotFoundError"):
            assert needle in doc, (method, needle)


def test_the_readme_and_changelog_name_loyalty_points():
    readme = " ".join((ROOT / "README.md").read_text(encoding="utf-8").split())
    for needle in (
        "`loyalty.update(enabled=, rate=, max_order_pct=, hold_days=)`",
        "### Loyalty points",
        "revision 2026-12-26",
        "Shop Bot 0.18.0",
        "One point is one Star off",
        "no cash value",
        "`store().store.loyalty`",
        "`OrderDetail.loyalty_points`",
        'event.data.get("loyalty_points", 0)',
    ):
        assert needle in readme, needle
    changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    entry = " ".join(changelog[changelog.index("## [0.11.0]"):changelog.index("## [0.10.0]")].split())
    assert "API revision 2026-12-26" in entry and "Shop Bot 0.18.0" in entry
    for name in ("loyalty.update()", "LoyaltyTerms", "LoyaltyAnswer", "StoreInfo.loyalty", "OrderDetail.loyalty_points",
                 "PendingApproval", "StoreSuspendedError", "order.refunded"):
        assert name in entry, name


def test_the_version_is_0_11_0():
    import apexai_shop

    assert apexai_shop.__version__ == "0.11.0"
    assert 'version = "0.11.0"' in (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert "shop-sdk@v0.11.0" in (ROOT / "README.md").read_text(encoding="utf-8")
