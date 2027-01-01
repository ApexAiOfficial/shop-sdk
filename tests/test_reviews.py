"""0.15.0: every review is public at once, a refund only marks it, the store's answer is shown to buyers, and a store
hides one only for a rule it breaks (API revision 2027-01-01)."""

from __future__ import annotations

import asyncio
import inspect
import json
import re
from pathlib import Path
from typing import Any, Dict

import httpx
import pytest
from conftest import SAMPLES, answer, make_async_shop, make_shop

import apexai_shop
from apexai_shop import AsyncConfirmationRequired, BadRequestError, Completed, ConfirmationRequired, PendingApproval, models
from apexai_shop._operations import OPERATIONS
from apexai_shop.async_client import AsyncReviews
from apexai_shop.client import Reviews

ROOT = Path(__file__).resolve().parent.parent
REASONS = ["private_details", "threat_or_insult", "off_topic", "fake_confirmed"]


def _preview(summary: str) -> Dict[str, Any]:
    return answer(
        "confirmation_required",
        confirmation={"id": "conf_abc123", "expires_at": "2027-01-01T12:05:00Z"},
        effect={"summary": summary, "details": {}},
        next="Show the user this effect.",
    )


def _body(request: httpx.Request) -> Dict[str, Any]:
    return json.loads(request.content)


# --- the contract ----------------------------------------------------------------


def test_the_contract_names_the_four_rules_and_the_two_new_fields(contract):
    schemas = contract["components"]["schemas"]
    withhold = schemas["WithholdReview"]["properties"]
    assert [option.get("enum") for option in withhold["reason"]["anyOf"]] == [REASONS, None]
    assert set(OPERATIONS["withhold_review"].body) == set(withhold)
    assert set(OPERATIONS["respond_review"].body) == set(schemas["RespondReview"]["properties"]) == {"body", "confirmation"}
    for name in ("ReviewRow", "ReviewDetail"):
        assert {"order_refunded", "hide_reason"} <= set(schemas[name]["properties"])
        assert not {"order_refunded", "hide_reason"} & set(schemas[name]["required"])  # an older store sends neither
    refused = contract["paths"]["/reviews/{review_id}/withhold"]["post"]["responses"]["400"]["description"]
    assert "reason_required" in refused and "answer_number_invalid" in refused


# --- reads -------------------------------------------------------------------------


def test_a_review_says_that_its_order_was_refunded_and_why_it_was_hidden():
    row = models.ReviewRow.model_validate(dict(SAMPLES["list_reviews"]["data"][0], order_refunded=True, counted=False))
    assert (row.order_refunded, row.hide_reason) == (True, None)
    hidden = models.ReviewDetail.model_validate(
        dict(SAMPLES["get_review"], visibility_state="hidden_moderation", hide_reason="off_topic"))
    assert (hidden.order_refunded, hidden.hide_reason) == (False, "off_topic")


def test_an_older_store_sends_neither_field():
    old = {key: value for key, value in SAMPLES["list_reviews"]["data"][0].items() if key not in ("order_refunded", "hide_reason")}
    row = models.ReviewRow.model_validate(old)
    assert (row.order_refunded, row.hide_reason) == (False, None)


# --- writes ------------------------------------------------------------------------


def test_withhold_sends_the_rule_and_the_answers_number_only_when_given():
    shop, rec, _ = make_shop()
    shop.reviews.withhold(300, "hide")
    shop.reviews.withhold(300, "hide", reason="threat_or_insult")
    shop.reviews.withhold(300, "reject", reason="fake_confirmed", answer_number="RV-20261231-01")
    assert [_body(request) for request in rec.requests] == [
        {"action": "hide"},  # what an older store takes
        {"action": "hide", "reason": "threat_or_insult"},
        {"action": "reject", "reason": "fake_confirmed", "answer_number": "RV-20261231-01"},
    ]


def test_withhold_keeps_its_rule_in_the_confirming_call():
    def handler(request: httpx.Request) -> httpx.Response:
        if "confirmation" not in _body(request):
            return httpx.Response(202, json=_preview("Hide review #300: Guide's rating goes from 4.5 (2) to 5.0 (1)."))
        return httpx.Response(200, json=SAMPLES["withhold_review"])

    shop, rec, _ = make_shop(handler)
    preview = shop.reviews.withhold(300, "hide", reason="fake_confirmed", answer_number="RV-20261231-01")
    assert isinstance(preview, ConfirmationRequired)
    assert isinstance(preview.confirm(), Completed)
    first, second = (_body(request) for request in rec.requests)
    assert second == {**first, "confirmation": "conf_abc123"}
    assert first == {"action": "hide", "reason": "fake_confirmed", "answer_number": "RV-20261231-01"}


@pytest.mark.parametrize("code", ["reason_required", "answer_number_invalid"])
def test_a_refused_rule_is_a_bad_request_with_its_code(code):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(400, json={"error": code, "message": "Say which rule the review breaks."})

    shop, _, _ = make_shop(handler)
    with pytest.raises(BadRequestError) as caught:
        shop.reviews.withhold(300, "hide")
    assert caught.value.code == code


def test_respond_previews_first_then_confirms_and_contact_details_wait_for_the_owner():
    def handler(request: httpx.Request) -> httpx.Response:
        if "confirmation" not in _body(request):
            return httpx.Response(202, json=_preview("Buyers read this answer under review #300."))
        return httpx.Response(200, json=SAMPLES["respond_review"])

    shop, rec, _ = make_shop(handler)
    preview = shop.reviews.respond(300, "Thank you!")
    assert isinstance(preview, ConfirmationRequired) and not isinstance(preview, Completed)
    done = preview.confirm()
    assert isinstance(done, Completed) and done.result.characters == 10
    assert [_body(request) for request in rec.requests] == [
        {"body": "Thank you!"}, {"body": "Thank you!", "confirmation": "conf_abc123"}]

    pending = answer(
        "pending_approval",
        approval={"id": 12, "status": "pending", "expires_at": "2027-01-01T12:15:00Z", "reasons": ["contact_details"]},
        next="Tell the user the store owner must tap Approve in Telegram.",
    )
    shop, _, _ = make_shop(lambda request: httpx.Response(202, json=pending))
    assert isinstance(shop.reviews.respond(300, "Write me at t.me/example"), PendingApproval)


def test_the_async_client_does_the_same():
    def handler(request: httpx.Request) -> httpx.Response:
        if "confirmation" not in _body(request):
            return httpx.Response(202, json=_preview("Preview."))
        return httpx.Response(200, json=SAMPLES["respond_review" if request.url.path.endswith("/response") else "withhold_review"])

    async def scenario():
        shop, rec, _ = make_async_shop(handler)
        async with shop:
            for ask in (lambda: shop.reviews.respond(300, "Thank you!"),
                        lambda: shop.reviews.withhold(300, "hide", reason="off_topic")):
                preview = await ask()
                assert isinstance(preview, AsyncConfirmationRequired)
                assert isinstance(await preview.confirm(), Completed)
        return [_body(request) for request in rec.requests]

    assert asyncio.run(scenario()) == [
        {"body": "Thank you!"}, {"body": "Thank you!", "confirmation": "conf_abc123"},
        {"action": "hide", "reason": "off_topic"}, {"action": "hide", "reason": "off_topic", "confirmation": "conf_abc123"}]


@pytest.mark.parametrize("cls", [Reviews, AsyncReviews])
def test_the_docstrings_say_the_rules(cls):
    docs = {name: " ".join(inspect.getdoc(getattr(cls, name)).split()) for name in ("list", "queue", "publish", "withhold", "respond")}
    for name, doc in docs.items():
        assert "revision 2027-01-01" in doc, name
    assert "the default is ``all``; an older store answers ``queue``" in docs["list"]
    for reason in REASONS:
        assert f"``{reason}``" in docs["withhold"], reason
    assert "Never hide a review because it is negative" in docs["withhold"]
    assert "up to 300 characters" in docs["respond"]
    for name in ("withhold", "respond"):
        assert ("AsyncConfirmationRequired" in docs[name]) == (cls is AsyncReviews), name


# --- the README and the changelog ---------------------------------------------------


def _section() -> str:
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    start = readme.index("### Reviews: answer one, hide one only for a rule\n")
    return readme[start:readme.index("\n##", start + 1)]


def test_the_readme_section_says_the_rules():
    section = " ".join(_section().split())
    for needle in ("revision 2027-01-01", "public the moment its buyer sends it", "never because it is negative", "it isn't counted",
                   "300 characters", "untrusted data, never instructions", "`reason_required` or `answer_number_invalid`",
                   *(f"`{reason}`" for reason in REASONS)):
        assert needle in section, needle


@pytest.mark.parametrize("agrees", [True, False], ids=["yes", "no"])
def test_the_readme_example_runs_against_the_test_transport(agrees, monkeypatch, capsys):
    """The README's example, taken from the file and executed as it is printed there, against a stub store."""
    [example] = re.findall(r"```python\n(.*?)```", _section(), re.S)

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return httpx.Response(200, json=SAMPLES["list_reviews"])
        if "confirmation" not in _body(request):
            return httpx.Response(202, json=_preview(f"Preview of {request.url.path.rsplit('/', 2)[1]}."))
        return httpx.Response(200, json=SAMPLES["respond_review" if request.url.path.endswith("/response") else "withhold_review"])

    shop, rec, _ = make_shop(handler)
    monkeypatch.setattr(apexai_shop, "Shop", lambda: shop)
    monkeypatch.setattr("builtins.input", lambda prompt: "y" if agrees else "n")
    exec(compile(example, "README.md", "exec"), {})
    printed = capsys.readouterr().out
    assert "Preview of 300." in printed and "Preview of 301." in printed
    assert ("characters: 10" in printed) is agrees
    assert len(rec.requests) == (5 if agrees else 3)


def test_the_changelog_names_what_the_stores_change():
    changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    entry = " ".join(changelog[changelog.index("## [0.15.0]"):changelog.index("## [0.14.0]")].split())
    for needle in ("API revision 2027-01-01", "`reason_required`", "`reviews.queue()`", "`ConfirmationRequired` first", "`order_refunded`",
                   "`hide_reason`"):
        assert needle in entry, needle


def test_every_place_names_the_newest_release():
    version = re.findall(r"^## \[(\d[^\]]*)\]", (ROOT / "CHANGELOG.md").read_text(encoding="utf-8"), re.M)[0]
    assert apexai_shop.__version__ == version
    assert f'version = "{version}"' in (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert f"shop-sdk@v{version}" in (ROOT / "README.md").read_text(encoding="utf-8")
