"""Static surface checks for the 0.11.0 loyalty points. Never run."""

from typing import Optional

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
    terms: Optional[models.LoyaltyTerms] = shop.store().store.loyalty
    if terms is not None:
        on: bool = terms.enabled
        rate: int = terms.rate
        share: int = terms.max_order_pct
        hold: int = terms.hold_days
        print(on, rate, share, hold)

    try:
        changed: WriteResult[models.LoyaltyTerms] = shop.loyalty.update(
            enabled=True, rate=5, max_order_pct=20, hold_days=14, idempotency_key="loyalty-terms-0001"
        )
    except StoreSuspendedError as exc:  # 423: a more generous change waits until the store is back
        print(exc.code)
        return
    if isinstance(changed, PendingApproval):  # more generous: the owner's Approve
        approval: models.Approval = changed.wait(timeout=900, poll=2)
        print(approval.status)
    elif isinstance(changed, Completed):  # less generous: applied
        now: models.LoyaltyTerms = changed.result
        print(now.rate)

    spent: int = shop.orders.get(100).loyalty_points
    print(spent)


async def async_surface(shop: AsyncShop) -> None:
    changed: WriteResult[models.LoyaltyTerms] = await shop.loyalty.update(rate=2)
    if isinstance(changed, AsyncPendingApproval):
        approval: models.Approval = await changed.wait()
        print(approval.status)
    off: WriteResult[models.LoyaltyTerms] = await shop.loyalty.update(enabled=False)
    print(off.noop, (await shop.store()).store.loyalty)
