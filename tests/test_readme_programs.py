"""Every Python program of the README, run as it stands against a store that answers like the real one.

Nothing leaves the process: the transports of the clients ``Shop()`` and
``AsyncShop()`` make are replaced, and ``input`` is answered by the test.
"""

from __future__ import annotations

import asyncio
import json
import re
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List

import httpx
import pytest

from apexai_shop import Shop, WriteResult
from apexai_shop.webhooks import compute_signature
from conftest import API_REVISION, BASE_URL, CONTRACT_PATH, PREFIX, SAMPLES, TOKEN, preview

README = (Path(__file__).resolve().parent.parent / "README.md").read_text(encoding="utf-8")
PROGRAMS = re.findall(r"^```python\n(.*?)^```", README, re.M | re.S)
SECRET = "whsec_test_secret"


def _named(source: str) -> str:
    """The first line of a program that says what it is about, for the test's name."""
    lines = [line for line in source.splitlines() if line and not line.startswith(("import ", "from "))]
    return re.sub(r"[^a-z0-9]+", "-", " ".join(lines[:3]).lower()).strip("-")[:60]


class Store:
    """Answers every operation of the contract with its sample, whatever the ids in the path.

    A two-step write answers its preview first, and its result once the
    confirmation comes back, as a store does.
    """

    def __init__(self) -> None:
        self.requests: List[httpx.Request] = []
        self.confirmed: List[str] = []
        self.operations = []
        contract = json.loads(CONTRACT_PATH.read_text(encoding="utf-8"))
        for path, methods in contract["paths"].items():
            pattern = re.compile("^" + re.sub(r"\{[^}]+\}", "[^/]+", path) + "$")
            for method, operation in methods.items():
                waits = operation["responses"].get("202", {}).get("description", "")
                self.operations.append((method.upper(), pattern, operation["operationId"], waits))

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        assert request.url.host == "your-store.example", request.url
        path = request.url.path[len(PREFIX):]
        [(operation, waits)] = [
            (name, waits) for method, pattern, name, waits in self.operations
            if method == request.method and pattern.match(path)
        ]
        body: Any = SAMPLES[operation]
        if request.method == "GET":
            if request.url.params.get("summary") == "true":
                body = dict(body, summary={"orders": 1, "total_stars": 300})
            return httpx.Response(200, json=body)
        if json.loads(request.content).get("confirmation"):
            self.confirmed.append(operation)
        elif "confirmation_required" in waits and operation != "update_coupon":
            shown = preview(summary=f"What {operation} would do.")
            if operation == "reprice_items":  # as the store tells it: a count in the summary, the prices here
                changes = json.loads(request.content)["changes"]
                shown["effect"]["details"] = {
                    "changes": [{"item_id": c["item_id"], "before": 300, "after": c["price_stars"]} for c in changes]
                }
            return httpx.Response(202, json=shown)
        return httpx.Response(202 if body["status"] != "done" else 200, json=body)


@pytest.fixture
def store(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Store:
    fake = Store()

    async def handle(self: Any, request: httpx.Request) -> httpx.Response:
        return fake(request)

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", lambda self, request: fake(request))
    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", handle)
    monkeypatch.setenv("SHOP_API_URL", BASE_URL)
    monkeypatch.setenv("SHOP_API_TOKEN", TOKEN)
    monkeypatch.setenv("SHOP_WEBHOOK_SECRET", SECRET)
    (tmp_path / "licence-keys.txt").write_text("KEY-ONE\nKEY-TWO\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    return fake


@pytest.fixture
def start(monkeypatch: pytest.MonkeyPatch, store: Store, capsys: pytest.CaptureFixture[str]):
    """Runs a program with the user answering ``says``; returns its names, what it printed and what it asked."""

    def run(source: str, says: str = "y", **names: Any):
        asked: List[str] = []

        def answered(prompt: str = "") -> str:
            asked.append(capsys.readouterr().out + prompt)
            return says

        monkeypatch.setattr("builtins.input", answered)
        now = datetime.now(timezone.utc)
        given: Dict[str, Any] = {"__name__": "__main__", "shop": Shop(), "start": now - timedelta(days=1), "end": now}
        given.update(names)
        exec(compile(source, "README.md", "exec"), given)
        for name in ("delete_category", "delete"):
            if asyncio.iscoroutinefunction(given.get(name)):
                asyncio.run(given[name](1))
        return given, capsys.readouterr().out, asked

    return run


def _program(*words: str) -> str:
    [found] = [source for source in PROGRAMS if all(word in source for word in words)]
    return found


@pytest.mark.parametrize("source", PROGRAMS, ids=_named)
@pytest.mark.parametrize("says", ["y", "n"])
def test_every_program_runs(store, start, source, says):
    _, _, asked = start(source, says=says, record_sale=lambda *sale: None)
    assert store.requests or "verify_webhook" in source
    if says == "n":
        assert store.confirmed == []  # what the user did not agree to was not done
    if store.confirmed:
        assert asked


def test_the_first_program_only_connects(store, start):
    """The first thing to run: is the address right, and what may this token do. Nothing else."""
    _, printed, _ = start(PROGRAMS[0])
    assert [f"{r.method} {r.url.path[len(PREFIX):]}" for r in store.requests] == ["GET /store"]
    assert "Demo Store" in printed and "catalog:read" in printed and "orders:read" in printed
    assert len([line for line in PROGRAMS[0].splitlines() if line]) <= 6


def test_the_async_delete_asks_like_the_other_one(store, start):
    source = _program("AsyncConfirmationRequired")
    _, printed, [asked] = start(source, says="n")
    assert "What delete_category would do." in asked and printed == "" and store.confirmed == []
    _, printed, _ = start(source, says="y")
    assert "deleted" in printed and store.confirmed == ["delete_category"]


def test_the_reprice_program_previews_several_items_and_asks(store, start):
    source = _program("RepriceChange")
    _, _, [asked] = start(source, says="n")
    assert "What reprice_items would do." in asked and store.confirmed == []
    assert "300 -> 250 Stars" in asked and "300 -> 400 Stars" in asked  # what the user agrees to
    [sent] = [json.loads(r.content) for r in store.requests if r.method == "POST"]
    assert len(sent["changes"]) >= 2 and all(change["version"] for change in sent["changes"])
    start(source, says="y")
    assert store.confirmed == ["reprice_items"]


def test_the_reprice_text_names_every_scope_its_program_needs():
    """The program reads each item's version first, so writing prices is not all its token must be allowed."""
    source = _program("RepriceChange")
    assert "shop.items.get(" in source and "shop.items.reprice(" in source
    before = " ".join(README[: README.index(source)].rsplit("```", 2)[-2].split())
    for scope in ("`catalog:read`", "`catalog:write`", "`pricing:write`"):
        assert scope in before, scope


def test_the_import_section_says_what_is_the_owners_before_the_program():
    section = README[README.index("## Importing licence keys"):]
    before = " ".join(section[: section.index("```python")].split())
    assert "The first import is the store owner's alone." in before
    assert "turn key delivery on for good" in before and "/addkeys" in before and "OwnerImportError" in before


def _deliver(handle: Callable[..., int], event_id: str, data: Dict[str, Any]) -> int:
    body = json.dumps(
        {"id": event_id, "type": "order.paid", "created_at": "2026-12-25T10:00:00Z",
         "api_revision": API_REVISION, "data": data}
    ).encode()
    stamp = int(time.time())
    return handle(
        body,
        {"Shop-Webhook-Id": event_id, "Shop-Webhook-Timestamp": str(stamp),
         "Shop-Webhook-Signature": compute_signature(SECRET, stamp, body)},
    )


def test_the_webhook_handler_records_a_sale_once_and_a_free_claim_never(store, start):
    sales: List[Any] = []
    given, _, _ = start(_program("verify_webhook"), record_sale=lambda *sale: sales.append(sale))
    paid = {"order_id": 100, "total_stars": 300}
    assert _deliver(given["handle"], "evt_1", paid) == 204
    assert _deliver(given["handle"], "evt_1", paid) == 204  # the store sends a delivery again when it got no answer
    assert _deliver(given["handle"], "evt_2", {"order_id": 101, "total_stars": 0, "free": True}) == 204
    assert _deliver(given["handle"], "evt_3", {"order_id": 102, "total_stars": 150, "free": False}) == 204
    assert sales == [(100, 300), (102, 150)]


def test_the_webhook_handler_tries_a_sale_again_that_was_not_recorded(store, start):
    """An event is remembered only once its sale is: the store's next delivery must find it new."""
    sales: List[Any] = []

    def record_sale(*sale: Any) -> None:
        sales.append(sale)
        if len(sales) == 1:
            raise RuntimeError("the database was away")

    given, _, _ = start(_program("verify_webhook"), record_sale=record_sale)
    with pytest.raises(RuntimeError):
        _deliver(given["handle"], "evt_1", {"order_id": 100, "total_stars": 300})
    assert _deliver(given["handle"], "evt_1", {"order_id": 100, "total_stars": 300}) == 204
    assert sales == [(100, 300), (100, 300)]


def test_every_result_class_a_program_checks_is_one_a_write_answers():
    """A typing slip in a program would make its ``isinstance`` never true: the names are real classes."""
    import apexai_shop

    for source in PROGRAMS:
        for name in re.findall(r"isinstance\(\w+, (\w+)\)", source):
            assert issubclass(getattr(apexai_shop, name), WriteResult), name
