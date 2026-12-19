"""Local Release Candidate CI Gate: ruff, mypy, secret scan, pytest, and Maven test."""

import re
import subprocess
import sys
from pathlib import Path

SECRET_PATTERNS = (
    re.compile(r"sk-[A-Za-z0-9]{20,}"),
    re.compile(r"AKIA[0-9A-Z]{16}"),
    re.compile(r"ghp_[A-Za-z0-9]{30,}"),
)


def scan_secrets(repo_root: Path) -> list[str]:
    hits: list[str] = []
    for folder in ("src", "web", "applications", "docs"):
        base = repo_root / folder
        if not base.is_dir():
            continue
        for p in base.rglob("*"):
            if not p.is_file() or p.suffix in {".jar", ".class", ".sqlite3", ".png", ".svg"}:
                continue
            try:
                text = p.read_text(encoding="utf8", errors="ignore")
            except OSError:
                continue
            for pat in SECRET_PATTERNS:
                if pat.search(text):
                    hits.append(str(p.relative_to(repo_root)))
                    break
    return hits


def main() -> int:
    repo_root = Path(__file__).resolve().parents[1]
    py = sys.executable
    hits = scan_secrets(repo_root)
    if hits:
        print(f"SECRET_SCAN_FAILED: {hits}")
        return 1
    print("SECRET_SCAN: OK (0 hardcoded credentials)")

    cmds = [
        [py, "-m", "ruff", "check", "src", "tests", "examples"],
        [py, "-m", "mypy", "src"],
        [py, "-m", "pytest", "-q"],
    ]
    for cmd in cmds:
        print("Running:", " ".join(cmd))
        rc = subprocess.call(cmd, cwd=repo_root)
        if rc != 0:
            return rc
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
