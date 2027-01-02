"""Unit tests for the rules of the passes of a sync."""

from __future__ import annotations

import ex.passes as p
import pytest

NOTHING = p.PassResult()
CHANGED = p.PassResult(changed=True)
FAILED = p.PassResult(failed=True)


def _run(passes: p.Passes, results: list[p.PassResult], requests: int = 0) -> p.Next:
    """Run a pass for each result. The first *requests* ones get a request."""
    passes.start_run()
    for number, result in enumerate(results, start=1):
        passes.begin()
        if number <= requests:
            passes.request()
        step = passes.end(result)
        if number < len(results):
            assert step is p.Next.PASS, number
    return step


def test_a_pass_that_changed_something_starts_the_next_one() -> None:
    assert _run(p.Passes(2), [NOTHING]) is p.Next.NOTHING
    assert _run(p.Passes(2), [CHANGED]) is p.Next.PASS
    assert _run(p.Passes(2), [CHANGED, CHANGED]) is p.Next.NOTHING
    assert _run(p.Passes(), [CHANGED] * 9) is p.Next.PASS
    assert _run(p.Passes(), [CHANGED] * 10) is p.Next.NOTHING


def test_a_request_during_a_pass_is_not_lost() -> None:
    passes = p.Passes(2)
    passes.request()
    assert _run(passes, [NOTHING]) is p.Next.NOTHING, "the pass sees what came before"
    assert _run(passes, [NOTHING], 1) is p.Next.PASS
    assert _run(passes, [NOTHING] * 10, 9) is p.Next.NOTHING
    assert _run(passes, [NOTHING] * 10, 10) is p.Next.RETRY
    assert _run(passes, [NOTHING]) is p.Next.NOTHING, "a new run counts from the start"


@pytest.mark.parametrize("before", [[], [CHANGED]])
def test_an_error_gives_a_new_try_later(before) -> None:
    assert _run(p.Passes(2), [*before, FAILED]) is p.Next.RETRY
    assert _run(p.Passes(2), [FAILED], 1) is p.Next.PASS, "a request does not wait"
    both = p.PassResult(changed=True, failed=True)
    assert _run(p.Passes(2), [both, NOTHING]) is p.Next.NOTHING
