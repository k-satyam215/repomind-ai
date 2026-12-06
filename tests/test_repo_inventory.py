from types import SimpleNamespace
from unittest.mock import patch

from src.main import analyze_repository
from src.utils.repo_inventory import inventory


def test_polyglot_inventory_identifies_manifests_and_test_files():
    data = inventory([
        "web/package.json", "web/src/main.tsx", "web/src/main.test.ts",
        "web/node_modules/package.json", "web/node_modules/hidden.js",
        "api\\go.mod", "api\\server.go", ".github/workflows/ci.yml",
        "README.md", "tools/Cargo.toml", "tools/src/lib.rs",
    ])
    assert data["languages"] == {"TypeScript": 2, "Go": 1, "Rust": 1}
    assert {entry["ecosystem"] for entry in data["manifests"]} == {"Node.js", "Go", "Rust"}
    assert data["test_examples"] == ["web/src/main.test.ts"]
    assert data["ci_workflows"] == [".github/workflows/ci.yml"]


def test_non_python_analysis_returns_overview_without_model_call(tmp_path, monkeypatch):
    monkeypatch.setenv("REPOMIND_HOSTED_REVIEW", "true")
    monkeypatch.setattr("src.main.REPO_WORKSPACE_ROOT", str(tmp_path))

    def clone(url, path, **kwargs):
        from pathlib import Path

        assert kwargs["depth"] == 1
        (Path(path) / "main.go").write_text("package main", encoding="utf-8")
        (Path(path) / "go.mod").write_text("module example", encoding="utf-8")
        return SimpleNamespace(head=SimpleNamespace(commit=SimpleNamespace(hexsha="test-revision")))

    with patch("src.main.git.Repo.clone_from", side_effect=clone),          patch("src.main.detect_bugs") as detect, patch("src.main.analyze_repo_structure") as model:
        result = analyze_repository("https://github.com/example/sample")

    assert result["review_status"] == "inventory_only"
    assert result["commit_sha"] == "test-revision"
    assert result["inventory"]["languages"] == {"Go": 1}
    detect.assert_not_called()
    model.assert_not_called()
