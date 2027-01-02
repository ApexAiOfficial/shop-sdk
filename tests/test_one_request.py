"""0.16.0: a product-file request is asked again only on purpose, after a look in the owner's chat, and more texts wait
for the owner (API revision 2027-01-04)."""

from __future__ import annotations

import inspect
import json
from pathlib import Path

import pytest

from apexai_shop import errors
from apexai_shop.async_client import AsyncCustomOrders, AsyncItems, AsyncReviews
from apexai_shop.client import CustomOrders, Items, Reviews

ROOT = Path(__file__).resolve().parents[1]


def _flat(text: str) -> str:
    return " ".join(text.split())


def _readme() -> str:
    return _flat((ROOT / "README.md").read_text(encoding="utf-8"))


@pytest.mark.parametrize("cls", [Items, AsyncItems])
def test_the_method_says_what_to_do_when_no_answer_came(cls):
    doc = _flat(inspect.getdoc(cls.request_file) or "")
    for needle in ("never sent again on its own", "look in the owner's chat with the store bot first", "only on purpose", "old key or a new one"):
        assert needle in doc, needle


def test_the_errors_except_the_file_request_from_the_safe_repeat():
    """Every place that says the same call can be repeated with the error's key names the one call that cannot."""
    for text in (errors.__doc__, inspect.getdoc(errors.ShopError)):
        words = _flat(text or "")
        assert "idempotency_key" in words and "``items.request_file``" in words and "on purpose" in words


def test_the_readme_never_tells_to_ask_again_with_a_fresh_key():
    readme = _readme()
    assert "make a new call with the default fresh key" not in readme
    assert "look in the owner's chat with the store bot first" in readme
    rows = [line for line in (ROOT / "README.md").read_text(encoding="utf-8").splitlines() if line.startswith(("| `ServerError`", "| `ConnectionError`"))]
    assert len(rows) == 2
    for row in rows:
        assert "items.request_file" in row, row


def test_the_contract_says_that_the_message_may_have_arrived():
    contract = json.loads((ROOT / "contract" / "merchant-api-v1.json").read_text(encoding="utf-8"))
    [path] = [one for one in contract["paths"] if one.endswith("/file-request")]
    answers = contract["paths"][path]["post"]["responses"]
    assert "look in the chat first, it may have arrived" in answers["503"]["description"]
    assert "still answered as it was, under its own Idempotency-Key" in answers["423"]["description"]


@pytest.mark.parametrize("method", [
    Reviews.respond, AsyncReviews.respond, CustomOrders.clarify, AsyncCustomOrders.clarify, CustomOrders.reject, AsyncCustomOrders.reject,
])
def test_the_texts_that_wait_since_revision_2027_01_04(method):
    doc = _flat(inspect.getdoc(method) or "")
    assert "40 or more characters in a row" in doc and "2027-01-04" in doc


def test_the_clients_have_the_same_words():
    assert inspect.getdoc(Items.request_file) == inspect.getdoc(AsyncItems.request_file)


def test_the_changelog_says_it():
    changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    entry = _flat(changelog[changelog.index("## [0.16.0]"):changelog.index("## [0.15.1]")])
    for needle in ("`items.request_file`", "revision 2027-01-04", "`reviews.respond()`"):
        assert needle in entry, needle
