"""Static surface checks for the 0.13.0 customer operations. Never run."""

from datetime import datetime
from typing import List, Optional

from apexai_shop import (
    AsyncConfirmationRequired,
    AsyncPendingApproval,
    AsyncShop,
    Completed,
    ConfirmationRequired,
    PendingApproval,
    Shop,
    WriteResult,
    models,
)


def sync_surface(shop: Shop) -> None:
    customer: models.CustomerDetail = shop.customers.get(1)
    tags: List[str] = customer.tags
    since: Optional[datetime] = customer.blocked_at
    for note in customer.notes:
        text: str = note.body
        author: str = note.author
        print(text, author, note.created_at)
    page: models.CustomerPage = shop.customers.list("vip", cursor=None)
    for row in shop.customers.iter(page.tag):
        blocked: bool = row.blocked
        print(row.tg_user_id, blocked)
    tagged: WriteResult[models.CustomerTags] = shop.customers.tag(1, "vip", idempotency_key="tag-customer-0001")
    if isinstance(tagged, ConfirmationRequired):
        print(tagged.confirm(), shop.customers.tag(1, "vip", confirmation=tagged.confirmation))
    removed: WriteResult[models.CustomerTags] = shop.customers.untag(1, "vip")
    noted: WriteResult[models.CustomerNoteAdded] = shop.customers.add_note(1, "Asked for an invoice.")
    if isinstance(noted, Completed):
        note_id: int = noted.result.note_id
        print(note_id)
    block: WriteResult[models.CustomerBlocked] = shop.customers.block(1, end_access=True)
    if isinstance(block, PendingApproval):
        print(block.wait(timeout=900, poll=2).status)
    unblock: WriteResult[models.CustomerUnblocked] = shop.customers.unblock(1)
    print(tags, since, removed.noop, unblock.noop)


async def async_surface(shop: AsyncShop) -> None:
    customer: models.CustomerDetail = await shop.customers.get(1)
    page: models.CustomerPage = await shop.customers.list("vip")
    async for row in shop.customers.iter("vip"):
        print(row.tags)
    noted: WriteResult[models.CustomerNoteAdded] = await shop.customers.add_note(1, "Asked for an invoice.")
    if isinstance(noted, AsyncConfirmationRequired):
        done: WriteResult[models.CustomerNoteAdded] = await noted.confirm()
        print(done.result)
    block: WriteResult[models.CustomerBlocked] = await shop.customers.block(1)
    if isinstance(block, AsyncPendingApproval):
        approval: models.Approval = await block.wait()
        print(approval.status)
    print(customer.notes_total, page.total, (await shop.customers.unblock(1)).noop)
