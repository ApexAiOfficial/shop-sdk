# Changelog

All notable changes to this project are documented here. The project follows
[Semantic Versioning](https://semver.org/).

## [Unreleased]

## [0.16.0] - 2027-01-02

Follows the stores' referral program (merchant API revision 2027-01-05); a store before that revision
answers 404 (`NotFoundError`) for the write. The descriptions follow revisions 2027-01-03 and 2027-01-04
too. No call, model or field is removed or renamed.

### Added

- `shop.referral_program.update(enabled=, discount_pct=, reward_pct=, min_order_stars=, rewards_at_checkout=)`,
  in `Shop` and `AsyncShop`: change the store's referral program (`catalog:write` and `pricing:write`).
  Only the values you give are sent. A change that gives more away (switching on; while on, a larger
  discount, a larger reward or a smaller smallest order; rewards at checkout on) answers `PendingApproval`
  until the store owner taps Approve in Telegram; the others answer `Completed` with the program. Buyers
  who already came through a link keep the numbers they came with. A suspended store refuses the changes
  that give more away with `StoreSuspendedError`.
- `StoreInfo.referral_program` in `store()`: the program, with the two values only the store's operator
  sets, `reward_cap_stars` and `paused` (`None` from an older store). `ReferralProgram` and
  `ReferralProgramAnswer` are its models.

### Fixed

- `StoreFeatures.referral_rewards_at_checkout`: the description said never while referrals are off. Buyers
  can use the rewards they hold while the program is off, and never while the operator has paused referrals.
- `items.request_file`: the README told you to call it again with a fresh key when no answer came, and the
  errors called a repeat with the same key safe for every write. For this one call both can send the owner a
  second question. The method, the errors and the README now say the same: it is never sent again on its own;
  look in the owner's chat with the store bot first, and ask again only on purpose.

### Changed by the stores (revision 2027-01-04)

- `reviews.respond()`, `custom_orders.clarify()` and `custom_orders.reject()` answer `PendingApproval` when the
  text repeats 40 or more characters in a row of what another customer wrote to the store in the last 90 days, as
  `tickets.reply()` does already. What buyers wrote in custom orders and in reviews that are not shown now
  counts for all four.
- 423 `store_suspended`: a request that went through before the suspension is still answered as it was, under its own
  `Idempotency-Key` (revision 2027-01-03).
- 503 `telegram_unavailable`: the message may have arrived when Telegram did not answer (revision 2027-01-03).

### Documentation

- README: a section on the referral program with a type-checked example, the methods, scopes, approvals and
  errors tables.
- `PendingApproval`: a call repeated with the same key gets the stored first answer, which still says pending after
  the owner decided. The README and the class now say to read the approval first.
- The bundled contract copies move to revision 2027-01-05.

## [0.15.1] - 2027-01-01

Corrections only: no call, model or field is added, removed or renamed, and the contract copies are unchanged.

### Fixed

- `customers.iter(tag)` failed after the first 20 customers: the next page was asked for without the `tag`
  the API requires (422, `BadRequestError`).
- Every `iter(limit=)` keeps its page size. Only the first page had it; later ones came in the store's
  default size. No record was missed or repeated.
- `PendingApproval.wait()` reads the approval once more when its time is up, so a decision made during the
  last wait is returned instead of raising `ApprovalTimeoutError`.
- `verify_webhook` refuses a signature or timestamp header that is not ASCII, and a timestamp too long to be
  one, with `WebhookVerificationError`. They raised `TypeError`, `UnicodeEncodeError` or `OverflowError`, so
  a forged request could make a handler fail instead of answering 400.
- An error from `stock.stage` or `stock.import_keys` carries nothing else from the store's answer that could
  repeat a licence key: of `fields` only the names of the call's own parameters stay, a `code` the contract
  does not know becomes `http_<status>`, and `request_id`, `reasons`, `current`, `current_status`, `preview`
  and the validation error behind an `invalid_response` are dropped.

### Changed

- `tickets.iter()` asks the store when you take the first ticket, as every other `iter()` does, no longer
  when you call it. An error, such as a missing scope, is raised there too.
- `Shop` and `AsyncShop` refuse a `timeout` of 0, a negative one, infinity and NaN with `ValueError`.

### Documentation

- README: how to get a store in the website's current words, the page size and the `tag` when you page by
  hand, and the arguments `limit` of `categories.iter` and `stock.iter` and `active` of `categories.create`.
- Tests for `timeout=`, for a `Retry-After` given as a date, and that no log has the token.

## [0.15.0] - 2026-12-26

Follows the stores' new review rules (merchant API revision 2027-01-01): every review is public at once, the
store's answer is shown to buyers, a refund marks a review and no longer removes it, and a store hides one
only for a rule it breaks. Code for an older store runs unchanged, except on these three points once its
store serves the new revision.

### Changed by the stores (revision 2027-01-01)

- `reviews.withhold()` without a `reason` is refused: `BadRequestError`, code `reason_required`.
- `reviews.respond()` answers `ConfirmationRequired` first, because buyers now read the answer; nothing is
  public until its `confirm()`.
- `reviews.queue()` and `status="queue"` are empty: nothing waits for approval. `reviews.list()` and
  `reviews.iter()` without a `status` answer all reviews, the newest first; an older store answers those
  that wait, the oldest first.

### Added

- `reviews.withhold(review_id, action, reason=, answer_number=, confirmation=)`: `reason` is
  `private_details`, `threat_or_insult`, `off_topic`, or `fake_confirmed` with the number of ApexAi's answer.
  It is sent only when given, so a call to an older store is the same as before.
- `reviews.respond(review_id, body, confirmation=)`.
- `ReviewRow` and `ReviewDetail`: `order_refunded` (`False` from an older store) and `hide_reason` (`None`
  from an older store).

### Documentation

- README: a section on reviews with a type-checked example, the methods, scopes and errors tables.
- `membership_plans.set_price()` and `MembershipPlanRow.price_stars` say who pays a new price: whoever joins,
  or joins again. A member who takes up an ended subscription again in Telegram pays the price it had
  (revision 2026-12-31; only the description changed).
- The bundled contract copies move to revision 2027-01-01.

## [0.14.0] - 2026-12-26

Follows the stores' messages about sales (merchant API revision 2026-12-31); a store before that
revision answers 404 (`NotFoundError`) for the write. No call, model or field is removed or renamed.
Two behaviours change, see Changed: a redirect raises, and `membership_plans.set_active(plan_id, True)`
can answer `PendingApproval`.

### Added

- `shop.sale_messages.update(sale_messages)`, in `Shop` and `AsyncShop`: how the store tells its owner
  and admins about sales in Telegram, `"each"` sale, `"daily"` or `"off"` (`catalog:write`). `"each"` and
  `"daily"` change at once; `"off"` answers `PendingApproval` until the store owner taps Approve in
  Telegram. `SaleMessagesResult` and `SaleMessagesAnswer` are its models.
- `StoreInfo.sale_messages` (`None` from an older store).

### Changed

- `membership_plans.set_active(plan_id, True)` answers `PendingApproval`: the plan stays off until the
  store owner taps Approve in Telegram, because a charge that Telegram takes after a member's stop is
  sent back from the store's balance. A store before revision 2026-12-31 still answers `Completed` at
  once, so code that switches a plan on must handle both. Switching one off is unchanged.
- **A redirect is an error.** Only a 2xx answer counts as success now, and the client never follows a
  redirect, also with an `http_client` you pass in that would: a change could have gone to another
  address. It raises `ShopError` with the code `http_301`, `http_307` and so on; check `SHOP_API_URL`.
- The bundled contract copies move to revision 2026-12-31. Besides the above, the descriptions of
  `set_membership_price` and of a plan's `price_stars` say what a returning member pays, and every
  price write names both scopes it needs, `catalog:write` and `pricing:write`.
- The README starts with a program that only connects and prints the store's name and the token's
  scopes, shows a change of several prices with `RepriceChange`, says before the import program what
  only the store owner can import, and asks before the async delete. Its webhook handler records an
  event once and does not take a free claim for a sale.
- `examples/reply_tickets.py` replies only to the ticket you name, after showing it and asking, and
  says "sent" only when Telegram took the reply; without a number it lists. `coupon_campaign.py` shows
  the coupon and asks first. `import_keys.py` names the owner's way when an import is the owner's
  alone. `low_stock.py` exits with 2, not 1, when the stock could not be read. `orders_to_csv.py`
  replaces the file only once every order was read, and has the columns `free` and
  `outside_order_id`. `reprice.py` shows the old and the new price before it asks.
- The test suite runs every program of the README and of `examples/` against a stand-in store.

## [0.13.1] - 2026-12-26

Follows the stores' new check on ticket replies (merchant API revision 2026-12-30). No call, model
or field changes. It was not released on its own: 0.14.0 is the first release that has it.

### Changed

- A ticket reply with 40 or more characters in a row of another buyer's ticket of the last 90 days
  answers `PendingApproval`, as one with contact details does: the owner taps Approve or Deny in
  Telegram. `tickets.reply` and the README say so.
- The bundled contract copies move to revision 2026-12-30: the description of `reply_ticket` alone
  changed.

## [0.13.0] - 2026-12-25

Follows the stores' customer tags, notes and blocks (Shop Bot 0.22.0, merchant API revision
2026-12-29): two reads, five writes and two webhook events. Every change is additive; a store before
revision 2026-12-29 answers 404 (`NotFoundError`) for them.

### Added

- `shop.customers`, in `Shop` and `AsyncShop`. Reads (`customers:read`): `list(tag, cursor=)` and
  `iter(tag)`, who holds a tag, and `get(tg_user_id)`, one customer's tags, the staff's internal notes
  and whether the store blocked them. Customers are named by Telegram id, never by name.
- Writes (`support:write` and `customers:read`): `tag(tg_user_id, tag)`, `untag(tg_user_id, tag)` and
  `add_note(tg_user_id, body)` answer `ConfirmationRequired` first, then `Completed`;
  `block(tg_user_id, end_access=)` and `unblock(tg_user_id)` always wait for the owner's Approve
  (`PendingApproval`). `end_access=True` also ends the customer's memberships and paid chat access.
  What would not change anything is a `noop`. The SDK checks nothing itself: a tag outside the
  allowed characters, a note over 1,000 characters, and an owner or staff member to block are the
  store's refusals, raised as `BadRequestError`.
- `CustomerPage`, `CustomerRow`, `CustomerDetail`, `CustomerNoteView`, `CustomerTags`,
  `CustomerNoteAdded`, `CustomerBlocked`, `CustomerUnblocked` and the four write envelopes.

### Changed

- The bundled contract copies move to revision 2026-12-29: the seven operations with their schemas,
  their MCP tools with the scopes, and the webhook events `customer.blocked` and `customer.unblocked`.
  `verify_webhook` needs no change: `event.data` is the contract's JSON.

### Documentation

- README: `customers`, the revision that serves it, a section on tags, notes and blocks with a
  type-checked example that the tests run, the scopes table (no new scope: a token that holds both
  scopes can use all of it, whenever it was minted), the owner approvals and the two events.

## [0.12.0] - 2026-12-22

Follows the stores' product texts in more languages (Shop Bot 0.19.0, merchant API revision
2026-12-27): one write, and the texts on the item. Every change is additive; a store before
revision 2026-12-27 answers 404 (`NotFoundError`) for the new write and sends no `translations`.

### Added

- `shop.items.set_translation(item_id, lang, title=, description=, version=, remove=)`
  (`POST /items/{item_id}/translations`, `catalog:write`), in `Shop` and `AsyncShop`: set an item's
  title and description in one of the store's other languages, or remove them. The text replaces
  the whole one there was: a title or description left out shows the original's. `version` is the
  item's as it was when the original was read, and is required to set a text: an item changed since
  answers 409 `conflict` (`ConflictError`, whose `current` is the item now). The same text again,
  or removing one that is not there, is a `noop`. A link or contact details answer
  `PendingApproval` and wait for the owner's Approve; every other text answers `Completed` with the
  `ItemDetail`. The SDK checks nothing itself: a language the store does not offer, its default
  language, a missing `version` and a text over the limits (200 characters for a title, 3,500 for a
  description) are the store's refusals, raised as `BadRequestError`.
- `ItemDetail.translations`, also on `Bundle`: the item's texts by language code
  (`ItemTranslation`: `lang`, `title`, `description`, `out_of_date`, `updated_at`), empty when none
  and from an older store. `out_of_date` marks a text whose original changed after it was written.
  Buyers still see it, but from revision 2026-12-28, once the title has changed, the pages that sell
  the item show the original.

### Changed

- The bundled contract copies move to revision 2026-12-28: the new write and its schemas,
  `translations` on items and bundles, and the MCP tool `set_item_translation` with its scope, all
  of revision 2026-12-27, and the description of `out_of_date`, the only change of 2026-12-28. The
  webhooks change only in the revision they name.

### Documentation

- README: `items.set_translation()`, the revision that serves it, a section on product texts in more
  languages with a type-checked example that the tests run, and the scopes table.
- README, corrected: `coupons.create()`, `coupons.update()` and `tickets.reply()` can also answer
  `PendingApproval`, and the methods table says when. The `coupons:write` row gives the whole rule:
  a large coupon, and also one that takes a price a buyer could reach under half of its price of the
  last 24 hours. A reply with contact details is queued for the owner, not refused: `ApprovalRequiredError`
  comes only from a store not yet updated. The row for
  `StoreSuspendedError` lists everything a suspended store refuses, more generous loyalty points and
  switching a membership plan on included. A test now checks the methods table against the contract.
- This changelog, corrected: 0.7.0 to 0.11.0 were released on 2026-12-21, not 2026-12-20.

## [0.11.0] - 2026-12-21

Follows the stores' loyalty points (Shop Bot 0.18.0, merchant API revision 2026-12-26): one write,
the terms on the store, and the points an order spent. Every change is additive; a store before
revision 2026-12-26 answers 404 (`NotFoundError`) for the new write, and `None` or 0 for the new
fields.

### Added

- `shop.loyalty.update(enabled=, rate=, max_order_pct=, hold_days=)` (`PATCH /loyalty`,
  `catalog:write` and `pricing:write`), in `Shop` and `AsyncShop`: switch the store's loyalty points
  on or off, or change the rate (points per 100 Stars charged, 1 to 20), the most of an order they
  may take off (1 to 50 percent, after every other discount, never below 1 Star) or the days an
  order's points wait before they can be spent (0 to 60). `None` leaves a term as it is. One point
  is one Star off a later order; points have no cash value. A change that gives more away
  (switching on; while on, a higher rate, a larger share or a shorter hold) answers
  `PendingApproval` and waits for the owner's Approve; every other change, and any change while
  loyalty stays off, answers `Completed` with the terms. A suspended store refuses the more
  generous changes: `StoreSuspendedError` (423 `store_suspended`). The SDK checks no range: the
  store answers 422 `invalid_request` for a term out of range and 400 `nothing_to_change` for a
  call that sets none, both raised as `BadRequestError`.
- `LoyaltyTerms` and `LoyaltyAnswer` (the write's envelope), `StoreInfo.loyalty` (`None` from an
  older store) and `OrderDetail.loyalty_points`, the points an order spent (0 for most orders, and
  from an older store). Older payloads parse.

### Changed

- The bundled contract copies move to revision 2026-12-26, Shop Bot 0.18.0's: the new write and
  its schemas, the terms on `GET /store`, `loyalty_points` on `GET /orders/{order_id}`,
  `loyalty_points` on the `order.paid` and `order.refunded` webhooks (optional; absent from events
  sent before loyalty points existed), and the MCP tool `update_loyalty` with its scope.

### Documentation

- README: `loyalty.update()`, the revision that serves it, a section on loyalty points with the
  terms, the approval rule and a type-checked example, the scopes table, the owner approvals,
  `OrderDetail.loyalty_points`, and `loyalty_points` on `order.paid` and `order.refunded` (read it
  with `event.data.get("loyalty_points", 0)`). `verify_webhook` needs no change: `event.data` is the
  contract's JSON.

## [0.10.0] - 2026-12-21

Follows the stores' free items and back-in-stock alerts (Shop Bot 0.17.0, merchant API revision
2026-12-25): one read, a price of 0 in the item writes, and the fields that mark a free item and its
claims. Every change is additive; a store before revision 2026-12-25 answers 404 (`NotFoundError`)
for the new read, refuses a price of 0 and `free_requires_news`, and sends none of the new fields.

### Added

- `shop.stock.alerts(item_id)` (`GET /items/{item_id}/stock-alerts`, `inventory:read`), in `Shop`
  and `AsyncShop`: how many buyers wait for a back-in-stock notice, and whether the item is out of
  stock now (`StockAlertCount`). A count, never who: the store never names or lists them.
- `items.create()` takes `free_requires_news` (sent only when true, the store's default being
  false) and `items.update()` takes `free_requires_news` (no `version` needed on its own): while
  the item is free, claiming it turns on the buyer's news and offers, after they agree.
- `ItemDetail.free` and `ItemDetail.free_requires_news` (also on `Bundle`), `OrderSummary.free`
  and `OrderDetail.free`. All default to `False`: older payloads parse.

### Changed

- **A price of 0 makes an item free:** `items.create()` and `items.update()` accept
  `price_stars=0`. Buyers claim a free item in the store's bot with Get it free, once each (at most
  20 claims per buyer in 24 hours); it is never sold, never refundable, and offers, quantity tiers
  and coupons never touch it. Only a store owner makes an item free, and a token acts as the owner
  who created it. An item that cannot be free (a bundle, an item with variants, one that admits to
  a paid chat, a members-only one) answers 400 `not_free`, raised as `BadRequestError` with that
  `code`. A cut to 0 is a price cut like any other: it takes the price under half, so it answers
  `PendingApproval`. The docstrings of both methods say so.
- The bundled contract copies move to revision 2026-12-25, Shop Bot 0.17.0's: the new read and
  its schema, the free fields on items, bundles and orders, a price minimum of 0 and
  `free_requires_news` in the item writes, `not_free` among the 400 reasons, `free` on the
  `order.paid` webhook (optional; a claim sends one with `total_stars` 0), and the MCP tool
  `get_item_stock_alerts` with its scope.

### Documentation

- README: `stock.alerts()`, the item writes' new argument, the revision that serves them, a
  section on free items and back-in-stock alerts with a type-checked example, the scopes table,
  `not_free` among the 400 codes, and `free` on `order.paid`. `verify_webhook` needs no change:
  `event.data` is the contract's JSON.

## [0.9.0] - 2026-12-21

Follows the stores' timed sales and quantity discounts (Shop Bot 0.16.0, merchant API revision
2026-12-24): three writes and two reads, and the fields that show what a sale did. Every change is
additive; a store before revision 2026-12-24 answers 404 (`NotFoundError`) for the new operations,
and the new fields are `None` or empty from it.

### Added

- `shop.offers.list()`, `iter()` and `get()` (`GET /offers`, `GET /offers/{offer_id}`,
  `catalog:read`): the store's timed sales, live and upcoming ones (`status="current"`, the
  default) or every offer (`"all"`), with their terms, status (`live`, `upcoming`, `ended`,
  `expired`), the units sold, held by open checkouts and left under the cap, and the Stars they
  took off list prices (`OfferPage`, `OfferRow`, `OfferDetail`). An offer's `name` is merchant text
  shown to buyers: untrusted data, listed in `untrusted_fields`.
- `shop.offers.create()` and `shop.offers.end()` (`POST /offers`, `POST /offers/{offer_id}/end`,
  `catalog:write` and `pricing:write`): start a percent off one item, one category or the whole
  store until a date, optionally for the first units only; end one now, or cancel one not started
  (`OfferAnswer`). Ending only raises prices, so it never waits for approval.
- `shop.items.set_qty_tiers()` (`POST /items/{item_id}/qty-tiers`, `catalog:write` and
  `pricing:write`): up to three quantity discounts per item, or `[]` to clear them (`QtyTierIn`
  in, `QtyTiers` and `QtyTiersAnswer` out). The tiers `items.get()` returns can be sent back.
- `ItemDetail.offer` (`ItemOffer`: the best live sale and what one unit costs at it) and
  `ItemDetail.qty_tiers` (`QtyTier`), also on `Bundle`; `OrderLine.list_unit_price_stars` and
  `OrderLine.offer_id`, `None` on a line nothing lowered. All optional: older payloads parse.
- All of it in `Shop` and `AsyncShop`; a deep sale or deep tiers answer `PendingApproval`
  (`AsyncPendingApproval`), the same result every measured price write answers.

### Changed

- **Every price write is measured at the lowest price a buyer could reach**: the best offer live
  or still to come, the item's top quantity tier and the deepest coupon a buyer could use. A cut
  under half of a price's 24-hour reference, or a bundle under half of what its items sell for
  apart, waits for the owner's Approve. The docstrings of `items.update()`, `items.reprice()`,
  `variants.add()`, `variants.update()`, `bundles.update()`, `coupons.create()` and
  `coupons.update()` say so; the async twins of `items.reprice()` and `variants.update()` now
  carry the sync text too.
- The `variants.add()` docstring said the variant is added hidden; as the contract says, the store
  adds it switched on, last in its list.
- A suspended store also refuses a new offer and deeper quantity tiers: 423 `store_suspended`,
  raised as `StoreSuspendedError`. Ending an offer and clearing or lowering tiers go on.
- The bundled contract copies move to revision 2026-12-24, Shop Bot 0.16.0's: the five operations
  and their schemas, `offer` and `qty_tiers` on items and bundles, `list_unit_price_stars` and
  `offer_id` on order lines and on the lines of the `order.paid` webhook (optional and nullable
  there; events sent before sales existed lack them), and the MCP tools with their scopes. The
  coupon descriptions name the measure.

### Documentation

- README: the five methods, the revision that serves them, a section on sales and quantity
  discounts (offers never stack, a unit never below 1 Star, what is never discounted, the measure,
  approvals, suspension) with a type-checked example, the scopes table, the 423 error, and the
  `order.paid` line fields. `verify_webhook` needs no change: `event.data` is the contract's JSON.

## [0.8.0] - 2026-12-21

Follows the stores' staff roles (Shop Bot 0.15.0, merchant API revision 2026-12-23): the staff
list, read only, under a new scope, `staff:read`. Every change is additive; a store before revision
2026-12-23 has no staff roles and answers 404 (`NotFoundError`) for the new read.

### Added

- `shop.staff.list()` (`GET /staff`, `staff:read`), in `Shop` and `AsyncShop`: each staff
  member's role (`manager`, `support` or `fulfilment`), the first name they gave Telegram and when
  they joined (`StaffList`, `StaffEntry`). Never a Telegram id, and never the owners. A name is
  untrusted data, listed in `untrusted_fields`.
- `staff:read` comes with the store's scopes version 3: a Full token minted on Shop Bot 0.15.0 or
  later holds it, and a custom token when the owner switches it on. A token minted before keeps
  exactly the scopes it was minted with (a Full one, or one with `customers:read`, included), so
  the store answers its `staff.list()` with 403 `insufficient_scope`, raised as
  `PermissionDeniedError`.

### Changed

- The bundled contract copies move to revision 2026-12-23, Shop Bot 0.15.0's: they add the
  store's `GET /staff` (`StaffList`, `StaffEntry`) and the MCP tool `list_staff` with its scope,
  `staff:read`, to the earlier revisions' additions. The webhook contract changes only its revision
  (`x-api-revision` and the payloads' `api_revision` examples): no event changed.

### Documentation

- README: `staff.list()` in the methods table, `staff:read` in the scopes table and the Full
  preset, why a token minted before Shop Bot 0.15.0 is refused and what to mint instead, staff
  names as untrusted data, and that staff are changed only in the store bot's chat (`/staff`).
  `TokenInfo.scopes` says a stored token is never widened.

## [0.7.0] - 2026-12-21

Follows the stores' merchant API through revision 2026-12-22: paid channel and group access
(2026-12-20), selling outside Telegram (2026-12-21) and the store's features (2026-12-22). Every
change is additive; the SDK still works against older stores, where the new reads answer 404
(`NotFoundError`) and the new fields are `None` or empty.

### Added

- `shop.access_chats.list()` (`GET /access-chats`, `catalog:read`): every paid channel and
  group the store linked, the bot's rights there (`rights_ok`, `rights_missing`), the items and
  plans that admit to it, and member counts from the last check (`AccessChatList`,
  `AccessChat`).
- `shop.outside_orders.list()`, `iter()` and `get()` (`GET /outside-orders`,
  `GET /outside-orders/{outside_order_id}`, `orders:read`): orders paid outside Telegram, with
  their status, amount and currency as exact decimal text, lines, and whether the claim link
  still works. The claim link itself is never returned (`OutsideOrderPage`, `OutsideOrderRow`,
  `OutsideOrderDetail`, `OutsideOrderLine`).
- `shop.outside_payments.get()` (`GET /outside-payments`, `catalog:read`): whether the store's
  web page is on, which ways to pay are set up (never a secret or an address, only its hint),
  and every item priced outside Telegram (`OutsidePayments`, `OutsidePrice`,
  `OutsideSigningSecret`, `OutsideTon`, `OutsideXrocket`).
- `StoreInfo.features` (`StoreFeatures`): protected files, referral rewards at checkout and
  the cart reminder delay.
- `ItemDetail.access_chat_id` and `MembershipPlanRow.access_chat_id`: the paid channel or group
  the item or plan admits to. `OrderSummary.outside_order_id` and
  `OrderDetail.outside_order_id`: the outside order a claimed order came from.
  `Sales.outside` (`OutsideSales`): sales paid outside Telegram per currency, apart from Stars.
- `AsyncShop` has the same resources.

### Changed

- The bundled contract copies follow the stores' contract at revision 2026-12-22, including
  the webhook events `access.granted`, `access.removed`, `access.rights_lost`,
  `access.rights_restored`, `outside_order.paid`, `outside_order.claimed` and
  `outside_order.refunded`. `verify_webhook` needs no change for them.

### Documentation

- The README's methods, scopes and webhook sections cover the new reads and events, the
  revisions they need, and the new untrusted fields: paid channel and group titles and
  usernames, and an outside order's `external_id` and `refund_reason`.

## [0.6.0] - 2026-12-17

Follows the stores' current merchant API (still revision 2026-11-16), which adds owner-only
answers. Every change is additive; the SDK still works against older stores.

### Added

- `OwnerImportError` (a `ConflictError`) for 409 `owner_import`: only the store owner can
  stock the first keys of an item that does not sell keys yet, or keys holding a link, an
  @mention, an email or a phone number. Nothing was stocked. A staging refusal carries a
  fixed message saying what the owner does (`/addkeys` in the bot), never the store's text.

### Changed

- The bundled contract copies follow the stores' current contract: creating or renaming a category, an
  item or a bundle, editing an item, and setting a version label may answer `PendingApproval`
  when the text they set holds contact details; `stock.void` answers `PendingApproval` (the
  owner approves every void); a current store ignores `enable_key_delivery`. The README's
  tables and the docstrings say so, and give the 50-a-day cap on ticket closes and download
  restores.

### Documentation

- README: the webhook example imports `os`, and the note on unfinished file items names the
  SDK method that refuses them in a bundle, `shop.bundles.update`, not the API operation id
  `update_bundle`.

## [0.5.0] - 2026-11-16

Drafts in one call. Requires a store on API revision 2026-11-16 for `active=False`;
everything else works against 2026-11-05 too.

### Added

- `categories.create(..., active=False)` creates a category hidden from buyers, and
  `coupons.create(..., active=False)` a coupon switched off, in one call, so a draft is never
  visible. The default (`True`) sends nothing new, so it works against a store
  on an older API revision; `active=False` needs a store on API revision 2026-11-16.

### Documentation

- README: ApexAi-operated stores serve the merchant API now (each at
  `https://<store id>.apexaistores.app/api/merchant/v1/`), and the beta is the
  public beta, not a free one.
- README: product files never travel through the API; `items.request_file` has the
  store bot ask the owner for the file in Telegram.

## [0.4.0] - 2026-11-04

Review moderation, custom-order questions and rejections, membership plans and
product version labels. Requires a store on API revision 2026-11-05; reviews
and custom orders need a token minted with their new scopes.

### Added

- Reviews (scopes `reviews:read`, `reviews:write`): `reviews.list(status=,
  item_id=, rating=, limit=, cursor=)` and `reviews.iter(...)`, with `status`
  `queue` (the default, oldest first), `public`, `hidden`, `removed` or `all`;
  `reviews.queue(...)`, every review waiting for moderation; `reviews.get(id)`
  with the store's response, the history (roles, never ids) and the item's
  rating; `reviews.publish(id)`, which also undoes a reject and shows a hidden
  review (`PendingApproval` when the review holds a link or contact details);
  `reviews.withhold(id, "reject" | "hide", confirmation=)`, two-step when the
  item's rating counts the review; and `reviews.respond(id, body)`, whose result
  holds the response's length, never its text (`PendingApproval` with contact
  details). Reviews never carry a buyer or order id.
- Custom orders (scopes `custom_orders:read`, `custom_orders:write`):
  `custom_orders.list(status=, limit=, cursor=)` and `custom_orders.iter(...)`
  (`open` by default, `all`, or one status), `custom_orders.get(id)`, and the
  two-step `custom_orders.clarify(id, question, confirmation=)` and
  `custom_orders.reject(id, reason, confirmation=)`. Both message the buyer at
  once and report `notified`; a text with a link or contact details answers
  `PendingApproval`. A rejection cannot be undone. No buyer id is returned.
- Membership plans: `membership_plans.list()` and `membership_plans.get(id)`
  (`catalog:read`; `get` reads the list and raises `NotFoundError` for an
  unknown id, with `status` `None` and `code` `not_found`), `membership_plans.set_price(id, price_stars, confirmation=)`
  (two-step, `catalog:write` and `pricing:write`; live members keep their
  locked price, and a cut to under half answers `PendingApproval`) and
  `membership_plans.set_active(id, active, confirmation=)` (`catalog:write`; on
  at once, off two-step).
- `items.set_version_label(item_id, label)` (`catalog:write`; `""` clears it)
  and `ItemDetail.version_label`. The label is not part of the item's
  `version`, so an item edit prepared before stays valid.
- Models: `ReviewRow`, `ReviewPage`, `ReviewDetail`, `ReviewEvent`,
  `ReviewResponseText`, `Rating`, `ReviewState`, `ReviewStateAnswer`,
  `ReviewResponseResult`, `ReviewResponseAnswer`, `CustomOrderRow`,
  `CustomOrderPage`, `CustomOrderDetail`, `CustomOrderQuote`,
  `CustomOrderNotice`, `CustomOrderState`, `CustomOrderAnswer`,
  `MembershipPlanRow`, `MembershipPlanList`, `MembershipPlanAnswer`,
  `VersionLabel` and `VersionLabelAnswer`.
- `WrongStateError` (409 `wrong_state`) and `NotPublishableError` (409
  `not_publishable`), both `ConflictError`s; `ConflictError.current_status`
  holds a custom order's status when a `wrong_state` refusal names it.

### Changed

- The bundled contracts (synced 2026-11-04) now list `update_bundle`'s approval answer, which the SDK already handled, and the `beta` store tier. `StoreInfo.tier` stays a plain string, so a new tier never breaks parsing.

- The bundled merchant API and webhook contracts are synchronized to revision
  2026-11-05 (53 operations). The contract tests check every write answer's
  typed `result` against its schema and pin which writes preview first.
- `contract/merchant-mcp-v1.json`, the store's MCP tool contract, is bundled
  too. A contract test checks the scopes every method docstring names against
  it (plus `pricing:write` where the API contract asks for it), and that every
  method added in this release names them. `items.reprice` now documents
  `catalog:write` as well as `pricing:write`.
- `NotFoundError` documents that `membership_plans.get` raises it without a
  request for an unknown plan id: `status` is `None` and `code` is
  `not_found`.

## [0.3.0] - 2026-11-04

Completes the merchant API write surface: catalog, prices, coupons, licence
keys, support, fulfilment, broadcasts and product delivery. Requires a store
whose merchant API takes changes.

### Security

- A plain `http://` base URL is refused unless it points at this machine (`localhost`, `127.0.0.1`, `::1`, `*.localhost`), so a token never crosses the network in clear text.

### Added

- Store-changing writes send a JSON body and an `Idempotency-Key` header: a random key per call (or
  your own with `idempotency_key=`), the same on every retry of that call, so a retry
  never changes the store twice.
- Key staging is intentionally non-idempotent in the contract. It sends no
  `Idempotency-Key` and is not retried after an ambiguous failure, avoiding duplicate
  open stages.
- Every error from an idempotent write carries the call's `idempotency_key`. A `ConnectionError`,
  `ServerError` or `invalid_response` does not say whether the change was made; repeating
  the same call with that key answers the stored result or makes the change once.
- Typed write results with the API's envelope fields (`status`, `replayed`, `noop`,
  `result`, `confirmation`, `approval`, `effect`, `next`), the `request_id`, and the
  parsed envelope as `answer` (a pydantic model, for `model_dump()`): `Completed`,
  `ConfirmationRequired` (with `.confirm()`, which repeats the same call with the
  confirmation) and `PendingApproval`; `WriteResult` is their base class. `AsyncShop`
  previews are `AsyncConfirmationRequired`, whose `confirm()` is typed as awaitable.
  `Completed.result` and a preview's `confirmation` and `effect` are never `None`: an
  answer without them is an `invalid_response` error.
- Owner approvals can be read with `approvals.get(approval_id)`, returning the
  new `Approval` model. `PendingApproval.wait(timeout=, poll=)` polls through
  `Shop` until a final status and raises `ApprovalTimeoutError` only when it is
  still pending at the timeout; `AsyncPendingApproval.wait()` is awaitable and
  has the same behavior. A queued change is not made unless the owner taps
  Approve in Telegram within 15 minutes and must never be reported as done from
  its initial 202 response.
- `repr()` never shows a confirmation id, `ConfirmationInfo`'s included.
- A `confirmation_invalid` that follows an attempt whose answer was lost says so: that
  attempt may have spent the confirmation, and nothing was changed.
- Category writes on `Shop` and `AsyncShop` (scope `catalog:write`):
  `categories.create(title)`, `categories.update(category_id, title=, active=)`,
  `categories.move(category_id, to_index)` and `categories.delete(category_id,
  confirmation=)`, a two-step delete; `confirmation=` takes the preview's
  `confirmation` or its id.
- Item writes (scope `catalog:write`; `pricing:write` too for a price):
  `items.create(category_id, title, price_stars, description=)` (created hidden),
  `items.update(item_id, version=, title=, description=, price_stars=, active=)`,
  `items.move(item_id, to_index)` and `items.delete(item_id, confirmation=)`, a
  two-step delete whose preview says whether the item is deleted or archived.
- Broadcasts (scope `broadcasts:write`): `broadcasts.send(text)` always queues
  owner approval before any buyer receives it; `broadcasts.cancel(id)` stops
  messages not sent yet and returns a typed `BroadcastInfo` result.
- Variants and bundles: `variants.add`, `variants.update`, `bundles.create` and
  `bundles.update`, with per-variant optimistic versions and exactly one bundle
  component added or removed per update. Deep variant price cuts can wait for
  owner approval. Adding an item to a bundle needs `pricing:write`, and
  `bundles.update` answers `PendingApproval` when an add leaves the bundle
  priced under half of what its items sell for apart.
- Product files: `items.request_file(item_id, variant_id=)` prompts the owner in
  Telegram. It carries a fresh idempotency key per call but is never retried
  automatically, because every call creates a new prompt.
- Bulk prices: `items.reprice(changes, confirmation=)` previews and confirms up
  to 100 versioned item-price changes together, or waits for owner approval
  when a cut is deep.
- Coupons: `coupons.list(status=, code=, limit=, cursor=)` and `coupons.iter()` (scope
  `coupons:read`); `coupons.create(code, pct_off, max_uses=, per_user_max_uses=,
  expires_at=)` and `coupons.update(code, active=, max_uses=, per_user_max_uses=,
  expires_at=, confirmation=)` (scope `coupons:write`). Switching off a used coupon
  previews first.
- Support tickets: `tickets.list(include_closed=, limit=)`, `tickets.iter()` and
  `tickets.get(ticket_id)` (scope `support:read`), plus
  `tickets.reply(ticket_id, body)` and `tickets.close(ticket_id)` (scope
  `support:write`), with typed ticket, thread, reply and close models. Buyer-written
  subjects and messages are explicitly marked as untrusted data; buyer ids are `None`
  without `customers:read`.
- Fulfilment: `orders.restore_downloads(order_id, downloads=)` (scope
  `fulfillment:write`) restores a paid order's file downloads and download window,
  with a typed `DownloadsRestored` result and the per-order daily cap exposed as
  `DailyCapError`.
- Ticket replies and download restores keep the SDK's idempotency-key behavior and
  the store's 10-minute duplicate protection. Replies over 4,000 characters are
  refused rather than cut; replies containing contact details require the owner's
  approval.
- Licence-key inventory: `stock.item(item_id)` (scope `inventory:read`), plus
  `stock.stage`, `stock.commit`, `stock.void` and `stock.release` (scope
  `inventory:write`) with typed, key-free results. Voiding unsold keys and releasing
  checkout holds use the same two-step confirmation flow as other destructive writes.
- `stock.import_keys(item_id, text=... or path=...)` reads explicit text or a UTF-8
  file, splits it below 1,000 keys, 60,000 characters and a 60 KiB JSON body per
  batch, stages and commits each batch, and returns secret-free per-batch and total
  counts. A refusal reports how many batches committed. Turning on key delivery
  requires explicit `enable_key_delivery=True`; `ConfirmKeyDeliveryError` never opts
  in on the caller's behalf.
- Licence-key text is excluded from result, error and summary representations and is
  redacted from staging failures and logs.
- Models: `Coupon`, `CouponUses`, `CouponPage`, `CouponAnswer`, `ItemAnswer`,
  `ItemMoveAnswer`, `ItemMoved`, `ItemDeleteAnswer`, `ItemDeleted`.
- Final write models: `BroadcastInfo`, `Bundle`, `Variant`, `FileRequested`,
  `RepriceChange`, `Repriced`, `RepriceResult` and their answer models.
- Support and fulfilment models: `TicketSummary`, `TicketPage`, `TicketMessage`,
  `TicketDetail`, `TicketReplied`, `TicketReplyAnswer`, `TicketClosed`,
  `TicketCloseAnswer`, `DownloadsRestored` and `DownloadsRestoreAnswer`.
- Inventory models: `StockDetail`, `StockCounts`, `StockHolds`, `KeyStage`,
  `StagedImport`, `KeyImport`, `KeysVoided`, `HoldsReleased` and their write-answer
  models, plus the SDK's `KeyImportBatch` and `KeyImportSummary`.
- Exceptions for refused writes: `ConflictError` (409, with `current`), `ChangedError`
  (409 `changed`, with a fresh bound `preview`), `ConfirmationInvalidError`,
  `StoreSuspendedError` (423), `DailyCapError` (429 `daily_cap`, a `RateLimitError`),
  `ApprovalRequiredError` (403, with `reasons`) and `WritesDisabledError` (403), the
  last two `PermissionDeniedError`s.
- Models for the write envelope: `WriteAnswer`, `CategoryAnswer`, `CategoryMoveAnswer`,
  `CategoryDeleteAnswer`, `CategoryMoved`, `CategoryDeleted`, `ConfirmationInfo`,
  `ApprovalInfo` and `Effect`.

### Changed

- The bundled contracts are synchronized to revision 2026-11-04. The merchant
  API contract adds the approval read and documents 202 `pending_approval` for
  broadcasts, deep price cuts (new variants and bundle adds included), large
  coupons and guarded support replies;
  the contract tests also check every write's body fields and declared idempotency header,
  and that every nullable body field is optional (the client leaves out `None`).
- CI type-checks the package, the examples and the README's write examples with
  `mypy --strict` (`mypy` joins the `dev` extra).
- Idempotent writes are retried on 409 `idempotency_in_progress`, 429 other than `daily_cap`, 502,
  503 (including `busy`), 504 and network errors, only when Retry-After is at most 30
  seconds (backing off 0.5 s, 1 s, 2 s when there is none). Retries of reads are
  unchanged.
- 409 responses raise `ConflictError` and 423 responses `StoreSuspendedError` instead
  of a plain `ShopError`.

## [0.2.0] - 2026-11-02

### Added

- `verify_webhook(body, headers, secret)` for the store's signed webhooks: it checks the
  `Shop-Webhook-Signature` (`v1=` HMAC-SHA256 over `timestamp.body`, compared in constant
  time, any of several values may match), refuses timestamps more than 5 minutes away, reads
  headers without regard to case, and returns a `WebhookEvent`. `WebhookVerificationError`
  marks anything that is not genuine; `compute_signature` is exposed for tests.
- `contract/merchant-webhooks-v1.json`: the JSON Schema of every event (`order.paid`,
  `order.refunded`, `ticket.created`, `stock.low`, `webhook.test`) and tests that keep
  `WebhookEvent` in step with it.
- Example: a standard-library webhook receiver (`examples/webhook_receiver.py`).

## [0.1.0] - 2026-11-01

First release, for merchant API contract version 1.

### Added

- `Shop` (sync, httpx) and `AsyncShop` (async) clients with the same surface:
  `store()`, `attention()`, `categories`, `items`, `stock`, `orders`,
  `payments` and `reports.summary()`.
- `iter()` on every list resource, following `next_cursor`.
- Pydantic v2 models for every response schema; unknown fields are ignored
  and enum-like values are plain strings, for forward compatibility.
- Exceptions: `ShopError` and `AuthenticationError`, `PermissionDeniedError`,
  `NotFoundError`, `BadRequestError` (with `fields`), `RateLimitError` (with
  `retry_after`), `ServerError`, `ConnectionError`.
- Retries for 429 (honouring Retry-After, capped at 30 s), 502/503/504 and
  transport errors, with 0.5 s / 1 s / 2 s backoff.
- Configuration from `SHOP_API_URL` and `SHOP_API_TOKEN`.
- The OpenAPI contract and tests that keep the client in step with it.
- Examples: daily sales, low stock, orders to CSV.

[0.1.0]: https://github.com/ApexAiOfficial/shop-sdk/releases/tag/v0.1.0
