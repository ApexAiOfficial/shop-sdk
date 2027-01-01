"""Secret-safe input handling for licence-key imports."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import List, Optional, Tuple, Union

from .errors import (
    ApprovalRequiredError,
    BadRequestError,
    ChangedError,
    ConflictError,
    ShopError,
)

MAX_KEYS_PER_BATCH = 1_000
MAX_KEYS_TEXT_CHARS = 60_000
MAX_JSON_BODY_BYTES = 60 * 1_024


def key_text(*, text: Optional[str], path: Optional[Union[str, os.PathLike[str]]]) -> str:
    """Return exactly one explicit text or UTF-8 file input."""
    if (text is None) == (path is None):
        raise TypeError("Pass exactly one of text= or path=.")
    if text is not None:
        if not isinstance(text, str):
            raise TypeError("text must be a string.")
        return text
    assert path is not None
    return Path(path).read_text(encoding="utf-8")


def _body_size(keys_text: str) -> int:
    body = json.dumps(
        {"keys_text": keys_text}, ensure_ascii=False, separators=(",", ":")
    )
    return len(body.encode("utf-8"))


def batches(keys_text: str) -> Tuple[str, ...]:
    """Split meaningful lines without ever including their text in an error."""
    lines: List[str] = []
    for line in keys_text.splitlines():
        stripped = line.strip()
        if stripped and not stripped.startswith("#"):
            lines.append(line)
    if not lines:
        raise ValueError("The licence-key input contains no key lines.")

    output: List[str] = []
    current: List[str] = []
    for line in lines:
        candidate = "\n".join((*current, line))
        fits = (
            len(current) < MAX_KEYS_PER_BATCH
            and len(candidate) <= MAX_KEYS_TEXT_CHARS
            and _body_size(candidate) < MAX_JSON_BODY_BYTES
        )
        if fits:
            current.append(line)
            continue
        if not current:
            raise ValueError(
                "A licence key is too large for the API's 60 KiB import batch limit."
            )
        output.append("\n".join(current))
        current = [line]
        candidate = line
        if (
            len(candidate) > MAX_KEYS_TEXT_CHARS
            or _body_size(candidate) >= MAX_JSON_BODY_BYTES
        ):
            raise ValueError(
                "A licence key is too large for the API's 60 KiB import batch limit."
            )
    if current:
        output.append("\n".join(current))
    return tuple(output)


#: The fixed text a staging refusal of code ``owner_import`` carries instead of the server's.
OWNER_IMPORT_MESSAGE = (
    "Only the store owner can stock these licence keys: the item does not sell keys yet, "
    "or a key holds a link, an @mention, an email or a phone number. The owner imports "
    "them with /addkeys in the bot, or the item's licence keys in the admin app."
)


#: The parameters of a staging request, as the store names them in ``fields``.
_STAGE_FIELDS = frozenset({"body", "body.keys_text", "keys_text", "path.item_id", "item_id"})
#: The codes the contract gives a staging refusal, and ``invalid_response``, which is this client's own.
_STAGE_CODES = frozenset({
    "no_keys", "too_many_keys", "nothing_to_stock", "invalid_request",
    "unauthorized", "token_expired", "token_revoked", "token_inactive",
    "insufficient_scope", "writes_disabled", "approval_required", "not_found",
    "owner_import", "idempotency_in_progress", "idempotency_key_reused", "request_too_large",
    "store_suspended", "rate_limited", "daily_cap", "busy", "telegram_unavailable",
    "invalid_response",
})  # fmt: skip


def redact_stage_error(exc: ShopError) -> None:
    """Remove whatever the server sent that might echo staged key text.

    Besides the message that is every detail an error class carries from the answer, a code the
    contract does not know (``http_<status>`` stands in for it), the request id, and the
    validation error behind an ``invalid_response``, which quotes the answer in a traceback.
    """
    if exc.status is not None and exc.code not in _STAGE_CODES:
        exc.code = f"http_{exc.status}"
    exc.request_id = None
    if isinstance(exc, BadRequestError):
        exc.fields = [name for name in exc.fields if name in _STAGE_FIELDS]
    elif isinstance(exc, ApprovalRequiredError):
        exc.reasons = []
    elif isinstance(exc, ConflictError):
        exc.current = exc.current_status = None
        if isinstance(exc, ChangedError):
            exc.preview = None
    if exc.code == "invalid_response":
        exc.__cause__ = exc.__context__ = None
    if exc.code == "owner_import":
        exc.message = OWNER_IMPORT_MESSAGE
    else:
        exc.message = "The store refused the licence-key staging request."
    exc.args = (str(exc),)


def add_import_progress(exc: ShopError, batches_committed: int) -> None:
    """Annotate a refusal without changing its useful, specific exception type."""
    exc.batches_committed = batches_committed
    exc.args = (str(exc),)
