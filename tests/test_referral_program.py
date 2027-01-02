"""0.16.0: the referral program (API revision 2027-01-05), through Shop and AsyncShop.

``shop.referral_program.update(enabled=, discount_pct=, reward_pct=, min_order_stars=, rewards_at_checkout=)`` changes the
store's referral program (``catalog:write`` and ``pricing:write``). A change that gives more away (switching on; while on, a
larger discount, a larger reward or a smaller smallest order; rewards at checkout on) waits for the owner's Approve:
``PendingApproval``. Every other change applies at once: ``Completed`` with the program. ``store().store.referral_program``
reads it, with the two values that only the operator sets: ``reward_cap_stars`` and ``paused``.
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

from apexai_shop import (
    AsyncPendingApproval,
    BadRequestError,
    Completed,
    NotFoundError,
    PendingApproval,
    PermissionDeniedError,
    ShopError,
    StoreSuspendedError,
    models,
)
from apexai_shop.async_client import AsyncReferralProgramSetting
from apexai_shop.client import ReferralProgramSetting
from conftest import PREFIX, REFERRAL_PROGRAM, SAMPLES, answer, make_async_shop, make_shop

ROOT = Path(__file__).resolve().parent.parent
PATH = PREFIX + "/referral-program"

#: The five values a merchant sets, and the two that only the store's operator sets.
VALUES = ("enabled", "discount_pct", "reward_pct", "min_order_stars", "rewards_at_checkout")
OPERATORS = ("reward_cap_stars", "paused")

#: The store's answer to a change that gives more away: nothing changed yet, the owner decides.
PENDING = answer(
    "pending_approval",
    approval={
        "id": 51,
        "status": "pending",
        "expires_at": "2027-01-05T12:15:00Z",
        "reasons": [
            "switching the referral program on: 10% off a new buyer's first order of 250 Stars or more, and a reward of 15% "
            "of what they paid for who shared"
        ],
    },
    effect={"summary": "Referral program: Referral program: off → on.",
            "details": {"before": {"enabled": False}, "after": {"enabled": True}, "lowers_prices": True}},
    next="Wait for the store owner to tap Approve in Telegram.",
)

#: The store's answer to any other change: applied at once, with the program now.
DONE = answer(result=dict(REFERRAL_PROGRAM, discount_pct=5),
              effect={"summary": "Referral program: New buyer's discount: 10% → 5%.", "details": {}})

SUSPENDED = {"error": "store_suspended", "message": "The store is suspended."}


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
    """The error ``call(shop)`` raises, with the requests it made and the sleeps between them."""
    seen = []

    def watched(request):
        seen.append(request)
        return handler(request)

    sleeps = []

    def noted(shop_handler):
        shop, rec, slept = make(shop_handler)
        sleeps.append(slept)
        return shop, rec, slept

    with pytest.raises(ShopError) as caught:
        if make is make_shop:
            shop, _, _ = noted(watched)
            with shop:
                call(shop)
        else:
            async def main():
                shop, _, _ = noted(watched)
                async with shop:
                    await call(shop)

            asyncio.run(main())
    return caught.value, seen, sleeps[0]


BOTH = pytest.mark.parametrize("make", [make_shop, make_async_shop], ids=["sync", "async"])


# --- the write: an approval or done -----------------------------------------------------------------------------------


@BOTH
def test_switching_on_waits_for_the_owner_and_is_not_done(make):
    """202: a ``PendingApproval``, never a ``Completed``; asked once, with the value and the key given."""
    waiting, rec, _ = _run(
        make, lambda shop: shop.referral_program.update(enabled=True, idempotency_key="referral-on-00001"),
        lambda request: httpx.Response(202, json=PENDING),
    )
    [request] = rec.requests
    assert (request.method, request.url.path) == ("PATCH", PATH)
    assert json.loads(request.content) == {"enabled": True}
    assert request.headers["idempotency-key"] == "referral-on-00001"
    assert type(waiting) is (PendingApproval if make is make_shop else AsyncPendingApproval)
    assert not isinstance(waiting, Completed) and waiting.result is None
    assert (waiting.status, waiting.approval.id, waiting.approval.status) == ("pending_approval", 51, "pending")
    assert waiting.approval.reasons == PENDING["approval"]["reasons"]


@BOTH
def test_a_change_that_gives_less_away_is_completed_with_the_program(make):
    done, rec, _ = _run(make, lambda shop: shop.referral_program.update(discount_pct=5),
                        lambda request: httpx.Response(200, json=DONE))
    [request] = rec.requests
    assert (request.method, request.url.path) == ("PATCH", PATH)
    assert "idempotency-key" in request.headers  # every write carries one
    assert isinstance(done, Completed) and not isinstance(done, PendingApproval)
    assert type(done.result) is models.ReferralProgram
    assert done.result.model_dump() == dict(REFERRAL_PROGRAM, discount_pct=5)
    assert (done.result.reward_cap_stars, done.result.paused) == (500, False)  # the operator's two come back with it


@BOTH
def test_the_program_as_it_is_answers_noop(make):
    done, _, _ = _run(make, lambda shop: shop.referral_program.update(enabled=True, reward_pct=15),
                      lambda request: httpx.Response(200, json=answer(result=REFERRAL_PROGRAM, noop=True)))
    assert isinstance(done, Completed) and done.noop is True and done.result.model_dump() == REFERRAL_PROGRAM


@BOTH
@pytest.mark.parametrize("status", ["done", "rejected", "changed"])
def test_what_became_of_it_is_known_only_from_the_approval(make, status):
    """``wait()`` reads the approval until the owner has decided; ``changed``: the program moved in the meantime."""
    polls = []

    def handler(request):
        if request.method == "PATCH":
            return httpx.Response(202, json=PENDING)
        polls.append(request.url.path)
        body = copy.deepcopy(SAMPLES["get_approval"])
        body.update(id=51, operation="update_referral_program", target="referral_program",
                    status="pending" if len(polls) == 1 else status)
        return httpx.Response(200, json=body)

    def ask(shop):
        return shop.referral_program.update(enabled=True).wait(timeout=30)

    async def ask_async(shop):
        return await (await shop.referral_program.update(enabled=True)).wait(timeout=30)

    ended, _, _ = _run(make, ask if make is make_shop else ask_async, handler)
    assert ended.status == status and polls == [PREFIX + "/approvals/51"] * 2


# --- what is sent: only what is given ---------------------------------------------------------------------------------


@BOTH
@pytest.mark.parametrize("name, value", [
    ("enabled", True), ("enabled", False), ("discount_pct", 20), ("reward_pct", 15), ("reward_pct", 0),
    ("min_order_stars", 400), ("rewards_at_checkout", True), ("rewards_at_checkout", False),
])
def test_each_value_is_sent_alone_and_only_when_it_is_given(make, name, value):
    """0 (no reward) and ``False`` are values of their own, never "leave it as it is"."""
    _, rec, _ = _run(make, lambda shop: shop.referral_program.update(**{name: value}),
                     lambda request: httpx.Response(200, json=DONE))
    [request] = rec.requests
    sent = json.loads(request.content)
    assert sent == {name: value} and type(sent[name]) is type(value)


@BOTH
def test_all_five_values_go_in_one_request(make):
    given = {"enabled": True, "discount_pct": 20, "reward_pct": 0, "min_order_stars": 400, "rewards_at_checkout": False}
    _, rec, _ = _run(make, lambda shop: shop.referral_program.update(**given),
                     lambda request: httpx.Response(200, json=DONE))
    [request] = rec.requests
    assert json.loads(request.content) == given


@BOTH
def test_none_is_the_same_as_not_given(make):
    """``None`` leaves a value as it is, so it is never sent, as in every other edit of the client."""
    _, rec, _ = _run(
        make, lambda shop: shop.referral_program.update(enabled=None, discount_pct=None, reward_pct=0, min_order_stars=None,
                                                        rewards_at_checkout=None),
        lambda request: httpx.Response(200, json=DONE),
    )
    [request] = rec.requests
    assert json.loads(request.content) == {"reward_pct": 0}


# --- refusals ---------------------------------------------------------------------------------------------------------


@BOTH
@pytest.mark.parametrize("given", [{}, dict.fromkeys(VALUES)], ids=["no argument", "only None"])
def test_no_value_is_the_stores_nothing_to_change(make, given):
    """The SDK checks nothing itself: the store answers, and the SDK raises."""
    refused = {"error": "nothing_to_change", "message": "Set at least one value."}
    err, seen, sleeps = _raises(make, lambda shop: shop.referral_program.update(**given),
                                lambda request: httpx.Response(400, json=refused))
    assert [json.loads(request.content) for request in seen] == [{}] and sleeps == []
    assert type(err) is BadRequestError and (err.status, err.code) == (400, "nothing_to_change")


@BOTH
def test_a_value_out_of_range_is_the_stores_to_refuse(make):
    refused = {"error": "invalid_request", "fields": ["body.discount_pct"]}
    err, seen, _ = _raises(make, lambda shop: shop.referral_program.update(discount_pct=51),
                           lambda request: httpx.Response(422, json=refused))
    assert [json.loads(request.content) for request in seen] == [{"discount_pct": 51}]  # sent as given
    assert type(err) is BadRequestError and (err.status, err.code, err.fields) == (422, "invalid_request", ["body.discount_pct"])


@BOTH
def test_a_suspended_store_refuses_a_change_that_gives_more(make):
    err, seen, sleeps = _raises(
        make, lambda shop: shop.referral_program.update(reward_pct=20, idempotency_key="referral-reward-01"),
        lambda request: httpx.Response(423, json=SUSPENDED, headers={"x-request-id": "req-9"}),
    )
    assert type(err) is StoreSuspendedError
    assert (err.status, err.code, err.request_id, err.idempotency_key) == (423, "store_suspended", "req-9", "referral-reward-01")
    assert len(seen) == 1 and sleeps == []  # never retried


@BOTH
def test_a_token_without_the_price_scope_is_refused(make):
    refused = {"error": "insufficient_scope", "message": "This token does not have the pricing:write scope."}
    err, seen, _ = _raises(make, lambda shop: shop.referral_program.update(enabled=False),
                           lambda request: httpx.Response(403, json=refused))
    assert type(err) is PermissionDeniedError and "pricing:write" in err.message and len(seen) == 1


@BOTH
@pytest.mark.parametrize("name, value", [("reward_cap_stars", 900), ("paused", False)])
def test_the_operators_two_cannot_even_be_asked_for(make, name, value):
    """Python refuses the call before anything is sent; the store would refuse the field (422)."""
    shop, rec, _ = make()
    with pytest.raises(TypeError, match=name):
        shop.referral_program.update(**{name: value})
    assert rec.requests == []
    shop.close() if make is make_shop else asyncio.run(shop.aclose())


# --- an older store ---------------------------------------------------------------------------------------------------


@BOTH
def test_an_older_store_has_no_such_route(make):
    """404 for the write: ``NotFoundError``, asked once."""
    err, seen, sleeps = _raises(make, lambda shop: shop.referral_program.update(enabled=False),
                                lambda request: httpx.Response(404, json={"error": "not_found"}))
    assert type(err) is NotFoundError and (err.status, err.code) == (404, "not_found")
    assert len(seen) == 1 and sleeps == []


@BOTH
@pytest.mark.parametrize("case", ["present", "null", "absent"])
def test_the_store_carries_its_program_or_none(make, case):
    """Always there from API revision 2027-01-05; an older store sends no such key; the contract also allows null."""
    body = copy.deepcopy(SAMPLES["get_store"])
    if case == "null":
        body["store"]["referral_program"] = None
    elif case == "absent":
        del body["store"]["referral_program"]
        body["api_revision"] = "2027-01-04"
    response, _, _ = _run(make, lambda shop: shop.store(), lambda request: httpx.Response(200, json=body))
    program = response.store.referral_program
    if case == "present":
        assert type(program) is models.ReferralProgram and program.model_dump() == REFERRAL_PROGRAM
    else:
        assert program is None
    assert response.store.loyalty is not None and response.store.sale_messages == "each"  # the rest as ever


# --- the surface and its docs -----------------------------------------------------------------------------------------


def test_the_models_are_typed_from_the_contract(contract):
    schemas = contract["components"]["schemas"]
    fields = models.ReferralProgram.model_fields
    assert tuple(fields) == (*VALUES, *OPERATORS)
    assert set(fields) == set(schemas["ReferralProgram"]["properties"]) == set(schemas["ReferralProgram"]["required"])
    kinds = {"boolean": bool, "integer": int}
    for name, field in fields.items():
        assert field.is_required() and field.annotation is kinds[schemas["ReferralProgram"]["properties"][name]["type"]], name
    assert not models.StoreInfo.model_fields["referral_program"].is_required()
    assert {"ReferralProgram", "ReferralProgramAnswer"} <= set(models.__all__)
    assert "UpdateReferralProgram" not in models.__all__  # a request body: the method's keyword arguments


def test_the_resource_has_exactly_update_with_the_five_values():
    expected = {"enabled": "bool", "discount_pct": "int", "reward_pct": "int", "min_order_stars": "int",
                "rewards_at_checkout": "bool"}
    for cls in (ReferralProgramSetting, AsyncReferralProgramSetting):
        assert {name for name in vars(cls) if not name.startswith("_")} == {"update"}, cls
        parameters = inspect.signature(cls.update).parameters
        assert list(parameters) == ["self", *VALUES, "idempotency_key"]
        for name, kind in expected.items():
            assert parameters[name].kind is inspect.Parameter.KEYWORD_ONLY, (cls, name)
            assert parameters[name].default is None and parameters[name].annotation == f"Optional[{kind}]", (cls, name)
    assert inspect.iscoroutinefunction(AsyncReferralProgramSetting.update)
    assert not inspect.iscoroutinefunction(ReferralProgramSetting.update)
    shop, _, _ = make_shop()
    ashop, _, _ = make_async_shop()
    assert type(shop.referral_program) is ReferralProgramSetting
    assert type(ashop.referral_program) is AsyncReferralProgramSetting
    shop.close()
    asyncio.run(ashop.aclose())


#: What a caller must know before the call, wherever the program is described in full.
GIVES_MORE = "switching on; while on, a larger discount, a larger reward or a smaller smallest order; rewards at checkout on"


def _flat(text) -> str:
    return " ".join((text or "").split())


def _section(readme: str) -> str:
    start = readme.index("### Referral program\n")
    return readme[start:readme.index("\n##", start + 1)]


def test_the_docstrings_say_what_to_know_first():
    for method, pending in ((ReferralProgramSetting.update, "~apexai_shop.PendingApproval"),
                            (AsyncReferralProgramSetting.update, "~apexai_shop.AsyncPendingApproval")):
        doc = _flat(method.__doc__)
        for needle in ("API revision 2027-01-05", "Needs ``catalog:write`` and ``pricing:write``", GIVES_MORE, f":class:`{pending}`",
                       "1 to 50 percent", "0 to 50 percent", "1 to 10,000", "before discounts",
                       "``None`` leaves a value as it is", "``nothing_to_change``", "keep the numbers they came with",
                       "rewards already earned stay", "``/referralgrant``", "``reward_cap_stars`` and ``paused`` are the operator's",
                       "StoreSuspendedError", "NotFoundError", "``store().store.referral_program`` reads it"):
            assert needle in doc, (method, needle)
    sync, asynchronous = (_flat(cls.update.__doc__) for cls in (ReferralProgramSetting, AsyncReferralProgramSetting))
    assert sync == asynchronous.replace("AsyncPendingApproval", "PendingApproval")


def test_the_checkout_feature_is_no_longer_tied_to_the_program_being_on():
    """Revision 2027-01-05 corrects the description: rewards can be used while the program is off, never while paused."""
    source = _flat(inspect.getsource(models.StoreFeatures))
    assert "never while the operator has paused referrals" in source and "while referrals are off" not in source


def test_the_readme_and_the_changelog_say_it():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    section = _section(readme)
    for needle in ("revision 2027-01-05", "`store().store.referral_program`", "`catalog:write` and `pricing:write`",
                   "| `discount_pct` | 1 to 50 |", "| `reward_pct` | 0 to 50 |", "| `min_order_stars` | 1 to 10,000 |",
                   "| `reward_cap_stars` | read only |", "| `paused` | read only |",
                   "**Every change that gives more away waits for the owner,** however small",
                   "keep the numbers they came with", "rewards already earned stay", "`/referralgrant`",
                   "cannot be changed through the API", "`StoreSuspendedError`", "`nothing_to_change`",
                   "`OrderDetail.referral_discount_stars`"):
        assert needle in _flat(section), needle
    [example] = re.findall(r"```python\n(.*?)```", section, re.S)
    compile(example, "README.md", "exec")
    assert "shop.referral_program.update(" in example and "isinstance(change, PendingApproval)" in example
    assert "`referral_program.update` revision 2027-01-05 or later" in _flat(readme)
    [approvals] = re.findall(r"\*\*Owner approvals\.\*\*(.*?)\n\n", readme, re.S)
    assert "a referral program that gives more away" in _flat(approvals)
    [scope] = [line for line in readme.splitlines() if line.startswith("| `pricing:write` |")]
    assert "`referral_program.update`" in scope
    changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    entry = _flat(changelog[changelog.index("## [0.16.0]"):changelog.index("## [0.15.1]")])
    for needle in ("API revision 2027-01-05", "`shop.referral_program.update(", "`ReferralProgram`", "`ReferralProgramAnswer`",
                   "`StoreInfo.referral_program`", "`PendingApproval`", "`StoreSuspendedError`", "`NotFoundError`"):
        assert needle in entry, needle


def test_the_readme_names_both_scopes_and_what_the_order_read_needs():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    for scope in ("catalog:write", "pricing:write"):
        [row] = [line for line in readme.splitlines() if line.startswith(f"| `{scope}` |")]
        assert "`referral_program.update`" in row, scope
    section = readme[readme.index("### Referral program"):readme.index("### Sale messages")]
    [example] = re.findall(r"```python\n(.*?)```", section, re.S)
    lines = example.splitlines()
    [at] = [i for i, line in enumerate(lines) if "shop.orders.get(" in line]
    assert "needs orders:read" in lines[at - 1], "the example's last line needs a scope of its own"


def test_the_readme_names_the_number_that_moves_by_itself_and_the_part_of_the_cost():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    section = _flat(readme[readme.index("### Referral program"):readme.index("### Sale messages")])
    assert "moves it to the nearest allowed value" in section
    assert "so neither is the whole cost of the program" in section


def test_a_repeated_call_still_says_pending_after_the_owner_decided():
    """The stored first answer comes back for the same key: only the approval says what happened since."""
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    [row] = [line for line in readme.splitlines() if line.startswith("| `PendingApproval` |")]
    for text in (row, _flat(inspect.getdoc(PendingApproval) or "")):
        for needle in ("repeated with the same key", "first answer", "also after the owner decided", "approvals.get()", "wait()"):
            assert needle in text, needle
