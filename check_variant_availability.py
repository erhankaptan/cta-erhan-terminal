import json

with open("/mnt/cta_terminal/cme_cot_raw_export.json", "r", encoding="utf-8") as f:
    export = json.load(f)

symbols = export.get("symbols", {})
for code in ["ES", "NQ", "RTY", "YM", "GC", "SI", "CL", "NG", "ZN"]:
    entry = symbols.get(code)
    if not entry:
        print(f"{code}: export'ta YOK")
        continue
    print(
        f"{code} | report_type={entry.get('report_type')} "
        f"| report_variant={entry.get('report_variant')} "
        f"| ust_seviye_anahtarlar={sorted(entry.keys())}"
    )
