"""0.14.0: how the store tells its owner about sales (API revision 2026-12-31), through Shop and AsyncShop.

``shop.sale_messages.update("each" | "daily" | "off")`` (``catalog:write``): ``"each"`` and ``"daily"`` are direct,
``Completed`` with the setting; ``"off"`` is ``PendingApproval`` until the store owner taps Approve in Telegram.
``store().store.sale_messages`` reads it, ``None`` from an older store.
"""

from __future__ import annotations

import asyncio
import copy
import inspect
import json
import re
from pathlib import Path

import httpx
import pytest

import apexai_shop
from apexai_shop import AsyncPendingApproval, BadRequestError, Completed, NotFoundError, PendingApproval, models
from apexai_shop._operations import OPERATIONS
from conftest import PREFIX, SAMPLES, answer, make_async_shop, make_shop

ROOT = Path(__file__).resolve().parent.parent
WORDS = ("each", "daily", "off")

#: The store's answer to "off": nothing changed yet, the owner decides.
PENDING = answer(
    "pending_approval",
    approval={
        "id": 41,
        "status": "pending",
        "expires_at": "2026-12-31T12:15:00Z",
        "reasons": ["switching the sale messages off: you and the admins get no message about new sales"],
    },
    effect={"summary": "Sale messages to the owner and the admins: a message for each sale to no message.",
            "details": {"before": "each", "after": "off"}},
    next="Wait for the store owner to tap Approve in Telegram.",
)


def _run(make, call, handler):
    shop, rec, sleeps = make(handler)
    if make is make_shop:
        with shop:
            return call(shop), rec, sleeps

    async def main():
        async with shop:
            return await call(shop)

    return asyncio.run(main()), rec, sleeps


BOTH = pytest.mark.parametrize("make", [make_shop, make_async_shop], ids=["sync", "async"])


@BOTH
@pytest.mark.parametrize("word", ["each", "daily"])
def test_each_and_daily_are_completed_with_the_setting(make, word):
    done, rec, _ = _run(
        make, lambda shop: shop.sale_messages.update(word, idempotency_key="sale-messages-0001"),
        lambda request: httpx.Response(200, json=answer(result={"sale_messages": word})),
    )
    [request] = rec.requests
    assert (request.method, request.url.path) == ("PATCH", PREFIX + "/sale-messages")
    assert json.loads(request.content) == {"sale_messages": word}
    assert request.headers["idempotency-key"] == "sale-messages-0001"
    assert isinstance(done, Completed) and not isinstance(done, PendingApproval)
    assert isinstance(done.result, models.SaleMessagesResult) and done.result.sale_messages == word


@BOTH
def test_off_waits_for_the_owner_and_is_not_done(make):
    """202: a ``PendingApproval``, never a ``Completed``; asked once, and the setting is as it was."""
    waiting, rec, _ = _run(make, lambda shop: shop.sale_messages.update("off"),
                           lambda request: httpx.Response(202, json=PENDING))
    [request] = rec.requests
    assert (request.method, request.url.path) == ("PATCH", PREFIX + "/sale-messages")
    assert json.loads(request.content) == {"sale_messages": "off"}
    assert isinstance(waiting, PendingApproval if make is make_shop else AsyncPendingApproval)
    assert not isinstance(waiting, Completed)
    assert (waiting.status, waiting.approval.id) == ("pending_approval", 41)
    assert waiting.approval.reasons == PENDING["approval"]["reasons"]
    assert waiting.effect.details == {"before": "each", "after": "off"}


@BOTH
@pytest.mark.parametrize("status", ["done", "rejected", "changed"])
def test_off_is_known_only_from_what_the_approval_ended_as(make, status):
    """``wait()`` reads the approval until the owner has decided; ``changed``: they chose another setting meanwhile."""
    polls = []

    def handler(request):
        if request.method == "PATCH":
            return httpx.Response(202, json=PENDING)
        polls.append(request.url.path)
        body = copy.deepcopy(SAMPLES["get_approval"])
        body.update(id=41, operation="update_sale_messages", target="setting:sale_messages",
                    status="pending" if len(polls) == 1 else status)
        return httpx.Response(200, json=body)

    def ask(shop):
        waiting = shop.sale_messages.update("off")
        return waiting.wait(timeout=30)

    async def ask_async(shop):
        waiting = await shop.sale_messages.update("off")
        return await waiting.wait(timeout=30)

    ended, _, _ = _run(make, ask if make is make_shop else ask_async, handler)
    assert ended.status == status
    assert polls == [PREFIX + "/approvals/41"] * 2


@BOTH
def test_the_setting_it_has_already_answers_noop(make):
    done, _, _ = _run(make, lambda shop: shop.sale_messages.update("each"),
                      lambda request: httpx.Response(200, json=answer(result={"sale_messages": "each"}, noop=True)))
    assert done.noop is True and done.result.sale_messages == "each"


@BOTH
@pytest.mark.parametrize("status, body, error", [
    (422, {"error": "invalid_request", "fields": ["body.sale_messages"]}, BadRequestError),
    (404, {"error": "not_found"}, NotFoundError),
], ids=["another word", "an older store"])
def test_a_refusal_is_raised_and_not_sent_again(make, status, body, error):
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(status, json=body)

    with pytest.raises(error):
        _run(make, lambda shop: shop.sale_messages.update("weekly"), handler)
    assert len(seen) == 1


@BOTH
def test_the_store_says_how_its_owner_hears_of_sales(make):
    now, _, _ = _run(make, lambda shop: shop.store(), lambda request: httpx.Response(200, json=SAMPLES["get_store"]))
    assert now.store.sale_messages == "each"
    older = copy.deepcopy(SAMPLES["get_store"])
    del older["store"]["sale_messages"]
    before, _, _ = _run(make, lambda shop: shop.store(), lambda request: httpx.Response(200, json=older))
    assert before.store.sale_messages is None


def test_the_contract_holds_the_three_words(contract):
    assert OPERATIONS["update_sale_messages"] == ("PATCH", "/sale-messages", (), ("sale_messages",), True)
    schemas = contract["components"]["schemas"]
    assert schemas["UpdateSaleMessages"]["required"] == ["sale_messages"]
    assert tuple(schemas["UpdateSaleMessages"]["properties"]["sale_messages"]["enum"]) == WORDS
    assert "sale_messages" not in schemas["StoreInfo"]["required"]
    # "off" alone waits: the write can answer 202 pending_approval, never a preview, and its text says when.
    operation = contract["paths"]["/sale-messages"]["patch"]
    assert "pending_approval" in operation["responses"]["202"]["description"]
    assert "confirmation_required" not in operation["responses"]["202"]["description"]
    assert "Switching them off waits for the owner's approval (202)" in operation["description"]


def test_the_readme_and_the_changelog_say_it():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    start = readme.index("### Sale messages\n")
    section = readme[start:readme.index("\n##", start + 1)]
    for needle in ("revision 2026-12-31", "`/salealerts`", "Buyers see", '`"each"` and `"daily"` change at once',
                   '`"off"` waits for the owner', "`PendingApproval`"):
        assert needle in " ".join(section.split()), needle
    [example] = re.findall(r"```python\n(.*?)```", section, re.S)
    compile(example, "README.md", "exec")
    assert 'sale_messages.update("off")' in example and "isinstance(changed, PendingApproval)" in example
    assert "`sale_messages.update` revision 2026-12-31 or later" in readme
    changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    entry = changelog[changelog.index("## [0.14.0]"):changelog.index("## [0.13.1]")]
    for needle in ("2026-12-31", "`shop.sale_messages.update(sale_messages)`", "`StoreInfo.sale_messages`",
                   '`"off"` answers `PendingApproval`'):
        assert needle in " ".join(entry.split()), needle


def test_no_text_says_that_off_is_direct():
    """What a reader could take for "off changes at once", in the docstrings, the README and the changelog's entry."""
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    start = readme.index("### Sale messages\n")
    [row] = [line for line in readme.splitlines() if line.startswith("| `sale_messages.update(")]
    [approvals] = re.findall(r"\*\*Owner approvals\.\*\*(.*?)\n\n", readme, re.S)
    changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    texts = {
        "Shop": apexai_shop.client.SaleMessagesSetting.update.__doc__,
        "AsyncShop": apexai_shop.async_client.AsyncSaleMessagesSetting.update.__doc__,
        "README, the method": row,
        "README, the section": readme[start:readme.index("\n##", start + 1)],
        "CHANGELOG": changelog[changelog.index("## [0.14.0]"):changelog.index("## [0.13.1]")],
    }
    for where, text in texts.items():
        flat = " ".join(text.split())
        assert "PendingApproval" in flat, where
        for wrong in ("never waits", "never waiting", "never an approval", "no approval", "Direct,", "is direct"):
            assert wrong not in flat, (where, wrong)
    assert "the sale messages switched off" in " ".join(approvals.split())


def test_the_changelog_does_not_call_two_changed_behaviours_additive():
    """A redirect raises and switching a plan on may wait for the owner: code that worked with 0.13 can see both."""
    changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    entry = changelog[changelog.index("## [0.14.0]"):changelog.index("## [0.13.1]")]
    first = " ".join(entry[: entry.index("### Added")].split())
    assert "additive" not in first
    assert "No call, model or field is removed or renamed" in first
    assert "Two behaviours change" in first and "a redirect" in first and "`membership_plans.set_active(plan_id, True)`" in first
    changed = " ".join(entry[entry.index("### Changed"):].split())
    assert "`membership_plans.set_active(plan_id, True)` answers `PendingApproval`" in changed
    assert "**A redirect is an error.**" in changed


def test_the_async_set_active_names_the_async_answer():
    on = " ".join(inspect.getdoc(apexai_shop.async_client.AsyncMembershipPlans.set_active).split("Turning a plan off")[0].split())
    assert ":class:`~apexai_shop.AsyncPendingApproval`" in on and ":class:`~apexai_shop.PendingApproval`" not in on
    assert ":class:`~apexai_shop.PendingApproval`" in inspect.getdoc(apexai_shop.client.MembershipPlans.set_active)


def test_the_version_is_0_14_0():
    assert apexai_shop.__version__ == "0.14.0"
    assert 'version = "0.14.0"' in (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert "shop-sdk@v0.14.0" in (ROOT / "README.md").read_text(encoding="utf-8")
