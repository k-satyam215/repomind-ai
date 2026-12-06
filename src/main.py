import base64
import os
import shutil
import tempfile

import git

from src.agents.bug_detector import GroqProviderError, detect_bugs
from src.agents.repo_analyzer import analyze_repo_structure
from src.core.cache import cache_get, cache_set
from src.core.config import MAX_ANALYSIS_FILES, REPO_WORKSPACE_ROOT, hosted_review
from src.core.logger import get_logger
from src.core.security import build_authenticated_clone_url, redact_token, strip_token_from_git_config
from src.tools.dependency_graph import build_dependency_map
from src.tools.file_prioritizer import prioritize_files
from src.tools.file_tools import read_file
from src.utils.repo_filter import filter_repo_files
from src.utils.repo_health import health_report
from src.utils.repo_inventory import inventory
from src.utils.repo_parser import get_repo_structure

logger = get_logger("RepoMind.Main")


def analyze_repository(
    repo_url: str, force_refresh: bool = False, github_token: str | None = None,
    *, private_workspace: str | None = None,
) -> dict:
    """
    Clone a GitHub repo, analyze its architecture, and detect bugs.

    Redis cache: if result is already cached and force_refresh=False,
    returns cached result immediately (skips clone + LLM calls).

    Private repositories: pass `github_token` (a GitHub PAT with repo read
    access, or falls back to the GITHUB_TOKEN env var if not given) to clone
    a private repo. The token is embedded in the clone URL ONLY for the
    `git clone` subprocess call -- it is never logged, never included in the
    cached/returned result, and is stripped from the clone's .git/config
    immediately after cloning succeeds. Any git error is scrubbed of the
    token before it's logged or surfaced to the caller, since git's own
    exceptions embed the full command line (including the authenticated URL).

    Returns:
        {
            "analysis": str,
            "issues": list,
            "repo_path": str | None,
            "dependency_map": dict,
            "repo_url": str,
            "cache_hit": bool   # True if served from Redis cache
        }
    """
    # Resolve authentication before looking in the shared cache.  Analysis
    # output can expose sensitive architecture and issue details, so a run
    # authorised with a PAT must never read from or write to a URL-only cache.
    # Public runs still use the cache normally.
    if hosted_review():
        if github_token and not private_workspace:
            raise ValueError("Hosted credentials require an isolated review workspace.")
    else:
        github_token = github_token or os.getenv("GITHUB_TOKEN")
    use_shared_cache = not hosted_review() and not bool(github_token)

    # ── Cache lookup ────────────────────────────────────────────────
    if use_shared_cache and not force_refresh:
        cached = cache_get(repo_url)
        if cached:
            return cached

    clone_url = build_authenticated_clone_url(repo_url, github_token) if not private_workspace else repo_url
    clone_options = {"depth": 1} if hosted_review() else {}
    if private_workspace:
        credential = base64.b64encode(f"x-access-token:{github_token}".encode()).decode("ascii")
        clone_options["env"] = {
            "GIT_TERMINAL_PROMPT": "0",
            "GIT_CONFIG_COUNT": "5",
            "GIT_CONFIG_KEY_0": "http.https://github.com/.extraheader",
            "GIT_CONFIG_VALUE_0": f"Authorization: Basic {credential}",
            "GIT_CONFIG_KEY_1": "http.followRedirects",
            "GIT_CONFIG_VALUE_1": "false",
            "GIT_CONFIG_KEY_2": "core.symlinks",
            "GIT_CONFIG_VALUE_2": "false",
            "GIT_CONFIG_KEY_3": "credential.helper",
            "GIT_CONFIG_VALUE_3": "",
            "GIT_CONFIG_KEY_4": "core.hooksPath",
            "GIT_CONFIG_VALUE_4": os.devnull,
        }

    workspace = private_workspace or REPO_WORKSPACE_ROOT
    os.makedirs(workspace, mode=0o700, exist_ok=True)
    temp_dir = tempfile.mkdtemp(prefix="repo_", dir=workspace)
    logger.info(f"Cloning: {repo_url} → {temp_dir}")

    try:
        cloned_repo = git.Repo.clone_from(clone_url, temp_dir, **clone_options)
        strip_token_from_git_config(temp_dir)
        logger.info("Clone complete")

        # 1. Parse + filter
        all_files = get_repo_structure(temp_dir)
        overview = inventory(all_files)
        health = health_report(temp_dir, all_files)
        commit_sha = cloned_repo.head.commit.hexsha if hosted_review() else None
        files = filter_repo_files(all_files)
        logger.info(f"Found {len(files)} Python source files after filtering")

        if not files:
            return {
                **_empty_result(temp_dir, repo_url, "Repository overview prepared from its file structure."),
                "inventory": overview,
                "health_report": health, "commit_sha": commit_sha,
                "source_files_found": 0, "files_analyzed": 0,
                "review_status": "inventory_only",
            }

        # 2. Dependency graph
        try:
            dep_map = build_dependency_map(temp_dir, files)
        except Exception as e:
            logger.warning(f"Dependency graph failed: {e}")
            dep_map = {}

        # 3. Architecture analysis
        try:
            analysis = analyze_repo_structure(files) or "Analysis failed"
        except Exception as e:
            logger.warning(f"Architecture analysis failed: {e}")
            analysis = f"Architecture analysis failed: {e}"

        # 4. Prioritize files for bug detection
        try:
            priority_files = prioritize_files(
                temp_dir, files, read_file, limit=MAX_ANALYSIS_FILES
            )
        except Exception as e:
            logger.warning(f"File prioritization failed: {e} — using first {MAX_ANALYSIS_FILES}")
            priority_files = files[:MAX_ANALYSIS_FILES]

        # 5. Bug detection
        issues = []
        files_analyzed = 0
        review_status = "completed"
        for f in priority_files:
            code = read_file(os.path.join(temp_dir, f))
            if not code:
                continue
            try:
                bug = detect_bugs(f, code)
                files_analyzed += 1
                if bug:
                    issues.append({"file": f, "report": bug})
                    logger.info(f"Bug detected in: {f}")
            except GroqProviderError:
                if not hosted_review():
                    raise
                review_status = "provider_unavailable"
                break
            except Exception as e:
                logger.warning(f"Bug detection failed for '{f}': {e}")
                continue

        logger.info(f"Analysis complete. Issues found: {len(issues)}")

        result = {
            "analysis": analysis,
            "issues": issues,
            "repo_path": temp_dir,
            "source_files_found": len(files),
            "files_analyzed": files_analyzed,
            "inventory": overview,
            "health_report": health,
            "review_status": review_status,
            "dependency_map": dep_map,
            "repo_url": repo_url,
            "cache_hit": False,
            "commit_sha": commit_sha
        }

        # Private-token runs deliberately bypass shared Redis caching.  The
        # result itself contains no token, but can still reveal private code
        # structure and security findings to a later caller of the same URL.
        if use_shared_cache:
            cache_set(repo_url, result)

        return result

    except git.exc.GitCommandError as e:
        error_msg = ("Check repository access, token permissions and the GitHub URL."
                     if private_workspace else redact_token(str(e), github_token))
        logger.error(f"Git clone failed: {error_msg}")
        shutil.rmtree(temp_dir, ignore_errors=True)
        return _empty_result(None, repo_url, f"Git clone failed: {error_msg}")

    except Exception as e:
        error_msg = "Private repository review failed." if private_workspace else redact_token(str(e), github_token)
        logger.error(f"Unexpected error during analysis: {error_msg}")
        shutil.rmtree(temp_dir, ignore_errors=True)
        return _empty_result(None, repo_url, f"Error: {error_msg}")


def _empty_result(repo_path, repo_url, message) -> dict:
    return {
        "analysis": message,
        "issues": [],
        "repo_path": repo_path,
        "dependency_map": {},
        "repo_url": repo_url
    }
