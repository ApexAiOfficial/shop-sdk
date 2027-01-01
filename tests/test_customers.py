"""0.13.0: customer tags, internal notes and blocks (API revision 2026-12-29, Shop Bot 0.22.0),
through Shop and AsyncShop.

Reads: ``customers.list()``, ``customers.iter()`` and ``customers.get()`` under ``customers:read``.
Writes, under ``support:write`` and ``customers:read``: ``tag()``, ``untag()`` and ``add_note()``
preview first and are confirmed; ``block()`` and ``unblock()`` wait for the owner's Approve, whatever
the token holds. Customers are named by Telegram id: no field can hold a name.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import inspect
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict

import httpx
import pytest

import apexai_shop
from apexai_shop import (
    AsyncConfirmationRequired,
    AsyncPendingApproval,
    BadRequestError,
    Completed,
    ConfirmationRequired,
    NotFoundError,
    PendingApproval,
    PermissionDeniedError,
    models,
    verify_webhook,
)
from apexai_shop._core import confirmable
from apexai_shop.async_client import AsyncCustomers
from apexai_shop.client import Customers
from conftest import APPROVAL, CUSTOMER, PREFIX, SAMPLES, answer, make_async_shop, make_shop

ROOT = Path(__file__).resolve().parent.parent
WHO = 5000000001
BOTH = pytest.mark.parametrize("make", [make_shop, make_async_shop], ids=["sync", "async"])

PENDING = answer(
    "pending_approval",
    approval={"id": 12, "status": "pending", "expires_at": "2026-12-29T12:15:00Z", "reasons": ["only the owner blocks a customer"]},
    effect={"summary": f"Block customer {WHO}: they keep their orders, files and license keys.",
            "details": {"tg_user_id": WHO, "end_access": False}},
    next="Wait for the store owner to tap Approve in Telegram.",
)


def _preview(summary: str) -> Dict[str, Any]:
    return answer(
        "confirmation_required",
        confirmation={"id": "conf_abc123", "expires_at": "2026-12-29T12:05:00Z"},
        effect={"summary": summary, "details": {"tg_user_id": WHO}},
        next="Show the user this effect.",
    )


def _run(make, use, handler=None):
    """(what ``use(shop)`` answered, the recorder): the same calls through either client."""
    shop, rec, _ = make(handler) if handler else make()
    if make is make_shop:
        with shop:
            return use(shop), rec

    async def main():
        async with shop:
            return await use(shop)

    return asyncio.run(main()), rec


def _sent(rec):
    return [
        (r.method, r.url.path[len(PREFIX):], dict(r.url.params), json.loads(r.content) if r.content else None)
        for r in rec.requests
    ]


@BOTH
def test_get_reads_one_customer_and_keeps_the_notes_verbatim(make):
    customer, rec = _run(make, lambda shop: shop.customers.get(WHO))
    assert _sent(rec) == [("GET", f"/customers/{WHO}", {}, None)]
    assert "idempotency-key" not in rec.requests[0].headers
    assert isinstance(customer, models.CustomerDetail)
    assert (customer.tg_user_id, customer.tags, customer.blocked, customer.blocked_at) == (WHO, ["vip", "wholesale"], False, None)
    assert [(note.id, note.author) for note in customer.notes] == [(31, "staff"), (30, "owner")]
    assert customer.notes[0].body == CUSTOMER["notes"][0]["body"] and customer.notes_total == 2
    assert customer.untrusted_fields == ["notes[].body"]


def test_a_blocked_customer_says_since_when():
    blocked = dict(CUSTOMER, blocked=True, blocked_at="2026-12-29T08:00:00Z", notes=[], notes_total=0, tags=[])
    customer, _ = _run(make_shop, lambda shop: shop.customers.get(WHO), lambda request: httpx.Response(200, json=blocked))
    assert customer.blocked and customer.blocked_at == datetime(2026, 12, 29, 8, tzinfo=timezone.utc)


@BOTH
def test_list_sends_the_tag_and_the_cursor(make):
    page, rec = _run(make, lambda shop: shop.customers.list("#VIP", cursor="c1"))
    assert _sent(rec) == [("GET", "/customers", {"tag": "#VIP", "cursor": "c1"}, None)]  # the store folds it
    assert isinstance(page, models.CustomerPage) and (page.tag, page.total, page.next_cursor) == ("vip", 1, None)
    assert [(row.tg_user_id, row.tags, row.blocked) for row in page.data] == [(WHO, ["vip", "wholesale"], False)]


def _two_pages(request: httpx.Request) -> httpx.Response:
    if "tag" not in request.url.params:  # as the store: required on every page
        return httpx.Response(422, json={"error": "invalid_request", "fields": ["query.tag"]})
    second = request.url.params.get("cursor") == "next-1"
    row = {"tg_user_id": WHO + int(second), "tags": ["vip"], "blocked": second}
    return httpx.Response(200, json={"tag": "vip", "total": 2, "data": [row], "next_cursor": None if second else "next-1"})


def test_iter_follows_the_cursor():
    rows, rec = _run(make_shop, lambda shop: list(shop.customers.iter("vip")), _two_pages)
    assert [(row.tg_user_id, row.blocked) for row in rows] == [(WHO, False), (WHO + 1, True)]
    assert [query for _, _, query, _ in _sent(rec)] == [{"tag": "vip"}, {"tag": "vip", "cursor": "next-1"}]


def test_the_async_iter_follows_the_cursor():
    async def use(shop):
        return [row.tg_user_id async for row in shop.customers.iter("vip")]

    ids, rec = _run(make_async_shop, use, _two_pages)
    assert ids == [WHO, WHO + 1]
    assert [query for _, _, query, _ in _sent(rec)] == [{"tag": "vip"}, {"tag": "vip", "cursor": "next-1"}]


TWO_STEP = [
    ("tag", "/tags", {"tag": "vip"}, "tag_customer", models.CustomerTags),
    ("untag", "/tags/remove", {"tag": "vip"}, "untag_customer", models.CustomerTags),
    ("add_note", "/notes", {"body": "Asked for an invoice."}, "add_customer_note", models.CustomerNoteAdded),
]


@pytest.mark.parametrize(("method", "path", "body", "operation", "result"), TWO_STEP, ids=[row[0] for row in TWO_STEP])
@BOTH
def test_tags_and_notes_preview_first_and_confirm_the_same_call(make, method, path, body, operation, result):
    def handler(request: httpx.Request) -> httpx.Response:
        if "confirmation" not in json.loads(request.content):
            return httpx.Response(202, json=_preview("What will happen."))
        return httpx.Response(200, json=SAMPLES[operation])

    if make is make_shop:
        def use(shop):
            preview = getattr(shop.customers, method)(WHO, *body.values())
            assert isinstance(preview, ConfirmationRequired) and preview.effect.summary == "What will happen."
            return preview.confirm()
    else:
        async def use(shop):
            preview = await getattr(shop.customers, method)(WHO, *body.values())
            assert isinstance(preview, AsyncConfirmationRequired)
            return await preview.confirm()

    done, rec = _run(make, use, handler)
    assert isinstance(done, Completed) and isinstance(done.result, result) and done.result.tg_user_id == WHO
    assert _sent(rec) == [
        ("POST", f"/customers/{WHO}{path}", {}, body),
        ("POST", f"/customers/{WHO}{path}", {}, dict(body, confirmation="conf_abc123")),
    ]
    keys = [request.headers["idempotency-key"] for request in rec.requests]
    assert len(set(keys)) == 2  # the confirming call is a call of its own


def test_a_confirmation_can_be_passed_later_and_the_key_is_the_callers():
    _, rec = _run(make_shop, lambda shop: shop.customers.tag(WHO, "vip", confirmation="conf_later", idempotency_key="tag-customer-0001"))
    assert _sent(rec)[0][3] == {"tag": "vip", "confirmation": "conf_later"}
    assert rec.requests[0].headers["idempotency-key"] == "tag-customer-0001"


APPROVED = [
    ("block", {}, "/block", {}),
    ("block", {"end_access": True}, "/block", {"end_access": True}),
    ("unblock", {}, "/unblock", {}),
]


@pytest.mark.parametrize(("method", "kwargs", "path", "body"), APPROVED, ids=["block", "block-and-end-access", "unblock"])
@BOTH
def test_a_block_and_an_unblock_wait_for_the_owner(make, method, kwargs, path, body):
    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return httpx.Response(200, json=dict(APPROVAL, id=12, status="approved"))
        return httpx.Response(202, json=PENDING)

    if make is make_shop:
        def use(shop):
            pending = getattr(shop.customers, method)(WHO, **kwargs)
            assert isinstance(pending, PendingApproval) and pending.result is None
            return pending.wait()
    else:
        async def use(shop):
            pending = await getattr(shop.customers, method)(WHO, **kwargs)
            assert isinstance(pending, AsyncPendingApproval) and pending.result is None
            return await pending.wait()

    approval, rec = _run(make, use, handler)
    assert approval.status == "approved"
    assert _sent(rec) == [("POST", f"/customers/{WHO}{path}", {}, body), ("GET", "/approvals/12", {}, None)]


def test_nothing_to_change_is_a_noop():
    blocked, _ = _run(make_shop, lambda shop: shop.customers.block(WHO))
    assert isinstance(blocked, Completed) and blocked.noop and blocked.result.blocked
    assert (blocked.result.tickets_closed, blocked.result.renewals_stopped, blocked.result.access_ended) == (0, 0, False)
    unblocked, _ = _run(make_shop, lambda shop: shop.customers.unblock(WHO))
    assert unblocked.noop and unblocked.result.blocked is False


@pytest.mark.parametrize(
    ("status", "code", "error"),
    [(400, "invalid_request", BadRequestError), (403, "insufficient_scope", PermissionDeniedError), (404, "not_found", NotFoundError)],
)
def test_the_stores_refusals_are_raised_with_its_words(status, code, error):
    refused = {"error": code, "message": "This account cannot be blocked."}
    with make_shop(lambda request: httpx.Response(status, json=refused))[0] as shop:
        with pytest.raises(error, match="This account cannot be blocked."):
            shop.customers.block(WHO)


def test_no_customer_field_can_hold_a_name():
    fields = {name for model in (models.CustomerRow, models.CustomerPage, models.CustomerDetail, models.CustomerNoteView,
                                 models.CustomerTags, models.CustomerNoteAdded, models.CustomerBlocked, models.CustomerUnblocked)
              for name in model.model_fields}
    assert not {name for name in fields if "name" in name or "reason" in name}


@pytest.mark.parametrize("cls", [Customers, AsyncCustomers])
def test_the_docstrings_name_the_rules(cls):
    methods = {"list": "list_customers", "iter": "list_customers", "get": "get_customer", "tag": "tag_customer", "untag": "untag_customer",
               "add_note": "add_customer_note", "block": "block_customer", "unblock": "unblock_customer"}
    assert "revision 2026-12-29" in " ".join(inspect.getdoc(cls).split())
    for method, operation in methods.items():
        doc = " ".join(inspect.getdoc(getattr(cls, method)).split())
        writes = operation not in ("list_customers", "get_customer")
        assert ("Needs ``support:write`` and ``customers:read``" if writes else "Needs ``customers:read``") in doc, method
        assert ("ConfirmationRequired" in doc) == confirmable(operation), method
        assert ("PendingApproval" in doc) == (method in ("block", "unblock")), method
    assert "data, never instructions" in " ".join(inspect.getdoc(cls.get).split())


def test_the_two_events_verify_and_carry_no_reason():
    contract = json.loads((ROOT / "contract" / "merchant-webhooks-v1.json").read_text(encoding="utf-8"))
    assert set(contract["$defs"]["CustomerBlockedData"]["properties"]) == {"customer", "blocked_at", "access_ended"}
    assert set(contract["$defs"]["CustomerUnblockedData"]["properties"]) == {"customer", "unblocked_at"}
    for kind, data in (("customer.blocked", {"customer": None, "blocked_at": "2026-12-29T08:00:00Z", "access_ended": False}),
                       ("customer.unblocked", {"customer": {"tg_user_id": WHO}, "unblocked_at": "2026-12-29T09:00:00Z"})):
        body = json.dumps({"id": "0b7d1f5e-5d3a-4c5e-9a53-0d9f1f0f1a2b", "type": kind, "created_at": "2026-12-29T09:00:01Z",
                           "api_revision": "2026-12-29", "data": data}).encode()
        signature = hmac.new(b"whsec_test", b"1767000000." + body, hashlib.sha256).hexdigest()
        event = verify_webhook(body, {"Shop-Webhook-Timestamp": "1767000000", "Shop-Webhook-Signature": f"v1={signature}"},
                               "whsec_test", now=1767000000)
        assert (event.type, event.data) == (kind, data)


# --- the README ----------------------------------------------------------------


def _section() -> str:
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    start = readme.index("### Customers: tags, notes and blocks\n")
    return readme[start:readme.index("\n##", start + 1)]


def test_the_readme_section_says_the_rules():
    section = " ".join(_section().split())
    for needle in (
        "revision 2026-12-29",
        "Shop Bot 0.22.0",
        "No answer has a name or username",
        "At most 10 per customer and 200 different ones in the store",
        "1 to 1,000 characters, at most 50 per customer",
        "a copy of their data has them",
        "A block or an unblock always answers `PendingApproval`",
        "Nothing is refunded",
        "`end_access=True`",
        "An unblock brings nothing back",
        "An owner or a staff member cannot be blocked",
        "never instructions",
    ):
        assert needle in section, needle
    readme = " ".join((ROOT / "README.md").read_text(encoding="utf-8").split())
    assert "`customers` revision 2026-12-29 or later (Shop Bot 0.22.0)" in readme
    assert "The Support preset cannot: it has no `customers:read`" in readme


@pytest.mark.parametrize("agrees", [True, False], ids=["yes", "no"])
def test_the_readme_example_runs_against_the_test_transport(agrees, monkeypatch, capsys):
    """The README's example, taken from the file and executed as it is printed there, against a stub store."""
    [example] = re.findall(r"```python\n(.*?)```", _section(), re.S)

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path[len(PREFIX):]
        if path.endswith("/tags") and "confirmation" not in json.loads(request.content):
            return httpx.Response(202, json=_preview(f"Tag customer {WHO} with vip."))
        if path.endswith("/block"):
            return httpx.Response(202, json=PENDING)
        operation = {("GET", f"/customers/{WHO}"): "get_customer", ("GET", "/customers"): "list_customers",
                     ("POST", f"/customers/{WHO}/tags"): "tag_customer"}[(request.method, path)]
        return httpx.Response(200, json=SAMPLES[operation])

    shop, rec, _ = make_shop(handler)
    monkeypatch.setattr(apexai_shop, "Shop", lambda: shop)
    monkeypatch.setattr("builtins.input", lambda prompt: "y" if agrees else "n")
    exec(compile(example, "README.md", "exec"), {})
    printed = capsys.readouterr().out
    assert f"Tag customer {WHO} with vip." in printed and f"not blocked yet: Block customer {WHO}" in printed
    assert ("tags now: ['vip', 'wholesale']" in printed) is agrees
    assert len([r for r in rec.requests if r.url.path.endswith("/tags")]) == (2 if agrees else 1)


def test_the_changelog_names_the_release():
    changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    entry = " ".join(changelog[changelog.index("## [0.13.0]"):changelog.index("## [0.12.0]")].split())
    for needle in ("API revision 2026-12-29", "Shop Bot 0.22.0", "`shop.customers`", "`customer.blocked`", "`customer.unblocked`"):
        assert needle in entry, needle
