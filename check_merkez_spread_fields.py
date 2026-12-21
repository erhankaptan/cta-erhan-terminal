import json

with open("/mnt/cta_terminal/cme_cot_raw_export.json", "r", encoding="utf-8") as f:
    export = json.load(f)

symbols = export.get("symbols", {})
for code in ["GC", "SI", "ES", "6B", "6C", "ZS", "RTY", "ZM", "CL", "DXY"]:
    entry = symbols.get(code)
    if not entry:
        print(f"{code}: export'ta YOK")
        continue
    obs = entry.get("weekly_observations", [])
    if not obs:
        print(f"{code}: weekly_observations BOS")
        continue
    o = obs[0]
    cats = o.get("categories", {})
    lf = cats.get("LEVERAGED_FUNDS", {})
    print(
        f"{code} | as_of={o.get('as_of_date')} | OI={o.get('open_interest', entry.get('open_interest'))} "
        f"| LF keys={sorted(lf.keys())} "
        f"| LF.spread={lf.get('spread')} | LF.traders_spread={lf.get('traders_spread')} "
        f"| LF.long={lf.get('long')} | LF.short={lf.get('short')}"
    )
