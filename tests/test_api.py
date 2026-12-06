"""
Tests for FastAPI routes using TestClient.
LLM and git calls are mocked.
"""
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.main import app

client = TestClient(app)


class TestHealthRoutes:

    def test_root(self):
        res = client.get("/")
        assert res.status_code == 200
        assert "RepoMind" in res.json()["message"]

    def test_health(self):
        res = client.get("/health")
        assert res.status_code == 200
        assert res.json()["status"] == "ok"


class TestAnalyzeRoute:

    def test_invalid_url_rejected(self):
        res = client.post("/analyze", json={"repo_url": "https://notgithub.com/owner/repo"})
        assert res.status_code == 422

    def test_empty_url_rejected(self):
        res = client.post("/analyze", json={"repo_url": ""})
        assert res.status_code == 422

    @patch("src.api.routes.analyze_repository")
    def test_successful_analysis(self, mock_analyze):
        mock_analyze.return_value = {
            "analysis": "FastAPI project",
            "issues": [],
            "repo_path": "/tmp/repomind_test",
            "dependency_map": {},
            "repo_url": "https://github.com/owner/repo"
        }

        res = client.post("/analyze", json={"repo_url": "https://github.com/owner/repo"})
        assert res.status_code == 200
        data = res.json()
        assert data["analysis"] == "FastAPI project"
        assert data["issues"] == []

    @patch("src.api.routes.analyze_repository")
    def test_private_repository_token_is_forwarded(self, mock_analyze):
        """A masked UI token reaches only the active analyzer call."""
        mock_analyze.return_value = {
            "analysis": "Private repository",
            "issues": [],
            "repo_path": "/tmp/repomind_private",
            "dependency_map": {},
            "repo_url": "https://github.com/owner/private-repo",
        }

        response = client.post(
            "/analyze",
            json={
                "repo_url": "https://github.com/owner/private-repo",
                "github_token": "github_pat_test_only",
            },
        )

        assert response.status_code == 200
        mock_analyze.assert_called_once_with(
            "https://github.com/owner/private-repo",
            github_token="github_pat_test_only",
        )


class TestDiffRoute:

    def test_basic_diff(self):
        res = client.post("/diff", json={
            "old": "x = 1\ny = 2",
            "new": "x = 1\ny = 3",
            "filename": "test.py"
        })
        assert res.status_code == 200
        assert "-y = 2" in res.json()["diff"]
        assert "+y = 3" in res.json()["diff"]

    def test_identical_returns_empty_diff(self):
        res = client.post("/diff", json={"old": "x = 1", "new": "x = 1"})
        assert res.status_code == 200
        assert res.json()["diff"] == ""


class TestFixRoute:

    def test_unmanaged_repo_is_rejected(self, tmp_path):
        res = client.post("/fix", json={
            "repo_path": str(tmp_path),
            "file": "nonexistent.py",
            "bug": {"bug": "x", "impact": "y", "fix_hint": "z"}
        })
        assert res.status_code == 403

    @patch("src.api.routes.generate_fix")
    def test_unmanaged_repo_cannot_be_read(self, mock_fix, tmp_path):
        f = tmp_path / "target.py"
        f.write_text("x = 1", encoding="utf-8")

        mock_fix.return_value = "x = 999"

        res = client.post("/fix", json={
            "repo_path": str(tmp_path),
            "file": "target.py",
            "bug": {"bug": "wrong value", "impact": "high", "fix_hint": "change to 999"}
        })

        assert res.status_code == 403
        mock_fix.assert_not_called()


class TestMetricsRoute:

    def test_metrics_returns_200(self):
        res = client.get("/metrics")
        assert res.status_code == 200

    def test_metrics_has_required_fields(self):
        res = client.get("/metrics")
        data = res.json()
        assert "total_runs" in data
        assert "fix_success_rate_pct" in data
        assert "severity_distribution" in data
        assert "retry_distribution" in data
        assert "avg_stage_latency_ms" in data
        assert "recent_runs" in data

    def test_fix_success_rate_is_numeric(self):
        res = client.get("/metrics")
        rate = res.json()["fix_success_rate_pct"]
        assert isinstance(rate, (int, float))
        assert 0.0 <= rate <= 100.0

    def test_langsmith_uses_stable_tracing_home_url(self, monkeypatch):
        monkeypatch.setattr("src.core.config.LANGSMITH_TRACING_ENABLED", True)
        monkeypatch.setattr("src.api.routes.LANGSMITH_TRACING_ENABLED", True, raising=False)
        res = client.get("/metrics")
        assert res.status_code == 200
        assert res.json()["integrations"]["langsmith"]["url"] == "https://smith.langchain.com/"

class TestHostedReviewPolicy:
    @patch.dict("os.environ", {"REPOMIND_HOSTED_REVIEW": "true"})
    @patch("src.api.routes.apply_approved_fixes")
    def test_write_is_denied_before_any_apply_call(self, apply):
        response = client.post("/fix/approve", json={
            "repo_path": "unused", "approved_fixes": {"module.py": "x = 1"},
        })
        assert response.status_code == 403
        apply.assert_not_called()

    @patch.dict("os.environ", {"REPOMIND_HOSTED_REVIEW": "true"})
    @patch("src.api.routes.analyze_repository")
    def test_hosted_mode_rejects_private_token_on_all_analysis_routes(self, analyze):
        for path in ("/analyze", "/analyze/stream", "/analyze/parallel"):
            response = client.post(path, json={
                "repo_url": "https://github.com/owner/repo",
                "github_token": "test-placeholder",
            })
            assert response.status_code == 403
        analyze.assert_not_called()

    @patch.dict("os.environ", {"REPOMIND_HOSTED_REVIEW": "true"})
    def test_hosted_mode_requests_a_repository_homepage(self):
        response = client.post("/analyze", json={"repo_url": "https://github.com/owner/repo/issues"})
        assert response.status_code == 422
