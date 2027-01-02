"""Each signed-in user can read a repair issue, so it holds nothing private."""

from __future__ import annotations

import ast
import json
from pathlib import Path

ROOT = Path(__file__).parents[2] / "custom_components" / "home_keeper_library"
# The versions of Home Keeper.
PUBLIC_PLACEHOLDERS = {"placeholders(reason)"}


def _issue_calls() -> list[ast.Call]:
    return [
        node
        for path in sorted(ROOT.glob("*.py"))
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
        if isinstance(node, ast.Call)
        and ast.unparse(node.func).endswith("async_create_issue")
    ]


def test_an_issue_has_no_private_data() -> None:
    calls = _issue_calls()
    assert len(calls) == 2
    for call in calls:
        values = {word.arg: ast.unparse(word.value) for word in call.keywords}
        assert "data" not in values
        texts = values.get("translation_placeholders")
        assert texts is None or texts in PUBLIC_PLACEHOLDERS


def test_the_title_of_a_question_needs_no_placeholder() -> None:
    for path in (ROOT / "strings.json", *(ROOT / "translations").glob("*.json")):
        issues = json.loads(path.read_text(encoding="utf-8"))["issues"]
        assert "{" not in issues["wishlist_books_gone"]["title"], path.name
