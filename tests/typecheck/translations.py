"""Static surface checks for the 0.12.0 item translations. Never run."""

from datetime import datetime
from typing import List, Optional

from apexai_shop import (
    AsyncPendingApproval,
    AsyncShop,
    Completed,
    ConflictError,
    PendingApproval,
    Shop,
    WriteResult,
    models,
)


def sync_surface(shop: Shop) -> None:
    item: models.ItemDetail = shop.items.get(10)
    texts: List[models.ItemTranslation] = item.translations
    for text in texts:
        lang: str = text.lang
        title: Optional[str] = text.title
        description: Optional[str] = text.description
        stale: bool = text.out_of_date
        saved_at: datetime = text.updated_at
        print(lang, title, description, stale, saved_at)

    try:
        saved: WriteResult[models.ItemDetail] = shop.items.set_translation(
            item.id, "es", title="Guía", description=None, version=item.version, idempotency_key="translate-es-00001"
        )
    except ConflictError as exc:  # the original changed since it was read
        print(exc.current)
        return
    if isinstance(saved, PendingApproval):  # a link or contact details
        reasons: List[str] = saved.approval.reasons
        print(reasons, saved.wait(timeout=900, poll=2).status)
    elif isinstance(saved, Completed):
        after: models.ItemDetail = saved.result
        print(after.translations)
    removed: WriteResult[models.ItemDetail] = shop.items.set_translation(item.id, "es", remove=True)
    print(removed.noop)


async def async_surface(shop: AsyncShop) -> None:
    item: models.ItemDetail = await shop.items.get(10)
    saved: WriteResult[models.ItemDetail] = await shop.items.set_translation(
        item.id, "de", title="Leitfaden", version=item.version
    )
    if isinstance(saved, AsyncPendingApproval):
        approval: models.Approval = await saved.wait()
        print(approval.status)
    removed: WriteResult[models.ItemDetail] = await shop.items.set_translation(item.id, "de", remove=True)
    print(removed.noop)
