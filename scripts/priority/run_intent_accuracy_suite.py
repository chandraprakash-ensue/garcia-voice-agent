#!/usr/bin/env python3
"""Chunk 4: run intent-accuracy gates (I-01..I-08) and write a short summary."""

from __future__ import annotations

import argparse
import csv
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

from _paths import ROOT, REPORT, PRIORITY, SCRIPTS, RECORDINGS
REPORT_DIR = ROOT / "docs" / "report"


def _run(cmd: list[str], *, cwd: Path, label: str) -> tuple[int, str]:
    proc = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    out = (proc.stdout or "") + (proc.stderr or "")
    tag = "PASS" if proc.returncode == 0 else "FAIL"
    print(f"[{tag}] {label} (exit {proc.returncode})")
    return proc.returncode, out


def _parse_pass3(stdout: str) -> list[dict]:
    rows: list[dict] = []
    for line in stdout.splitlines():
        line = line.strip()
        if not line.startswith('{"id":'):
            continue
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return rows


def _fixture(rows: list[dict], fid: str) -> dict | None:
    for r in rows:
        if r.get("id") == fid:
            return r
    return None


def _baseline_ok(r: dict | None, *, expect_handoff: bool | None = None) -> bool:
    if r is None:
        return False
    if r.get("fails"):
        return False
    if expect_handoff is None:
        return True
    return bool(r.get("handoff")) == expect_handoff


def _csv_handoff_match() -> tuple[int, int, str]:
    path = REPORT_DIR / "test_cases.csv"
    if not path.is_file():
        return 0, 0, "missing test_cases.csv"
    want_handoff = {"dev-16", "dev-17", "dev-27"}
    want_no = {"dev-28"}
    ok, total = 0, 0
    with path.open(encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            sid = row.get("id") or ""
            if sid in want_handoff:
                total += 1
                if row.get("match") == "yes" and "handoff" in (row.get("expected") or ""):
                    ok += 1
            if sid in want_no:
                total += 1
                if row.get("match") == "yes":
                    ok += 1
    return ok, total, path.name


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--skip-pass3", action="store_true", help="faster: unit tests + negatives only")
    ap.add_argument("--write", type=Path, default=REPORT_DIR / "intent_suite_summary.json")
    args = ap.parse_args()

    checks: list[dict] = []
    failed = 0
    py = sys.executable

    rc, _ = _run([py, "tests/test_intent_llm.py"], cwd=ROOT, label="I-06 test_intent_llm.py")
    checks.append({"id": "I-06", "name": "intent_llm unit", "pass": rc == 0})
    failed += int(rc != 0)

    rc, _ = _run([py, "tests/test_connect_ask_policy.py"], cwd=ROOT, label="I-03/I-04 connect_ask_policy")
    checks.append({"id": "I-03/I-04", "name": "connect_ask_policy", "pass": rc == 0})
    failed += int(rc != 0)

    rc, _ = _run([py, "scripts/run_negatives_matrix.py"], cwd=ROOT, label="I-03 negatives matrix")
    checks.append({"id": "I-03b", "name": "run_negatives_matrix", "pass": rc == 0})
    failed += int(rc != 0)

    pass3_rows: list[dict] = []
    if not args.skip_pass3:
        rc, out = _run([py, "tests/sim/run_pass3.py"], cwd=ROOT, label="pass3 headless")
        checks.append({"id": "pass3", "name": "run_pass3", "pass": rc == 0})
        failed += int(rc != 0)
        pass3_rows = _parse_pass3(out)

        def add_pass3(iid: str, name: str, ok: bool) -> None:
            nonlocal failed
            checks.append({"id": iid, "name": name, "pass": ok})
            if not ok:
                failed += 1

        add_pass3(
            "I-01",
            "phantom baselines no handoff",
            all(
                _baseline_ok(_fixture(pass3_rows, x), expect_handoff=False)
                for x in (
                    "llm-phantom-140645",
                    "llm-phantom-odia-bypass-noise",
                    "phantom-odia",
                    "synthetic-latin-accept-no-cue",
                )
            ),
        )
        add_pass3(
            "I-02",
            "confirm_two_turn handoff",
            _baseline_ok(_fixture(pass3_rows, "confirm-two-turn"), expect_handoff=True),
        )
        add_pass3(
            "I-04",
            "genuine / explicit handoff",
            all(
                _baseline_ok(_fixture(pass3_rows, x), expect_handoff=True)
                for x in ("genuine-direct", "haan-ji-connect-karo", "haan-karo-lock-en")
            ),
        )
        add_pass3(
            "I-05",
            "brush / trailing bye no handoff",
            all(
                _baseline_ok(_fixture(pass3_rows, x), expect_handoff=False)
                for x in ("haan-karo-bye", "brush-at-connect-ask", "haan-karo-not-now")
            ),
        )
        add_pass3(
            "I-08",
            "STT noise discards",
            all(
                _baseline_ok(_fixture(pass3_rows, x), expect_handoff=False)
                for x in ("hook-hoon", "phantom-odia")
            ),
        )
        baselines_only = [
            r
            for r in pass3_rows
            if r.get("id")
            and r.get("expected")
            and "layer" not in r
            and "check" not in r
            and "fixture" not in r
        ]
        add_pass3(
            "I-07",
            "pass3 all baselines green",
            len(baselines_only) >= 21 and all(not r.get("fails") for r in baselines_only),
        )

    ok_csv, total_csv, csv_note = _csv_handoff_match()
    csv_pass = total_csv == 0 or ok_csv == total_csv
    checks.append(
        {
            "id": "I-07b",
            "name": f"scenario50 CSV accept rows ({csv_note})",
            "pass": csv_pass,
            "detail": f"{ok_csv}/{total_csv} match",
        }
    )
    failed += int(not csv_pass)

    summary = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "branch_note": "calling-reliability-t2",
        "checks": checks,
        "failed": failed,
        "pass3_fixture_count": len(pass3_rows),
    }
    args.write.parent.mkdir(parents=True, exist_ok=True)
    args.write.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(f"\nWrote {args.write}")

    print("\n=== Intent accuracy (I-01..I-08) ===")
    for c in checks:
        tag = "PASS" if c["pass"] else "FAIL"
        extra = f" ({c['detail']})" if c.get("detail") else ""
        print(f"  [{tag}] {c['id']} {c['name']}{extra}")
    print(f"SUMMARY: {len(checks) - failed}/{len(checks)} passed")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())