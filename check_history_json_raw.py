import json
from pathlib import Path

HISTORY_FILE = Path("/app/data/cot_weekly_history.json")
if not HISTORY_FILE.exists():
    HISTORY_FILE = Path(__file__).parent / "data" / "cot_weekly_history.json"
data = json.loads(HISTORY_FILE.read_text(encoding="utf-8"))

for code in ["RTY", "ES", "NQ", "GC", "SI", "CL", "DX"]:
    records = data.get(code) or []
    print(f"\n=== {code} ({len(records)} kayit) ===")
    for r in records[:2]:
        cp = r.get("cta_proxy") or {}
        print(
            f"  report_date={r.get('report_date')} report_type={r.get('report_type')} "
            f"cta_proxy_keys={sorted(cp.keys())} spread={cp.get('spread')} "
            f"traders_spread={cp.get('traders_spread')}"
        )
