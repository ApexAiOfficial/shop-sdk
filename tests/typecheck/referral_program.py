"""Static surface checks for the 0.16.0 referral program. Never run."""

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
    program: Optional[models.ReferralProgram] = shop.store().store.referral_program
    if program is not None:
        on: bool = program.enabled
        discount: int = program.discount_pct
        reward: int = program.reward_pct
        smallest: int = program.min_order_stars
        in_cart: bool = program.rewards_at_checkout
        cap: int = program.reward_cap_stars
        paused: bool = program.paused
        print(on, discount, reward, smallest, in_cart, cap, paused)

    try:
        changed: WriteResult[models.ReferralProgram] = shop.referral_program.update(
            enabled=True,
            discount_pct=10,
            reward_pct=0,
            min_order_stars=250,
            rewards_at_checkout=False,
            idempotency_key="referral-program-0001",
        )
    except StoreSuspendedError as exc:  # 423: giving more away waits until the store is back
        print(exc.code)
        return
    if isinstance(changed, PendingApproval):  # gives more away: the owner's Approve
        approval: models.Approval = changed.wait(timeout=900, poll=2)
        print(approval.status)
    elif isinstance(changed, Completed):  # gives less: applied
        now: models.ReferralProgram = changed.result
        print(now.discount_pct)

    saved: int = shop.orders.get(100).referral_discount_stars
    print(saved)


async def async_surface(shop: AsyncShop) -> None:
    changed: WriteResult[models.ReferralProgram] = await shop.referral_program.update(reward_pct=20)
    if isinstance(changed, AsyncPendingApproval):
        approval: models.Approval = await changed.wait()
        print(approval.status)
    off: WriteResult[models.ReferralProgram] = await shop.referral_program.update(enabled=False)
    print(off.noop, (await shop.store()).store.referral_program)
