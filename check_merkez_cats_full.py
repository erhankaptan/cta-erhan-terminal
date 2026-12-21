import json

with open("/mnt/cta_terminal/cme_cot_raw_export.json", "r", encoding="utf-8") as f:
    export = json.load(f)

symbols = export.get("symbols", {})
for code in ["GC", "SI", "CL", "ZS", "ZM", "ES"]:
    entry = symbols.get(code)
    if not entry:
        print(f"{code}: export'ta YOK")
        continue
    report_type = entry.get("report_type")
    obs = entry.get("weekly_observations", [])
    if not obs:
        print(f"{code}: weekly_observations BOS")
        continue
    o = obs[0]
    cats = o.get("categories", {})
    print(f"\n=== {code} | report_type={report_type} | as_of={o.get('as_of_date')} ===")
    print(f"  mevcut kategori isimleri: {sorted(cats.keys())}")
    for cat_name, cat in cats.items():
        print(f"  [{cat_name}] keys={sorted(cat.keys())} spread={cat.get('spread')} traders_spread={cat.get('traders_spread')} long={cat.get('long')} short={cat.get('short')}")
