#!/usr/bin/env python3
import json, subprocess, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
rows=[json.loads(l) for l in (ROOT/"tests/chat_scripts/scenarios.jsonl").read_text(encoding="utf-8").splitlines() if l.strip() and json.loads(l)["id"] in ("lm-11","lm-12","lm-13")]
tmp=ROOT/"tests/chat_scripts/scenarios_lm11_13.jsonl"
tmp.write_text("\n".join(json.dumps(r,ensure_ascii=False) for r in rows)+"\n",encoding="utf-8")
sys.exit(subprocess.call([sys.executable,str(ROOT/"scripts/run_scenarios.py"),"--data",str(tmp),"--runs","3","--jobs","1","--cost-cap-usd","2"],cwd=str(ROOT)))