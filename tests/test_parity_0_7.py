"""0.7.0: paid channels and groups, orders paid outside Telegram, and the store's features.

The reads added by API revisions 2026-12-20 (access chats), 2026-12-21 (outside orders) and
2026-12-22 (store features), through Shop and AsyncShop, and the older answers they must
still parse: a store on an earlier revision sends none of the new fields.
"""

from __future__ import annotations

import asyncio
import copy
from decimal import Decimal

import httpx
import pytest

from apexai_shop import NotFoundError, models
from conftest import PREFIX, SAMPLES, make_async_shop, make_shop

OUTSIDE_ID = SAMPLES["get_outside_order"]["outside_order_id"]


def _paths(recorder):
    return [request.url.path[len(PREFIX):] for request in recorder.requests]


# --- reads, sync and async ----------------------------------------------------------


def test_the_new_reads_hit_their_paths_and_parse():
    shop, rec, _ = make_shop()
    with shop:
        chats = shop.access_chats.list()
        page = shop.outside_orders.list(status="paid", limit=5)
        order = shop.outside_orders.get(OUTSIDE_ID)
        setup = shop.outside_payments.get()
    assert _paths(rec) == ["/access-chats", "/outside-orders", f"/outside-orders/{OUTSIDE_ID}", "/outside-payments"]
    assert dict(rec.requests[1].url.params) == {"status": "paid", "limit": "5"}
    assert isinstance(chats, models.AccessChatList) and chats.data[0].sellable is True
    assert chats.untrusted_fields == ["data[].title", "data[].username"]
    assert chats.data[0].item_ids == [10] and chats.data[0].plan_ids == [5]
    assert isinstance(page, models.OutsideOrderPage) and isinstance(page.data[0], models.OutsideOrderRow)
    assert isinstance(order, models.OutsideOrderDetail) and order.untrusted_fields == ["external_id", "refund_reason"]
    assert Decimal(order.amount) == Decimal("2.5") and order.order_id == 101
    assert order.items[0].item_id == 10 and order.items[0].bundle_item_id is None
    assert isinstance(setup, models.OutsidePayments) and setup.ton.address_hint == "UQAb…x9Yz"
    assert setup.items[0].currency == "TON" and setup.signing_secret.set is True and setup.xrocket.status is None


def test_the_async_reads_match_the_sync_ones():
    async def main():
        shop, rec, _ = make_async_shop()
        async with shop:
            chats = await shop.access_chats.list()
            page = await shop.outside_orders.list(status="claimed")
            order = await shop.outside_orders.get(OUTSIDE_ID)
            setup = await shop.outside_payments.get()
        return rec, chats, page, order, setup

    rec, chats, page, order, setup = asyncio.run(main())
    assert _paths(rec) == ["/access-chats", "/outside-orders", f"/outside-orders/{OUTSIDE_ID}", "/outside-payments"]
    assert dict(rec.requests[1].url.params) == {"status": "claimed"}
    shop, _, _ = make_shop()
    with shop:
        assert chats == shop.access_chats.list()
        assert page == shop.outside_orders.list(status="claimed")
        assert order == shop.outside_orders.get(OUTSIDE_ID)
        assert setup == shop.outside_payments.get()


@pytest.mark.parametrize("hostile", ["../store", "oo_x/../../store", "oo_x?status=all", "oo_x#frag", "oo_x%2F"])
def test_an_outside_order_id_never_leaves_its_path_segment(hostile):
    """The id is the caller's text: whatever it holds stays one percent-encoded segment."""
    shop, rec, _ = make_shop()
    with shop:
        with pytest.raises(NotFoundError):  # the sample route knows only the real id
            shop.outside_orders.get(hostile)
    request = rec.requests[0]
    assert request.url.raw_path.startswith(PREFIX.encode() + b"/outside-orders/")
    segment = request.url.raw_path[len(PREFIX) + len("/outside-orders/"):]
    assert b"/" not in segment and b"?" not in segment and b"#" not in segment
    assert dict(request.url.params) == {}


def test_an_unknown_outside_order_is_not_found():
    def handler(request):
        return httpx.Response(404, json={"error": "not_found", "message": "No such outside order."})

    shop, _, _ = make_shop(handler)
    with shop:
        with pytest.raises(NotFoundError) as caught:
            shop.outside_orders.get("oo_abcdefghjk23456789zz")
    assert caught.value.status == 404 and caught.value.code == "not_found"


@pytest.mark.parametrize("make", [make_shop, make_async_shop], ids=["sync", "async"])
def test_outside_orders_iter_follows_the_cursor_with_the_first_pages_filters(make):
    base = SAMPLES["list_outside_orders"]["data"][0]

    def handler(request):
        cursor = request.url.params.get("cursor")
        if cursor is None:
            return httpx.Response(200, json={"untrusted_fields": [], "data": [dict(base, outside_order_id="oo_aaaaaaaaaaaaaaaaaaaa")], "next_cursor": "c1"})
        if cursor == "c1":
            return httpx.Response(200, json={"untrusted_fields": [], "data": [dict(base, outside_order_id="oo_bbbbbbbbbbbbbbbbbbbb")], "next_cursor": "c1"})
        raise AssertionError(cursor)

    shop, rec, _ = make(handler)
    if make is make_shop:
        with shop:
            ids = [row.outside_order_id for row in shop.outside_orders.iter(status="refunded", limit=1)]
    else:
        async def main():
            async with shop:
                return [row.outside_order_id async for row in shop.outside_orders.iter(status="refunded", limit=1)]

        ids = asyncio.run(main())
    # A server that repeats a cursor ends the walk instead of looping for ever.
    assert ids == ["oo_aaaaaaaaaaaaaaaaaaaa", "oo_bbbbbbbbbbbbbbbbbbbb"]
    assert dict(rec.requests[0].url.params) == {"status": "refunded", "limit": "1"}
    assert dict(rec.requests[1].url.params) == {"cursor": "c1", "limit": "1"} and len(rec.requests) == 2


# --- the new fields on existing answers ---------------------------------------------


def test_the_store_features_and_the_new_fields_on_existing_answers():
    store = models.StoreResponse.model_validate(SAMPLES["get_store"])
    assert store.store.features == models.StoreFeatures(
        protected_files=True, referral_rewards_at_checkout=False, cart_reminder_after_hours=24
    )
    item = models.ItemDetail.model_validate(dict(SAMPLES["get_item"], access_chat_id=3))
    plan = models.MembershipPlanRow.model_validate(dict(SAMPLES["list_membership_plans"]["data"][0], access_chat_id=3))
    order = models.OrderDetail.model_validate(dict(SAMPLES["get_order"], outside_order_id=OUTSIDE_ID, total_stars=0))
    row = models.OrderSummary.model_validate(dict(SAMPLES["list_orders"]["data"][0], outside_order_id=OUTSIDE_ID))
    summary = copy.deepcopy(SAMPLES["sales_summary"])
    outside = [{"currency": "TON", "paid_orders": 2, "paid_amount": "5.25", "refunded_orders": 1, "refunded_amount": "2.5"}]
    summary["current"] = dict(summary["current"], outside=outside)  # the sample shares one dict for both windows
    sales = models.SalesSummary.model_validate(summary)
    assert item.access_chat_id == plan.access_chat_id == 3
    assert order.outside_order_id == row.outside_order_id == OUTSIDE_ID
    outside = sales.current.outside[0]
    assert Decimal(outside.paid_amount) - Decimal(outside.refunded_amount) == Decimal("2.75")
    assert sales.previous.outside == []


def test_an_older_stores_answers_still_parse_without_the_new_fields():
    """A store on revision 2026-11-16 sends none of them: the SDK reads it, with the defaults."""
    store = copy.deepcopy(SAMPLES["get_store"])
    del store["store"]["features"]
    assert models.StoreResponse.model_validate(store).store.features is None
    item = {k: v for k, v in SAMPLES["get_item"].items() if k != "access_chat_id"}
    assert models.ItemDetail.model_validate(item).access_chat_id is None
    plan = {k: v for k, v in SAMPLES["list_membership_plans"]["data"][0].items() if k != "access_chat_id"}
    assert models.MembershipPlanRow.model_validate(plan).access_chat_id is None
    order = {k: v for k, v in SAMPLES["get_order"].items() if k != "outside_order_id"}
    assert models.OrderDetail.model_validate(order).outside_order_id is None
    summary = copy.deepcopy(SAMPLES["sales_summary"])
    summary["current"] = {k: v for k, v in summary["current"].items() if k != "outside"}
    assert models.SalesSummary.model_validate(summary).current.outside == []


def test_a_new_status_or_kind_arrives_as_text_not_an_error():
    """Enums are typed as str: a value a later revision adds never breaks this client."""
    chat = dict(SAMPLES["list_access_chats"]["data"][0], kind="forum", rights_missing=["topics"])
    order = dict(SAMPLES["get_outside_order"], status="disputed", provider="stars_link", source="import")
    xrocket = dict(SAMPLES["get_outside_payments"]["xrocket"], status="suspended")
    assert models.AccessChat.model_validate(chat).kind == "forum"
    parsed = models.OutsideOrderDetail.model_validate(order)
    assert (parsed.status, parsed.provider, parsed.source) == ("disputed", "stars_link", "import")
    assert models.OutsideXrocket.model_validate(xrocket).status == "suspended"


def test_no_outside_answer_carries_a_claim_link_field():
    """The contract never returns the link; the models declare no field that could hold one."""
    for model in (models.OutsideOrderRow, models.OutsideOrderDetail, models.OutsideOrderPage, models.OutsidePayments):
        assert not {name for name in model.model_fields if "link" in name or "token" in name or "secret" in name.replace("signing_secret", "")}
