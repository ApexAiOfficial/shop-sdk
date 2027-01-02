"""The README's write examples are the code CI type-checks (tests/typecheck/readme_writes.py)."""

from __future__ import annotations

import inspect
import re
from pathlib import Path

from apexai_shop import Shop

ROOT = Path(__file__).resolve().parent.parent
TYPECHECKED = Path(__file__).resolve().parent / "typecheck" / "readme_writes.py"


def _section(text: str, heading: str) -> str:
    start = text.index(f"## {heading}\n")
    end = text.find("\n## ", start + 1)
    return text[start:] if end == -1 else text[start:end]


def test_readme_write_examples_are_type_checked():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    blocks = re.findall(r"```python\n(.*?)```", _section(readme, "Changing the store"), re.S)
    assert len(blocks) >= 2
    copy = TYPECHECKED.read_text(encoding="utf-8")
    for block in blocks:
        assert block in copy, block


# --- the README against the contract: which calls can wait for the owner, what a suspended store refuses -----------


def _readme() -> str:
    return (ROOT / "README.md").read_text(encoding="utf-8")


def _method_rows(readme: str):
    """(method, path) of each row of the methods table -> (what is called, what it returns)."""
    rows = {}
    for line in _section(readme, "Quickstart").splitlines():
        match = re.match(r"\| (`.*?`) \| `(GET|POST|PATCH) (/[^`?]*)[^`]*` \| (.*) \|$", line)
        if match:
            rows.setdefault((match[2], match[3]), []).append((match[1], match[4]))
    return rows


def test_every_operation_has_a_row_that_names_the_results_it_can_answer(contract):
    """A 202 in the contract is a preview, an owner's approval or both; each row says which, and no other does."""
    rows, waiting = _method_rows(_readme()), set()
    for path, methods in contract["paths"].items():
        for method, operation in methods.items():
            answers = operation["responses"].get("202", {}).get("description", "")
            texts = rows[(method.upper(), path)]
            for name, returns in texts:
                assert ("PendingApproval" in returns) == ("pending_approval" in answers), name
                previews = "ConfirmationRequired" in returns or "previews first" in returns
                assert previews == ("confirmation_required" in answers), name
            if "pending_approval" in answers:
                waiting.add(operation["operationId"])
    assert {"create_coupon", "update_coupon", "reply_ticket", "set_item_translation"} <= waiting


def test_the_coupon_rules_are_whole_wherever_they_are_told():
    """A coupon waits when it is large, and also when it takes a price a buyer can reach under half."""
    readme = _readme()
    rows = _method_rows(readme)
    [(name, created)], [(_, updated)] = rows[("POST", "/coupons")], rows[("PATCH", "/coupons/{code}")]
    assert "active=" in name
    [scope] = [line for line in _section(readme, "Scopes").splitlines() if line.startswith("| `coupons:write` |")]
    for text in (created, scope):
        assert "50% off or more, no limit of uses, or more than 1,000 uses" in text
    for text in (created, updated, scope):
        assert "under half of its price of the last 24 hours" in text
        assert "a bundle under half of what its items sell for apart" in text
    for text in (updated, scope):
        assert "widening a large" in text and "usable again" in text


def test_a_reply_with_contact_details_is_queued_for_the_owner_never_refused():
    readme = " ".join(_section(_readme(), "Changing the store").split())
    paragraph = readme[readme.index("**Support replies.**"):readme.index("**Download restores.**")]
    assert "answers `PendingApproval`" in paragraph and "queued" in paragraph
    assert "ApprovalRequiredError" not in paragraph and "nothing is queued" not in paragraph


def test_the_suspended_store_row_lists_everything_it_refuses():
    [row] = [line for line in _readme().splitlines() if line.startswith("| `StoreSuspendedError` |")]
    for refused in (
        "publishing an item, variant or category",
        "creating, switching on or widening a coupon",
        "a new offer",
        "deeper quantity tiers",
        "more generous loyalty points",
        "a referral program that gives more away",
        "switching a membership plan on",
        "broadcasts",
    ):
        assert refused in row, refused
    assert "translations" in row[row.index("go on") - 80:]  # a translation is an edit: it goes on


def test_the_changelog_dates_are_the_release_dates():
    """0.7.0 to 0.11.0 were released on one day; 0.12.0 once every store served its revision."""
    changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    dates = dict(re.findall(r"^## \[(\d+\.\d+\.\d+)\] - (\S+)$", changelog, re.M))
    assert {dates[f"0.{minor}.0"] for minor in (7, 8, 9, 10, 11)} == {"2026-12-21"}
    assert dates["0.12.0"] == "2026-12-22"
    assert "2026-12-20" not in dates.values()


def test_the_methods_table_names_every_argument():
    """Each call of the table that lists its arguments lists them all (``idempotency_key`` is told apart)."""
    shop, checked = Shop("https://your-store.example/api/merchant/v1/", "token"), 0
    for line in _section(_readme(), "Quickstart").splitlines():
        if not re.match(r"\| `.*` \| `(GET|POST|PATCH) ", line) and not line.startswith("| `stock.import_keys("):
            continue
        for name, arguments in re.findall(r"`([a-z_.]+)\((.*?)\)`", line.split(" | ")[0]):
            if arguments == "...":  # those of the call beside it
                continue
            method = shop
            for part in name.split("."):
                method = getattr(method, part)
            expected = set(inspect.signature(method).parameters) - {"idempotency_key"}
            assert set(re.findall(r"[a-z_]+", arguments)) - {"or"} == expected, name
            checked += 1
    assert checked > 50


def test_no_plan_or_offer_is_named_that_the_website_no_longer_has():
    """Prices and offers live on the website; a plan's name or a dated availability note goes stale here."""
    text = _readme().lower()
    for stale in ("public beta", "business plan", "business store", "availability (", "review moderation"):
        assert stale not in text, stale
