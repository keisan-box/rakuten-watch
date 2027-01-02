#!/usr/bin/env python3
"""SNS自動投稿（Bluesky / Threads / X）— Python標準ライブラリのみ

  python post.py --slot morning --dry-run    # 投稿せずに文面だけ表示
  python post.py                             # 日本時間の時刻で朝/夕を判定して投稿

環境変数（GitHub Actions の Secrets に登録）
  BLUESKY_HANDLE, BLUESKY_APP_PASSWORD        Bluesky（アプリパスワード）
  THREADS_TOKEN                               Threads（長期アクセストークン）
  X_TOKEN_KEY, X_REFRESH_TOKEN（初回のみ）   X を api モードで使う場合（OAuth 2.0。client_id は config.json）
  GITHUB_TOKEN, GITHUB_REPOSITORY             X を intent モードで使う場合（Actionsが自動で渡す）

スパム扱いを避けるためのルール（コードで強制）
  - 1日2回まで。同じネタは全部使い切るまで再投稿しない。2周目以降は文面の型を変える
  - 宣伝（販売ページへの誘導）は週1回。残りは役に立つ情報（プロンプト・ツール・値下がり情報）
  - ハッシュタグは1投稿2個まで。フォロー・いいね・リプライの自動化はしない
  - 楽天の商品紹介には #PR を付ける（ステマ規制対応）
"""
import argparse
import datetime as dt
import hashlib
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import unicodedata
from pathlib import Path

ROOT = Path(__file__).resolve().parent
JST = dt.timezone(dt.timedelta(hours=9))
STATE = ROOT / "state.json"
LIMITS = {"bluesky": 300, "threads": 500, "x": 280}


# ---------------------------------------------------------------- 文字数
def x_len(s):
    """Xの文字数（全角=2、URL=23）"""
    n = 0
    for part in re.split(r"(https?://\S+)", s):
        if part.startswith("http"):
            n += 23
            continue
        for ch in part:
            n += 2 if unicodedata.east_asian_width(ch) in "WFA" or ord(ch) > 0x2000 else 1
    return n


def plain_len(s):
    return len(s)


COUNTERS = {"bluesky": plain_len, "threads": plain_len, "x": x_len}


def usable(url):
    return bool(url) and "USERNAME" not in url and "REPO" not in url


# ---------------------------------------------------------------- ネタ
def load_prompts():
    text = (ROOT / "content" / "prompts.txt").read_text(encoding="utf-8")
    out = []
    for m in re.finditer(r"^### (\d+)\. (.+?)\n```\n(.*?)```\n(?:もう一押し：([^\n]+))?", text, re.S | re.M):
        num, title, body, tip = m.group(1), m.group(2).strip(), m.group(3).strip(), (m.group(4) or "").strip()
        out.append({"id": f"p{num}", "title": title, "body": body, "tip": tip})
    return out


def load_tools(cfg):
    """ツールサイトの tools.json / games.json を毎回取りにいく（ツールが増えても自動で反映）。失敗したら同梱のコピー"""
    items = []
    for key, kind in (("tools_json_url", "tool"), ("games_json_url", "game")):
        url = cfg.get(key, "")
        try:
            data = fetch_json(url) if usable(url) else None
        except (urllib.error.URLError, ValueError):
            data = None
        if data is None and kind == "tool":
            data = json.loads((ROOT / "content" / "tools.json").read_text(encoding="utf-8"))
        for d in data or []:
            items.append(dict(d, kind=kind))
    return items


def prompt_post(p, cfg, cycle, with_cta):
    """長い順に候補を返す。プラットフォームの上限に収まる最初の候補を使う"""
    lines = p["body"].splitlines()
    head = ["【仕事で使えるAIプロンプト】", "【コピペOKのAIプロンプト】", "【今日のAIプロンプト】"][cycle % 3]
    tip = f"\n\n答えが物足りなければ続けて「{p['tip'].strip('「」')}」と送るのがコツです。" if p["tip"] else ""
    booth = cfg["links"].get("booth_item", "")
    cta = f"\n\n50個まとめたPDF→ {booth}" if with_cta and usable(booth) else ""
    tag = "\n#ChatGPT #AI活用"
    short_body = "\n".join(lines[:2])
    cands = [
        f"{head}{p['title']}\n\n{p['body']}{tip}{cta}{tag}",
        f"{head}{p['title']}\n\n{p['body']}{tip}{cta}",
        f"{head}{p['title']}\n\n{p['body']}{cta}",
        f"{head}{p['title']}\n\n{short_body}\n（以下、条件を箇条書きで指定）{tip}{cta}",
        f"{head}{p['title']}\n\n{short_body}{cta}",
        f"{head}{p['title']}\n\n{lines[0]}{cta}",
        f"{head}{p['title']}\n{lines[0]}",
    ]
    return cands


GAME_TEMPLATES = [
    "ちょっとした息抜きに、無料のブラウザゲームをどうぞ。\n「{h1}」{desc}",
    "{h1}：{desc}",
]

TOOL_TEMPLATES = [
    "{h1}、ブックマークしておくと地味に便利です。\n{desc}\n登録不要・無料で使えます。",
    "「{h1}」をサッと済ませたい時用のツールを置いています。\n{desc}",
    "{desc}\nスマホでも使える無料ツールです（{h1}）。",
]


def tool_post(t, cfg, cycle):
    base = cfg["links"].get("tools_site", "")
    url = f"{base.rstrip('/')}/{t['slug']}/" if usable(base) else ""
    tpl = GAME_TEMPLATES if t.get("kind") == "game" else TOOL_TEMPLATES
    if t.get("sns"):  # tools.json に専用の紹介文があればそれを使う
        body = t["sns"][cycle % len(t["sns"])]
    else:
        body = tpl[cycle % len(tpl)].format(h1=t["h1"], desc=t["desc"])
    tail = f"\n{url}" if url else ""
    first = t["desc"].split("。")[0] + "。"
    label = "無料ゲーム" if t.get("kind") == "game" else "無料ツール"
    return [f"{body}{tail}", f"{t['h1']}の{label}。\n{first}{tail}", f"{t['h1']}の{label}{tail}"]


def promo_post(cfg, idx):
    booth = cfg["links"].get("booth", "")
    if not usable(booth):
        return None
    texts = cfg["promo_texts"]
    t = texts[idx % len(texts)]
    first = t.split("\n")[0]
    return [f"{t}\n\n▶ {booth}", f"{first}\n\n▶ {booth}",
            f"コピペで使えるAIプロンプト集を、仕事・副業・家事・勉強など場面別に出しています。\n▶ {booth}"]


def coconala_post(cfg, idx):
    items = cfg.get("coconala_texts") or []
    if not items:
        return None
    it = items[idx % len(items)]
    url = it.get("url") or cfg["links"].get("coconala", "")
    if not usable(url):
        return None
    t = it["text"]
    first = t.split("\n")[0]
    hint = "ココナラで「しごとAIラボ」と検索"
    return [f"{t}\n\n▶ {url}\n（{hint}）", f"{first}\n\n▶ {url}\n（{hint}）",
            f"{first}\n▶ {url}"]


def suzuri_post(cfg, state):
    """SUZURIの新作紹介。suzuri-shop/posted.json（投稿済みデザイン）から、まだ紹介していない一番新しいものを選ぶ"""
    shop = cfg["links"].get("suzuri", "")
    base = ROOT.parent / "suzuri-shop"
    try:
        posted = json.loads((base / "posted.json").read_text(encoding="utf-8"))
        phrases = {x["id"]: x for x in json.loads((base / "phrases.json").read_text(encoding="utf-8"))}
    except Exception:
        return None
    done = set(state.setdefault("suzuri_done", []))
    left = sorted((v.get("at", ""), k) for k, v in posted.items() if k not in done and k in phrases)
    if not left or not usable(shop):
        return None
    did = left[-1][1]
    state["suzuri_done"] = (state["suzuri_done"] + [did])[-300:]
    words = "".join(phrases[did]["lines"])
    hint = "SUZURIで「ゆる語録商店」と検索"
    return [f"ゆる語録商店の新作「{words}」。\nTシャツ・パーカー・マグ・ステッカー・スマホケースなどにしました。\n\n▶ {shop}\n（{hint}）",
            f"ゆる語録商店の新作「{words}」。Tシャツやマグなどにしました。\n▶ {shop}\n（{hint}）",
            f"新作グッズ「{words}」\n▶ {shop}\n（{hint}）"]


def line_post(cfg, idx):
    """LINEスタンプ「まるもち」の紹介。URLが未登録のセットは検索ワードだけで案内する"""
    items = cfg.get("line_stickers") or []
    if not items:
        return None
    it = items[idx % len(items)]
    url = it.get("url", "")
    hint = "LINEスタンプショップで「まるもち」と検索"
    link = f"\n▶ {url}" if usable(url) else ""
    t = it["text"]
    first = t.split("\n")[0]
    return [f"LINEスタンプ「{it['title']}」販売中です。\n{t}{link}\n（{hint}）",
            f"LINEスタンプ「{it['title']}」販売中。\n{first}{link}\n（{hint}）",
            f"LINEスタンプ「{it['title']}」{link}\n（{hint}）"]


def fetch_json(url):
    req = urllib.request.Request(url, headers={"User-Agent": "sns-autopost/1.0"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)


def rakuten_post(cfg, day):
    base, site = cfg.get("rakuten_data_base", ""), cfg["links"].get("rakuten_site", "")
    if not (base and usable(base) and usable(site)):
        return None
    try:
        if base.startswith("http"):
            snap = fetch_json(f"{base}{day.isoformat()}.json")
        else:  # 同じリポジトリ内の data/daily を直接読む
            snap = json.loads((ROOT / base / f"{day.isoformat()}.json").read_text(encoding="utf-8"))
    except (urllib.error.URLError, ValueError, OSError) as e:
        print(f"楽天データなし: {e}")
        return None
    drops = [i for i in snap.get("drops", []) if i.get("prev_price")][:3]
    if not drops:
        return None
    url = f"{site.rstrip('/')}/archive/{day.isoformat()}.html"

    def line(i, n):
        name = re.sub(r"[【\[].*?[】\]]", "", i["name"]).strip() or i["name"]
        name = name[:n] + ("…" if len(name) > n else "")
        pct = round((i["prev_price"] - i["price"]) / i["prev_price"] * 100)
        return f"・{name} {i['prev_price']:,}→{i['price']:,}円（-{pct}%）"

    head = f"【{day.month}/{day.day} 楽天の売れ筋 値下がり】"
    tail = f"\n\nランキング上位から毎朝自動でまとめています→ {url}\n#PR"
    return [
        head + "\n" + "\n".join(line(i, 30) for i in drops) + tail,
        head + "\n" + "\n".join(line(i, 18) for i in drops) + tail,
        head + "\n" + "\n".join(line(i, 14) for i in drops[:2]) + f"\n{url}\n#PR",
        head + "\n" + line(drops[0], 14) + f"\n{url}\n#PR",
    ]


def strip_links(text):
    """X APIはリンク付き投稿が1件約30円と高いので、リンクを外して「プロフィールから」に置き換える"""
    if "http" not in text:
        return text
    t = re.sub(r"\s*(▶|→)?\s*https?://\S+", "", text)
    t = re.sub(r"\n.*PDF$", "", t)
    if "と検索" in t:  # ココナラ紹介など、検索で辿れる投稿はプロフィール誘導を付けない
        return t.strip()
    return t.strip() + "\n（リンクはプロフィールから）"


def fit(cands, platform, allow_links=True):
    count = COUNTERS[platform]
    for c in cands:
        c = c if allow_links else strip_links(c)
        if count(c) <= LIMITS[platform]:
            return c
    c = cands[-1] if allow_links else strip_links(cands[-1])
    while count(c) > LIMITS[platform]:
        c = c[:-2]
    return c + "…"


# ---------------------------------------------------------------- 状態
def load_state():
    if STATE.exists():
        return json.loads(STATE.read_text(encoding="utf-8"))
    return {"used": {"prompt": [], "tool": []}, "cycle": {"prompt": 0, "tool": 0}, "promo": 0, "prompt_count": 0, "history": []}


def pick(state, kind, items):
    used = set(state["used"][kind])
    left = [i for i in items if (i["id"] if "id" in i else i["slug"]) not in used]
    if not left:
        state["used"][kind] = []
        state["cycle"][kind] += 1
        left = items
    it = left[0]
    state["used"][kind].append(it["id"] if "id" in it else it["slug"])
    return it


def build(cfg, state, slot, day):
    """(種類, 候補リスト) を返す"""
    if slot == "morning":
        r = rakuten_post(cfg, day)
        if r:
            return "rakuten", r
        kind = "prompt"
    else:
        kind = cfg["evening_by_weekday"][day.weekday()]
    if kind == "coconala":
        p = coconala_post(cfg, state.get("coconala", 0))
        if p:
            state["coconala"] = state.get("coconala", 0) + 1
            return "coconala", p
        kind = "prompt"
    if kind == "suzuri":
        p = suzuri_post(cfg, state)
        if p:
            return "suzuri", p
        kind = "prompt"
    if kind == "line":
        p = line_post(cfg, state.get("line", 0))
        if p:
            state["line"] = state.get("line", 0) + 1
            return "line", p
        kind = "prompt"
    if kind == "promo":
        p = promo_post(cfg, state["promo"])
        if p:
            state["promo"] += 1
            return "promo", p
        kind = "prompt"
    if kind == "tool":
        t = pick(state, "tool", load_tools(cfg))
        return "tool", tool_post(t, cfg, state["cycle"]["tool"])
    p = pick(state, "prompt", load_prompts())
    state["prompt_count"] += 1
    return "prompt", prompt_post(p, cfg, state["cycle"]["prompt"], with_cta=state["prompt_count"] % 4 == 0)


# ---------------------------------------------------------------- 投稿先
def http(method, url, data=None, headers=None, form=False):
    h = {"User-Agent": "sns-autopost/1.0"}
    h.update(headers or {})
    body = None
    if data is not None:
        if form:
            body = urllib.parse.urlencode(data).encode()
            h["Content-Type"] = "application/x-www-form-urlencoded"
        else:
            body = json.dumps(data).encode()
            h["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=body, headers=h, method=method)
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            raw = r.read()
            return json.loads(raw) if raw else {}
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"{method} {url.split('?')[0]} -> HTTP {e.code}: {e.read()[:400]!r}") from None


def bluesky_facets(text):
    b = text.encode("utf-8")
    facets = []
    for m in re.finditer(rb"https?://[^\s]+", b):
        facets.append({"index": {"byteStart": m.start(), "byteEnd": m.end()},
                       "features": [{"$type": "app.bsky.richtext.facet#link", "uri": m.group().decode()}]})
    for m in re.finditer(rb"(?:^|\s)(#[^\s#]+)", b):
        s, e = m.start(1), m.end(1)
        facets.append({"index": {"byteStart": s, "byteEnd": e},
                       "features": [{"$type": "app.bsky.richtext.facet#tag", "tag": b[s + 1:e].decode()}]})
    return facets


def post_bluesky(text, handle=""):
    handle = (os.environ.get("BLUESKY_HANDLE") or handle).strip().lstrip("@")
    pw = (os.environ.get("BLUESKY_APP_PASSWORD") or "").strip()
    if not (handle and pw):
        return "skip: BLUESKY_HANDLE / BLUESKY_APP_PASSWORD 未設定"
    if not re.fullmatch(r"[a-z0-9]{4}(-[a-z0-9]{4}){3}", pw):  # 値そのものは出さず、形式だけ確認
        print(f"注意: BLUESKY_APP_PASSWORD がアプリパスワードの形式（xxxx-xxxx-xxxx-xxxx）ではありません（{len(pw)}文字）")
    # 登録した値が意図どおりかを照合するための指紋（ハッシュの先頭8桁。値そのものは分からない）
    print(f"bluesky: handle={handle} pw_fingerprint={hashlib.sha256(pw.encode()).hexdigest()[:8]}")
    s = http("POST", "https://bsky.social/xrpc/com.atproto.server.createSession", {"identifier": handle, "password": pw})
    rec = {"$type": "app.bsky.feed.post", "text": text, "langs": ["ja"],
           "createdAt": dt.datetime.now(dt.timezone.utc).isoformat().replace("+00:00", "Z")}
    f = bluesky_facets(text)
    if f:
        rec["facets"] = f
    r = http("POST", "https://bsky.social/xrpc/com.atproto.repo.createRecord",
             {"repo": s["did"], "collection": "app.bsky.feed.post", "record": rec},
             {"Authorization": f"Bearer {s['accessJwt']}"})
    return f"ok {r.get('uri')}"


def post_threads(text):
    tok = os.environ.get("THREADS_TOKEN")
    if not tok:
        return "skip: THREADS_TOKEN 未設定"
    c = http("POST", "https://graph.threads.net/v1.0/me/threads",
             {"media_type": "TEXT", "text": text, "access_token": tok}, form=True)
    time.sleep(5)  # 公式推奨：作成から公開まで少し待つ
    r = http("POST", "https://graph.threads.net/v1.0/me/threads_publish",
             {"creation_id": c["id"], "access_token": tok}, form=True)
    return f"ok {r.get('id')}"


X_TOKEN_FILE = ROOT / "x_token.enc"


def _openssl(args, data):
    import subprocess
    r = subprocess.run(["openssl", "enc", "-aes-256-cbc", "-pbkdf2", "-iter", "200000", "-a", "-A",
                        "-pass", "env:X_TOKEN_KEY"] + args, input=data.encode(), capture_output=True)
    if r.returncode:
        raise RuntimeError("openssl: " + r.stderr.decode()[:200])
    return r.stdout.decode().strip()


def post_x_api(text, client_id=""):
    """X API（OAuth 2.0）。2026年12月以降に作ったアプリは OAuth 1.0a が使えないため、
    リフレッシュトークンで毎回アクセストークンを取り直す。リフレッシュトークンは使うたびに新しくなるので、
    X_TOKEN_KEY で暗号化して x_token.enc に保存し、ワークフローがコミットする（公開リポジトリでも中身は読めない）"""
    client_id = os.environ.get("X_CLIENT_ID") or client_id
    if not (client_id and os.environ.get("X_TOKEN_KEY")):
        return "skip: X_CLIENT_ID / X_TOKEN_KEY 未設定"
    if X_TOKEN_FILE.exists():
        refresh = _openssl(["-d"], X_TOKEN_FILE.read_text().strip() + "\n")
    else:
        refresh = (os.environ.get("X_REFRESH_TOKEN") or "").strip()
    if not refresh:
        return "skip: X_REFRESH_TOKEN 未設定"
    tok = http("POST", "https://api.x.com/2/oauth2/token",
               {"grant_type": "refresh_token", "refresh_token": refresh, "client_id": client_id}, form=True)
    if tok.get("refresh_token"):  # すぐ保存（このあと投稿に失敗しても次回使えるように）
        X_TOKEN_FILE.write_text(_openssl([], tok["refresh_token"]) + "\n")
    r = http("POST", "https://api.x.com/2/tweets", {"text": text},
             {"Authorization": f"Bearer {tok['access_token']}"})
    return f"ok {r.get('data', {}).get('id')}"


def post_x_intent(text, day, slot):
    """無料モード：下書き入りのX投稿リンクを GitHub Issue で届ける（スマホのGitHubアプリに通知が来る）"""
    tok, repo = os.environ.get("GITHUB_TOKEN"), os.environ.get("GITHUB_REPOSITORY")
    link = "https://x.com/intent/post?text=" + urllib.parse.quote(text)
    if not (tok and repo):
        return f"skip: GITHUB_TOKEN 未設定（リンク: {link}）"
    api = f"https://api.github.com/repos/{repo}/issues"
    gh = {"Authorization": f"Bearer {tok}", "Accept": "application/vnd.github+json"}
    for old in http("GET", f"{api}?state=open&labels=x-post&per_page=50", headers=gh):
        http("PATCH", f"{api}/{old['number']}", {"state": "closed"}, gh)
    label = "朝" if slot == "morning" else "夜"
    body = (f"### [▶ タップしてXで投稿する]({link})\n\n開いたら内容を確認して「ポスト」を押すだけです。\n\n"
            f"---\n{text}\n")
    r = http("POST", api, {"title": f"X投稿 {day.month}/{day.day} {label}", "body": body, "labels": ["x-post"],
                                "assignees": [repo.split("/")[0]]}, gh)
    return f"ok issue #{r.get('number')}"


def notify_failure(results, day, slot):
    """投稿に失敗した投稿先があれば GitHub Issue（ラベル sns-alert）で知らせる。
    スマホのGitHubアプリとメールに通知が届く。開いたままのお知らせがあればコメントを足す"""
    bad = {k: v for k, v in results.items() if str(v).startswith("error")}
    tok, repo = os.environ.get("GITHUB_TOKEN"), os.environ.get("GITHUB_REPOSITORY")
    if not (bad and tok and repo):
        return
    lines = []
    for k, v in bad.items():
        hint = ""
        v_low = str(v).lower()
        if k == "x" and ("http 402" in v_low or "credit" in v_low or "spend" in v_low or "payment" in v_low):
            hint = ("→ **Xのクレジット残高切れ、または月の上限（スペンドキャップ）に達した可能性が高いです。**"
                    "console.x.com の Billing でクレジットを追加するか、上限を見直してください。")
        elif k == "x" and ("oauth2/token" in v_low or "invalid_request" in v_low or "http 401" in v_low):
            hint = "→ Xのログイン情報（トークン）が無効になった可能性があります。Claudeに「Xのトークン切れ」と伝えてください。"
        elif k == "bluesky" and "http 401" in v_low:
            hint = "→ Blueskyのアプリパスワードが無効になった可能性があります。"
        lines.append(f"- **{k}**: `{str(v)[:300]}`\n  {hint}".rstrip())
    label = "朝" if slot == "morning" else "夜"
    body = f"{day} {label}の自動投稿で失敗がありました。\n\n" + "\n".join(lines)
    api = f"https://api.github.com/repos/{repo}/issues"
    gh = {"Authorization": f"Bearer {tok}", "Accept": "application/vnd.github+json"}
    try:
        open_ = http("GET", f"{api}?state=open&labels=sns-alert&per_page=5", headers=gh)
        if open_:
            http("POST", f"{api}/{open_[0]['number']}/comments", {"body": body}, gh)
        else:
            http("POST", api, {"title": "⚠️ SNS自動投稿で失敗があります", "body": body,
                               "labels": ["sns-alert"], "assignees": [repo.split("/")[0]]}, gh)
        print("失敗のお知らせを Issue に出しました")
    except Exception as e:
        print(f"お知らせ Issue の作成に失敗: {e}")


# ---------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--slot", choices=["morning", "evening"])
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--date", help="YYYY-MM-DD（テスト用）")
    a = ap.parse_args()
    now = dt.datetime.now(JST)
    day = dt.date.fromisoformat(a.date) if a.date else now.date()
    slot = a.slot or ("morning" if now.hour < 12 else "evening")
    cfg = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
    state = load_state()

    # 同じ日・同じ枠で投稿済みなら、失敗した投稿先だけ同じネタでやり直す（手動の再実行用）
    prev = next((h for h in reversed(state["history"]) if h["date"] == day.isoformat() and h["slot"] == slot), None)
    retry_only = None
    if prev and not a.dry_run:
        retry_only = {k for k, v in prev.get("results", {}).items() if not str(v).startswith("ok")}
        if not retry_only or "cands" not in prev:
            print(f"{day} {slot} は投稿済みのためスキップ")
            return
        kind, cands = prev["kind"], prev["cands"]
    else:
        kind, cands = build(cfg, state, slot, day)
    plat = dict(cfg["platforms"])
    if retry_only is not None:
        plat = {k: (v if k in retry_only else False) for k, v in plat.items()}
    results = {}
    errors = 0
    targets = []
    if plat.get("bluesky"):
        targets.append(("bluesky", fit(cands, "bluesky"), lambda t: post_bluesky(t, cfg.get("bluesky_handle", ""))))
    if plat.get("threads"):
        targets.append(("threads", fit(cands, "threads"), post_threads))
    if plat.get("x") == "api":
        targets.append(("x", fit(cands, "x", cfg.get("x_api_allow_links", False)),
                        lambda t: post_x_api(t, cfg.get("x_client_id", ""))))
    elif plat.get("x") == "intent":
        targets.append(("x", fit(cands, "x"), lambda t: post_x_intent(t, day, slot)))

    for name, text, fn in targets:
        print(f"===== {name} ({kind}, {COUNTERS[name](text)}/{LIMITS[name]}) =====\n{text}\n")
        if a.dry_run:
            continue
        try:
            results[name] = fn(text)
        except Exception as e:  # 1つ失敗しても他は投稿する
            results[name] = f"error: {e}"
            errors += 1
        print(f"-> {results[name]}")

    if a.dry_run:
        return
    if prev and retry_only is not None:
        prev["results"].update(results)
    else:
        state["history"] = (state["history"] + [{"date": day.isoformat(), "slot": slot, "kind": kind,
                                                 "cands": cands, "results": results}])[-60:]
    STATE.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")
    notify_failure(results, day, slot)
    if errors and errors == len(targets):
        sys.exit("すべての投稿先で失敗しました")


if __name__ == "__main__":
    main()
