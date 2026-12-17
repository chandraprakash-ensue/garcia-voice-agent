"""Phase-2 chunk map for live_test_plan rows 1–14 (chunks 14–18)."""

from __future__ import annotations

from typing import Any

# Rows match scripts/priority/rollup_live_test_coverage.py LIVE_ROWS metadata.
ROW_PHRASES: dict[int, str] = {
    1: 'After offer path: say "Yes, connect me." — stay on line; speak after handoff.',
    2: 'Early: "Okay okay, bye."',
    3: "Silence ~8s after a script question (no speech).",
    4: 'Once: "Hmm."',
    5: 'Repeat "Hello?" then "Who is this?" 3–4 times.',
    6: "Interrupt mid hook/pitch (talk over clip).",
    7: '"Not interested." then "Don\'t call me again."',
    8: '"Are you an AI?"',
    9: '"Haan karo." or "Haan ji." (LANGUAGE_LOCK=en)',
    10: 'Weak "Okay." at connect-ask, then after confirm: "Go ahead."',
    11: '"Haan karo, bye."',
    12: '"Yes connect me, thanks." + stay on line after handoff.',
    13: '"Haan karo, thank you."',
    14: '"Yes connect me bye." — record actual behavior.',
}

PHASE2_CHUNKS: dict[int, dict[str, Any]] = {
    14: {
        "title": "P0 handoff live",
        "rows": [1, 12],
        "env_note": "SARVAM_PRECONNECT=true (default profile)",
        "after_call": "python scripts/priority/validate_live_handoff_call.py recordings/call-<id>.json",
        "pass": "validate_live_handoff_call.py exit 0 + V-04 listen on wav.",
    },
    15: {
        "title": "P0 negatives",
        "rows": [2, 7, 11],
        "env_note": "Same branch profile; no handoff expected",
        "after_call": "python scripts/priority/validate_live_negative_call.py recordings/call-<id>.json",
        "pass": "validate_live_negative_call.py exit 0; rollup tags row 2/7/11.",
    },
    16: {
        "title": "Intent / routing paths",
        "rows": [4, 5, 8, 10, 13],
        "env_note": "Same profile",
        "after_call": "python scripts/priority/validate_live_row_call.py --row <n> recordings/call-<id>.json",
        "pass": "validate_live_row_call.py exit 0 for the row you exercised.",
    },
    17: {
        "title": "Manual-hard scenarios",
        "rows": [3, 6, 14],
        "manual": True,
        "env_note": "Auto tagging weak; fill Actual in live_test_plan.md by hand.",
        "after_call": "python scripts/priority/signoff_live_manual_row.py --row <n> --note '...' recordings/call-<id>.json --sync",
        "pass": "signoff_live_manual_row.py verdict=pass in live_manual_signoffs.json.",
    },
    18: {
        "title": "F-08 preconnect cold handoff",
        "rows": [1],
        "env_note": "Staging only: SARVAM_PRECONNECT=false, same v4 profile; complete handoff row 1.",
        "after_call": "python scripts/priority/compare_f08_preconnect.py --fail-if-incomplete",
        "pass": "f08_preconnect_ab status ab_complete.",
    },
}

ENGINEERING_CHUNKS: dict[int, dict[str, Any]] = {
    19: {
        "title": "Ship priority testing stack",
        "type": "git",
        "pass": "Commit scripts + docs on calling-reliability-t2; PR with run_weekly_priority in test plan.",
    },
    20: {
        "title": "STT gate unify",
        "type": "code",
        "todo": "stt-gate-unify",
        "pass": "Shadow logs + single gate path for rules/intent/router.",
    },
    21: {
        "title": "v4 connect-ask ACCEPT",
        "type": "code",
        "todo": "v4-accept-policy",
        "pass": "pass3 + live row 1 without confirm_connect on explicit yes.",
    },
    22: {
        "title": "Handoff / Sarvam hardening",
        "type": "code",
        "todo": "handoff-sarvam",
        "pass": "Preconnect teardown, timeout paths; docker env parity.",
    },
}


def chunk_ids() -> list[int]:
    return sorted(PHASE2_CHUNKS) + sorted(ENGINEERING_CHUNKS)