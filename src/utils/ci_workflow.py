"""Classify common CI failures and record externally reported verification."""

import hashlib
import re
from datetime import datetime, timezone

MAX_LOG_CHARS = 100_000
MAX_PATCH_BYTES = 1_000_000
_ANSI = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")
_RULES = (
    ("Missing dependency", r"ModuleNotFoundError:|Cannot find module|error\[E043[23]\]",
     "Check the failing job's install step and confirm the dependency is declared in the correct workspace."),
    ("Lockfile mismatch", r"ERR_PNPM_OUTDATED_LOCKFILE|npm ci.*(?:in sync|lockfile)|YN0028",
     "Compare the manifest and lockfile in the failing commit using the project's declared package manager."),
    ("Type or compile error", r"error TS\d{4}:|SyntaxError:|error\[E\d{4}\]:",
     "Open the compiler-reported location and reproduce with the same compiler version and configuration."),
    ("Test assertion", r"AssertionError:|^FAILED\s+\S+::|^FAIL\s+\S+\.(?:test|spec)\.",
     "Run the failing test in the same environment and compare its expected and actual output."),
    ("Missing configuration",
     r"(?:missing|required) environment variable|environment variable .* (?:not set|is required)",
     "Compare required variable names with the failing job's configuration."),
    ("Resource or timeout", r"out of memory|heap limit|(?:test|job|command) timed out|exit code 137",
     "Check the runner's timeout, memory limit and the step that was active when it stopped."),
)
_PATTERNS = [(title, re.compile(pattern, re.I), next_step) for title, pattern, next_step in _RULES]


def triage_ci_log(log: str) -> dict:
    if len(log) > MAX_LOG_CHARS:
        raise ValueError("Paste a failing log section of up to 100,000 characters.")

    for number, raw in enumerate(log.splitlines(), 1):
        line = _ANSI.sub("", raw).strip()
        for title, pattern, next_step in _PATTERNS:
            match = pattern.search(line)
            if match:
                return {"category": title, "line": number, "next_step": next_step}
    return {"category": "No recognized failure", "line": None,
            "next_step": "Check the first failed CI step and paste the surrounding output."}


def build_verification_report(commit: str, command: str, exit_code: int | None, patch: bytes | None) -> dict:
    commit = commit.strip().lower()
    command = command.strip()
    if not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", commit):
        raise ValueError("Enter the full Git commit SHA for the working tree's base revision.")
    if not command or len(command) > 500 or "\n" in command or "\r" in command:
        raise ValueError("Enter a single command of up to 500 characters.")
    if patch is not None and not 0 < len(patch) <= MAX_PATCH_BYTES:
        raise ValueError("Attach a nonempty patch up to 1 MB.")

    return {
        "schema_version": 1,
        "source": "developer_reported",
        "recorded_at_utc": datetime.now(timezone.utc).isoformat(),
        "base_commit": commit,
        "patch_sha256": hashlib.sha256(patch).hexdigest() if patch is not None else None,
        "command": command,
        "exit_code": exit_code,
        "status": "not_run" if exit_code is None else "passed" if exit_code == 0 else "failed",
    }
