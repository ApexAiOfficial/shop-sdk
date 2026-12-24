"""Import licence keys from a UTF-8 file without displaying key text.

Needs a token with inventory:write, and an item that sells keys already: the first
import turns key delivery on for good and is the store owner's alone, as are keys that
hold a link, an @mention, an email or a phone number.

    python examples/import_keys.py 42 licence-keys.txt
    python examples/import_keys.py 42 licence-keys.txt --enable-key-delivery   # an older store only
"""

from __future__ import annotations

import argparse

from apexai_shop import ConfirmKeyDeliveryError, OwnerImportError, Shop


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("item_id", type=int, help="item that will receive the keys")
    parser.add_argument("path", help="UTF-8 file containing one key per line")
    parser.add_argument(
        "--enable-key-delivery",
        action="store_true",
        help="for a store not yet updated: the owner agrees that the first keys turn key delivery "
        "on for good (a current store ignores this and leaves the first import to the owner)",
    )
    args = parser.parse_args()

    try:
        with Shop() as shop:
            summary = shop.stock.import_keys(
                args.item_id,
                path=args.path,
                enable_key_delivery=args.enable_key_delivery,
            )
    except OwnerImportError as exc:
        committed = exc.batches_committed or 0
        print(f"Import stopped after {committed} completed batch(es): {exc.message}")
        print(
            f"The store owner stocks these keys: with /addkeys {args.item_id} in the private chat "
            "with the store's bot, or in the admin app under the item's licence keys."
        )
        return 1
    except ConfirmKeyDeliveryError as exc:
        committed = exc.batches_committed or 0
        print(f"Import stopped after {committed} completed batch(es).")
        print("Key delivery is not enabled for this item.")
        print("After the owner agrees, rerun with --enable-key-delivery.")
        return 1

    for batch in summary.batches:
        print(
            f"Batch {batch.batch}: {batch.keys} read, {batch.added} added, "
            f"{batch.duplicates} duplicates, {batch.too_long} too long, "
            f"{batch.available} available"
        )
    print(
        f"Total: {summary.total_added} added, "
        f"{summary.total_duplicates} duplicates, {summary.total_too_long} too long; "
        f"{summary.available} available"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
