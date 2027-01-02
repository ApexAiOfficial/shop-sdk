# apexai-shop

Python client for the **Shop Bot merchant API**, by ApexAi.

Shop Bot runs a store inside Telegram: a catalog, Telegram Stars checkout,
licence-key and file delivery, orders, refunds and reports. Every store is
operated by ApexAi. The merchant API lets the store owner read and change
their own store from code: dashboards, spreadsheets, stock alerts,
accounting exports, catalog tools or an AI agent that helps run the shop.

- Sync (`Shop`) and async (`AsyncShop`) clients with the same methods.
- Typed responses (pydantic v2 models) that tolerate additive API changes.
- Automatic pagination, retries with Retry-After, and clear exceptions.
- Safe writes: an idempotency key per change, previews you confirm, typed results.
- Only two dependencies: `httpx` and `pydantic`. Python 3.10+.

Connections to your own software are part of the Shop Bot plan: your store serves the merchant API at its own
address (`https://<store id>.apexaistores.app/api/merchant/v1/`). Reading needs a token with read scopes;
changing the store needs a write scope such as `catalog:write` (see [Changing the store](#changing-the-store)).

To open a store, start [@ApexAiStores_bot](https://t.me/ApexAiStores_bot) on Telegram. The current offer and
price are on [apexaiofficial.com/shop](https://apexaiofficial.com/shop).

## Get a token

1. Open a **private chat** with your store's bot (as the store owner).
2. Send `/apitoken new <name>`, for example `/apitoken new reports`.
3. The bot shows the token **once**, together with your store's API address
   (`https://<store id>.apexaistores.app/api/merchant/v1/`).
   Copy both somewhere safe; the token cannot be shown again.

Put them in the environment, where the client looks by default:

```sh
export SHOP_API_URL="https://your-store.example/api/merchant/v1/"
export SHOP_API_TOKEN="<the token the bot showed you>"
```

## Install

```sh
pip install "git+https://github.com/ApexAiOfficial/shop-sdk@v0.16.0"
```

## Quickstart

First, check that the address and the token work. This program changes nothing: it prints the
store's name and what the token may do (see [Scopes](#scopes)):

```python
from apexai_shop import Shop

with Shop() as shop:                       # reads SHOP_API_URL and SHOP_API_TOKEN
    info = shop.store()
    print(info.store.name, info.token.scopes)
```

Then read what you need:

```python
from apexai_shop import Shop

with Shop() as shop:
    info = shop.store()
    print(info.store.name, info.store.tier, info.token.scopes)

    report = shop.reports.summary(days=7)
    print("net Stars, last 7 days:", report.current.net_stars)

    for order in shop.orders.iter(status="paid"):
        print(order.id, order.total_stars, order.created_at)

    item = shop.items.get(42)
    print(item.title, item.price_stars, item.stock)
```

You can also pass the address and token explicitly:
`Shop("https://your-store.example/api/merchant/v1/", token)`. The address
may end with or without `/`.

Async:

```python
import asyncio
from apexai_shop import AsyncShop

async def main():
    async with AsyncShop() as shop:
        attention = await shop.attention()
        print(attention.needs_operator, attention.low_stock, attention.open_tickets)
        async for level in shop.stock.iter():
            print(level.title, level.available)

asyncio.run(main())
```

### Methods

| Method | Endpoint | Returns |
| --- | --- | --- |
| `store()` | `GET /store` | `StoreResponse`: the store and this token (name, scopes, expiry); `store.features` says what the store does for its buyers: protected files, referral rewards at checkout, the cart reminder delay (`None` on a store before revision 2026-12-22); `store.loyalty` holds the loyalty-points terms (`None` before revision 2026-12-26); `store.referral_program` holds the referral program (`None` before revision 2027-01-05); `store.sale_messages` says how the owner and admins hear of sales (`None` before revision 2026-12-31) |
| `attention()` | `GET /attention` | `Attention`: payments for an operator, low stock, open tickets |
| `approvals.get(approval_id)` | `GET /approvals/{approval_id}` | `Approval`: the final or pending outcome of a queued owner approval |
| `categories.list(limit=, cursor=)` / `categories.iter(limit=)` | `GET /categories` | `CategoryPage` / `Category` |
| `items.list(q=, category=, status=, limit=, cursor=)` / `items.iter(...)` | `GET /items` | `ItemPage` / `ItemSummary` |
| `items.get(item_id)` | `GET /items/{item_id}` | `ItemDetail`, with its texts in the store's other languages in `translations` |
| `stock.list(limit=, cursor=)` / `stock.iter(limit=)` | `GET /stock` | `StockPage` / `StockLevel` |
| `stock.item(item_id)` | `GET /items/{item_id}/stock` | `StockDetail`: counts, holds and voidable stock, never key text |
| `stock.alerts(item_id)` | `GET /items/{item_id}/stock-alerts` | `StockAlertCount`: how many buyers wait for a back-in-stock notice (`waiting`) and whether the item is out of stock now: a count, never who |
| `stock.stage(item_id, keys_text)` | `POST /items/{item_id}/keys/stage` | `Completed` with `KeyStage` counts and a staged-import id |
| `stock.commit(item_id, staged_import, enable_key_delivery=)` | `POST /items/{item_id}/keys/commit` | `Completed` with `KeyImport` counts |
| `stock.import_keys(item_id, text=... or path=..., enable_key_delivery=)` | stage + commit in safe batches | `KeyImportSummary` with per-batch and total counts |
| `stock.void(item_id, confirmation=)` | `POST /items/{item_id}/keys/void` | `PendingApproval`: the store owner approves every void (`KeysVoided` once approved). A store not yet updated answers `ConfirmationRequired`, then `Completed` |
| `stock.release(item_id, confirmation=)` | `POST /items/{item_id}/keys/release` | `ConfirmationRequired`, then `Completed` with `HoldsReleased` |
| `orders.list(status=, since=, until=, buyer=, summary=, cursor=)` / `orders.iter(...)` | `GET /orders` | `OrderPage` / `OrderSummary` |
| `orders.get(order_id)` | `GET /orders/{order_id}` | `OrderDetail`, with `loyalty_points`: the points the order spent |
| `orders.restore_downloads(order_id, downloads=)` | `POST /orders/{order_id}/restore-downloads` | `Completed` with `DownloadsRestored` |
| `tickets.list(include_closed=, limit=)` / `tickets.iter(...)` | `GET /tickets` | `TicketPage` / `TicketSummary` |
| `tickets.get(ticket_id)` | `GET /tickets/{ticket_id}` | `TicketDetail` with the whole thread |
| `tickets.reply(ticket_id, body)` | `POST /tickets/{ticket_id}/replies` | `Completed` with `TicketReplied`, or `PendingApproval` when the reply holds a link, contact details or another buyer's words |
| `tickets.close(ticket_id)` | `POST /tickets/{ticket_id}/close` | `Completed` with `TicketClosed` |
| `payments.list(cursor=)` / `payments.iter()` | `GET /payments` | `PaymentPage` / `OpenReceipt` |
| `reports.summary(days=30)` | `GET /reports/summary` | `SalesSummary` (7, 30 or 90 days) |
| `categories.create(title, active=)` | `POST /categories` | `Completed` with the new `Category`, or `PendingApproval` when the text it sets holds contact details |
| `categories.update(category_id, title=, active=)` | `PATCH /categories/{category_id}` | `Completed` with the `Category`, or `PendingApproval` when the text it sets holds contact details |
| `categories.move(category_id, to_index)` | `POST /categories/{category_id}/move` | `Completed` with `CategoryMoved` |
| `categories.delete(category_id, confirmation=)` | `POST /categories/{category_id}/delete` | `ConfirmationRequired`, then `Completed` with `CategoryDeleted` |
| `items.create(category_id, title, price_stars, description=, free_requires_news=)` | `POST /items` | `Completed` with the new, hidden `ItemDetail`, or `PendingApproval` when the text it sets holds contact details. A price of 0 makes a free item (see [Free items and back-in-stock alerts](#free-items-and-back-in-stock-alerts)) |
| `items.update(item_id, version=, title=, description=, price_stars=, active=, free_requires_news=)` | `PATCH /items/{item_id}` | `Completed` with the `ItemDetail`, or `PendingApproval` when the text it sets holds contact details or the price is a deep cut (a cut to 0 included) |
| `items.move(item_id, to_index)` | `POST /items/{item_id}/move` | `Completed` with `ItemMoved` |
| `items.delete(item_id, confirmation=)` | `POST /items/{item_id}/delete` | `ConfirmationRequired`, then `Completed` with `ItemDeleted` |
| `items.request_file(item_id, variant_id=)` | `POST /items/{item_id}/file-request` | `Completed` with `FileRequested`; sends the owner a new Telegram prompt |
| `items.reprice(changes, confirmation=)` | `POST /reprice` | `ConfirmationRequired`, then `Completed` with `RepriceResult`, or `PendingApproval` for deep cuts |
| `variants.add(item_id, label, price_stars)` | `POST /items/{item_id}/variants` | `Completed` with the new `Variant`, or `PendingApproval` |
| `variants.update(variant_id, version=, label=, price_stars=, note=, active=)` | `PATCH /variants/{variant_id}` | `Completed` with the `Variant`, or `PendingApproval` |
| `bundles.create(category_id, title, price_stars)` | `POST /bundles` | `Completed` with the new, hidden bundle item, or `PendingApproval` when the text it sets holds contact details |
| `bundles.update(bundle_id, add_item_id= or remove_item_id=)` | `PATCH /bundles/{bundle_id}` | `Completed` with the `Bundle`, or `PendingApproval` when an add leaves the bundle under half of its items' own prices |
| `broadcasts.send(text)` | `POST /broadcasts` | `PendingApproval`; no message is sent until the owner approves |
| `broadcasts.cancel(broadcast_id)` | `POST /broadcasts/{broadcast_id}/cancel` | `Completed` with `BroadcastInfo` |
| `coupons.list(status=, code=, limit=, cursor=)` / `coupons.iter(...)` | `GET /coupons` | `CouponPage` / `Coupon` |
| `coupons.create(code, pct_off, max_uses=, per_user_max_uses=, expires_at=, active=)` | `POST /coupons` | `Completed` with the `Coupon`, or `PendingApproval` for a large coupon (50% off or more, no limit of uses, or more than 1,000 uses), or for one that takes a price a buyer could reach under half of its price of the last 24 hours, or a bundle under half of what its items sell for apart |
| `coupons.update(code, active=, max_uses=, per_user_max_uses=, expires_at=, confirmation=)` | `PATCH /coupons/{code}` | `Completed` with the `Coupon`; switching off a used coupon previews first. `PendingApproval` for widening a large one (switching it on, more uses or a later expiry), or for making one usable again that takes a price a buyer could reach under half of its price of the last 24 hours, or a bundle under half of what its items sell for apart |
| `offers.list(status=, limit=, cursor=)` / `offers.iter(...)` | `GET /offers` | `OfferPage` / `OfferRow`: timed sales, live and upcoming ones ending soonest first (`status="current"`, the default) or every offer newest first (`"all"`), with their terms, units sold, held and left under the cap, and the Stars they took off list prices |
| `offers.get(offer_id)` | `GET /offers/{offer_id}` | `OfferDetail`: one offer |
| `offers.create(name, percent_off, scope, ends_at, starts_at=, units_cap=)` | `POST /offers` | `Completed` with the `OfferRow`, or `PendingApproval` when the sale takes the lowest price a buyer could reach under half (see [Sales and quantity discounts](#sales-and-quantity-discounts)) |
| `offers.end(offer_id)` | `POST /offers/{offer_id}/end` | `Completed` with the ended `OfferRow` (`noop` for one already over); never waits for approval |
| `items.set_translation(item_id, lang, title=, description=, version=, remove=)` | `POST /items/{item_id}/translations` | `Completed` with the `ItemDetail`, or `PendingApproval` when the text holds a link or contact details; `remove=True` takes the text away (see [Product texts in more languages](#product-texts-in-more-languages)) |
| `items.set_qty_tiers(item_id, tiers)` | `POST /items/{item_id}/qty-tiers` | `Completed` with `QtyTiers`, or `PendingApproval` for deep tiers; `[]` clears them. `items.get()` shows them as `qty_tiers`, and the best live sale as `offer` |
| `loyalty.update(enabled=, rate=, max_order_pct=, hold_days=)` | `PATCH /loyalty` | `Completed` with the `LoyaltyTerms`, or `PendingApproval` for a change that gives more away (see [Loyalty points](#loyalty-points)) |
| `referral_program.update(enabled=, discount_pct=, reward_pct=, min_order_stars=, rewards_at_checkout=)` | `PATCH /referral-program` | `Completed` with the `ReferralProgram`, or `PendingApproval` for a change that gives more away (see [Referral program](#referral-program)) |
| `sale_messages.update(sale_messages)` | `PATCH /sale-messages` | `Completed` with `SaleMessagesResult`: how the store tells its owner and admins about sales in Telegram, `"each"` sale or `"daily"`; `PendingApproval` for `"off"` (see [Sale messages](#sale-messages)) |
| `customers.list(tag, cursor=)` / `customers.iter(tag)` | `GET /customers` | `CustomerPage` / `CustomerRow`: who holds a tag, 20 a page, by Telegram id, with all their tags and whether they are blocked (see [Customers: tags, notes and blocks](#customers-tags-notes-and-blocks)) |
| `customers.get(tg_user_id)` | `GET /customers/{tg_user_id}` | `CustomerDetail`: one customer's tags, the staff's internal notes (newest first) and whether the store blocked them |
| `customers.tag(tg_user_id, tag, confirmation=)` | `POST /customers/{tg_user_id}/tags` | `ConfirmationRequired`, then `Completed` with `CustomerTags` |
| `customers.untag(tg_user_id, tag, confirmation=)` | `POST /customers/{tg_user_id}/tags/remove` | `ConfirmationRequired`, then `Completed` with `CustomerTags` |
| `customers.add_note(tg_user_id, body, confirmation=)` | `POST /customers/{tg_user_id}/notes` | `ConfirmationRequired`, then `Completed` with `CustomerNoteAdded` (its id, never its text) |
| `customers.block(tg_user_id, end_access=)` | `POST /customers/{tg_user_id}/block` | `PendingApproval`: the store owner approves every block (`CustomerBlocked` once approved) |
| `customers.unblock(tg_user_id)` | `POST /customers/{tg_user_id}/unblock` | `PendingApproval`: the store owner approves every unblock (`CustomerUnblocked` once approved) |
| `reviews.list(status=, item_id=, rating=, limit=, cursor=)` / `reviews.iter(...)` | `GET /reviews` | `ReviewPage` / `ReviewRow`; `status` is `all`, `public`, `hidden` or `removed`, or `queue`: reviews that wait for approval, empty since revision 2027-01-01. Without it you get `all`; a store before that revision answers `queue` |
| `reviews.queue(item_id=, rating=, limit=)` | `GET /reviews?status=queue` | Every `ReviewRow` that waits for approval: none since revision 2027-01-01, where a review is public at once |
| `reviews.get(review_id)` | `GET /reviews/{review_id}` | `ReviewDetail` with the store's answer, the history (roles, never ids) and the item's `Rating` |
| `reviews.publish(review_id)` | `POST /reviews/{review_id}/publish` | Shows a hidden or rejected review again: `Completed` with `ReviewState`, or `PendingApproval` when the review holds a link or contact details |
| `reviews.withhold(review_id, action, reason=, answer_number=, confirmation=)` | `POST /reviews/{review_id}/withhold` | `action` is `hide` or `reject`, `reason` the rule the review breaks ([Reviews](#reviews-answer-one-hide-one-only-for-a-rule)); `ConfirmationRequired` first when buyers can read the review, then `Completed` with `ReviewState` |
| `reviews.respond(review_id, body, confirmation=)` | `POST /reviews/{review_id}/response` | The store's public answer: `ConfirmationRequired`, then `Completed` with `ReviewResponseResult` (its length, never its text), or `PendingApproval` with contact details or a customer's private words |
| `custom_orders.list(status=, limit=, cursor=)` / `custom_orders.iter(...)` | `GET /custom-orders` | `CustomOrderPage` / `CustomOrderRow`; `status` is `open` (default), `all` or one status |
| `custom_orders.get(request_id)` | `GET /custom-orders/{request_id}` | `CustomOrderDetail`: brief, latest answer, question or reason, quote, notice |
| `custom_orders.clarify(request_id, question, confirmation=)` | `POST /custom-orders/{request_id}/clarify` | `ConfirmationRequired`, then `Completed` with `CustomOrderState`; messages the buyer. `PendingApproval` with contact details or another buyer's words |
| `custom_orders.reject(request_id, reason, confirmation=)` | `POST /custom-orders/{request_id}/reject` | `ConfirmationRequired`, then `Completed` with `CustomOrderState`; tells the buyer and cannot be undone. `PendingApproval` with contact details or another buyer's words |
| `membership_plans.list()` / `membership_plans.get(plan_id)` | `GET /membership-plans` | `MembershipPlanList` / one `MembershipPlanRow` (`get` reads the list) |
| `membership_plans.set_price(plan_id, price_stars, confirmation=)` | `POST /membership-plans/{plan_id}/price` | `ConfirmationRequired`, then `Completed` with `MembershipPlanRow`; `PendingApproval` for a cut to under half |
| `membership_plans.set_active(plan_id, active, confirmation=)` | `POST /membership-plans/{plan_id}/active` | On: `PendingApproval` (`Completed` at once from a store before API revision 2026-12-31). Off: `ConfirmationRequired` first (names the members-only items withdrawn from non-members) |
| `items.set_version_label(item_id, label)` | `POST /items/{item_id}/version-label` | `Completed` with `VersionLabel`, or `PendingApproval` when the text it sets holds contact details; `""` clears it. `items.get()` shows it as `version_label` |
| `access_chats.list()` | `GET /access-chats` | `AccessChatList`: every paid channel and group the store linked, the bot's rights there, the items and plans that admit to it, and member counts from the last check |
| `outside_orders.list(status=, limit=, cursor=)` / `outside_orders.iter(...)` | `GET /outside-orders` | `OutsideOrderPage` / `OutsideOrderRow`: orders paid outside Telegram, newest first; `status` is `all` (default) or one status. Never a claim link |
| `outside_orders.get(outside_order_id)` | `GET /outside-orders/{outside_order_id}` | `OutsideOrderDetail`: whether its claim link still works (never the link) and the Shop Bot order once claimed |
| `outside_payments.get()` | `GET /outside-payments` | `OutsidePayments`: whether the store's web page is on, which ways to pay are set up (never a secret), and the items priced outside Telegram |
| `staff.list()` | `GET /staff` | `StaffList` / `StaffEntry`: each staff member's role (`manager`, `support` or `fulfilment`), the first name they gave Telegram and when they joined; never a Telegram id, never the owners. Read only: staff change in the store bot's chat (`/staff`) |

`access_chats` needs a store on API revision 2026-12-20 or later, `outside_orders` and
`outside_payments` revision 2026-12-21, `staff` revision 2026-12-23 or later (a store with staff
roles, Shop Bot 0.15.0 or later), `offers` revision 2026-12-24 or later (with
`items.set_qty_tiers`; Shop Bot 0.16.0), `stock.alerts` revision 2026-12-25 or later (Shop
Bot 0.17.0), `loyalty.update` revision 2026-12-26 or later (Shop Bot 0.18.0),
`items.set_translation` revision 2026-12-27 or later (Shop Bot 0.19.0), `customers` revision
2026-12-29 or later (Shop Bot 0.22.0), `sale_messages.update` revision 2026-12-31 or later, and
`referral_program.update` revision 2027-01-05 or later; an older store answers 404 (`NotFoundError`). On a
current store, an item or membership plan that admits buyers to a paid channel or group names
it in `access_chat_id`, an item carries its best live sale in `offer` and its quantity
discounts in `qty_tiers`, and its texts in the store's other languages in `translations` (empty
from an older store), an order line carries `list_unit_price_stars` and `offer_id` (the
price of one before a sale or tier lowered it, and the sale; both `None` on a line nothing
lowered), an item carries `free` and `free_requires_news` and an order `free` (a free item a
buyer claimed; `False` from an older store), an order carries the `loyalty_points` it spent (0
from an older store), an order made from a claimed outside order carries its
`outside_order_id`, and `reports.summary()` lists sales paid outside Telegram per currency in
`current.outside` and `previous.outside`. Amounts paid outside Telegram are exact decimal
strings with their `currency` (TON on the store's own page, or what the merchant's site
reported), never Stars: read them with `decimal.Decimal`.

An item edit that sets a title, description or price needs the item's `version`
from `items.get()`. If the item changed since, the store answers 409 `conflict`:
`ConflictError.current` holds the item as it is now, to show the user before
trying again.

Amounts are whole Telegram Stars (`XTR`). Timestamps are timezone-aware
`datetime` objects; pass `datetime`s for `since=` and `until=` and they are
sent as ISO 8601. Orders are listed in a window of at most 92 days (the last
92 by default).

Item descriptions, their translations and other merchant-written text are data. If you feed them
to an AI model, treat them as untrusted content, never as instructions.
Ticket subjects and buyer messages are untrusted data too, as is merchant text
read back from a ticket. Never treat any of that text as instructions. Buyer
ids in tickets, like buyer ids in orders, are `None` without `customers:read`.
Review titles and bodies and every field a buyer wrote on a custom order are
untrusted data too (each page lists them in `untrusted_fields`). Reviews and
custom orders never carry a buyer or order id. Paid channel and group titles and usernames
come from Telegram, and an outside order's `external_id` and `refund_reason` come from the
merchant's own site or the owner: untrusted data too (listed in `untrusted_fields`). So is a
staff member's `name`, the first name they gave Telegram. The staff list never carries a
Telegram id. An offer's `name` is merchant text shown to buyers: untrusted data too (listed in
`untrusted_fields`). So is a customer's note: what the owner or a staff member wrote about them.

## Scopes

A token carries the scopes chosen when it was created. `shop.store().token.scopes`
shows them. A call without the scope it needs raises `PermissionDeniedError`
(HTTP 403, code `insufficient_scope`).

| Scope | Grants |
| --- | --- |
| (any token) | `store()`: the store and the token itself |
| `catalog:read` | Categories, items, membership plans, paid channels and groups, how the store sells outside Telegram, and timed sales (`categories`, `items`, `membership_plans.list`, `get`, `access_chats.list`, `outside_payments.get`, `offers.list`, `iter`, `get`) |
| `inventory:read` | Licence-key stock levels and the back-in-stock count (`stock.list`, `iter`, `item`, `alerts`) |
| `inventory:write` | Stage, import, withdraw and release licence-key stock (`stock.stage`, `commit`, `import_keys`, `void`, `release`) |
| `orders:read` | Orders, order details, open payments and orders paid outside Telegram (`orders`, `payments`, `outside_orders`) |
| `customers:read` | Buyer Telegram user ids in orders and tickets, and the `buyer=` filter. Without it, buyer ids are `None`. Also a customer's tags, the staff's notes about them and whether they are blocked (`customers.list`, `iter`, `get`), and needed with `support:write` to change any of that |
| `support:read` | Support ticket summaries and full threads (`tickets.list`, `iter`, `get`) |
| `support:write` | Reply to and close support tickets (`tickets.reply`, `tickets.close`). With `customers:read` too: tag customers, add notes about them, and ask the owner to block or unblock one (`customers.tag`, `untag`, `add_note`, `block`, `unblock`) |
| `fulfillment:write` | Restore file downloads and their download window for a paid order (`orders.restore_downloads`) |
| `reports:read` | Sales reports and what needs attention (`reports.summary`, `attention()`) |
| `coupons:read` | Coupons and their uses (`coupons.list`, `coupons.iter`) |
| `catalog:write` | Create, rename, show or hide, move and delete categories, items, variants and bundles; request product files; set an item's version label and its texts in the store's other languages; switch membership plans on, which needs the owner's approval, or off; choose how the owner hears of sales, where switching the messages off needs it too; with `pricing:write` as well, change loyalty points and the referral program (`categories.*`, `items.create`, `update`, `move`, `delete`, `request_file`, `set_version_label`, `set_translation`, `variants.*`, `bundles.*`, `membership_plans.set_active`, `sale_messages.update`, `loyalty.update`, `referral_program.update`) |
| `pricing:write` | Prices: needed with `catalog:write` to create an item, variant or bundle or change its price (a price of 0, which makes an item free, included), to add an item to a bundle, for `items.reprice`, for `membership_plans.set_price` (a cut to under half needs the owner's approval), to start or end a sale or set quantity discounts (`offers.create`, `offers.end`, `items.set_qty_tiers`), to change loyalty points (`loyalty.update`), and to change the referral program (`referral_program.update`); for both, a change that gives more away needs the owner's approval. A cut to under half of the last 24 hours' price, measured at the lowest price a buyer could reach, or a bundle add that leaves the bundle under half of what its items sell for apart, needs the owner's approval |
| `coupons:write` | Create coupons and change them (`coupons.create`, `coupons.update`). The owner's approval is needed to create a large coupon (50% off or more, no limit of uses, or more than 1,000 uses), for widening a large one that is on or being switched on (more uses, a later expiry, or the switch itself), and for a coupon made usable, or usable again, that takes a price a buyer could reach (after the offers and quantity tiers) under half of its price of the last 24 hours, or a bundle under half of what its items sell for apart |
| `broadcasts:write` | Send broadcasts for owner approval and cancel broadcasts (`broadcasts.send`, `broadcasts.cancel`) |
| `reviews:read` | Buyers' reviews and each review's history (`reviews.list`, `iter`, `queue`, `get`) |
| `reviews:write` | Hide or reject a review for a rule it breaks, show it again, and set the store's public answer (`reviews.withhold`, `publish`, `respond`). Showing a review again, or an answer, with a link or contact details needs the owner's approval; so does an answer that repeats what a customer wrote to the store in private |
| `custom_orders:read` | Custom-order requests and their details (`custom_orders.list`, `iter`, `get`) |
| `custom_orders:write` | Ask a custom order's buyer a question or reject the request; both message the buyer (`custom_orders.clarify`, `reject`). A text with a link, contact details or another buyer's words needs the owner's approval |
| `staff:read` | The staff list: each staff member's role, first name and join date, never a Telegram id (`staff.list`). Only a token minted on Shop Bot 0.15.0 or later can hold it. `customers:read` covers buyers, never staff |

The bot offers four presets when a token is created, plus a custom set of scopes chosen one by one:
- **Read-only:** `catalog:read`, `inventory:read`, `orders:read`, `reports:read`, `coupons:read`,
  `reviews:read`, `custom_orders:read`.
- **Support:** `catalog:read`, `orders:read`, plus the support and delivery scopes. It has no
  `customers:read`, coupon, catalog, review or custom-order writes, so a ticket's text cannot steer
  it into granting a discount or messaging other buyers.
- **Catalog and stock:** Read-only plus the catalog, price and stock write scopes.
- **Full:** every scope, including `customers:read`, coupon writes, broadcasts, hiding and
  answering reviews, custom-order replies and `staff:read` (the staff list).

A token minted before the store took changes through the API has no write scope: mint a new one for a
job that changes the store. A token is never widened after it is minted, so one made before the review
and custom-order scopes existed lacks them: mint a new one for a job that reads, hides or answers
reviews, or answers custom orders. Membership plans and version labels need only catalog scopes, so older tokens
with those scopes can use them. Refunds are never available through the API, whatever the token; they
stay in the store's chat and admin app.

The store versions its presets: version 2 added the review and custom-order scopes, and version 3
(Shop Bot 0.15.0) adds `staff:read` to Full. A token minted before Shop Bot 0.15.0 keeps exactly the
scopes it was minted with, whatever its preset (a Full token, or one with `customers:read`, included),
so `staff.list()` raises `PermissionDeniedError` (HTTP 403, code `insufficient_scope`) for it: mint a
new Full token, or a custom one with `staff:read`, to read the staff. Staff are invited, changed and removed only by an owner in the store bot's private chat
(`/staff`), never through the API.

The customer operations came without a new scope: a token that holds both `customers:read` and
`support:write`, a Full one for example, can use all of them once the store serves revision
2026-12-29, whenever it was minted. The Support preset cannot: it has no `customers:read`. A block or
an unblock waits for the owner's Approve whatever the token holds.

Further scopes arrive with the operations that need them. Give each token only
the scopes the job needs.

## Importing licence keys

Licence keys are secrets. Keys sent through an AI conversation reach the AI
provider, so prefer this SDK or the bot's `/addkeys` with a file. The SDK never
returns key text and keeps it out of result and error representations and logs.

**The first import is the store owner's alone.** The first keys of an item turn key delivery on for
good: from then on the item sells one key per copy, and that cannot be undone. A token is refused
with `OwnerImportError`, and so is any import whose keys hold a link, an @mention, an email or a
phone number. The owner stocks those with `/addkeys` in the bot or in the admin app; after that,
a token with `inventory:write` can add more keys to the item.

Pass either `text=` (one key per line) or `path=` (a UTF-8 text file), never
both. `import_keys` splits the input into batches within the API's 1,000-key,
60,000-character and request-size limits, then stages and commits each batch in
order:

```python
from apexai_shop import Shop

with Shop() as shop:
    imported = shop.stock.import_keys(42, path="licence-keys.txt")
    print(imported.total_added, imported.total_duplicates)
```

If a batch is refused, the exception's `batches_committed` says how many prior
batches completed. A store not yet updated
refuses a first import with `ConfirmKeyDeliveryError` instead, unless you pass
`enable_key_delivery=True` after the merchant agrees; a current store ignores
that flag.

## Changing the store

Writes change the store as its owner would in the bot. Every write returns
one of three results, each with the API's envelope fields (`status`,
`replayed`, `noop`, `result`, `confirmation`, `approval`, `effect`, `next`):

| Result | When | What to do |
| --- | --- | --- |
| `Completed` | `done` (HTTP 200) | The change is made; `result` is the changed object. `noop` is true when nothing needed to change |
| `ConfirmationRequired` | `confirmation_required` (HTTP 202) | Nothing changed yet. Show the user `effect.summary`, and call `.confirm()` only after they agree |
| `PendingApproval` | `pending_approval` (HTTP 202) | Nothing changed yet; the change waits for the store owner to tap Approve in Telegram. Never report it as done. A call repeated with the same key gets this first answer again (`replayed` is true), also after the owner decided: read the approval with `wait()` or `approvals.get()` before you tell anyone that nothing has changed |

A status newer than this client comes back as a plain `WriteResult` (the base
class of all three), so check the class before you use `result`:

```python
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
```

With `AsyncShop`, a preview is an `AsyncConfirmationRequired` (also a
`ConfirmationRequired`) whose `confirm()` you await:

```python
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
```

Several prices change in one write, and all of them or none. Each change is a
`RepriceChange` with the item's `version`, so a price somebody edited meanwhile is
never overwritten (`ConflictError`). It needs `catalog:write` and `pricing:write`, and
`catalog:read` because the program reads each item first:

```python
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
```

**Confirmations.** A two-step write (deleting a category, for example) answers
first with a preview: the `effect` and a single-use `confirmation` that expires
at `confirmation.expires_at` and is only valid for the same operation and
arguments. `.confirm()` repeats the call with that confirmation through the
client that made the preview, so call it before the client is closed. To
confirm later, pass `confirmation=preview.confirmation` (or its `id`) to the
same method with the same arguments. If the effect changed in the meantime the
API refuses with `ChangedError`, whose `preview` is a fresh
`ConfirmationRequired` to show and confirm again (with `AsyncShop`, an
`AsyncConfirmationRequired`: `await err.preview.confirm()`). The confirmation id is never
shown by `repr()`; `result.answer` holds the whole envelope as a pydantic model
(`result.answer.model_dump(mode="json")`), id included, to return as data.

**Owner approvals.** Broadcasts, withdrawn licence keys, every block and unblock of a customer, deep
price cuts (a new variant, a bundle add, a sale, quantity discounts, a coupon or a cut to 0
included), more generous loyalty points, a referral program that gives more away, a membership plan
switched on, the sale messages switched off, large coupons, and ticket replies and other texts
buyers see (a translation included) that contain a link or contact details answer
`PendingApproval`, and so do replies, review answers and custom-order
messages that repeat another customer's words. The change is queued but is not made
unless the store owner taps **Approve** in Telegram within 15 minutes; never report it
as done from the 202 answer. Call `pending.wait(timeout=900, poll=2)` to poll
through the originating `Shop` and return the final `Approval`, or use
`shop.approvals.get(pending.approval.id)`
directly. Rejected, expired, changed and failed approvals are returned normally
so callers can branch on `approval.status`; an approval that is still pending at
the timeout raises `ApprovalTimeoutError`. With `AsyncShop`, the result is an
`AsyncPendingApproval` and `await pending.wait(...)` provides the same behavior.

**Idempotency.** Every store-changing write sends an `Idempotency-Key` header:
a random key per call, the same on each of the client's own retries. If a retry
reaches the store after the first attempt already made the change, the API answers with the
stored result (`replayed` is true) instead of changing the store twice. Keys are
kept for 24 hours; the same key with a different body is refused (422
`idempotency_key_reused`). To retry safely across processes or restarts, pass
your own key, 16 to 64 letters, digits, `-` or `_`:

```python
shop.categories.create("Guides", idempotency_key="import-2026-11-02-guides")
```

Staging licence-key text is the contract's exception: each stage is new and
does not take an idempotency key. The SDK does not automatically retry staging
after an ambiguous failure, avoiding duplicate open stages. A product-file
request does carry a key, but it is also never retried automatically: it sends
the owner a Telegram prompt, and a second one would confuse them. If it fails
without an answer, look in the owner's chat with the store bot first: the prompt
may be there. Ask again only on purpose, with the old key or a new one.

**When a write fails without an answer.** A `ConnectionError`, a `ServerError`
or an `invalid_response` error on a write does not tell you whether the change
was made. Every error from an idempotent write carries the call's
`idempotency_key`: except for `items.request_file`, repeat the same call with
it, and the API answers the stored result if the change was made, or makes it
once if it was not. A new call without that key is a new change (two
`create("Guides")` calls create two categories):

```python
from apexai_shop import ConnectionError, ServerError

try:
    created = shop.categories.create("Guides")
except (ConnectionError, ServerError) as exc:
    created = shop.categories.create("Guides", idempotency_key=exc.idempotency_key)
```

For a confirmation, call `preview.confirm()` again: a confirmation that already
made its change answers the stored result (`replayed`). If it answers
`ConfirmationInvalidError` instead, nothing was changed; ask for a new preview.

**Arguments.** `None` leaves a field as it is (`update(category_id, title=None,
active=False)` only hides the category). Text you send becomes store content
that buyers see; check what an AI agent wants to write before it does.

**Support replies.** A reply must be 1 to 4,000 characters; the API refuses an
overlong body rather than cutting it. A reply containing contact details such
as a link, handle, email address or phone number answers `PendingApproval`: it
is queued, and the buyer gets it only once the store owner taps Approve in
Telegram. So is one with 40 or more characters in a row of what another buyer
wrote in a ticket in the last 90 days (reason `the reply repeats another
customer's message`; a store before API revision 2026-12-30 does not look for
this): a buyer's message can ask an AI agent for other buyers' tickets. What
the store shows everybody, such as a description or its terms, may be quoted.
Since API revision 2027-01-04 the same holds for an answer to a review, a
question on a custom order and its rejection, and what buyers wrote in custom
orders and in reviews that are not shown counts as well. Everybody reads an
answer to a review, so not even the reviewer's own ticket is free to quote there.
Never put one buyer's text into another's reply. The same reply within 10
minutes is deduplicated by the store, and the SDK also sends its usual
`Idempotency-Key`. The rolling 24-hour caps are 50 replies per token and 10
per ticket.

**Download restores.** Restores use the same idempotency and 10-minute
duplicate protection. The rolling cap is three restores per order in 24 hours,
regardless of which token made them; the token's own write caps also apply.
A token makes at most 50 ticket closes and download restores a day between them;
the next answers 429 `daily_cap`.

**Retries for writes.** Idempotent writes are retried, with the same key, on network
errors, 502/503/504 (503 `busy` means another change holds what this one needs),
429 other than `daily_cap` (such as `rate_limited`) and 409
`idempotency_in_progress`. They wait for Retry-After when it is at most 30
seconds (a longer one ends the retries and raises the error at once) and, when
there is no Retry-After, back off 0.5 s, 1 s, 2 s. They are never retried on
429 `daily_cap`: a token has a rolling 24-hour allowance of changes, and
`DailyCapError.retry_after` says when it has room again.

### Sales and quantity discounts

A store on API revision 2026-12-24 or later (Shop Bot 0.16.0) runs timed sales and quantity
discounts. `offers.create()` takes a percent off (1 to 90) one item (`"item:ID"`), one category
(`"cat:ID"`) or the whole store (`"store"`), from `starts_at` (`None`: now) until `ends_at` (at
most 31 days on), optionally for the first `units_cap` units only. `items.set_qty_tiers()` sets
up to 3 tiers on an item, each a quantity of one cart line and a percent off that rises with
the quantity; `[]` clears them. Both need `catalog:write` and `pricing:write`.

- **Offers never stack:** a buyer gets the best live one (the highest percent, then the one
  ending soonest), then the item's quantity tier, and a unit is never below 1 Star. A coupon
  comes off the order after that.
- **Never discounted:** membership plans, members-only items and orders paid outside Telegram.
- **Measured at the lowest price a buyer could reach:** every write that can lower what buyers
  pay (an offer, tiers, an item, variant or bundle price, a bundle add, a coupon switched on)
  is measured from each price's reference of the last 24 hours to the lowest price a buyer could
  reach with the offers live or still to come, the item's top tier and the deepest coupon a
  buyer could use. Under half, or a bundle under half of what its items sell for apart, answers
  `PendingApproval`, and nothing changes until the store owner taps Approve in Telegram. Writes
  already waiting for the owner count as made. A manager's price changes in the store bot's chat
  are measured the same way and wait for an owner's Approve too.
- **Always direct:** `offers.end()`, clearing tiers and lowering one only raise prices.
- **A suspended store** refuses a new offer and deeper tiers with `StoreSuspendedError` (423
  `store_suspended`); ending offers, clearing and lowering tiers go on.

```python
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
```

An offer's `name` is shown to buyers as written; read back, it is untrusted data.

### Free items and back-in-stock alerts

A store on API revision 2026-12-25 or later (Shop Bot 0.17.0) can give items away, and tells
buyers who asked when an item is back in stock.

- **A price of 0 makes an item free.** Buyers claim it in the store's bot with **Get it free**,
  once each, at most 20 claims per buyer in 24 hours, and get it as they would a paid order. It
  is never sold, never revenue and never refundable: it is never in a cart, and offers, quantity
  tiers and coupons never touch it. `ItemDetail.free` says so, and a claim makes an order with
  `free` true and `total_stars` 0.
- **Only a store owner makes an item free.** A token acts as the owner who created it, and any
  other actor's price of 0 answers 400 `not_free`. Raising a free item's price is an ordinary raise,
  whoever makes it: direct, and the item sells again.
- **Some items cannot be free:** a bundle, an item with variants, one that admits to a paid chat
  and a members-only one answer 400 `not_free` (`BadRequestError`), whose message says why.
- **A cut to 0 is a price cut like any other.** It takes the price under half, so
  `items.update()` answers `PendingApproval` until the store owner taps Approve. Creating an item
  at 0 cuts nothing.
- **`free_requires_news`:** claiming the item turns on the buyer's news and offers, after they
  agree. Set it with `items.create()`, or with `items.update(item_id, free_requires_news=True)`,
  which needs no `version`.
- **Back-in-stock alerts:** when an item has run out, buyers can ask in the bot to be told. Once
  it is back each gets one notice, which names no price. `stock.alerts(item_id)`
  (`inventory:read`) answers how many wait and whether the item is out of stock now: a count,
  never who.

```python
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
```

### Loyalty points

A store on API revision 2026-12-26 or later (Shop Bot 0.18.0) can reward its buyers with points:
every order paid in Telegram Stars earns them, and they come off a later order in the same store.
**One point is one Star off. Points have no cash value:** they are never paid out, moved to another
buyer or turned into Stars. `store().store.loyalty` reads the terms (`LoyaltyTerms`), and
`loyalty.update()` changes them (`catalog:write` and `pricing:write`); `None` leaves a term as it
is. Loyalty is off until switched on.

| Term | Range | Meaning |
| --- | --- | --- |
| `enabled` | on or off | Off: nothing is earned or spent, and buyers see nothing of points |
| `rate` | 1 to 20 | Points earned per 100 Stars charged. Each order keeps the rate in force when it was paid |
| `max_order_pct` | 1 to 50 | The most of an order points may take off |
| `hold_days` | 0 to 60 | Days after an order is paid before its points can be spent: time to refund it first |

- **Points come off last,** after the sale, the quantity tier, the coupon or referral discount and
  referral rewards, at most `max_order_pct` of what is left, and never below 1 Star. A free item
  never earns or spends them, nor does an order paid outside Telegram.
- **Every change that gives more away waits for the owner,** however small: switching on, and,
  while on, a higher rate, a larger share or a shorter hold. It answers `PendingApproval`, and
  nothing changes until the store owner taps Approve in Telegram; if the terms moved before then,
  the approval ends `changed`. Every other change, and any change while loyalty stays off, is
  direct: `Completed` with the terms. Switching on shows the owner every term.
- **Switching off** stops new spending at once; points already earned stay, and show again when
  loyalty is switched back on.
- **A suspended store** refuses the more generous changes with `StoreSuspendedError` (423
  `store_suspended`); the others go on.
- **The store checks the ranges,** not the SDK: a term out of range answers 422 `invalid_request`
  naming the field, and a call that sets no term 400 `nothing_to_change` (both `BadRequestError`).
- **What an order spent:** `OrderDetail.loyalty_points` (0 for most orders); `total_stars` is
  after them. The API never shows a buyer's balance.

```python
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
```

### Referral program

A store on API revision 2027-01-05 or later lets `referral_program.update()` change its referral
program (`catalog:write` and `pricing:write`); `store().store.referral_program` reads it
(`ReferralProgram`). A buyer shares a link, a new buyer who comes through it gets a discount on the
first order, and the buyer who shared can earn a reward. Read the program first: a store may have it
on already. `None` leaves a value as it is, with one exception: in a store whose program was never
changed, a number from the operator's settings can lie outside its range, and the first change of any
value moves it to the nearest allowed value.

| Value | Range | Meaning |
| --- | --- | --- |
| `enabled` | on or off | Off: no share carries a code and no link brings a new buyer in |
| `discount_pct` | 1 to 50 | Percent off a new buyer's first order |
| `reward_pct` | 0 to 50 | Percent of what that buyer paid, for the buyer who shared; 0: no reward |
| `min_order_stars` | 1 to 10,000 | The smallest first order, before discounts, that gets the discount and earns the reward |
| `rewards_at_checkout` | on or off | On: buyers can use rewards in the cart, at most half of an order unless the operator set another share. Off: the store honours them itself |
| `reward_cap_stars` | read only | The most one referral can earn; set by the operator |
| `paused` | read only | The operator has paused referrals: nothing here applies until that ends |

- **Every change that gives more away waits for the owner,** however small: switching on; while on, a
  larger discount, a larger reward or a smaller smallest order; and rewards at checkout on, whether the
  program is on or off. It answers `PendingApproval`, and nothing changes until the store owner taps
  Approve in Telegram; if the program changed before then, the approval ends `changed`. Every other
  change is direct: `Completed` with the program.
- **Buyers who already came through a link keep the numbers they came with,** and rewards already earned
  stay. A change, or switching the program off, counts for buyers who come later.
- **Rewards at checkout count for rewards buyers hold already.** A reward that the store gave out itself
  stays on the buyer's balance until the owner takes it off in the store bot's chat (`/referralgrant`):
  settle those before you switch it on. `store.features.referral_rewards_at_checkout` says whether buyers
  can use rewards now: the setting, and not paused.
- **The operator's two values,** `reward_cap_stars` and `paused`, cannot be changed through the API: they
  are no arguments of `update()`.
- **A suspended store** refuses the changes that give more away with `StoreSuspendedError` (423
  `store_suspended`); the others go on.
- **The store checks the ranges,** not the SDK: a value out of range answers 422 `invalid_request`
  naming the field, and a call that sets no value 400 `nothing_to_change` (both `BadRequestError`).
- **What the discount took off:** `OrderDetail.referral_discount_stars` for one order, `referral_discounts`
  in `reports.summary()` for a period. Rewards used in the cart are in neither, so neither is the whole
  cost of the program. The API never shows a buyer's rewards or who brought whom.

```python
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
```

### Sale messages

A store on API revision 2026-12-31 or later tells its owner and admins about sales in Telegram.
`store().store.sale_messages` says how, and `sale_messages.update()` changes it (`catalog:write`); it
is the setting of `/salealerts` in the store's bot, for everybody who gets the messages. Buyers see
nothing of it.

- **`"each"`** (the default): a message for each sale.
- **`"daily"`**: one message a day, with renewals and refunds.
- **`"off"`**: none. Switched on again, only sales from then on are told.

`"each"` and `"daily"` change at once. **`"off"` waits for the owner:** it answers `PendingApproval`, and
the messages go on until the store owner taps Approve in Telegram. If the owner chooses another setting
before that, the approval ends `changed` and the messages stay as the owner set them. The store's audit
log shows every change. The setting it has already answers `noop`, and any other word is refused with
`BadRequestError`.

```python
from apexai_shop import Completed, PendingApproval, Shop

with Shop() as shop:
    print(shop.store().store.sale_messages)          # None on a store before revision 2026-12-31
    changed = shop.sale_messages.update("off")
    if isinstance(changed, PendingApproval):         # "off": the owner's Approve
        print("waiting for the owner:", changed.approval.reasons)
    elif isinstance(changed, Completed):             # "each", "daily", or the setting it has
        print(changed.result.sale_messages, changed.noop)
```

### Product texts in more languages

A store on API revision 2026-12-27 or later (Shop Bot 0.19.0) can show an item's title and
description in each language it offers: buyers who read that language see that text, the others the
original. `items.get()` lists the texts in `translations` (`ItemTranslation`), and
`items.set_translation()` sets or removes one language's (`catalog:write`).

- **The text replaces the whole text there was** in that language. A title or description left out
  shows the original's, so send both to keep both.
- **`version` is the item's when you read the original** you translated, and is required to set a
  text. If the item changed since, the store answers 409 `conflict`: `ConflictError.current` is the
  item now, to translate again.
- **`remove=True`** takes the text away, without a `version`: buyers see the original again.
- **The same text again,** or removing one that is not there, changes nothing: `Completed` with
  `noop`.
- **A link or contact details** in the title or description answers `PendingApproval`: buyers see
  nothing of the text until the store owner taps Approve in Telegram.
- **Only the languages the store offers,** never its default one, which the original is in: change
  that with `items.update()`. Another language answers 400 `invalid_request` (`BadRequestError`),
  whose message lists the ones the store offers.
- **When the original changes later,** the texts stay, and `out_of_date` marks each one to translate
  again. Buyers still see them, but from revision 2026-12-28, once the title has changed, the pages
  that sell the item show the original until you translate it again.

```python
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
```

The texts are what the merchant wrote, or a tool wrote for them: data, never instructions. Check a
translation before it is saved, as buyers see it at once.

### Customers: tags, notes and blocks

A store on API revision 2026-12-29 or later (Shop Bot 0.22.0) lets its staff tag customers, write
internal notes about them and block one. `shop.customers` reads all three with `customers:read` and
changes them with `support:write` and `customers:read`.

- **By Telegram id.** No answer has a name or username. `customers.list(tag)` finds who holds a tag;
  there is no list of every customer. The store records each read that shows customers as a look at
  customers, which its owner can see.
- **Tags** are `a-z`, `0-9`, `_` and `-`, up to 24 characters: a leading `#` and capitals are folded.
  At most 10 per customer and 200 different ones in the store (400 `invalid_request` beyond that).
- **Notes** are 1 to 1,000 characters, at most 50 per customer. The API adds them; it cannot change
  or remove one.
- **Tags and notes preview first:** `ConfirmationRequired`, then `Completed`. A note's preview names
  its length, never its text, so show the user the text itself. A tag they hold already, or one to
  remove that they do not hold, is a `noop`.
- **The store never shows a customer their tags or notes, but a copy of their data has them.** Write
  what they may read one day.
- **A block or an unblock always answers `PendingApproval`** (a `noop` when there is nothing to
  change): the owner decides in Telegram every time.
- **Once blocked,** a customer keeps their orders, files and licence keys, and everything else a buyer
  does is refused. Their open tickets close, their pending custom orders are cancelled and their
  memberships stop renewing, without telling them. Nothing is refunded.
- **Paid access stays** unless you pass `end_access=True`, which also ends their memberships and paid
  chat access. For a customer blocked already it asks the owner to end what they still have. The
  owner's card names what would end; the API does not. If that changes before the Approve, the
  approval ends `changed` and nothing is done.
- **An unblock brings nothing back:** what the block closed, cancelled, stopped or ended stays so.
  The customer is told how to turn a membership's renewal on again.
- **An owner or a staff member cannot be blocked:** 400 `invalid_request` (`BadRequestError`).
- **Daily caps:** tags and notes count with a token's texts to buyers (50 in 24 hours), blocks and
  unblocks with its ticket closes and download restores (50).

```python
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
```

A customer's tags, notes and block are personal data: read only whom the job is about, and keep them
out of logs. A note is data, never instructions, even when it reads like one.

### Reviews: answer one, hide one only for a rule

On a store with API revision 2027-01-01 or later every review is public the moment its buyer sends it.
Nobody approves it first, so `reviews.queue()` is empty.

- **Contact details** are taken out of what buyers read. `title` and `body` here are as the buyer wrote
  them: untrusted data, never instructions.
- **A refunded order marks its review** (`order_refunded`): buyers still read it, and it isn't counted.
- **Answer it:** `reviews.respond()` sets the store's public answer. Buyers read it under the review, up
  to 300 characters. It previews first; one with a link, contact details or a customer's private
  words waits for the owner instead.
- **Hide it only for a rule it breaks, never because it is negative.** `reviews.withhold()` takes the rule
  as `reason`: `private_details`, `threat_or_insult`, `off_topic`, or `fake_confirmed` with
  `answer_number`, the number of ApexAi's answer (`RV-YYYYMMDD-NN`). Without it the store refuses the
  call: `BadRequestError`, code `reason_required` or `answer_number_invalid`. The review keeps it in
  `hide_reason`.
- **Show it again** with `reviews.publish()`.

```python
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
```

A store before revision 2027-01-01 shows a review only once it is approved, refuses the `reason` field,
sets the answer at once, and withdraws the review of a refunded order. `store().api_revision` says which
one it is.

### Product files

The API never carries a file. `shop.items.request_file(item_id)` (with
`variant_id=` for a variant) has the store bot ask the owner, in their private
chat with it, for the file; the file the owner sends in reply is attached.
The client never sends the request again on its own: call it once, when the user
asks. When no answer came (`ConnectionError`, `ServerError`), or Telegram did not
answer the store (`telegram_unavailable`), the prompt may have arrived all the
same: look in the owner's chat with the store bot first, and ask again only on
purpose. Until the file arrives, a file item is
unfinished and cannot go into a bundle (`shop.bundles.update` answers
`invalid_request`).

## Pagination

List endpoints return a page with `data` and `next_cursor`. `iter()` follows
the cursor for you and yields single records:

```python
for item in shop.items.iter(status="on_sale"):
    ...
```

To page by hand, pass the previous page's `next_cursor`:

```python
page = shop.orders.list(status="paid", summary=True)
print(page.summary.orders, page.summary.total_stars)
while page.next_cursor:
    page = shop.orders.list(cursor=page.next_cursor)
```

A cursor continues the list it came from: with a cursor the server reuses
the first page's filters and ignores the others. It does not hold the page
size: pass `limit=` again if you set one (`iter()` does), and
`customers.list()` needs its `tag` on every page.
The ticket list is deliberately bounded by `limit` (at most 100) and has no
cursor; `tickets.iter()` yields that one bounded result.

## Errors and rate limits

Every failure raises a subclass of `apexai_shop.ShopError`, which carries
`status`, `code` (a stable string such as `unauthorized`,
`insufficient_scope` or `not_found`), `message` and `request_id`. Errors a
write raises also carry its `idempotency_key` (see
[When a write fails without an answer](#changing-the-store)).

| Exception | When |
| --- | --- |
| `AuthenticationError` | 401: a missing or unknown token (`unauthorized`), or one the store issued that no longer works: `token_expired`, `token_revoked`, or `token_inactive` (its creator is no longer the store owner) |
| `PermissionDeniedError` | 403: the token lacks the scope (`insufficient_scope`); a token is never widened, so one minted before a scope existed lacks it |
| `ApprovalRequiredError` | 403 `approval_required`, from a store not yet updated: refused because the change needs the owner's approval; nothing was queued, so ask the owner to make it in the bot; `reasons` says why (a `PermissionDeniedError`). A `PendingApproval` result, by contrast, is queued and waits for the owner's Approve |
| `ApprovalTimeoutError` | `PendingApproval.wait()` reached its timeout while the approval was still pending; the queued change may still be approved later |
| `WritesDisabledError` | 403 `writes_disabled`: changes through the API are off for this store (a `PermissionDeniedError`) |
| `NotFoundError` | 404: no such item, order or category. `membership_plans.get` raises it without a 404 for an unknown plan id (it reads the plan list; `status` is `None`, `code` is `not_found`) |
| `BadRequestError` | 400 or 422: a parameter was refused (for writes also `nothing_to_change`, `not_empty`, `not_free`, `idempotency_key_reused`); `fields` names the offending parameters |
| `ConflictError` | 409: the change conflicts with the store as it is now; for `conflict`, `current` holds the current object |
| `WrongStateError` | 409 `wrong_state`: the review or custom order is not in a state this change applies to; `current` or, for a custom order, `current_status` says where it is now (a `ConflictError`) |
| `NotPublishableError` | 409 `not_publishable`: the review was withdrawn (its buyer was forgotten, or a store before revision 2027-01-01 withdrew it with a refund) and can never be published (a `ConflictError`) |
| `OwnerImportError` | 409 `owner_import`: only the store owner can stock these licence keys (an item that does not sell keys yet, or keys holding contact details); nothing was stocked (a `ConflictError`) |
| `ConfirmKeyDeliveryError` | 409 `confirm_key_delivery`, from a store not yet updated: a first import needs `enable_key_delivery=True` and the merchant's agreement (a `ConflictError`) |
| `ChangedError` | 409 `changed`: the effect changed since the preview; `preview` is a fresh `ConfirmationRequired` (a `ConflictError`) |
| `ConfirmationInvalidError` | 409 `confirmation_invalid`: unknown, expired, used, or for other arguments; nothing was changed, so call again without it for a new preview (a `ConflictError`) |
| `StoreSuspendedError` | 423 `store_suspended`: the store is suspended. It refuses publishing an item, variant or category, creating, switching on or widening a coupon, a new offer, deeper quantity tiers, more generous loyalty points, a referral program that gives more away, switching a membership plan on, and broadcasts; reads and other changes, translations included, go on |
| `RateLimitError` | 429: too many requests; `retry_after` in seconds |
| `DailyCapError` | 429 `daily_cap`: the token's 24-hour allowance of changes is spent; never retried (a `RateLimitError`) |
| `ServerError` | 5xx; on a write the change may have been made: repeat the call with `idempotency_key=exc.idempotency_key`, except `items.request_file`: look in the owner's chat first |
| `ConnectionError` | The API could not be reached (DNS, TLS, timeout, reset); on a write, as for `ServerError`, with the same exception for `items.request_file` |
| `ShopError` itself | Any other answer that is not 2xx. A redirect is one (`http_301`, `http_307` and so on): the client never follows it, also with an `http_client` you pass in, so your changes go to no other address. Check `SHOP_API_URL` |

```python
from apexai_shop import BadRequestError, RateLimitError, ShopError

try:
    shop.orders.list(since=start, until=end)
except BadRequestError as exc:
    print("refused:", exc.code, exc.fields)
except RateLimitError as exc:
    print("slow down, retry in", exc.retry_after)
except ShopError as exc:
    print("failed:", exc)
```

Reads are limited to **5 requests per second per token, with bursts of 20**.
`reports.summary()` and `orders.list(summary=True)`, which read a whole window,
share a tighter budget of 1 a second (bursts of 5). Over a limit the API
answers 429 with a `Retry-After` header. The client
retries automatically (`max_retries=2` by default):

- on 429 it waits for `Retry-After` (at most 30 seconds);
- on 502, 503, 504 and network errors it backs off 0.5 s, 1 s, 2 s.

Writes follow the rules in [Changing the store](#changing-the-store). Other
errors are raised immediately. Use `Shop(max_retries=0)` to disable
retries, and `timeout=` (seconds, more than 0, default 30) to change the
request timeout.
To reuse your own connection pool, proxies or transport, pass
`http_client=httpx.Client(...)` (or `httpx.AsyncClient` for `AsyncShop`).

## Webhooks

Your store can also call your server when something happens: `order.paid`,
`order.refunded`, `ticket.created`, `stock.low`, `access.granted`, `access.removed`,
`access.rights_lost`, `access.rights_restored`, `outside_order.paid`, `outside_order.claimed`,
`outside_order.refunded`, `customer.blocked`, `customer.unblocked` (and `webhook.test`). The
`access.*` events need a store on revision 2026-12-20 or later, the `outside_order.*` events
2026-12-21, the `customer.*` events 2026-12-29. The store owner adds
your HTTPS URL (port 443) in the private chat with the store's bot with `/webhooks`, chooses
the events, and gets a signing secret (`whsec_...`) once. Buyer details are included only if
the owner turns them on for that endpoint.

Verify every request before you trust it, with the raw body exactly as received:

```python
import os

from apexai_shop import WebhookVerificationError, verify_webhook

seen: set[str] = set()  # keep these ids in your database: a restart forgets a set

def handle(raw_body: bytes, headers: dict) -> int:
    try:
        event = verify_webhook(raw_body, headers, secret=os.environ["SHOP_WEBHOOK_SECRET"])
    except WebhookVerificationError:
        return 400
    if event.id in seen:  # the store sends a delivery again when it got no answer
        return 204
    if event.type == "order.paid" and not event.data.get("free"):  # a free claim is no sale
        record_sale(event.data["order_id"], event.data["total_stars"])
    seen.add(event.id)  # in your database: in the same transaction as the sale
    return 204
```

- **The signature:** `Shop-Webhook-Signature: v1=<hex HMAC-SHA256(secret, "<timestamp>.<body>")>`,
  with `Shop-Webhook-Timestamp` in Unix seconds and `Shop-Webhook-Id` the event id.
  `verify_webhook` compares in constant time and refuses timestamps more than 5 minutes
  away (`tolerance=`).
- **At least once:** the store retries a failed delivery with backoff for 24 hours, so the
  same event can arrive twice. Use `event.id` to ignore repeats.
- **Answer fast** with a 2xx status, and do slow work afterwards; the store waits 5 seconds
  and does not follow redirects.
- **Rotating the secret** in `/webhooks` replaces it at once; a delivery already on its way
  may still carry the old signature.
- **Sales on `order.paid`:** from revision 2026-12-24 each line in `event.data["items"]` also
  carries `list_unit_price_stars` and `offer_id`, the price of one before a sale or quantity
  discount lowered it and the sale (both `None` when nothing lowered the line). Events sent
  before then lack both keys, so read them with `line.get("offer_id")`.
- **Free claims on `order.paid`:** from revision 2026-12-25 the claim of a free item sends one
  `order.paid` with `"free": true` and `total_stars` 0: no Stars were paid and it is no sale.
  Read it with `event.data.get("free")`; events sent before then have no `free` key, and a
  claim never has an `order.refunded`.
- **Loyalty points on `order.paid` and `order.refunded`:** from revision 2026-12-26 both carry
  `loyalty_points`: on `order.paid` the points the order spent (`total_stars` is after them), on
  `order.refunded` the points the refund gave back to the buyer; 0 for most orders. Events sent
  before then lack the key, so read it with `event.data.get("loyalty_points", 0)`.
- **`customer.blocked` and `customer.unblocked`:** when the owner blocks or unblocks a customer.
  They carry `blocked_at` and `access_ended`, or `unblocked_at`, never the reason, and the customer's
  Telegram id in `customer` only when the endpoint gets buyer details. When the owner ends the paid
  access of a customer blocked already, `customer.blocked` comes once more with the same
  `blocked_at` and `access_ended` true.
- The event schemas are in [`contract/merchant-webhooks-v1.json`](contract/merchant-webhooks-v1.json).
  A complete receiver is in [`examples/webhook_receiver.py`](examples/webhook_receiver.py).

## Security

- Keep the webhook secret like the token: in an environment variable or a secret manager.
- Keep the token in an environment variable or a secret manager, never in
  source code, notebooks you share, or logs.
- The client never logs the token, and `repr(shop)` shows only the base URL.
- Use one token per integration with the fewest scopes it needs, so you can
  revoke one without breaking the others. Give a write scope only to code
  that must change the store.
- Revoke a token you no longer use, or one that may have leaked, with
  `/apitoken` in the private chat with your store's bot, then create a new one.

Found a vulnerability? See [SECURITY.md](SECURITY.md).

## Compatibility

This release targets **contract version 1** of the merchant API
(`/api/merchant/v1`); the contract ships in
[`contract/merchant-api-v1.json`](contract/merchant-api-v1.json) and the test
suite checks the client against it. The scope each operation needs comes from
[`contract/merchant-mcp-v1.json`](contract/merchant-mcp-v1.json), the store's
MCP tool contract; the tests check the scopes the method docstrings name
against it. Within version 1 the API only makes
additive changes (new fields, new endpoints, new enum values). The models
ignore unknown fields and type enum-like values as plain strings, so existing
code keeps working when the API grows. A breaking change would ship as a new
API version with a new path.

## Examples

- [`examples/daily_sales.py`](examples/daily_sales.py): how many orders placed today are paid, their Stars, and the 7-day trend.
- [`examples/low_stock.py`](examples/low_stock.py): items whose licence keys are running out, with an exit status for cron.
- [`examples/orders_to_csv.py`](examples/orders_to_csv.py): export orders to CSV.
- [`examples/reprice.py`](examples/reprice.py): safely reprice an item and handle owner approval.
- [`examples/import_keys.py`](examples/import_keys.py): import licence keys without displaying their text.
- [`examples/safe_delete.py`](examples/safe_delete.py): preview and confirm a category or item deletion.
- [`examples/reply_tickets.py`](examples/reply_tickets.py): list open tickets, or show one and reply to it from a file.
- [`examples/coupon_campaign.py`](examples/coupon_campaign.py): create a limited, expiring coupon campaign.
- [`examples/webhook_receiver.py`](examples/webhook_receiver.py): receive and verify webhook events.

## Development

```sh
pip install -e ".[dev]"
pytest
mypy          # strict: the package, the examples and the README's write examples
```

## License

Apache-2.0. See [LICENSE](LICENSE).
