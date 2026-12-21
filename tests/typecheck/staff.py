"""Static surface checks for the 0.8.0 staff list. Never run."""

from datetime import datetime
from typing import List, Optional

from apexai_shop import AsyncShop, NotFoundError, PermissionDeniedError, Shop, models


def sync_surface(shop: Shop) -> None:
    try:
        staff: models.StaffList = shop.staff.list()
    except PermissionDeniedError as exc:  # a token minted before Shop Bot 0.15.0: no staff:read
        code: str = exc.code
        print(code)
        return
    except NotFoundError:  # a store without the staff list
        return
    rows: List[models.StaffEntry] = staff.data
    untrusted: List[str] = staff.untrusted_fields
    for row in rows:
        staff_id: int = row.id
        role: str = row.role
        name: Optional[str] = row.name
        added: datetime = row.added_at
        print(staff_id, role, name, added, untrusted)


async def async_surface(shop: AsyncShop) -> None:
    staff: models.StaffList = await shop.staff.list()
    first: Optional[models.StaffEntry] = staff.data[0] if staff.data else None
    print(first)
