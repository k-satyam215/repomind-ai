import hashlib

import pytest

from src.utils.ci_workflow import build_verification_report, triage_ci_log


def test_ci_triage_uses_first_recognized_line_and_excludes_raw_output():
    log = "setup\n\x1b[31mModuleNotFoundError: private-package\x1b[0m\nAssertionError: later"
    result = triage_ci_log(log)
    assert (result["category"], result["line"]) == ("Missing dependency", 2)
    assert "private-package" not in str(result)


def test_ci_triage_reports_unknown_output_without_guessing():
    assert triage_ci_log("Process completed with exit code 1.")["line"] is None


@pytest.mark.parametrize(("exit_code", "expected"), [(None, "not_run"), (0, "passed"), (1, "failed")])
def test_verification_report_is_attributed_and_bound_to_patch(exit_code, expected):
    patch = b"--- a/module.py\n+++ b/module.py\n"
    report = build_verification_report("a" * 40, "python -m pytest", exit_code, patch)
    assert report["status"] == expected
    assert report["source"] == "developer_reported"
    assert report["patch_sha256"] == hashlib.sha256(patch).hexdigest()
    assert "--- a/" not in str(report)
