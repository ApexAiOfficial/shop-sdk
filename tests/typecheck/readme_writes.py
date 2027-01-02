"""The README's "Changing the store" examples, unchanged, for the type checker.

CI runs ``mypy --strict`` on this file; ``tests/test_readme.py`` checks that every
Python block of that README section appears here verbatim. Never imported or run.
"""

# --- the write example -------------------------------------------------------

from apexai_shop import Completed, ConfirmationRequired, Shop

with Shop() as shop:
    created = shop.categories.create("Guides")
    if not isinstance(created, Completed):
        raise SystemExit(f"Not created yet: {created.next}")
    guides = created.result
    shop.categories.update(guides.id, title="Handbooks")
    shop.categories.move(guides.id, 0)               # first in the list

    preview = shop.categories.delete(guides.id)      # two steps: preview first
    if isinstance(preview, ConfirmationRequired):
        print(preview.effect.summary)                # show the user what will happen
        if input("Delete? [y/N] ") == "y":
            done = preview.confirm()                 # the same call, plus the confirmation
            if isinstance(done, Completed):
                print("deleted", done.result.category_id)

# --- the async example -------------------------------------------------------

from apexai_shop import AsyncConfirmationRequired, AsyncShop, Completed


async def delete_category(category_id: int) -> None:
    async with AsyncShop() as shop:
        preview = await shop.categories.delete(category_id)
        if isinstance(preview, AsyncConfirmationRequired):
            print(preview.effect.summary)            # show the user what will happen
            if input("Delete? [y/N] ") == "y":
                done = await preview.confirm()
                if isinstance(done, Completed):
                    print("deleted", done.result.category_id)

# --- several prices in one write ----------------------------------------------

from apexai_shop import Completed, ConfirmationRequired, PendingApproval, Shop
from apexai_shop.models import RepriceChange

new_prices = {42: 250, 43: 400}                      # item id: Stars

with Shop() as shop:
    changes = []
    for item_id, stars in new_prices.items():
        item = shop.items.get(item_id)
        changes.append(RepriceChange(item_id=item.id, version=item.version, price_stars=stars))

    answer = shop.items.reprice(changes)
    if isinstance(answer, ConfirmationRequired):     # nothing changed yet
        print(answer.effect.summary)                 # how many go up and how many down
        for change in answer.effect.details["changes"]:
            print(change["item_id"], change["before"], "->", change["after"], "Stars")
        if input("Change these prices? [y/N] ") == "y":
            answer = answer.confirm()
    if isinstance(answer, PendingApproval):          # a deep cut: the owner's Approve
        print("waiting for the owner:", answer.approval.reasons)
    elif isinstance(answer, Completed):
        for changed in answer.result.items:
            print(changed.item_id, "now costs", changed.price_stars, "Stars")

# --- your own key and retrying after a lost answer ---------------------------

shop = Shop()

shop.categories.create("Guides", idempotency_key="import-2026-11-02-guides")

from apexai_shop import ConnectionError, ServerError

try:
    created = shop.categories.create("Guides")
except (ConnectionError, ServerError) as exc:
    created = shop.categories.create("Guides", idempotency_key=exc.idempotency_key)

# --- owner approval waits ---------------------------------------------------

from apexai_shop import AsyncPendingApproval, PendingApproval, models


def wait_for_approval(pending: PendingApproval[object]) -> models.Approval:
    return pending.wait(timeout=900, poll=2)


async def wait_for_approval_async(pending: AsyncPendingApproval[object]) -> models.Approval:
    return await pending.wait(timeout=900, poll=2)

# --- sales and quantity discounts --------------------------------------------

from datetime import datetime, timedelta, timezone

from apexai_shop import Completed, PendingApproval, Shop, models

with Shop() as shop:
    ends = datetime.now(timezone.utc) + timedelta(days=3)
    sale = shop.offers.create("Spring sale", 20, "cat:4", ends, units_cap=100)
    if isinstance(sale, PendingApproval):            # deep: waits for the owner's Approve
        print("waiting for the owner:", sale.approval.reasons)
    elif isinstance(sale, Completed):
        print("on sale until", sale.result.ends_at)

    shop.items.set_qty_tiers(42, [models.QtyTierIn(min_qty=3, percent_off=10)])
    for offer in shop.offers.iter():                 # live and upcoming
        print(offer.id, offer.status, offer.units_sold, offer.discount_stars)

# --- free items and back-in-stock alerts -------------------------------------

from apexai_shop import BadRequestError, Completed, Shop

with Shop() as shop:
    try:
        made = shop.items.create(4, "Starter guide", 0, free_requires_news=True)
    except BadRequestError as exc:                   # not_free: this item cannot be free
        print(exc.code, exc.message)
    else:
        if isinstance(made, Completed):              # hidden until it can deliver and is published
            print("free:", made.result.free)

    count = shop.stock.alerts(42)
    print(count.waiting, "waiting;", "out of stock" if count.out_of_stock else "in stock")

# --- loyalty points ----------------------------------------------------------

from apexai_shop import Completed, PendingApproval, Shop, StoreSuspendedError

with Shop() as shop:
    print(shop.store().store.loyalty)                # None on a store before 0.18.0
    try:
        change = shop.loyalty.update(enabled=True, rate=5, max_order_pct=20, hold_days=14)
    except StoreSuspendedError as exc:               # 423: more generous terms wait for the store
        print(exc.code, exc.message)
    else:
        if isinstance(change, PendingApproval):      # more generous: the owner's Approve
            print("waiting for the owner:", change.approval.reasons)
        elif isinstance(change, Completed):          # less generous, or while off: applied
            print("rate now", change.result.rate)

    spent = shop.orders.get(100).loyalty_points      # Stars the order took off with points

# --- product texts in more languages -----------------------------------------

from apexai_shop import Completed, ConflictError, PendingApproval, Shop

with Shop() as shop:
    item = shop.items.get(42)                        # the original, and its version
    try:
        saved = shop.items.set_translation(
            item.id,
            "es",
            title="Guía de acuarela",                # your translation of item.title
            description="Una guía de 40 páginas.",   # and of item.description
            version=item.version,
        )
    except ConflictError as exc:                     # 409: the original changed since you read it
        print("changed meanwhile, now:", (exc.current or {}).get("title"))
    else:
        if isinstance(saved, PendingApproval):       # a link or contact details: the owner's Approve
            print("waiting for the owner:", saved.approval.reasons)
        elif isinstance(saved, Completed):
            print("saved:", [text.lang for text in saved.result.translations])

    for text in shop.items.get(42).translations:
        if text.out_of_date:                         # the original changed after this text
            print("translate again:", text.lang)

    shop.items.set_translation(42, "de", remove=True)  # buyers see the original again

# --- customers: tags, notes and blocks ------------------------------------------

from apexai_shop import Completed, ConfirmationRequired, PendingApproval, Shop

with Shop() as shop:
    customer = shop.customers.get(5000000001)        # needs customers:read
    print(customer.tags, customer.notes_total, customer.blocked)

    tag_preview = shop.customers.tag(customer.tg_user_id, "vip")
    if isinstance(tag_preview, ConfirmationRequired):  # nothing changed yet
        print(tag_preview.effect.summary)
        if input("Tag them? [y/N] ") == "y":
            tagged = tag_preview.confirm()
            if isinstance(tagged, Completed):
                print("tags now:", tagged.result.tags)

    for row in shop.customers.iter("vip"):
        print(row.tg_user_id, row.blocked)

    block = shop.customers.block(customer.tg_user_id)
    if isinstance(block, PendingApproval):           # the owner decides in Telegram
        print("not blocked yet:", block.effect.summary if block.effect else "")

# --- the referral program -------------------------------------------------------

from apexai_shop import Completed, PendingApproval, Shop, StoreSuspendedError

with Shop() as shop:
    program = shop.store().store.referral_program    # None on a store before revision 2027-01-05
    if program is not None and not program.paused:   # paused: by the operator, nothing applies now
        print(program.enabled, program.discount_pct, program.reward_pct, program.min_order_stars)
        try:
            change = shop.referral_program.update(enabled=True, discount_pct=10, reward_pct=15)
        except StoreSuspendedError as exc:           # 423: giving more away waits for the store
            print(exc.code, exc.message)
        else:
            if isinstance(change, PendingApproval):  # gives more away: the owner's Approve
                print("waiting for the owner:", change.approval.reasons)
            elif isinstance(change, Completed):      # gives less, or as it was: applied
                print("discount now", change.result.discount_pct, change.noop)

    # The Stars a first order by link got off; reading an order needs orders:read.
    first_order_off = shop.orders.get(100).referral_discount_stars

# --- how the owner hears of sales -----------------------------------------------

from apexai_shop import Completed, PendingApproval, Shop

with Shop() as shop:
    print(shop.store().store.sale_messages)          # None on a store before revision 2026-12-31
    changed = shop.sale_messages.update("off")
    if isinstance(changed, PendingApproval):         # "off": the owner's Approve
        print("waiting for the owner:", changed.approval.reasons)
    elif isinstance(changed, Completed):             # "each", "daily", or the setting it has
        print(changed.result.sale_messages, changed.noop)


# --- reviews: answer one, hide one only for a rule -------------------------------

from apexai_shop import Completed, ConfirmationRequired, Shop

with Shop() as shop:
    for review in shop.reviews.iter(status="public", item_id=10):
        print(review.review_id, review.rating, "refunded" if review.order_refunded else "")

    reply = shop.reviews.respond(300, "Thank you. Version 2 fixes that: download it again.")
    if isinstance(reply, ConfirmationRequired):      # nothing changed yet
        print(reply.effect.summary)
        if input("Answer publicly? [y/N] ") == "y":
            answered = reply.confirm()
            if isinstance(answered, Completed):
                print("characters:", answered.result.characters)

    hide = shop.reviews.withhold(301, "hide", reason="private_details")
    if isinstance(hide, ConfirmationRequired):
        print(hide.effect.summary)                   # the rating before and after
        if input("Hide it? [y/N] ") == "y":
            hide.confirm()
