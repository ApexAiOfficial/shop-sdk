"""Export orders from the last N days (at most 92) to CSV.

Needs a token with orders:read; buyer ids are filled in only with customers:read.
``free`` marks a free item a buyer claimed, which is no sale; an order paid outside
Telegram has its number in ``outside_order_id``. Both have 0 in ``total_stars``.

    python examples/orders_to_csv.py --days 30 --status paid > orders.csv
    python examples/orders_to_csv.py --days 7 --output week.csv

With --output the file appears only once every order was read, so an export that
breaks off leaves the file of the last one as it was.
"""

from __future__ import annotations

import argparse
import csv
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import TextIO

from apexai_shop import Shop

COLUMNS = [
    "id",
    "status",
    "total_stars",
    "created_at",
    "paid_at",
    "buyer_tg_user_id",
    "free",
    "outside_order_id",
]


def export(out: TextIO, *, status: str, since: datetime, until: datetime) -> int:
    writer = csv.writer(out)
    writer.writerow(COLUMNS)
    count = 0
    with Shop() as shop:
        for order in shop.orders.iter(status=status, since=since, until=until):
            writer.writerow(
                [
                    order.id,
                    order.status,
                    order.total_stars,
                    order.created_at.isoformat(),
                    order.paid_at.isoformat() if order.paid_at else "",
                    order.buyer_tg_user_id if order.buyer_tg_user_id is not None else "",
                    "yes" if order.free else "no",
                    order.outside_order_id or "",
                ]
            )
            count += 1
    return count


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--days", type=int, default=30, help="how far back to go (1-92)")
    parser.add_argument(
        "--status",
        default="all",
        help="all, paid, refunded, processing or pending",
    )
    parser.add_argument("--output", type=Path, help="file to write (default: standard output)")
    args = parser.parse_args()
    if not 1 <= args.days <= 92:
        parser.error("--days must be between 1 and 92")

    until = datetime.now(timezone.utc)
    since = until - timedelta(days=args.days)

    if args.output is None:
        count = export(sys.stdout, status=args.status, since=since, until=until)
    else:
        # Written beside the target, so that putting it in place at the end is one step.
        part = args.output.with_name(args.output.name + ".part")
        try:
            with open(part, "w", newline="", encoding="utf-8") as out:
                count = export(out, status=args.status, since=since, until=until)
            part.replace(args.output)
        finally:
            part.unlink(missing_ok=True)
    print(f"{count} order(s) exported.", file=sys.stderr)


if __name__ == "__main__":
    main()
