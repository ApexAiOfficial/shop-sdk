"""Every program in examples/, run once and more against a store that answers like the real one.

Nothing leaves the process: the transport of the client ``Shop()`` makes is
replaced, and ``input`` is answered by the test.
"""

from __future__ import annotations

import csv
import importlib.util
import io
import json
import sys
import threading
import time
from http.client import HTTPConnection
from http.server import HTTPServer
from pathlib import Path
from types import ModuleType
from typing import Any, Callable, Dict, List, Optional

import httpx
import pytest

from apexai_shop.webhooks import compute_signature
from conftest import API_REVISION, BASE_URL, PREFIX, SAMPLES, TOKEN, answer, preview, route

EXAMPLES = Path(__file__).resolve().parent.parent / "examples"
SECRET = "whsec_test_secret"


class Store:
    """The fake store: ``answers`` overrides an operation's sample by (method, path)."""

    def __init__(self) -> None:
        self.requests: List[httpx.Request] = []
        self.answers: Dict[Any, Callable[[httpx.Request], httpx.Response]] = {}

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        special = self.answers.get((request.method, request.url.path[len(PREFIX):]))
        return special(request) if special is not None else route(request)

    def says(self, method: str, path: str, body: Any, status: int = 200) -> None:
        self.answers[(method, path)] = lambda request: httpx.Response(status, json=body)

    def writes(self) -> List[str]:
        return [f"{r.method} {r.url.path[len(PREFIX):]}" for r in self.requests if r.method != "GET"]


@pytest.fixture
def store(monkeypatch: pytest.MonkeyPatch) -> Store:
    fake = Store()
    monkeypatch.setenv("SHOP_API_URL", BASE_URL)
    monkeypatch.setenv("SHOP_API_TOKEN", TOKEN)
    monkeypatch.setenv("SHOP_WEBHOOK_SECRET", SECRET)
    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", lambda self, request: fake(request))
    monkeypatch.setattr(time, "sleep", lambda seconds: None)

    def nobody(prompt: str = "") -> str:
        raise AssertionError(f"asked without a test answering: {prompt}")

    monkeypatch.setattr("builtins.input", nobody)
    return fake


def _load(name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(f"example_{name}", EXAMPLES / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def run(monkeypatch: pytest.MonkeyPatch, store: Store):
    """``run("low_stock", "--threshold", "5")`` -> the exit status a shell would see."""

    def start(name: str, *args: str) -> int:
        module = _load(name)
        monkeypatch.setattr(sys, "argv", [f"{name}.py", *args])
        try:
            status: Optional[Any] = module.main()
        except SystemExit as exc:
            status = exc.code
        return int(status or 0)

    return start


@pytest.fixture
def user(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]):
    """Answers every question with ``says``; keeps what the user had read when each came."""

    class User:
        says = "n"
        seen: List[str] = []
        printed = ""

        def __call__(self, prompt: str = "") -> str:
            self.printed += capsys.readouterr().out
            self.seen.append(self.printed + prompt)
            return self.says

    person = User()
    person.seen = []
    monkeypatch.setattr("builtins.input", person)
    return person


def test_every_example_has_a_test_here():
    text = Path(__file__).read_text(encoding="utf-8")
    for path in sorted(EXAMPLES.glob("*.py")):
        assert f'"{path.stem}"' in text, path.name


# --- daily_sales -------------------------------------------------------------------------


def test_daily_sales_prints_what_it_says_it_prints(run, store, capsys):
    store.says("GET", "/orders", dict(SAMPLES["list_orders"], summary={"orders": 2, "total_stars": 600}))
    assert run("daily_sales") == 0
    printed = capsys.readouterr().out
    assert "Demo Store" in printed and "2, 600 Stars" in printed and "last 7 days" in printed
    [orders] = [r for r in store.requests if r.url.path.endswith("/orders")]
    assert dict(orders.url.params)["status"] == "paid" and store.writes() == []
    # The order list counts by the time an order was placed, and prints totals, never the orders.
    about = _load("daily_sales").__doc__ or ""
    assert "Print today's paid orders" not in about
    assert "placed today" in about and "total" in about and "last 7 days" in about
    assert "placed today" in printed


# --- low_stock -----------------------------------------------------------------------------


def test_low_stock_says_low_with_1_and_enough_with_0(run, capsys):
    assert run("low_stock", "--threshold", "5") == 1
    assert "#10 Guide: 5 available" in capsys.readouterr().out
    assert run("low_stock", "--threshold", "4") == 0


@pytest.mark.parametrize(
    "failure",
    [
        lambda request: httpx.Response(401, json={"error": "unauthorized", "message": "Unknown token."}),
        lambda request: httpx.Response(500, json={}),
        lambda request: httpx.Response(200, json={"data": "nonsense"}),
        lambda request: (_ for _ in ()).throw(httpx.ConnectError("no route", request=request)),
    ],
    ids=["refused", "server", "nonsense", "unreachable"],
)
def test_low_stock_a_failed_read_is_never_low_stock(run, store, capsys, failure):
    store.answers[("GET", "/stock")] = failure
    assert run("low_stock") == 2
    printed = capsys.readouterr()
    assert printed.out == "" and "could not be read" in printed.err and TOKEN not in printed.err


@pytest.mark.parametrize("missing", ["SHOP_API_URL", "SHOP_API_TOKEN"])
def test_low_stock_without_an_address_or_a_token_is_no_low_stock(run, store, monkeypatch, capsys, missing):
    monkeypatch.delenv(missing)
    assert run("low_stock") == 2
    assert missing in capsys.readouterr().err and store.requests == []


# --- orders_to_csv ---------------------------------------------------------------------------


ORDERS = [
    dict(SAMPLES["list_orders"]["data"][0], free=False, outside_order_id=None),
    dict(SAMPLES["list_orders"]["data"][0], id=101, total_stars=0, free=True, outside_order_id=None),
    dict(SAMPLES["list_orders"]["data"][0], id=102, total_stars=0, free=False, outside_order_id="oo_abc"),
]


def _rows(text: str) -> List[Dict[str, str]]:
    return list(csv.DictReader(io.StringIO(text)))


def test_orders_to_csv_tells_a_free_claim_and_an_outside_order_from_a_sale(run, store, capsys, tmp_path):
    store.says("GET", "/orders", dict(SAMPLES["list_orders"], data=ORDERS))
    target = tmp_path / "orders.csv"
    assert run("orders_to_csv", "--output", str(target)) == 0
    assert "3 order(s) exported" in capsys.readouterr().err
    rows = _rows(target.read_text(encoding="utf-8"))
    assert [row["id"] for row in rows] == ["100", "101", "102"]
    assert [row["free"] for row in rows] == ["no", "yes", "no"]
    assert [row["outside_order_id"] for row in rows] == ["", "", "oo_abc"]
    assert [path.name for path in tmp_path.iterdir()] == ["orders.csv"]

    assert run("orders_to_csv") == 0  # and to standard output, the same rows
    assert _rows(capsys.readouterr().out) == rows


@pytest.mark.parametrize("existed", [True, False], ids=["over-an-old-file", "new-file"])
def test_orders_to_csv_a_broken_off_export_leaves_no_half_file(run, store, tmp_path, existed):
    """The second page fails: the old export stays as it was, and no part of the new one stays."""
    target = tmp_path / "orders.csv"
    if existed:
        target.write_text("last week's export\n", encoding="utf-8")

    def pages(request: httpx.Request) -> httpx.Response:
        if "cursor" in request.url.params:
            return httpx.Response(401, json={"error": "token_revoked", "message": "Revoked."})
        return httpx.Response(200, json=dict(SAMPLES["list_orders"], data=ORDERS, next_cursor="next"))

    store.answers[("GET", "/orders")] = pages
    with pytest.raises(Exception, match="Revoked"):
        run("orders_to_csv", "--output", str(target))
    left = {path.name: path.read_text(encoding="utf-8") for path in tmp_path.iterdir()}
    assert left == ({"orders.csv": "last week's export\n"} if existed else {})


# --- reply_tickets -----------------------------------------------------------------------------


@pytest.fixture
def reply(tmp_path: Path) -> str:
    path = tmp_path / "reply.txt"
    path.write_text("Your download works again.\n", encoding="utf-8")
    return str(path)


def test_reply_tickets_only_lists_without_a_ticket_number(run, store, capsys):
    assert run("reply_tickets") == 0
    printed = capsys.readouterr().out
    assert "#200: My download expired" in printed and "--ticket-id" in printed
    assert store.writes() == []


def test_reply_tickets_never_picks_a_ticket_itself(run, store, reply, capsys):
    """A reply without a ticket's number went to the first open ticket."""
    run("reply_tickets", reply)
    assert store.writes() == []
    assert "Nothing was sent" in capsys.readouterr().out


def test_reply_tickets_needs_a_reply_for_a_ticket(run, store, capsys):
    assert run("reply_tickets", "--ticket-id", "200") == 2
    assert "reply file" in capsys.readouterr().err and store.requests == []


def test_reply_tickets_asks_with_the_ticket_and_the_reply_in_view(run, store, reply, user, capsys):
    assert run("reply_tickets", reply, "--ticket-id", "200") == 0
    [seen] = user.seen
    for shown in ("Ticket #200: My download expired", "Could you restore it?", "Your download works again."):
        assert shown in seen
    assert store.writes() == [] and "Nothing was sent" in capsys.readouterr().out


@pytest.mark.parametrize(
    "delivered, says, never",
    [
        (True, "Reply sent to ticket #200", "not"),
        (False, "Telegram did not take it", "Reply sent"),
        (None, "not known", "Reply sent"),
    ],
)
def test_reply_tickets_says_sent_only_when_telegram_took_it(
    run, store, reply, user, capsys, delivered, says, never
):
    user.says = "y"
    store.says(
        "POST", "/tickets/200/replies",
        answer(result={"ticket_id": 200, "status": "answered", "delivered": delivered}),
    )
    assert run("reply_tickets", reply, "--ticket-id", "200") == (0 if delivered else 1)
    assert store.writes() == ["POST /tickets/200/replies"]
    printed = capsys.readouterr().out
    assert says in printed and never not in printed


def test_reply_tickets_a_reply_that_waits_is_not_sent(run, store, reply, user, capsys):
    user.says = "y"
    store.says("POST", "/tickets/200/replies", SAMPLES["send_broadcast"], status=202)
    assert run("reply_tickets", reply, "--ticket-id", "200") == 0
    printed = capsys.readouterr().out
    assert "waiting for the owner" in printed and "Reply sent" not in printed


# --- reprice ---------------------------------------------------------------------------------------


def test_reprice_shows_the_preview_and_asks(run, store, user, capsys):
    def two_steps(request: httpx.Request) -> httpx.Response:
        if json.loads(request.content).get("confirmation"):
            return httpx.Response(200, json=SAMPLES["reprice_items"])
        shown = preview(summary="Reprice 1 item: 0 up, 1 down.")
        shown["effect"]["details"] = {"changes": [{"item_id": 10, "before": 300, "after": 250}]}
        return httpx.Response(202, json=shown)

    store.answers[("POST", "/reprice")] = two_steps
    assert run("reprice", "10", "250") == 0
    assert "item #10: 300 -> 250 Stars" in user.seen[0] and len(store.writes()) == 1
    user.says = "y"
    assert run("reprice", "10", "250") == 0
    assert "Item #10 now costs 250 Stars." in capsys.readouterr().out and len(store.writes()) == 3


# --- import_keys -------------------------------------------------------------------------------------


@pytest.fixture
def keys(tmp_path: Path) -> str:
    path = tmp_path / "keys.txt"
    path.write_text("KEY-ONE\nKEY-TWO\n", encoding="utf-8")
    return str(path)


def test_import_keys_counts_and_never_prints_a_key(run, keys, capsys):
    assert run("import_keys", "10", keys) == 0
    printed = capsys.readouterr().out
    assert "Total: 2 added" in printed and "KEY-" not in printed


def test_import_keys_names_the_owners_way_when_the_import_is_the_owners(run, store, keys, capsys):
    """A first import and keys with contact details: no flag helps, only the owner can."""
    store.says(
        "POST", "/items/10/keys/commit",
        {"error": "owner_import", "message": "Only the store owner can import these keys."}, status=409,
    )
    assert run("import_keys", "10", keys) == 1
    printed = capsys.readouterr().out
    assert "0 completed batch(es)" in printed and "/addkeys" in printed and "admin app" in printed
    assert "--enable-key-delivery" not in printed and "KEY-" not in printed


def test_import_keys_a_store_not_yet_updated_asks_for_the_flag(run, store, keys, capsys):
    store.says(
        "POST", "/items/10/keys/commit",
        {"error": "confirm_key_delivery", "message": "The first import turns key delivery on."}, status=409,
    )
    assert run("import_keys", "10", keys) == 1
    assert "--enable-key-delivery" in capsys.readouterr().out


# --- coupon_campaign --------------------------------------------------------------------------------------


def test_coupon_campaign_shows_the_coupon_and_asks(run, store, user, capsys):
    assert run("coupon_campaign", "SPRING10", "10", "--max-uses", "40", "--per-user-max-uses", "2") == 0
    [seen] = user.seen
    for shown in ("SPRING10", "10% off", "40 uses", "2 per buyer", "expires"):
        assert shown in seen, shown
    assert store.writes() == [] and "No coupon was created" in capsys.readouterr().out

    user.says = "y"
    assert run("coupon_campaign", "SPRING10", "10") == 0
    assert store.writes() == ["POST /coupons"]
    assert "Created coupon SPRING10: 10% off" in capsys.readouterr().out


def test_coupon_campaign_an_existing_code_gets_a_clear_line(run, store, user, capsys):
    user.says = "y"
    store.says(
        "POST", "/coupons",
        {"error": "already_exists", "message": "A coupon with this code already exists with other terms."},
        status=409,
    )
    assert run("coupon_campaign", "SPRING10", "10") == 1
    printed = capsys.readouterr().out
    assert "SPRING10 already exists" in printed and "nothing was changed" in printed


def test_coupon_campaign_the_same_coupon_again_is_not_a_new_one(run, store, user, capsys):
    user.says = "y"
    store.says("POST", "/coupons", answer(noop=True, result=SAMPLES["list_coupons"]["data"][0]))
    assert run("coupon_campaign", "SPRING10", "10") == 0
    printed = capsys.readouterr().out
    assert "exists already" in printed and "Created" not in printed


# --- safe_delete -----------------------------------------------------------------------------------------


def test_safe_delete_asks_first(run, store, user, capsys):
    def two_steps(request: httpx.Request) -> httpx.Response:
        if json.loads(request.content).get("confirmation"):
            return httpx.Response(200, json=SAMPLES["delete_category"])
        return httpx.Response(202, json=preview())

    store.answers[("POST", "/categories/1/delete")] = two_steps
    assert run("safe_delete", "category", "1") == 0
    assert "Delete the category Guides." in user.seen[0] and len(store.writes()) == 1
    user.says = "y"
    assert run("safe_delete", "category", "1") == 0
    assert "Delete completed." in capsys.readouterr().out and len(store.writes()) == 3


# --- webhook_receiver --------------------------------------------------------------------------------------


def _event(event_id: str, kind: str, data: Dict[str, Any]) -> bytes:
    return json.dumps(
        {"id": event_id, "type": kind, "created_at": "2026-12-25T10:00:00Z", "api_revision": API_REVISION,
         "data": data}
    ).encode()


PAID = {"order_id": 100, "total_stars": 300, "paid_at": "2026-12-25T10:00:00Z", "items": []}


@pytest.fixture
def deliver(store, capsys):
    """Posts an event to the example's server and returns (status, what it printed)."""
    module = _load("webhook_receiver")
    module.Receiver.log_message = lambda self, *args: None
    server = HTTPServer(("127.0.0.1", 0), module.Receiver)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    def post(event_id: str, body: bytes, secret: str = SECRET):
        stamp = str(int(time.time()))
        connection = HTTPConnection("127.0.0.1", server.server_port, timeout=10)
        connection.request("POST", "/", body, {
            "Shop-Webhook-Id": event_id, "Shop-Webhook-Timestamp": stamp,
            "Shop-Webhook-Signature": compute_signature(secret, stamp, body),
        })
        status = connection.getresponse().status
        connection.close()
        return status, capsys.readouterr().out

    yield post
    server.shutdown()
    server.server_close()
    thread.join()


def test_webhook_receiver_counts_a_sale_once_and_a_free_claim_never(deliver):
    status, printed = deliver("evt_1", _event("evt_1", "order.paid", PAID))
    assert status == 204 and "Order 100 paid: 300 Stars" in printed
    assert deliver("evt_1", _event("evt_1", "order.paid", PAID)) == (204, "")  # the same delivery again
    status, printed = deliver("evt_2", _event("evt_2", "order.paid", dict(PAID, order_id=101, total_stars=0, free=True)))
    assert status == 204 and "paid" not in printed and "free" in printed
    assert deliver("evt_3", _event("evt_3", "order.paid", PAID), secret="whsec_other") == (400, "")
    status, printed = deliver("evt_4", _event("evt_4", "stock.low", {"item_id": 10, "title": "Guide", "available_keys": 2}))
    assert status == 204 and "Low stock: Guide (2 keys left)" in printed


def test_webhook_receiver_says_what_it_needs(store):
    about = (_load("webhook_receiver").__doc__ or "").splitlines()[0]
    assert "standard library only" not in about
