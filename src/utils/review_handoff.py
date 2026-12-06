"""Build a plain-text report suitable for forwarding to a reviewer."""


def _line(value):
    return " ".join(str(value).splitlines())[:300]


def build_review_handoff(result: dict) -> str:
    report = result["health_report"]
    review_status = {
        "completed": "Python model review completed",
        "inventory_only": "Inventory only",
        "provider_unavailable": "Model review incomplete",
    }.get(result.get("review_status"), "Unreported")
    lines = [
        "RepoMind AI | Repository health handoff",
        "",
        f"Commit: {_line(result.get('commit_sha') or 'Unavailable')}",
        f"Review status: {review_status}",
        "Validation: Static health checks only. Builds and tests were not run by this report.",
        f"Checks: {', '.join(report['checks'])}",
        f"Files skipped: {report['skipped_count']}",
        f"Findings omitted by limit: {report['omitted_findings']}",
        "",
    ]
    for finding in report["findings"]:
        lines.extend([
            f"{_line(finding['file'])}:{finding['line']} | {_line(finding['rule'])}",
            f"Evidence: {_line(finding['evidence'])}",
            f"Next step: {_line(finding['next_step'])}",
            "",
        ])
    if not report["findings"]:
        lines.append("No findings in the files reviewed by these checks.")
    return "\n".join(lines).rstrip() + "\n"
