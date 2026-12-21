"""Static surface checks for the 0.10.0 free items and back-in-stock alerts. Never run."""

from typing import List

from apexai_shop import (
    AsyncPendingApproval,
    AsyncShop,
    BadRequestError,
    Completed,
    PendingApproval,
    Shop,
    WriteResult,
    models,
)


def sync_surface(shop: Shop) -> None:
    count: models.StockAlertCount = shop.stock.alerts(10)
    waiting: int = count.waiting
    out: bool = count.out_of_stock
    print(count.item_id, count.title, waiting, out)

    item: models.ItemDetail = shop.items.get(10)
    free: bool = item.free
    asks_news: bool = item.free_requires_news
    print(free, asks_news)

    try:
        created: WriteResult[models.ItemDetail] = shop.items.create(
            1, "Starter guide", 0, description="A sample chapter.", free_requires_news=True
        )
    except BadRequestError as exc:  # 400 not_free: this item cannot be free
        print(exc.code, exc.message)
        return
    if isinstance(created, Completed):
        print(created.result.free)

    made_free: WriteResult[models.ItemDetail] = shop.items.update(10, version=item.version, price_stars=0)
    if isinstance(made_free, PendingApproval):  # a deep cut, to 0 included, waits for the owner
        reasons: List[str] = made_free.approval.reasons
        print(reasons)
    switched: WriteResult[models.ItemDetail] = shop.items.update(10, free_requires_news=False)
    print(switched.noop)

    order: models.OrderDetail = shop.orders.get(100)
    row: models.OrderSummary = shop.orders.list().data[0]
    claimed: bool = order.free or row.free
    print(claimed)


async def async_surface(shop: AsyncShop) -> None:
    count: models.StockAlertCount = await shop.stock.alerts(10)
    print(count.waiting)
    created: WriteResult[models.ItemDetail] = await shop.items.create(1, "Starter guide", 0)
    updated: WriteResult[models.ItemDetail] = await shop.items.update(10, price_stars=0, version="v1")
    if isinstance(updated, AsyncPendingApproval):
        approval: models.Approval = await updated.wait()
        print(approval.status)
    print(created, (await shop.items.get(10)).free)
