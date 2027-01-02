"""Every operation of contract version 1: operation id -> method, path, query params and body fields.

Paths are relative to the API base URL (which ends in ``/api/merchant/v1``).
Reads are GETs with query parameters; writes send their body fields as JSON.
The table also records which writes carry an ``Idempotency-Key`` (staging key
text deliberately does not). Tests check it against
``contract/merchant-api-v1.json``.
"""

from __future__ import annotations

from typing import Dict, NamedTuple, Tuple


class Operation(NamedTuple):
    method: str
    path: str
    query: Tuple[str, ...] = ()
    body: Tuple[str, ...] = ()
    uses_idempotency_key: bool = False

    @property
    def is_write(self) -> bool:
        return self.method != "GET"


OPERATIONS: Dict[str, Operation] = {
    # --- reads -------------------------------------------------------------
    "get_approval": Operation("GET", "/approvals/{approval_id}"),
    "get_store": Operation("GET", "/store"),
    "needs_attention": Operation("GET", "/attention"),
    "list_categories": Operation("GET", "/categories", ("limit", "cursor")),
    "list_items": Operation("GET", "/items", ("q", "category", "status", "limit", "cursor")),
    "get_item": Operation("GET", "/items/{item_id}"),
    "list_stock": Operation("GET", "/stock", ("limit", "cursor")),
    "get_item_stock": Operation("GET", "/items/{item_id}/stock"),
    "list_orders": Operation(
        "GET",
        "/orders",
        ("status", "since", "until", "buyer", "summary", "cursor"),
    ),
    "get_order": Operation("GET", "/orders/{order_id}"),
    "list_tickets": Operation("GET", "/tickets", ("include_closed", "limit")),
    "get_ticket": Operation("GET", "/tickets/{ticket_id}"),
    "list_payments": Operation("GET", "/payments", ("cursor",)),
    "sales_summary": Operation("GET", "/reports/summary", ("days",)),
    "list_coupons": Operation("GET", "/coupons", ("status", "code", "limit", "cursor")),
    "list_reviews": Operation(
        "GET", "/reviews", ("status", "item_id", "rating", "limit", "cursor")
    ),
    "get_review": Operation("GET", "/reviews/{review_id}"),
    "list_custom_orders": Operation("GET", "/custom-orders", ("status", "limit", "cursor")),
    "get_custom_order": Operation("GET", "/custom-orders/{request_id}"),
    "list_membership_plans": Operation("GET", "/membership-plans"),
    "list_access_chats": Operation("GET", "/access-chats"),
    "list_outside_orders": Operation("GET", "/outside-orders", ("status", "limit", "cursor")),
    "get_outside_order": Operation("GET", "/outside-orders/{outside_order_id}"),
    "get_outside_payments": Operation("GET", "/outside-payments"),
    "list_staff": Operation("GET", "/staff"),
    "list_offers": Operation("GET", "/offers", ("status", "limit", "cursor")),
    "get_offer": Operation("GET", "/offers/{offer_id}"),
    "get_item_stock_alerts": Operation("GET", "/items/{item_id}/stock-alerts"),
    "list_customers": Operation("GET", "/customers", ("tag", "cursor")),
    "get_customer": Operation("GET", "/customers/{tg_user_id}"),
    # --- writes ------------------------------------------------------------
    "send_broadcast": Operation(
        "POST", "/broadcasts", body=("text",), uses_idempotency_key=True
    ),
    "cancel_broadcast": Operation(
        "POST", "/broadcasts/{broadcast_id}/cancel", uses_idempotency_key=True
    ),
    "create_bundle": Operation(
        "POST",
        "/bundles",
        body=("category_id", "price_stars", "title"),
        uses_idempotency_key=True,
    ),
    "update_bundle": Operation(
        "PATCH",
        "/bundles/{bundle_id}",
        body=("add_item_id", "remove_item_id"),
        uses_idempotency_key=True,
    ),
    "create_category": Operation("POST", "/categories", body=("title", "active"), uses_idempotency_key=True),
    "update_category": Operation(
        "PATCH", "/categories/{category_id}", body=("title", "active"), uses_idempotency_key=True
    ),
    "move_category": Operation(
        "POST", "/categories/{category_id}/move", body=("to_index",), uses_idempotency_key=True
    ),
    "delete_category": Operation(
        "POST",
        "/categories/{category_id}/delete",
        body=("confirmation",),
        uses_idempotency_key=True,
    ),
    "create_item": Operation(
        "POST",
        "/items",
        body=("category_id", "title", "description", "price_stars", "free_requires_news"),
        uses_idempotency_key=True,
    ),
    "update_item": Operation(
        "PATCH",
        "/items/{item_id}",
        body=("version", "title", "description", "price_stars", "active", "free_requires_news"),
        uses_idempotency_key=True,
    ),
    "move_item": Operation(
        "POST", "/items/{item_id}/move", body=("to_index",), uses_idempotency_key=True
    ),
    "delete_item": Operation(
        "POST", "/items/{item_id}/delete", body=("confirmation",), uses_idempotency_key=True
    ),
    "request_product_file": Operation(
        "POST",
        "/items/{item_id}/file-request",
        body=("variant_id",),
        uses_idempotency_key=True,
    ),
    "add_variant": Operation(
        "POST",
        "/items/{item_id}/variants",
        body=("label", "price_stars"),
        uses_idempotency_key=True,
    ),
    "update_variant": Operation(
        "PATCH",
        "/variants/{variant_id}",
        body=("active", "label", "note", "price_stars", "version"),
        uses_idempotency_key=True,
    ),
    "reprice_items": Operation(
        "POST",
        "/reprice",
        body=("changes", "confirmation"),
        uses_idempotency_key=True,
    ),
    "create_coupon": Operation(
        "POST",
        "/coupons",
        body=("code", "pct_off", "max_uses", "per_user_max_uses", "expires_at", "active"),
        uses_idempotency_key=True,
    ),
    "update_coupon": Operation(
        "PATCH",
        "/coupons/{code}",
        body=("active", "max_uses", "per_user_max_uses", "expires_at", "confirmation"),
        uses_idempotency_key=True,
    ),
    "stage_key_import": Operation(
        "POST", "/items/{item_id}/keys/stage", body=("keys_text",)
    ),
    "commit_key_import": Operation(
        "POST",
        "/items/{item_id}/keys/commit",
        body=("enable_key_delivery", "staged_import"),
        uses_idempotency_key=True,
    ),
    "void_keys": Operation(
        "POST",
        "/items/{item_id}/keys/void",
        body=("confirmation",),
        uses_idempotency_key=True,
    ),
    "release_key_holds": Operation(
        "POST",
        "/items/{item_id}/keys/release",
        body=("confirmation",),
        uses_idempotency_key=True,
    ),
    "reply_ticket": Operation(
        "POST",
        "/tickets/{ticket_id}/replies",
        body=("body",),
        uses_idempotency_key=True,
    ),
    "close_ticket": Operation(
        "POST", "/tickets/{ticket_id}/close", uses_idempotency_key=True
    ),
    "restore_downloads": Operation(
        "POST",
        "/orders/{order_id}/restore-downloads",
        body=("downloads",),
        uses_idempotency_key=True,
    ),
    "publish_review": Operation(
        "POST", "/reviews/{review_id}/publish", uses_idempotency_key=True
    ),
    "withhold_review": Operation(
        "POST",
        "/reviews/{review_id}/withhold",
        body=("action", "reason", "answer_number", "confirmation"),
        uses_idempotency_key=True,
    ),
    "respond_review": Operation(
        "POST",
        "/reviews/{review_id}/response",
        body=("body", "confirmation"),
        uses_idempotency_key=True,
    ),
    "clarify_custom_order": Operation(
        "POST",
        "/custom-orders/{request_id}/clarify",
        body=("question", "confirmation"),
        uses_idempotency_key=True,
    ),
    "reject_custom_order": Operation(
        "POST",
        "/custom-orders/{request_id}/reject",
        body=("reason", "confirmation"),
        uses_idempotency_key=True,
    ),
    "set_membership_price": Operation(
        "POST",
        "/membership-plans/{plan_id}/price",
        body=("price_stars", "confirmation"),
        uses_idempotency_key=True,
    ),
    "set_membership_active": Operation(
        "POST",
        "/membership-plans/{plan_id}/active",
        body=("active", "confirmation"),
        uses_idempotency_key=True,
    ),
    "set_version_label": Operation(
        "POST", "/items/{item_id}/version-label", body=("label",), uses_idempotency_key=True
    ),
    "create_offer": Operation(
        "POST",
        "/offers",
        body=("name", "percent_off", "scope", "starts_at", "ends_at", "units_cap"),
        uses_idempotency_key=True,
    ),
    "end_offer": Operation("POST", "/offers/{offer_id}/end", uses_idempotency_key=True),
    "set_qty_tiers": Operation(
        "POST", "/items/{item_id}/qty-tiers", body=("tiers",), uses_idempotency_key=True
    ),
    "set_item_translation": Operation(
        "POST",
        "/items/{item_id}/translations",
        body=("lang", "title", "description", "version", "remove"),
        uses_idempotency_key=True,
    ),
    "update_loyalty": Operation(
        "PATCH",
        "/loyalty",
        body=("enabled", "rate", "max_order_pct", "hold_days"),
        uses_idempotency_key=True,
    ),
    "update_referral_program": Operation(
        "PATCH",
        "/referral-program",
        body=("enabled", "discount_pct", "reward_pct", "min_order_stars", "rewards_at_checkout"),
        uses_idempotency_key=True,
    ),
    "update_sale_messages": Operation(
        "PATCH",
        "/sale-messages",
        body=("sale_messages",),
        uses_idempotency_key=True,
    ),
    "tag_customer": Operation(
        "POST",
        "/customers/{tg_user_id}/tags",
        body=("tag", "confirmation"),
        uses_idempotency_key=True,
    ),
    "untag_customer": Operation(
        "POST",
        "/customers/{tg_user_id}/tags/remove",
        body=("tag", "confirmation"),
        uses_idempotency_key=True,
    ),
    "add_customer_note": Operation(
        "POST",
        "/customers/{tg_user_id}/notes",
        body=("body", "confirmation"),
        uses_idempotency_key=True,
    ),
    "block_customer": Operation(
        "POST", "/customers/{tg_user_id}/block", body=("end_access",), uses_idempotency_key=True
    ),
    "unblock_customer": Operation(
        "POST", "/customers/{tg_user_id}/unblock", uses_idempotency_key=True
    ),
}
