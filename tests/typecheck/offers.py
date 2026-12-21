"""Static surface checks for the 0.9.0 offers and quantity tiers. Never run."""

from datetime import datetime, timezone
from typing import Iterator, List, Optional

from apexai_shop import (
    AsyncPendingApproval,
    AsyncShop,
    Completed,
    PendingApproval,
    Shop,
    StoreSuspendedError,
    WriteResult,
    models,
)


def sync_surface(shop: Shop) -> None:
    page: models.OfferPage = shop.offers.list(status="all", limit=10)
    rows: List[models.OfferRow] = page.data
    cursor: Optional[str] = page.next_cursor
    untrusted: List[str] = page.untrusted_fields
    every: Iterator[models.OfferRow] = shop.offers.iter(status="current")
    detail: models.OfferDetail = shop.offers.get(7)
    left: Optional[int] = detail.units_left
    ended: Optional[datetime] = detail.ended_at
    print(rows, cursor, untrusted, list(every), left, ended)

    ends = datetime(2026, 12, 31, tzinfo=timezone.utc)
    try:
        created: WriteResult[models.OfferRow] = shop.offers.create(
            "Spring sale", 20, "cat:1", ends, starts_at=None, units_cap=100
        )
    except StoreSuspendedError as exc:  # a suspended store starts no new offer
        print(exc.code, exc.idempotency_key)
        return
    if isinstance(created, PendingApproval):  # deep at the lowest price a buyer could reach
        reasons: List[str] = created.approval.reasons
        print(reasons, created.wait(timeout=900, poll=2).status)
    elif isinstance(created, Completed):
        offer: models.OfferRow = created.result
        stopped: WriteResult[models.OfferRow] = shop.offers.end(offer.id)
        print(stopped.noop)

    item: models.ItemDetail = shop.items.get(10)
    sale: Optional[models.ItemOffer] = item.offer
    unit: Optional[int] = sale.unit_price_stars if sale is not None else None
    tiers: List[models.QtyTier] = item.qty_tiers
    print(unit)
    kept: WriteResult[models.QtyTiers] = shop.items.set_qty_tiers(10, tiers[:1])
    new: WriteResult[models.QtyTiers] = shop.items.set_qty_tiers(
        10, [models.QtyTierIn(min_qty=3, percent_off=10), models.QtyTierIn(min_qty=5, percent_off=20)]
    )
    cleared: WriteResult[models.QtyTiers] = shop.items.set_qty_tiers(10, [])
    print(kept, new, cleared)

    line: models.OrderLine = shop.orders.get(100).items[0]
    list_price: Optional[int] = line.list_unit_price_stars
    offer_id: Optional[int] = line.offer_id
    print(list_price, offer_id)


async def async_surface(shop: AsyncShop) -> None:
    page: models.OfferPage = await shop.offers.list()
    detail: models.OfferDetail = await shop.offers.get(page.data[0].id)
    async for row in shop.offers.iter():
        print(row.name)
    ends = datetime(2026, 12, 31, tzinfo=timezone.utc)
    created: WriteResult[models.OfferRow] = await shop.offers.create("Flash", 60, "store", ends)
    if isinstance(created, AsyncPendingApproval):
        approval: models.Approval = await created.wait()
        print(approval.status)
    stopped: WriteResult[models.OfferRow] = await shop.offers.end(detail.id)
    tiers: WriteResult[models.QtyTiers] = await shop.items.set_qty_tiers(
        10, [models.QtyTierIn(min_qty=2, percent_off=5)]
    )
    print(stopped, tiers)
