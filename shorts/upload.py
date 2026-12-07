#!/usr/bin/env python3
"""make_short.py が作った動画を YouTube Data API v3 でアップロードする（標準ライブラリのみ）。

環境変数:
  YT_CLIENT_ID / YT_CLIENT_SECRET / YT_REFRESH_TOKEN  （必須。取得方法は shorts/README.md）
  YT_PRIVACY   public / unlisted / private（省略時 public）

注意: API の監査（Audit）を通過していない Google Cloud プロジェクトからのアップロードは、
YouTube 側で「非公開」に固定されます。監査通過までは private で動作確認してください。

使い方:
  python shorts/upload.py                 # 今日の動画
  python shorts/upload.py --date 2026-12-05
"""
import argparse
import datetime as dt
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = HERE / "out"
LOG = HERE / "uploaded.json"
JST = dt.timezone(dt.timedelta(hours=9))


def access_token():
    body = urllib.parse.urlencode({
        "client_id": os.environ["YT_CLIENT_ID"],
        "client_secret": os.environ["YT_CLIENT_SECRET"],
        "refresh_token": os.environ["YT_REFRESH_TOKEN"],
        "grant_type": "refresh_token",
    }).encode()
    try:
        with urllib.request.urlopen("https://oauth2.googleapis.com/token", data=body, timeout=30) as r:
            return json.load(r)["access_token"]
    except urllib.error.HTTPError as e:
        msg = e.read().decode(errors="replace")
        hint = ""
        if "invalid_grant" in msg:
            hint = ("\n→ リフレッシュトークンが失効しています。OAuth同意画面が「テスト」のままだと7日で失効します。"
                    "「本番環境」に公開してからトークンを取り直してください（README参照）。")
        sys.exit(f"トークン取得に失敗: HTTP {e.code} {msg[:300]}{hint}")


def start_session(token, meta, size, parts):
    privacy = os.environ.get("YT_PRIVACY", "public")
    body = {
        "snippet": {
            "title": meta["title"],
            "description": meta["description"],
            "tags": meta["tags"],
            "categoryId": "22",
            "defaultLanguage": "ja",
            "defaultAudioLanguage": "ja",
        },
        "status": {"privacyStatus": privacy, "selfDeclaredMadeForKids": False, "embeddable": True},
    }
    if "paidProductPlacementDetails" in parts:
        # アフィリエイト（PR）を含むため「有料プロモーション」を申告する
        body["paidProductPlacementDetails"] = {"hasPaidProductPlacement": True}
    url = ("https://www.googleapis.com/upload/youtube/v3/videos?uploadType=resumable&part="
           + ",".join(parts))
    req = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST", headers={
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json; charset=UTF-8",
        "X-Upload-Content-Type": "video/mp4",
        "X-Upload-Content-Length": str(size),
    })
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.headers["Location"]


def upload(path, meta):
    token = access_token()
    data = path.read_bytes()
    parts = ["snippet", "status", "paidProductPlacementDetails"]
    try:
        loc = start_session(token, meta, len(data), parts)
    except urllib.error.HTTPError as e:
        msg = e.read().decode(errors="replace")
        if e.code == 400 and "paidProductPlacement" in msg:
            parts.remove("paidProductPlacementDetails")
            loc = start_session(token, meta, len(data), parts)
        else:
            sys.exit(f"アップロード開始に失敗: HTTP {e.code} {msg[:500]}")
    for attempt in range(5):
        req = urllib.request.Request(loc, data=data, method="PUT", headers={
            "Authorization": f"Bearer {token}", "Content-Type": "video/mp4"})
        try:
            with urllib.request.urlopen(req, timeout=600) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code in (500, 502, 503, 504) and attempt < 4:
                time.sleep(10 * (attempt + 1))
                continue
            sys.exit(f"アップロードに失敗: HTTP {e.code} {e.read()[:500]!r}")
        except (urllib.error.URLError, TimeoutError):
            if attempt < 4:
                time.sleep(10 * (attempt + 1))
                continue
            raise


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", default=dt.datetime.now(JST).date().isoformat())
    a = ap.parse_args()
    for k in ("YT_CLIENT_ID", "YT_CLIENT_SECRET", "YT_REFRESH_TOKEN"):
        if not os.environ.get(k):
            print(f"{k} が未設定なのでアップロードはスキップします（動画は Actions の成果物から確認できます）")
            return
    meta_path = OUT / f"{a.date}.json"
    if not meta_path.exists():
        sys.exit(f"{meta_path} がありません。先に make_short.py を実行してください")
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    log = json.loads(LOG.read_text(encoding="utf-8")) if LOG.exists() else {}
    if a.date in log:
        print(f"{a.date} はアップロード済み: https://youtube.com/shorts/{log[a.date]['id']}")
        return
    res = upload(OUT / meta["file"], meta)
    vid = res["id"]
    log[a.date] = {"id": vid, "title": meta["title"], "format": meta["format"],
                   "privacy": res.get("status", {}).get("privacyStatus")}
    LOG.write_text(json.dumps(log, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"アップロード完了: https://youtube.com/shorts/{vid}（{log[a.date]['privacy']}）")


if __name__ == "__main__":
    main()
