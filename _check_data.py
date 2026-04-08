import json, os

log_dir = r'D:\Langgraph Study\data\ops_store\logs'
total_entries = 0
for f in sorted(os.listdir(log_dir)):
    with open(os.path.join(log_dir, f)) as fh:
        d = json.load(fh)
        raw = d.get('raw_text', '')
        entries = d.get('entries', [])
        lines = raw.count('\n') + 1 if raw else 0
        summary_total = d.get('summary', {}).get('total_count', 0)
        print(f"{f}: entries={len(entries)}, raw_lines={lines}, summary_total={summary_total}")
        total_entries += summary_total

print(f"\nTotal summary count across all files: {total_entries}")

# Check tamper events log
tamper_log = r'D:\Langgraph Study\logs\tamper_events.jsonl'
if os.path.exists(tamper_log):
    with open(tamper_log) as fh:
        lines = fh.readlines()
        print(f"\nTamper events log: {len(lines)} events")
        if lines:
            print("Last event:", lines[-1].strip()[:200])
