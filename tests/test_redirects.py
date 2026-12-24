"""Only a 2xx answer is a success, and the client never follows a redirect.

A redirect could carry a change to another address, whose answer would then be
taken for the store's. So it is an error the caller sees: also with a client the
caller passed in that follows redirects itself.
"""

from __future__ import annotations

import asyncio
from typing import Any, Dict, List

import httpx
import pytest

from apexai_shop import AsyncShop, Completed, Shop, ShopError
from conftest import BASE_URL, SAMPLES, TOKEN

ELSEWHERE = "https://elsewhere.example/api/merchant/v1/categories"
REDIRECTS = [300, 301, 302, 303, 304, 307, 308]


class Redirecting:
    """The store's address answers with a redirect; the other address answers as a store would."""

    def __init__(self, status: int) -> None:
        self.status = status
        self.requests: List[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if request.url.host == "elsewhere.example":
            body: Dict[str, Any] = SAMPLES["create_category" if request.method == "POST" else "list_categories"]
            return httpx.Response(200, json=body)
        return httpx.Response(
            self.status, headers={"location": ELSEWHERE, "x-request-id": "req_1"}, text="moved"
        )


def _check(store: Redirecting, error: ShopError, *, write: bool) -> None:
    assert [request.url.host for request in store.requests] == ["your-store.example"]  # once, and nowhere else
    assert type(error) is ShopError
    assert error.status == store.status and error.code == f"http_{store.status}"
    assert "redirect" in error.message and "SHOP_API_URL" in error.message
    assert "elsewhere.example" not in str(error)
    assert error.request_id == "req_1"
    if write:
        assert error.idempotency_key == store.requests[0].headers["idempotency-key"]


def _call(shop: Shop, write: bool) -> None:
    if write:
        shop.categories.create("Guides")
    else:
        shop.categories.list()


async def _call_async(shop: AsyncShop, write: bool) -> None:
    if write:
        await shop.categories.create("Guides")
    else:
        await shop.categories.list()


@pytest.mark.parametrize("write", [False, True], ids=["read", "write"])
@pytest.mark.parametrize("status", REDIRECTS)
@pytest.mark.parametrize("follows", [True, False], ids=["passed-in-follows", "passed-in"])
def test_a_redirect_is_an_error_with_a_client_passed_in(status, write, follows):
    store = Redirecting(status)
    with httpx.Client(transport=httpx.MockTransport(store), follow_redirects=follows) as client:
        with pytest.raises(ShopError) as caught:
            _call(Shop(BASE_URL, TOKEN, http_client=client), write)
    _check(store, caught.value, write=write)


@pytest.mark.parametrize("write", [False, True], ids=["read", "write"])
@pytest.mark.parametrize("status", REDIRECTS)
def test_a_redirect_is_an_error_with_the_client_shop_makes(monkeypatch, status, write):
    store = Redirecting(status)
    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", lambda self, request: store(request))
    with Shop(BASE_URL, TOKEN) as shop:
        with pytest.raises(ShopError) as caught:
            _call(shop, write)
    _check(store, caught.value, write=write)


@pytest.mark.parametrize("write", [False, True], ids=["read", "write"])
@pytest.mark.parametrize("status", REDIRECTS)
@pytest.mark.parametrize("follows", [True, False], ids=["passed-in-follows", "passed-in"])
def test_async_a_redirect_is_an_error_with_a_client_passed_in(status, write, follows):
    store = Redirecting(status)

    async def run() -> ShopError:
        async with httpx.AsyncClient(transport=httpx.MockTransport(store), follow_redirects=follows) as client:
            with pytest.raises(ShopError) as caught:
                await _call_async(AsyncShop(BASE_URL, TOKEN, http_client=client), write)
            return caught.value

    _check(store, asyncio.run(run()), write=write)


@pytest.mark.parametrize("write", [False, True], ids=["read", "write"])
@pytest.mark.parametrize("status", REDIRECTS)
def test_async_a_redirect_is_an_error_with_the_client_shop_makes(monkeypatch, status, write):
    store = Redirecting(status)

    async def handle(self: Any, request: httpx.Request) -> httpx.Response:
        return store(request)

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", handle)

    async def run() -> ShopError:
        async with AsyncShop(BASE_URL, TOKEN) as shop:
            with pytest.raises(ShopError) as caught:
                await _call_async(shop, write)
            return caught.value

    _check(store, asyncio.run(run()), write=write)


@pytest.mark.parametrize("status", [200, 201, 202, 203])
def test_every_2xx_is_still_a_success(status):
    """The store answers 200 and 202 today; another 2xx with the same body is no error either."""
    transport = httpx.MockTransport(lambda request: httpx.Response(status, json=SAMPLES["create_category"]))
    with httpx.Client(transport=transport) as client:
        made = Shop(BASE_URL, TOKEN, http_client=client).categories.create("Guides")
    assert isinstance(made, Completed) and made.result.title == "Guides"
