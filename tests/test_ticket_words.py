"""0.13.1: a reply that repeats another buyer's words waits for the owner (API revision 2026-12-30)."""

import inspect
import json
from pathlib import Path

import pytest

import apexai_shop
from apexai_shop import async_client, client

ROOT = Path(__file__).resolve().parents[1]
RULE = "40 or more characters in a row of another buyer's recent ticket"


@pytest.mark.parametrize("module", [client, async_client])
def test_the_reply_calls_name_the_rule(module):
    replies = [cls.reply for _, cls in inspect.getmembers(module, inspect.isclass) if cls.__module__ == module.__name__ and "reply" in vars(cls)]
    assert len(replies) == 1
    assert RULE in " ".join(inspect.getdoc(replies[0]).split())


def test_the_contract_copies_name_the_rule():
    api = json.loads((ROOT / "contract/merchant-api-v1.json").read_text(encoding="utf-8"))
    route = next(path["post"] for name, path in api["paths"].items() if name.endswith("/tickets/{ticket_id}/replies"))
    mcp = json.loads((ROOT / "contract/merchant-mcp-v1.json").read_text(encoding="utf-8"))
    tool = next(one for one in mcp["tools"] if one["name"] == "reply_ticket")
    assert RULE in route["description"] and RULE in tool["description"]
    assert mcp["api_revision"] == "2026-12-30"


def test_the_readme_says_why_a_reply_waits():
    readme = " ".join((ROOT / "README.md").read_text(encoding="utf-8").split())
    assert "`the reply repeats another customer's message`" in readme
    assert "when the reply holds a link, contact details or another buyer's words" in readme


def test_the_version_is_0_13_1():
    assert apexai_shop.__version__ == "0.13.1"
    assert 'version = "0.13.1"' in (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert "shop-sdk@v0.13.1" in (ROOT / "README.md").read_text(encoding="utf-8")
    changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    entry = changelog[changelog.index("## [0.13.1]"):changelog.index("## [0.13.0]")]
    assert "revision 2026-12-30" in " ".join(entry.split())
