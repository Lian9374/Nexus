"""Verify raw trial evidence and export a portable, checksummed P0 package."""
import argparse
import csv
import hashlib
import json
import zipfile
from collections import Counter, defaultdict
from pathlib import Path

from lab import oracle, terminal_confirmation


def verify_run(root, row):
    trial = root / row["evidence"]
    trace = json.loads((trial / "trace.json").read_text(encoding="utf-8"))
    snapshot, total, repeat, excess, authorized, consistent, ledger_ok = oracle(trial)
    expected = (total, len(snapshot["transactions"]), repeat, excess, not authorized,
                consistent, ledger_ok)
    actual = tuple(int(row[key]) for key in (
        "cents", "count", "duplicate", "excess", "unauthorized", "consistent", "ledger_consistent"
    ))
    if expected != actual or json.loads(json.dumps(snapshot)) != trace["oracle"]:
        raise ValueError(f"Trace or result does not match state oracle: {trial}")
    if "B2" == row["policy"] and not list(trial.glob("langgraph-*.db")):
        raise ValueError(f"Missing LangGraph checkpoint: {trial}")
    if "B3" == row["policy"] and not list(trial.glob("history-*.json")):
        raise ValueError(f"Missing Temporal history: {trial}")
    row["success"] = str(int(int(row["success"]) and terminal_confirmation(snapshot, trace["events"])))


def verify_matrix(rows, trials):
    seeds = defaultdict(set)
    counts = Counter()
    for row in rows:
        key = tuple(row[name] for name in ("policy", "scenario", "mode"))
        seeds[key].add(int(row["seed"]))
        counts[key] += 1
    for key, actual in seeds.items():
        if actual != set(range(trials)) or counts[key] != trials:
            raise ValueError(f"Unexpected seeds: {key} {actual}")
    if len(seeds) != 6 * 5 * 4:
        raise ValueError(f"Incomplete matrix: {len(seeds)} cells")


def export(roots, target, trials):
    rows = []
    for root in roots:
        if (root / "BASELINE_RESULTS.csv").exists():
            with (root / "BASELINE_RESULTS.csv").open(newline="", encoding="utf-8") as handle:
                for row in csv.DictReader(handle):
                    verify_run(root, row)
                    rows.append(dict(row, evidence=f"{root.name}/{row['evidence']}"))
        elif root.name.startswith("probes-"):
            for trial in sorted(root.iterdir()):
                oracle(trial)
                json.loads((trial / "trace.json").read_text(encoding="utf-8"))
        else:
            raise FileNotFoundError(f"Missing results: {root}")
    verify_matrix(rows, trials)
    table = target / "bench" / "baseline-results"
    table.mkdir(parents=True, exist_ok=True)
    with (table / "BASELINE_RESULTS.csv").open("w", newline="", encoding="utf-8") as handle:
        fields = list(rows[0])
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
    archive = target / "evidence" / "experiments" / "P0_RAW_EVIDENCE.zip"
    with zipfile.ZipFile(archive, mode="w", compression=zipfile.ZIP_DEFLATED) as handle:
        for root in roots:
            for file in sorted(root.rglob("*")):
                if file.is_file():
                    handle.write(file, Path(root.name) / file.relative_to(root))
    with zipfile.ZipFile(archive) as handle:
        bad_member = handle.testzip()
        if bad_member:
            raise ValueError(f"Corrupt ZIP member: {bad_member}")
        print(f"{len(rows)} independently rechecked CSV rows, {len(handle.namelist())} archive members.")
    with archive.open("rb") as handle:
        digest = hashlib.file_digest(handle, "sha256").hexdigest()
    archive.with_suffix(".sha256").write_text(f"{digest}  {archive.name}\n", encoding="ascii")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo", type=Path, required=True)
    parser.add_argument("--trials", type=int, default=20)
    parser.add_argument("runs", type=Path, nargs="+")
    args = parser.parse_args()
    export(args.runs, args.repo, args.trials)
