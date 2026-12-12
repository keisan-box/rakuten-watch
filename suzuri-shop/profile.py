"""ショップのプロフィール（表示名・紹介文・アイコン・ヘッダー）を SUZURI API で設定する。
PUT /api/v1/user のパラメータは公式ドキュメントに明記がないため、候補のキーを順に試し、結果をログに出す。
"""
import base64, json, os, urllib.request, urllib.error
from pathlib import Path

ROOT = Path(__file__).resolve().parent
TOKEN = os.environ["SUZURI_TOKEN"]
cfg = json.loads((ROOT / "profile.json").read_text(encoding="utf-8"))


def call(method, path, body=None):
    req = urllib.request.Request("https://suzuri.jp/api/v1" + path, method=method,
                                 data=json.dumps(body).encode() if body is not None else None)
    req.add_header("Authorization", f"Bearer {TOKEN}")
    req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            return r.status, json.loads(r.read().decode() or "{}")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode(errors="replace")[:300]


def uri(name):
    return "data:image/png;base64," + base64.b64encode((ROOT / "branding" / name).read_bytes()).decode()


def show(tag, res):
    st, body = res
    u = body.get("user", {}) if isinstance(body, dict) else {}
    print(tag, st, json.dumps({k: u.get(k) for k in ("displayName", "avatarUrl", "profile")}, ensure_ascii=False)[:400] if u else body)


show("before", call("GET", "/user"))
show("text", call("PUT", "/user", {"displayName": cfg["displayName"],
                                   "profile": {"body": cfg["body"], "url": cfg["url"]},
                                   "body": cfg["body"], "url": cfg["url"]}))
for key in ("avatar", "avatarUrl"):
    show("avatar:" + key, call("PUT", "/user", {key: uri("icon.png")}))
for body in ({"profile": {"header": uri("header.png")}}, {"header": uri("header.png")},
             {"profile": {"headerUrl": uri("header.png")}}):
    show("header:" + list(body)[0], call("PUT", "/user", body))
show("after", call("GET", "/user"))
