"""SUZURI の売れたもの・日別販売数・activities を API で取得してログに出す（読み取りのみ）。"""
import json, os, urllib.request, urllib.error, datetime

TOKEN = os.environ["SUZURI_TOKEN"]


def get(path):
    req = urllib.request.Request("https://suzuri.jp/api/v1" + path)
    req.add_header("Authorization", f"Bearer {TOKEN}")
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.loads(r.read().decode() or "{}")
    except urllib.error.HTTPError as e:
        return {"error": e.code, "body": e.read().decode(errors="replace")[:300]}


today = datetime.date.today()
start = (today - datetime.timedelta(days=40)).isoformat()
print("SOLD", json.dumps(get("/user/sold?type=goods&limit=50"), ensure_ascii=False)[:3000])
print("DAILY", json.dumps(get(f"/user/analytics/daily_sales?startDate={start}&endDate={today.isoformat()}"), ensure_ascii=False)[:3000])
acts = get("/activities?limit=30")
for a in acts.get("activities", []):
    print("ACT", a.get("createdAt"), a.get("eventType"), a.get("message", "")[:80])
if "error" in acts:
    print("ACT error", acts)
me = get("/user")
print("USER", json.dumps({k: me.get("user", {}).get(k) for k in ("name", "displayName")}, ensure_ascii=False))
