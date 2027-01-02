"""The nightly workflow reports each of its jobs, and runs each model test.

A person closes the issue of a failed model test. A later pass uses other inputs.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import yaml

_ROOT = Path(__file__).resolve().parents[2]
_MODELS = sorted((_ROOT / "tests" / "unit").glob("test_*_model.py"))


def _jobs() -> dict:
    path = _ROOT / ".github" / "workflows" / "ha-beta.yml"
    return yaml.safe_load(path.read_text(encoding="utf-8"))["jobs"]


def _test_jobs() -> set[str]:
    return set(_jobs()) - {"report", "close-on-recovery"}


def _script(name: str) -> str:
    (step,) = _jobs()[name]["steps"]
    return step["with"]["script"]


def _run_models(tmp_path: Path, fail_on: int) -> tuple[int, list[list[str]]]:
    """Run the job's command with a fake ``python``. Give its exit code and calls."""
    fake = tmp_path / "python"
    fake.write_text(
        '#!/bin/sh\necho "$@" >> "$CALLS"\n[ "$(wc -l < "$CALLS")" -ne "$FAIL_ON" ]\n',
        encoding="utf-8",
    )
    fake.chmod(0o755)
    calls = tmp_path / f"calls{fail_on}"
    env = {
        **os.environ,
        "PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}",
        "CALLS": str(calls),
        "FAIL_ON": str(fail_on),
    }
    # GitHub runs a step with no `shell` key as `bash -e`.
    run = _jobs()["models"]["steps"][-1]["run"]
    done = subprocess.run(
        ["bash", "-e", "-c", run], cwd=_ROOT, env=env, capture_output=True, check=False
    )
    lines = calls.read_text(encoding="utf-8").splitlines()
    return done.returncode, [line.split() for line in lines]


def test_the_report_counts_each_test_job() -> None:
    assert set(_jobs()["report"]["needs"]) == _test_jobs()
    # The script names the jobs of each issue. A job that it does not name is lost.
    script = _script("report")
    for job in _test_jobs():
        assert f"'{job}'" in script, job
    # A job that timed out ends as `cancelled`.
    assert "['failure', 'cancelled'].includes(needs[job].result)" in script


def test_a_pass_of_the_models_closes_no_issue() -> None:
    close = _jobs()["close-on-recovery"]
    assert set(close["needs"]) == _test_jobs() - {"models"}
    for job in close["needs"]:
        assert f"needs.{job}.result == 'success'" in close["if"], job
    assert "stateful-search-failure" in _script("report")
    assert "stateful-search-failure" not in _script("close-on-recovery")


def test_the_job_runs_each_model_with_random_inputs(tmp_path: Path) -> None:
    code, calls = _run_models(tmp_path, fail_on=0)
    assert code == 0 and len(calls) >= 20
    models = [path.relative_to(_ROOT).as_posix() for path in _MODELS]
    assert models
    for call in calls:
        assert [arg for arg in call if arg.endswith(".py")] == models
        # With `CI` set, Hypothesis uses the same inputs in each run without this.
        assert "--hypothesis-profile=default" in call


def test_the_job_fails_if_1_run_fails(tmp_path: Path) -> None:
    code, calls = _run_models(tmp_path, fail_on=3)
    assert code != 0 and len(calls) == 3
