from pathlib import Path

from src.utils.repo_health import health_report


def fixture(root: Path, entries: dict[str, str]) -> list[str]:
    for filename, text in entries.items():
        destination = root / filename
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(text, encoding="utf-8")
    return list(entries)


def test_health_report_returns_exact_file_line_and_evidence(tmp_path):
    files = fixture(tmp_path, {
        "README.md": "# Demo\n[Setup](docs/setup.md)\n",
        ".github/workflows/ci.yml": "jobs:\n  test:\n    uses: ./.github/workflows/reusable.yml\n",
        ".python-version": "3.12\n",
        "Dockerfile": "FROM python:3.11-slim\n",
    })
    report = health_report(str(tmp_path), files)
    assert [(row["file"], row["line"], row["evidence"]) for row in report["findings"]] == [
        ("README.md", 2, "docs/setup.md"),
        (".github/workflows/ci.yml", 3, "./.github/workflows/reusable.yml"),
        ("Dockerfile", 1, "Docker Python 3.11; .python-version pins 3.12"),
    ]


def test_existing_targets_and_literal_code_are_not_reported(tmp_path):
    files = fixture(tmp_path, {
        "README.md": "[Folder](docs/)\n[Link](docs/a%20file.md)\n```md\n[Example](missing.md)\n```\n",
        "docs/a file.md": "A file.",
        ".github/workflows/ci.yml": (
            "steps:\n  - run: |\n      uses: ./example-only\n"
            "  - uses: ./.github/actions/check\n"
        ),
        ".github/actions/check/action.yml": "name: check\n",
        ".python-version": "3.12.4\n",
        "Dockerfile": "FROM python:3.12-slim\n",
    })
    assert health_report(str(tmp_path), files)["findings"] == []


def test_large_readme_is_reported_as_skipped(tmp_path):
    files = fixture(tmp_path, {"README.md": "a" * (128 * 1024 + 1)})
    report = health_report(str(tmp_path), files)
    assert report["skipped_files"] == ["README.md"]
    assert report["findings"] == []
