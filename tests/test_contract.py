"""The client must match contract/merchant-api-v1.json exactly."""

from __future__ import annotations

import re
import typing

import pytest
from pydantic import BaseModel

from apexai_shop import models
from apexai_shop._core import IDEMPOTENCY_HEADER, IDEMPOTENCY_KEY_PATTERN, confirmable, next_page_query
from apexai_shop._operations import OPERATIONS
from conftest import API_REVISION, SAMPLES

#: Error bodies become exceptions, not models.
ERROR_SCHEMAS = {"Error", "InvalidRequest", "WriteError"}
SDK_ONLY_MODELS = {"KeyImportBatch", "KeyImportSummary"}

def _operations(contract):
    for path, methods in contract["paths"].items():
        for method, op in methods.items():
            yield method.upper(), path, op


def _ref_name(schema):
    """The schema name a ``$ref`` (possibly inside ``anyOf`` with null) points to, or None."""
    if "$ref" in schema:
        return schema["$ref"].rsplit("/", 1)[-1]
    for option in schema.get("anyOf", []):
        if "$ref" in option:
            return option["$ref"].rsplit("/", 1)[-1]
    return None


def _body_schema_name(op):
    body = op.get("requestBody")
    if body is None:
        return None
    return _ref_name(body["content"]["application/json"]["schema"])


def _request_body_schemas(contract):
    """Schemas used only as request bodies: the operations table's body fields, not models."""
    names = {_body_schema_name(op) for _, _, op in _operations(contract)}
    return names - {None}


def _schemas(contract):
    excluded = ERROR_SCHEMAS | _request_body_schemas(contract)
    return {
        name: schema
        for name, schema in contract["components"]["schemas"].items()
        if name not in excluded
    }


def test_contract_is_version_1(contract):
    assert contract["info"]["version"] == "1"
    assert contract["servers"] == [{"url": "/api/merchant/v1"}]


def test_operation_table_matches_contract_paths(contract):
    in_contract = {(method, path) for method, path, _ in _operations(contract)}
    in_table = {(op.method, op.path) for op in OPERATIONS.values()}
    assert in_table == in_contract
    assert len(OPERATIONS) == len(in_contract) == 75


def test_operation_ids_match(contract):
    for method, path, op in _operations(contract):
        assert op["operationId"] in OPERATIONS, op["operationId"]
        assert OPERATIONS[op["operationId"]][:2] == (method, path)


def test_query_and_path_params_match(contract):
    for _, path, op in _operations(contract):
        params = op.get("parameters", [])
        query = {p["name"] for p in params if p["in"] == "query"}
        path_params = {p["name"] for p in params if p["in"] == "path"}
        table = OPERATIONS[op["operationId"]]
        assert set(table.query) == query, op["operationId"]
        assert len(table.query) == len(set(table.query))
        assert set(re.findall(r"{(\w+)}", table.path)) == path_params


def test_body_fields_match_request_body(contract):
    schemas = contract["components"]["schemas"]
    for method, _, op in _operations(contract):
        table = OPERATIONS[op["operationId"]]
        name = _body_schema_name(op)
        if name is None:
            assert "requestBody" not in op, op["operationId"]
            assert table.body == (), op["operationId"]
            continue
        assert set(table.body) == set(schemas[name]["properties"]), op["operationId"]
        assert len(table.body) == len(set(table.body))


def test_nullable_body_fields_are_optional(contract):
    """The client omits a ``None`` body field ("leave as it is"), which equals null only
    when the field is optional. A required nullable field would need an explicit null."""
    schemas = contract["components"]["schemas"]
    checked = 0
    for _, _, op in _operations(contract):
        name = _body_schema_name(op)
        if name is None:
            continue
        schema = schemas[name]
        for field, prop in schema["properties"].items():
            if _nullable(prop):
                checked += 1
                assert field not in schema.get("required", []), (op["operationId"], field)
    assert checked > 0


def test_operation_write_classification(contract):
    for method, _, op in _operations(contract):
        table = OPERATIONS[op["operationId"]]
        assert table.is_write == (method != "GET"), op["operationId"]
        if method == "GET":
            assert "requestBody" not in op, op["operationId"]
    assert {op.method for op in OPERATIONS.values()} == {"GET", "POST", "PATCH"}


def test_writes_take_the_idempotency_key_header(contract):
    for method, _, op in _operations(contract):
        headers = {p["name"]: p for p in op.get("parameters", []) if p["in"] == "header"}
        if method == "GET":
            assert IDEMPOTENCY_HEADER not in headers, op["operationId"]
            assert not OPERATIONS[op["operationId"]].uses_idempotency_key
            continue
        declared = IDEMPOTENCY_HEADER in headers
        assert OPERATIONS[op["operationId"]].uses_idempotency_key == declared
        if not declared:
            assert IDEMPOTENCY_HEADER not in headers
            continue
        header = headers[IDEMPOTENCY_HEADER]
        assert header["required"] is False
        patterns = [o["pattern"] for o in header["schema"]["anyOf"] if "pattern" in o]
        assert patterns == [IDEMPOTENCY_KEY_PATTERN.pattern], op["operationId"]
    assert {"stage_key_import"} == {
        op["operationId"]
        for method, _, op in _operations(contract)
        if method != "GET"
        and IDEMPOTENCY_HEADER
        not in {p["name"] for p in op.get("parameters", []) if p["in"] == "header"}
    }


def test_confirmable_writes_send_confirmation_in_the_body(contract):
    """Every two-step write (a ``Confirm`` body, or a 202 preview) takes ``confirmation``,
    and the client binds ``confirm()`` exactly for those."""
    two_step = set()
    for _, _, op in _operations(contract):
        preview_202 = "confirmation_required" in op["responses"].get("202", {}).get("description", "")
        if _body_schema_name(op) == "Confirm" or preview_202:
            two_step.add(op["operationId"])
    assert two_step, "no two-step write found: the selection matched nothing"
    for operation_id in two_step:
        assert "confirmation" in OPERATIONS[operation_id].body, operation_id
    assert {operation_id for operation_id in OPERATIONS if confirmable(operation_id)} == two_step


def test_write_answers_and_errors_are_documented(contract):
    for method, _, op in _operations(contract):
        if method == "GET":
            continue
        responses = op["responses"]
        answer = _ref_name(responses["200"]["content"]["application/json"]["schema"])
        assert issubclass(getattr(models, answer), models.WriteAnswer), op["operationId"]
        if "202" in responses:
            assert _ref_name(responses["202"]["content"]["application/json"]["schema"]) == answer
        for status in ("400", "403", "404", "409", "422", "423", "429", "503"):
            schema = responses[status]["content"]["application/json"]["schema"]
            assert _ref_name(schema) == "WriteError", (op["operationId"], status)


def test_every_schema_has_a_model(contract):
    for name in _schemas(contract):
        model = getattr(models, name, None)
        assert isinstance(model, type) and issubclass(model, BaseModel), name
        assert name in models.__all__


def test_no_model_without_a_schema(contract):
    names = set(_schemas(contract)) | SDK_ONLY_MODELS
    for name in models.__all__:
        assert name in names, name


@pytest.mark.parametrize("name", sorted(set(models.__all__) - SDK_ONLY_MODELS))
def test_model_fields_match_schema(contract, name):
    schema = contract["components"]["schemas"][name]
    model = getattr(models, name)
    assert set(model.model_fields) == set(schema["properties"])
    for field in schema.get("required", []):
        assert model.model_fields[field].is_required(), f"{name}.{field}"


def _nullable(prop) -> bool:
    if prop.get("type") == "null":
        return True
    return any(option.get("type") == "null" for option in prop.get("anyOf", []))


def _is_datetime(prop) -> bool:
    if prop.get("format") == "date-time":
        return True
    return any(option.get("format") == "date-time" for option in prop.get("anyOf", []))


@pytest.mark.parametrize("name", sorted(set(models.__all__) - SDK_ONLY_MODELS))
def test_model_nullability_and_datetimes_match_schema(contract, name):
    from datetime import datetime

    schema = contract["components"]["schemas"][name]
    model = getattr(models, name)
    hints = typing.get_type_hints(model)
    for field, prop in schema["properties"].items():
        args = typing.get_args(hints[field])
        allows_none = hints[field] is type(None) or type(None) in args
        assert allows_none == _nullable(prop), f"{name}.{field}"
        if _is_datetime(prop):
            assert hints[field] is datetime or datetime in args, f"{name}.{field}"


def test_models_ignore_unknown_fields_and_values():
    payload = dict(SAMPLES["list_items"]["data"][0], status="archived", new_field=1)
    item = models.ItemSummary.model_validate(payload)
    assert item.status == "archived"
    assert not hasattr(item, "new_field")


def test_test_samples_cover_every_operation_and_validate(contract):
    """The fixtures the other tests use are valid 200 bodies for their operation."""
    assert set(SAMPLES) == set(OPERATIONS)
    for _, _, op in _operations(contract):
        ref = op["responses"]["200"]["content"]["application/json"]["schema"]["$ref"]
        model = getattr(models, ref.rsplit("/", 1)[-1])
        model.model_validate(SAMPLES[op["operationId"]])


def _write_answer_names(contract):
    """The answer schema of every write, from its 200 response."""
    return {
        _ref_name(op["responses"]["200"]["content"]["application/json"]["schema"])
        for method, _, op in _operations(contract)
        if method != "GET"
    }


def test_write_answer_subclasses_only_type_the_result(contract):
    """Each operation's answer is the WriteAnswer envelope with a typed ``result``."""
    base = contract["components"]["schemas"]["WriteAnswer"]
    names = _write_answer_names(contract)
    assert names >= {
        "CategoryAnswer",
        "CategoryMoveAnswer",
        "CategoryDeleteAnswer",
        "KeyStageAnswer",
        "KeyImportAnswer",
        "KeysVoidAnswer",
        "HoldsReleaseAnswer",
        "TicketReplyAnswer",
        "TicketCloseAnswer",
        "DownloadsRestoreAnswer",
        "BroadcastAnswer",
        "BundleAnswer",
        "FileRequestAnswer",
        "RepriceAnswer",
        "VariantAnswer",
        "ReviewStateAnswer",
        "ReviewResponseAnswer",
        "CustomOrderAnswer",
        "MembershipPlanAnswer",
        "VersionLabelAnswer",
        "OfferAnswer",
        "QtyTiersAnswer",
        "ReferralProgramAnswer",
        "CustomerTagAnswer",
        "CustomerNoteAnswer",
        "CustomerBlockAnswer",
        "CustomerUnblockAnswer",
    }
    for name in names:
        schema = contract["components"]["schemas"][name]
        assert set(schema["properties"]) == set(base["properties"]), name
        assert schema["required"] == base["required"], name
        model = getattr(models, name)
        assert issubclass(model, models.WriteAnswer), name
        result_schema = _ref_name(schema["properties"]["result"])
        result_hint = typing.get_type_hints(model)["result"]
        assert getattr(models, result_schema) in typing.get_args(result_hint), name


def test_confirmable_writes_are_exactly_the_two_step_ones_by_name(contract):
    """Pins which writes preview first, so a contract change cannot move one silently."""
    assert {operation_id for operation_id in OPERATIONS if confirmable(operation_id)} == {
        "delete_category",
        "delete_item",
        "reprice_items",
        "update_coupon",
        "void_keys",
        "release_key_holds",
        "withhold_review",
        "respond_review",
        "clarify_custom_order",
        "reject_custom_order",
        "set_membership_price",
        "set_membership_active",
        "tag_customer",
        "untag_customer",
        "add_customer_note",
    }


def test_approval_only_writes_have_a_pending_202(contract):
    """Writes that can wait for the owner but never preview: a 202 that is only pending_approval."""
    approval_only = set()
    for method, _, op in _operations(contract):
        description = op["responses"].get("202", {}).get("description", "")
        if "pending_approval" in description and "confirmation_required" not in description:
            approval_only.add(op["operationId"])
    assert "publish_review" in approval_only
    # Revision 2027-01-01: buyers read the store's answer to a review, so it previews first.
    assert "respond_review" not in approval_only
    # Revision 2026-12-24: a new offer or new quantity tiers can wait for the owner;
    # ending an offer never does.
    assert {"create_offer", "set_qty_tiers"} <= approval_only
    # Revision 2026-12-26: a more generous loyalty change waits for the owner; it never previews.
    assert "update_loyalty" in approval_only
    # Revision 2026-12-27: a translation with a link or contact details waits for the owner; it never previews.
    assert "set_item_translation" in approval_only
    # Revision 2026-12-29: a block and an unblock always wait for the owner; they never preview.
    assert {"block_customer", "unblock_customer"} <= approval_only
    # Revision 2026-12-31: switching the sale messages off waits for the owner; the write never previews.
    assert "update_sale_messages" in approval_only
    # Revision 2027-01-05: a referral program that gives more away waits for the owner; the write never previews.
    assert "update_referral_program" in approval_only
    # And a membership plan: switched on it waits for the owner, switched off it previews.
    switched = contract["paths"]["/membership-plans/{plan_id}/active"]["post"]["responses"]["202"]["description"]
    assert "confirmation_required" in switched and "pending_approval" in switched
    assert "202" not in contract["paths"]["/offers/{offer_id}/end"]["post"]["responses"]
    for operation_id in approval_only:
        assert not confirmable(operation_id), operation_id


def test_a44_reads_take_their_documented_filters(contract):
    assert OPERATIONS["list_reviews"].query == ("status", "item_id", "rating", "limit", "cursor")
    assert OPERATIONS["list_custom_orders"].query == ("status", "limit", "cursor")
    assert OPERATIONS["list_membership_plans"].query == ()
    statuses = {
        p["name"]: p["schema"]
        for p in contract["paths"]["/reviews"]["get"]["parameters"]
        if p["in"] == "query"
    }
    assert statuses["status"]["enum"] == ["queue", "public", "hidden", "removed", "all"]
    assert statuses["status"]["default"] == "all"  # "queue" before revision 2027-01-01, where nothing waits any more


def test_webhook_contract_has_the_same_revision_as_the_samples(contract):
    import json
    from conftest import CONTRACT_PATH

    webhooks = json.loads(
        (CONTRACT_PATH.parent / "merchant-webhooks-v1.json").read_text(encoding="utf-8")
    )
    assert webhooks["x-api-revision"] == SAMPLES["get_store"]["api_revision"] == API_REVISION


def test_item_version_label_is_optional_and_nullable(contract):
    for name in ("ItemDetail", "Bundle"):
        schema = contract["components"]["schemas"][name]
        assert "version_label" in schema["properties"]
        assert "version_label" not in schema.get("required", [])
        assert not models.ItemDetail.model_fields["version_label"].is_required()


# --- scopes: the docstrings must name what the contracts require ------------

#: The operations added in API revision 2026-11-05 (A4.4): each SDK method that
#: reaches one must say which scopes it needs.
A44_OPERATIONS = {
    "list_reviews",
    "get_review",
    "publish_review",
    "withhold_review",
    "respond_review",
    "list_custom_orders",
    "get_custom_order",
    "clarify_custom_order",
    "reject_custom_order",
    "list_membership_plans",
    "set_membership_price",
    "set_membership_active",
    "set_version_label",
}
_SCOPE = re.compile(r"``([a-z_]+:(?:read|write))``")
_NEEDS = re.compile(r"Needs\s+(.*?)(?:\.\s|\.$|;)", re.S)
_CLIENT_SOURCES = ("client.py", "async_client.py")


def _mcp_contract():
    import json
    from conftest import CONTRACT_PATH

    return json.loads(
        (CONTRACT_PATH.parent / "merchant-mcp-v1.json").read_text(encoding="utf-8")
    )


def _required_scopes(contract, mcp):
    """Operation id -> the scopes a token needs, from the two contracts.

    The MCP contract maps each tool (named like the operation) to its main
    scope; an operation that also needs ``pricing:write`` or ``customers:read``
    says so in its API description ("Needs pricing:write ...").
    """
    required = {}
    for _, _, op in _operations(contract):
        operation_id = op["operationId"]
        scope = mcp["scopes"][operation_id]
        needs = {scope} if scope else set()
        needs |= set(re.findall(r"\bNeeds (pricing:write|customers:read)\b", op.get("description", "")))
        required[operation_id] = needs
    return required


def _operation_ids(node):
    import ast

    return {
        c.value
        for c in ast.walk(node)
        if isinstance(c, ast.Constant) and isinstance(c.value, str) and c.value in OPERATIONS
    }


def _documented_methods():
    """(source, class, method, operation ids reached, scopes its docstring names or None).

    A method reaches the operations it names and those of the methods of its
    own class it calls (``reviews.queue`` pages through ``iter``,
    ``membership_plans.get`` reads ``list``).
    """
    import ast
    from pathlib import Path

    import apexai_shop

    package = Path(apexai_shop.__file__).resolve().parent
    for source in _CLIENT_SOURCES:
        tree = ast.parse((package / source).read_text(encoding="utf-8"))
        for cls in (n for n in tree.body if isinstance(n, ast.ClassDef)):
            methods = {
                n.name: n
                for n in cls.body
                if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
            }
            for name, method in methods.items():
                if name.startswith("_"):
                    continue
                operation_ids = _operation_ids(method)
                for call in ast.walk(method):
                    if (
                        isinstance(call, ast.Call)
                        and isinstance(call.func, ast.Attribute)
                        and isinstance(call.func.value, ast.Name)
                        and call.func.value.id == "self"
                        and call.func.attr in methods
                    ):
                        operation_ids |= _operation_ids(methods[call.func.attr])
                if not operation_ids:
                    continue
                needs = _NEEDS.search(ast.get_docstring(method) or "")
                scopes = set(_SCOPE.findall(needs.group(1))) if needs else None
                yield source, cls.name, name, operation_ids, scopes


def test_mcp_contract_scopes_every_operation(contract):
    mcp = _mcp_contract()
    assert mcp["api_revision"] == API_REVISION
    assert set(mcp["scopes"]) == {tool["name"] for tool in mcp["tools"]} == set(OPERATIONS)
    required = _required_scopes(contract, mcp)
    # The scopes the A4.4 design settled, as the contracts state them.
    assert required["list_reviews"] == required["get_review"] == {"reviews:read"}
    assert required["respond_review"] == {"reviews:write"}
    assert required["list_custom_orders"] == {"custom_orders:read"}
    assert required["reject_custom_order"] == {"custom_orders:write"}
    assert required["list_membership_plans"] == {"catalog:read"}
    assert required["set_membership_active"] == required["set_version_label"] == {"catalog:write"}
    assert required["set_membership_price"] == {"catalog:write", "pricing:write"}
    assert required["list_access_chats"] == required["get_outside_payments"] == {"catalog:read"}
    assert required["list_outside_orders"] == required["get_outside_order"] == {"orders:read"}
    assert required["list_staff"] == {"staff:read"}
    # Revision 2026-12-24: an offer is a public price, read under catalog:read; every
    # offer or tier write sets prices, so it needs pricing:write besides catalog:write.
    assert required["list_offers"] == required["get_offer"] == {"catalog:read"}
    assert required["create_offer"] == required["end_offer"] == required["set_qty_tiers"] == {
        "catalog:write",
        "pricing:write",
    }
    # Revision 2026-12-25: the back-in-stock count is a stock read; a free item is a price.
    assert required["get_item_stock_alerts"] == required["get_item_stock"] == {"inventory:read"}
    assert required["create_item"] == {"catalog:write", "pricing:write"}
    # Revision 2026-12-26: loyalty points take Stars off what buyers pay, so their terms are a price.
    assert required["update_loyalty"] == {"catalog:write", "pricing:write"}
    # Revision 2026-12-27: a translation is catalog text, never a price.
    assert required["set_item_translation"] == {"catalog:write"}
    # Revision 2026-12-31: how the owner hears of sales touches no price and no buyer.
    assert required["update_sale_messages"] == {"catalog:write"}
    # Revision 2027-01-05: the referral program takes Stars off what buyers pay, so it is a price.
    assert required["update_referral_program"] == {"catalog:write", "pricing:write"}
    # Revision 2026-12-29: who a customer is stays behind customers:read, for the writes too.
    assert required["list_customers"] == required["get_customer"] == {"customers:read"}
    for operation_id in ("tag_customer", "untag_customer", "add_customer_note", "block_customer", "unblock_customer"):
        assert required[operation_id] == {"support:write", "customers:read"}, operation_id


def test_staff_read_is_the_staff_lists_scope_alone_and_staff_only_read(contract):
    """Scopes version 3 (Shop Bot 0.15.0) adds ``staff:read`` for the staff list and nothing else;
    staff are invited, changed and removed only in the store bot's chat, so no route writes them."""
    required = _required_scopes(contract, _mcp_contract())
    assert {op for op, needs in required.items() if "staff:read" in needs} == {"list_staff"}
    staff_routes = {path: set(methods) for path, methods in contract["paths"].items() if "staff" in path}
    assert staff_routes == {"/staff": {"get"}}
    assert OPERATIONS["list_staff"] == ("GET", "/staff", (), (), False)


def test_docstring_scopes_match_the_contracts(contract):
    required = _required_scopes(contract, _mcp_contract())
    checked = set()
    for source, cls, name, operation_ids, scopes in _documented_methods():
        if scopes is None:
            continue
        expected = set().union(*(required[o] for o in operation_ids))
        assert scopes == expected, (source, cls, name, sorted(operation_ids))
        checked.add((source, frozenset(operation_ids)))
    assert checked  # the docstring pattern still finds something


#: The operations added in API revision 2026-12-24: offers and quantity tiers.
OFFER_OPERATIONS = {"list_offers", "get_offer", "create_offer", "end_offer", "set_qty_tiers"}


def test_every_offer_method_names_its_scopes():
    """Each SDK method reaching an offer or tier operation names its scopes, in both clients,
    and every offer operation is reached by some method."""
    seen = {source: set() for source in _CLIENT_SOURCES}
    for source, cls, name, operation_ids, scopes in _documented_methods():
        if operation_ids & OFFER_OPERATIONS:
            assert scopes, f"{source} {cls}.{name} does not say which scopes it needs"
            seen[source] |= operation_ids & OFFER_OPERATIONS
    assert seen == {source: OFFER_OPERATIONS for source in _CLIENT_SOURCES}


def test_offer_operations_take_their_documented_parameters(contract):
    assert OPERATIONS["list_offers"] == ("GET", "/offers", ("status", "limit", "cursor"), (), False)
    assert OPERATIONS["get_offer"] == ("GET", "/offers/{offer_id}", (), (), False)
    assert OPERATIONS["end_offer"] == ("POST", "/offers/{offer_id}/end", (), (), True)
    assert OPERATIONS["set_qty_tiers"] == ("POST", "/items/{item_id}/qty-tiers", (), ("tiers",), True)
    status = {
        p["name"]: p["schema"]
        for p in contract["paths"]["/offers"]["get"]["parameters"]
        if p["in"] == "query"
    }["status"]
    assert (status["enum"], status["default"]) == (["current", "all"], "current")
    body = contract["components"]["schemas"]["CreateOffer"]
    assert set(body["required"]) == {"name", "percent_off", "scope", "ends_at"}
    assert body["properties"]["percent_off"]["maximum"] == 90
    tiers = contract["components"]["schemas"]["SetQtyTiers"]["properties"]["tiers"]
    assert tiers["maxItems"] == 3


def test_every_a44_method_names_its_scopes():
    seen = {source: set() for source in _CLIENT_SOURCES}
    for source, cls, name, operation_ids, scopes in _documented_methods():
        if operation_ids & A44_OPERATIONS:
            assert scopes, f"{source} {cls}.{name} does not say which scopes it needs"
            seen[source] |= operation_ids & A44_OPERATIONS
    assert seen == {source: A44_OPERATIONS for source in _CLIENT_SOURCES}


#: The operation added in API revision 2026-12-25 (free items and back-in-stock alerts).
FREE_RESTOCK_OPERATIONS = {"get_item_stock_alerts"}


def test_every_free_restock_method_names_its_scopes():
    """The back-in-stock read names its scope in both clients, and some method reaches it."""
    seen = {source: set() for source in _CLIENT_SOURCES}
    for source, cls, name, operation_ids, scopes in _documented_methods():
        if operation_ids & FREE_RESTOCK_OPERATIONS:
            assert scopes == {"inventory:read"}, f"{source} {cls}.{name}"
            seen[source] |= operation_ids & FREE_RESTOCK_OPERATIONS
    assert seen == {source: FREE_RESTOCK_OPERATIONS for source in _CLIENT_SOURCES}


def test_free_restock_operations_take_their_documented_parameters(contract):
    """A price of 0 makes an item free, and both item writes take ``free_requires_news``: optional on create
    (default false; the schema refuses unknown fields, so an older store refuses it), nullable on update."""
    assert OPERATIONS["get_item_stock_alerts"] == ("GET", "/items/{item_id}/stock-alerts", (), (), False)
    assert "free_requires_news" in OPERATIONS["create_item"].body
    assert "free_requires_news" in OPERATIONS["update_item"].body
    schemas = contract["components"]["schemas"]
    create, update = schemas["CreateItem"], schemas["UpdateItem"]
    assert create["properties"]["price_stars"]["minimum"] == 0
    assert [option.get("minimum") for option in update["properties"]["price_stars"]["anyOf"]] == [0, None]
    assert create["properties"]["free_requires_news"] == {
        "default": False,
        "description": create["properties"]["free_requires_news"]["description"],
        "title": "Free Requires News",
        "type": "boolean",
    }
    assert "free_requires_news" not in create["required"]
    assert create["additionalProperties"] is False and update["additionalProperties"] is False
    assert _nullable(update["properties"]["free_requires_news"])
    for path in ("/items", "/items/{item_id}"):
        method = "post" if path == "/items" else "patch"
        assert "not_free" in contract["paths"][path][method]["responses"]["400"]["description"], path
    stock_alerts = contract["paths"]["/items/{item_id}/stock-alerts"]["get"]
    assert set(stock_alerts["responses"]) >= {"200", "403", "404"}
    assert "A count only: never who they are." in stock_alerts["description"]


def test_every_loyalty_method_names_its_scopes():
    """The loyalty write names both its scopes in both clients, and some method reaches it."""
    seen = {source: set() for source in _CLIENT_SOURCES}
    for source, cls, name, operation_ids, scopes in _documented_methods():
        if "update_loyalty" in operation_ids:
            assert scopes == {"catalog:write", "pricing:write"}, f"{source} {cls}.{name}"
            seen[source].add("update_loyalty")
    assert seen == {source: {"update_loyalty"} for source in _CLIENT_SOURCES}


def test_the_loyalty_operation_takes_its_documented_terms(contract):
    """``PATCH /loyalty`` takes the four terms, each nullable (null leaves it as it is), refuses any other field,
    and answers the write envelope with the terms; ``GET /store`` carries them, optional for older stores."""
    assert OPERATIONS["update_loyalty"] == (
        "PATCH", "/loyalty", (), ("enabled", "rate", "max_order_pct", "hold_days"), True
    )
    schemas = contract["components"]["schemas"]
    update, terms = schemas["UpdateLoyalty"], schemas["LoyaltyTerms"]
    assert update["additionalProperties"] is False and not update.get("required")
    assert set(update["properties"]) == set(terms["properties"]) == set(terms["required"])
    for name in update["properties"]:
        assert _nullable(update["properties"][name]), name
    ranges = {name: (prop.get("minimum"), prop.get("maximum")) for name, prop in terms["properties"].items()}
    assert ranges == {"enabled": (None, None), "rate": (1, 20), "max_order_pct": (1, 50), "hold_days": (0, 60)}
    assert "one point is one Star off" in terms["description"] and "no cash value" in terms["description"]
    store = schemas["StoreInfo"]
    assert "loyalty" in store["properties"] and "loyalty" not in store["required"]
    assert _nullable(store["properties"]["loyalty"])
    order = schemas["OrderDetail"]["properties"]["loyalty_points"]
    assert (order["type"], order["default"], order["minimum"]) == ("integer", 0, 0)
    assert "loyalty_points" not in schemas["OrderSummary"]["properties"]
    patch = contract["paths"]["/loyalty"]["patch"]
    assert {"200", "202", "423"} <= set(patch["responses"])
    assert "Needs pricing:write" in patch["description"]
    assert "switching on; while on, a higher rate, a larger share or a shorter hold" in patch["description"]


def test_the_translation_method_names_its_scope():
    """The translation write names its one scope in both clients, and exactly one method reaches it."""
    reached = [
        (source, cls, name, scopes)
        for source, cls, name, operation_ids, scopes in _documented_methods()
        if "set_item_translation" in operation_ids
    ]
    assert reached == [
        ("client.py", "Items", "set_translation", {"catalog:write"}),
        ("async_client.py", "AsyncItems", "set_translation", {"catalog:write"}),
    ]


def test_the_translation_operation_takes_its_documented_arguments(contract):
    """``POST /items/{item_id}/translations`` takes a language, a nullable title, description and version, and
    ``remove`` (default false: the client sends it only when true), refuses any other field, and answers the item."""
    assert OPERATIONS["set_item_translation"] == (
        "POST", "/items/{item_id}/translations", (), ("lang", "title", "description", "version", "remove"), True
    )
    schemas = contract["components"]["schemas"]
    body = schemas["SetItemTranslation"]
    assert body["additionalProperties"] is False and body["required"] == ["lang"]
    assert body["properties"]["remove"]["default"] is False
    assert {name for name, prop in body["properties"].items() if _nullable(prop)} == {
        "title", "description", "version"
    }
    limits = {name: body["properties"][name]["anyOf"][0]["maxLength"] for name in ("title", "description")}
    assert limits == {"title": 200, "description": 3500}
    for name in ("ItemDetail", "Bundle"):
        texts = schemas[name]["properties"]["translations"]
        assert texts["type"] == "array" and _ref_name(texts["items"]) == "ItemTranslation"
        assert "translations" not in schemas[name]["required"]
    assert "translations" not in schemas["ItemSummary"]["properties"]
    write = contract["paths"]["/items/{item_id}/translations"]["post"]
    assert _ref_name(write["responses"]["200"]["content"]["application/json"]["schema"]) == "ItemAnswer"
    assert "with current" in write["responses"]["409"]["description"]
    assert "A text with a link or contact details waits for the owner's approval" in write["description"]


def test_the_referral_program_method_names_its_scopes():
    """The write names both its scopes in both clients, and exactly one method reaches it."""
    reached = [
        (source, cls, name, scopes)
        for source, cls, name, operation_ids, scopes in _documented_methods()
        if "update_referral_program" in operation_ids
    ]
    assert reached == [
        ("client.py", "ReferralProgramSetting", "update", {"catalog:write", "pricing:write"}),
        ("async_client.py", "AsyncReferralProgramSetting", "update", {"catalog:write", "pricing:write"}),
    ]


def test_the_referral_program_operation_takes_its_documented_values(contract):
    """``PATCH /referral-program`` takes five values, each nullable (null leaves it as it is), refuses any other field, the
    operator's two included, and answers the write envelope with the program; ``GET /store`` carries it, optional for older
    stores. The SDK's documents repeat these ranges and this rule."""
    values = ("enabled", "discount_pct", "reward_pct", "min_order_stars", "rewards_at_checkout")
    assert OPERATIONS["update_referral_program"] == ("PATCH", "/referral-program", (), values, True)
    schemas = contract["components"]["schemas"]
    update, program = schemas["UpdateReferralProgram"], schemas["ReferralProgram"]
    assert update["additionalProperties"] is False and not update.get("required")
    assert set(update["properties"]) == set(values)
    assert set(program["required"]) == set(program["properties"]) == {*values, "reward_cap_stars", "paused"}
    ranges = {}
    for name, prop in update["properties"].items():
        assert _nullable(prop), name
        [given] = [option for option in prop["anyOf"] if option["type"] != "null"]
        ranges[name] = (given["type"], given.get("minimum"), given.get("maximum"))
    assert ranges == {
        "enabled": ("boolean", None, None), "discount_pct": ("integer", 1, 50), "reward_pct": ("integer", 0, 50),
        "min_order_stars": ("integer", 1, 10000), "rewards_at_checkout": ("boolean", None, None),
    }
    assert "keeps the numbers of then" in program["description"]
    assert "Set by the operator" in program["properties"]["reward_cap_stars"]["description"]
    assert "The operator has paused referrals" in program["properties"]["paused"]["description"]
    store = schemas["StoreInfo"]
    assert "referral_program" not in store["required"] and _nullable(store["properties"]["referral_program"])
    assert "always present from 2027-01-05" in store["properties"]["referral_program"]["description"]
    patch = contract["paths"]["/referral-program"]["patch"]
    assert {"200", "202", "423"} <= set(patch["responses"])
    for needle in ("Needs pricing:write", "Buyers who already came through a link keep the numbers they came with",
                   "switching on; while on, a larger discount or reward or a smaller smallest order; rewards at checkout on"):
        assert needle in patch["description"], needle


def test_a_later_page_repeats_every_parameter_its_list_requires(contract):
    """The cursor holds the filters, but a required parameter must still be sent, and so must the page size."""
    paged = 0
    for methods in contract["paths"].values():
        for operation in methods.values():
            parameters = {p["name"]: p for p in operation.get("parameters", []) if p["in"] == "query"}
            if "cursor" not in parameters:
                continue
            paged += 1
            needed = {name for name, p in parameters.items() if p.get("required") or name == "limit"}
            sent = next_page_query(dict.fromkeys(parameters, "x"), "c1")
            assert sent == {**dict.fromkeys(needed, "x"), "cursor": "c1"}, operation["operationId"]
    assert paged >= 10
