"""Deterministic repository inventory from filenames, without executing code."""
from collections import Counter
from pathlib import PurePosixPath

LANGUAGES = {
    ".py": "Python", ".pyi": "Python", ".js": "JavaScript", ".jsx": "JavaScript",
    ".mjs": "JavaScript", ".cjs": "JavaScript", ".ts": "TypeScript", ".tsx": "TypeScript",
    ".java": "Java", ".kt": "Kotlin", ".kts": "Kotlin", ".go": "Go", ".rs": "Rust",
    ".cs": "C#", ".c": "C", ".h": "C/C++ headers", ".hpp": "C++",
    ".cc": "C++", ".cpp": "C++", ".swift": "Swift", ".rb": "Ruby", ".php": "PHP",
    ".dart": "Dart", ".scala": "Scala", ".vue": "Vue", ".svelte": "Svelte",
    ".html": "HTML", ".css": "CSS", ".scss": "SCSS", ".sql": "SQL",
    ".sh": "Shell", ".ps1": "PowerShell", ".lua": "Lua", ".r": "R", ".m": "MATLAB/Objective-C",
    ".ex": "Elixir", ".exs": "Elixir", ".clj": "Clojure", ".hs": "Haskell",
    ".fs": "F#", ".zig": "Zig", ".sol": "Solidity", ".tf": "Terraform", ".ino": "Arduino",
}
MANIFESTS = {
    "package.json": "Node.js", "pyproject.toml": "Python", "requirements.txt": "Python",
    "go.mod": "Go", "cargo.toml": "Rust", "pom.xml": "Maven",
    "build.gradle": "Gradle", "build.gradle.kts": "Gradle", "gemfile": "Ruby Bundler",
    "composer.json": "PHP Composer", "pubspec.yaml": "Dart", "package.swift": "Swift",
    "cmakelists.txt": "CMake", "mix.exs": "Elixir Mix",
}
IGNORED_COMPONENTS = {
    ".git", "node_modules", ".venv", "venv", "__pycache__", "dist", "build",
    "vendor", "target", ".next", "coverage",
}


def inventory(files: list[str]) -> dict:
    counts = Counter()
    manifests = []
    tests = []
    workflows = []
    directories = Counter()
    readmes = []
    paths = sorted({item.replace(chr(92), "/") for item in files})
    for path in paths:
        parsed = PurePosixPath(path)
        if any(part.lower() in IGNORED_COMPONENTS for part in parsed.parts):
            continue
        name = parsed.name.lower()
        suffix = parsed.suffix.lower()
        language = LANGUAGES.get(suffix)
        if language:
            counts[language] += 1
            if len(parsed.parts) > 1:
                directories[parsed.parts[0]] += 1
        ecosystem = MANIFESTS.get(name)
        if suffix in {".csproj", ".fsproj", ".sln"}:
            ecosystem = ".NET"
        if ecosystem:
            manifests.append({"path": path, "ecosystem": ecosystem})
        if name == "readme" or name.startswith("readme."):
            readmes.append(path)
        if path.startswith(".github/workflows/") and suffix in {".yml", ".yaml"}:
            workflows.append(path)
        if language and (
            any(part.lower() in {"test", "tests", "__tests__", "spec"} for part in parsed.parts[:-1])
            or name.startswith("test_") or parsed.stem.lower().endswith(("_test", ".test", ".spec"))
        ):
            tests.append(path)

    return {
        "languages": dict(counts.most_common()),
        "source_directories": dict(directories.most_common(8)),
        "manifests": manifests[:12],
        "readmes": readmes[:5],
        "test_examples": tests[:8],
        "ci_workflows": workflows[:8],
    }
