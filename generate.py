#!/usr/bin/env python3
"""楽天ランキング／Yahoo!ショッピングの人気順を取得し、前日との差分（値下がり・急上昇・新登場）を静的サイトとして出力する。

標準ライブラリのみ。GitHub Actions から毎日実行する想定。

環境変数:
  RAKUTEN_APP_ID      楽天ウェブサービスのアプリID（必須）
  RAKUTEN_ACCESS_KEY  同アクセスキー（必須）
  RAKUTEN_AFFILIATE_ID 楽天アフィリエイトID（任意。あるとリンクが成果対象になる）
  YAHOO_APP_ID        Yahoo!デベロッパーネットワークのClient ID（source=yahoo のとき必須）
  VC_AFFILIATE_ID     バリューコマースのアフィリエイトID（任意。config の vc_affiliate_id でも可）

config.json の "source" で取得元を選ぶ: "rakuten"（既定）または "yahoo"。
  SITE_BASE_URL       config.json の base_url を上書き（任意）

使い方:
  python generate.py            # API から取得してビルド
  python generate.py --demo     # ダミーデータでビルド（動作確認用、data/ は汚さない）
"""
import argparse
import datetime as dt
import html
import json
import os
import random
import shutil
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path
from xml.sax.saxutils import escape as xml_escape

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
OUT = ROOT / "_site"
API = "https://openapi.rakuten.co.jp/ichibaranking/api/IchibaItem/Ranking/20220601"
JST = dt.timezone(dt.timedelta(hours=9))
YAHOO_API = "https://shopping.yahooapis.jp/ShoppingWebService/V3/itemSearch"

SOURCES = {
    "rakuten": {"mall": "楽天市場", "short": "楽天", "rank": "ランキング", "asp": "楽天アフィリエイト",
                "api": "楽天ウェブサービスのランキングAPI",
                "credit": '<a href="https://webservice.rakuten.co.jp/" target="_blank" rel="noopener">Supported by Rakuten Developers</a>'},
    "yahoo": {"mall": "Yahoo!ショッピング", "short": "Yahoo!ショッピング", "rank": "人気順（おすすめ順）",
              "asp": "バリューコマース（Yahoo!ショッピングのアフィリエイト）",
              "api": "Yahoo!ショッピング商品検索API",
              "credit": '<a href="https://developer.yahoo.co.jp/sitemap/" target="_blank" rel="noopener">Webサービス by Yahoo! JAPAN</a>'},
}
S = SOURCES["rakuten"]


# ---------------------------------------------------------------- 取得
def fetch_genre(genre_id, app_id, access_key, affiliate_id, limit, site_url=""):
    params = {"applicationId": app_id, "accessKey": access_key, "formatVersion": "2",
              "elements": "rank,itemName,itemPrice,itemCode,itemUrl,affiliateUrl,mediumImageUrls,shopName,reviewAverage,reviewCount,pointRate"}
    if genre_id != "0":
        params["genreId"] = genre_id
    if affiliate_id:
        params["affiliateId"] = affiliate_id
    url = API + "?" + urllib.parse.urlencode(params)
    headers = {"User-Agent": "daily-ranking-site/1.0"}
    if site_url:  # 2026年の新APIはアプリ登録した「許可サイト」の Referer/Origin を要求する
        parts = urllib.parse.urlsplit(site_url)
        headers["Referer"] = site_url.rstrip("/") + "/"
        headers["Origin"] = f"{parts.scheme}://{parts.netloc}"
    req = urllib.request.Request(url, headers=headers)
    for attempt in range(4):
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                body = json.load(r)
            break
        except urllib.error.HTTPError as e:
            if e.code == 429 and attempt < 3:
                time.sleep(5 * (attempt + 1))
                continue
            raise RuntimeError(f"genre {genre_id}: HTTP {e.code} {e.read()[:300]!r}") from e
    items = []
    for it in body.get("Items", [])[:limit]:
        imgs = it.get("mediumImageUrls") or []
        img = imgs[0] if imgs else ""
        if isinstance(img, dict):
            img = img.get("imageUrl", "")
        items.append({
            "rank": int(it.get("rank", 0)),
            "code": it.get("itemCode", ""),
            "name": it.get("itemName", ""),
            "price": int(it.get("itemPrice", 0)),
            "url": it.get("affiliateUrl") or it.get("itemUrl", ""),
            "img": img,
            "shop": it.get("shopName", ""),
            "review": float(it.get("reviewAverage") or 0),
            "reviews": int(it.get("reviewCount") or 0),
            "point": int(it.get("pointRate") or 1),
        })
    return items


def fetch_genre_yahoo(category_id, app_id, vc_id, limit):
    params = {"appid": app_id.strip(), "genre_category_id": category_id, "sort": "-score",
              "results": str(min(limit, 100)), "in_stock": "true"}
    if vc_id:
        params.update({"affiliate_type": "vc", "affiliate_id": vc_id})
    req = urllib.request.Request(YAHOO_API + "?" + urllib.parse.urlencode(params),
                                 headers={"User-Agent": "daily-ranking-site/1.0"})  # appid はクエリだけで渡す（ヘッダーと重複すると401）
    for attempt in range(4):
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                body = json.load(r)
            break
        except urllib.error.HTTPError as e:
            if e.code == 429 and attempt < 3:
                time.sleep(5 * (attempt + 1))
                continue
            raise RuntimeError(f"yahoo category {category_id}: HTTP {e.code} {e.read()[:300]!r}") from e
    items = []
    for rank, it in enumerate(body.get("hits", [])[:limit], 1):
        review = it.get("review") or {}
        img = (it.get("image") or {}).get("medium") or ""
        point = it.get("point") or {}
        items.append({
            "rank": rank,
            "code": "y:" + str(it.get("code", "")),
            "name": it.get("name", ""),
            "price": int(it.get("price") or 0),
            "url": it.get("url", ""),
            "img": img,
            "shop": (it.get("seller") or {}).get("name", ""),
            "review": float(review.get("rate") or 0),
            "reviews": int(review.get("count") or 0),
            "point": int(point.get("times") or 1),
        })
    return items


def demo_items(genre, day_seed, limit):
    rnd = random.Random(f"{genre['id']}-{day_seed}")
    pool = list(range(limit + 10))
    rnd.shuffle(pool)
    out = []
    for rank, n in enumerate(pool[:limit], 1):
        base = 1000 + (n * 377) % 9000
        price = base - (rnd.choice([0, 0, 0, 100, 300]) if day_seed % 2 else 0)
        out.append({"rank": rank, "code": f"demo:{genre['slug']}-{n}",
                    "name": f"【デモ】{genre['name']}の人気商品 No.{n}",
                    "price": price, "url": "#", "img": "", "shop": "デモショップ",
                    "review": round(3.5 + (n % 15) / 10, 2), "reviews": n * 13, "point": 1})
    return out


# ---------------------------------------------------------------- 差分
def diff(today, yesterday):
    prev = {i["code"]: i for i in yesterday}
    for it in today:
        p = prev.get(it["code"])
        it["prev_rank"] = p["rank"] if p else None
        it["prev_price"] = p["price"] if p else None
    drops = [i for i in today if i["prev_price"] and i["price"] < i["prev_price"]]
    drops.sort(key=lambda i: (i["prev_price"] - i["price"]) / i["prev_price"], reverse=True)
    risers = [i for i in today if i["prev_rank"] and i["prev_rank"] - i["rank"] >= 3]
    risers.sort(key=lambda i: i["prev_rank"] - i["rank"], reverse=True)
    new = [i for i in today if i["prev_rank"] is None] if yesterday else []
    return drops, risers, new


# ---------------------------------------------------------------- HTML
E = html.escape


def yen(n):
    return f"{n:,}円"


def badge(it):
    if it.get("prev_rank") is None:
        return '<span class="b new">NEW</span>'
    d = it["prev_rank"] - it["rank"]
    if d > 0:
        return f'<span class="b up">▲{d}</span>'
    if d < 0:
        return f'<span class="b down">▼{-d}</span>'
    return '<span class="b same">→</span>'


def card(it, show_rank=True):
    price = yen(it["price"])
    if it.get("prev_price") and it["price"] < it["prev_price"]:
        off = it["prev_price"] - it["price"]
        price = f'<s>{yen(it["prev_price"])}</s> <strong>{yen(it["price"])}</strong> <span class="off">{off:,}円安</span>'
    img = f'<img src="{E(it["img"])}" alt="" loading="lazy" width="128" height="128">' if it["img"] else '<div class="noimg"></div>'
    rank = f'<div class="rank">{it["rank"]}位 {badge(it)}</div>' if show_rank else ""
    stars = f'★{it["review"]:.2f}（{it["reviews"]:,}件）' if it["reviews"] else ""
    pt = f' ポイント{it["point"]}倍' if it.get("point", 1) > 1 else ""
    return (f'<li class="card">{rank}<a href="{E(it["url"])}" rel="sponsored noopener" target="_blank">{img}'
            f'<span class="name">{E(it["name"][:90])}</span></a>'
            f'<div class="price">{price}</div><div class="meta">{E(it["shop"])} {stars}{pt}</div></li>')


def page(cfg, title, body, rel="", desc=None, canonical=""):
    desc = desc or cfg["site_description"]
    related = (f'<p><a href="{E(cfg["related_site_url"])}">{E(cfg.get("related_site_name", "関連サイト"))}</a></p>'
               if cfg.get("related_site_url") else "")
    nav = "".join(f'<a href="{rel}genre/{g["slug"]}.html">{E(g["name"])}</a>' for g in cfg["genres"])
    return f"""<!DOCTYPE html>
<html lang="ja"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{E(title)}</title>
<meta name="description" content="{E(desc)}">
<link rel="canonical" href="{E(cfg['base_url'] + '/' + canonical)}">
<link rel="alternate" type="application/rss+xml" href="{rel}feed.xml">
<link rel="stylesheet" href="{rel}style.css">
</head><body>
<header><a class="logo" href="{rel}index.html">{E(cfg['site_title'])}</a><nav>{nav}</nav></header>
<p class="pr">【PR】当サイトは{S["asp"]}を利用しています。商品リンクから購入されると運営者に報酬が支払われることがあります。価格・在庫は取得時点のもので、最新情報はリンク先でご確認ください。</p>
<main>{body}</main>
<footer>{related}<p>データは毎朝自動更新されます。<a href="{rel}archive/index.html">過去の記録</a> / <a href="{rel}about.html">このサイトについて</a></p>
<!-- API提供元のクレジット（利用規約で表示が必要） -->
<p>{S["credit"]}</p></footer>
</body></html>"""


def section(title, items, show_rank=True, empty="該当なし"):
    if not items:
        return f"<section><h2>{E(title)}</h2><p class='empty'>{E(empty)}</p></section>"
    return f"<section><h2>{E(title)}</h2><ul class='grid'>{''.join(card(i, show_rank) for i in items)}</ul></section>"


def build(cfg, day, results, history_days):
    if OUT.exists():
        shutil.rmtree(OUT)
    (OUT / "genre").mkdir(parents=True)
    (OUT / "archive").mkdir()
    shutil.copy(ROOT / "static" / "style.css", OUT / "style.css")
    date_jp = f"{day.year}年{day.month}月{day.day}日"

    all_drops, all_risers = [], []
    for g in cfg["genres"]:
        r = results[g["slug"]]
        for i in r["drops"]:
            all_drops.append((g, i))
        for i in r["risers"]:
            all_risers.append((g, i))
    all_drops.sort(key=lambda x: (x[1]["prev_price"] - x[1]["price"]) / x[1]["prev_price"], reverse=True)
    all_risers.sort(key=lambda x: x[1]["prev_rank"] - x[1]["rank"], reverse=True)

    # トップページ
    summary = "".join(
        f'<tr><td><a href="genre/{g["slug"]}.html">{E(g["name"])}</a></td><td>{len(results[g["slug"]]["drops"])}</td>'
        f'<td>{len(results[g["slug"]]["risers"])}</td><td>{len(results[g["slug"]]["new"])}</td></tr>'
        for g in cfg["genres"])
    body = (f"<h1>{date_jp}の{S['short']}売れ筋 値下がり・急上昇まとめ</h1>"
            f"<p>{S['mall']}の{len(cfg['genres'])}ジャンルの{S['rank']}上位{cfg['items_per_genre']}位を毎朝集計し、前日と比べて変化があった商品をまとめています。</p>"
            f"<table class='sum'><tr><th>ジャンル</th><th>値下がり</th><th>急上昇</th><th>新登場</th></tr>{summary}</table>"
            + section("前日から値下がりした人気商品", [i for _, i in all_drops[:12]], empty="今日は前日比で値下がりした商品はありませんでした。")
            + section("順位が急上昇した商品", [i for _, i in all_risers[:12]], empty="今日は大きく順位を上げた商品はありませんでした。"))
    (OUT / "index.html").write_text(page(cfg, f"{date_jp} {S['short']}売れ筋の値下がり・急上昇まとめ｜{cfg['site_title']}", body), encoding="utf-8")

    # ジャンル別
    for g in cfg["genres"]:
        r = results[g["slug"]]
        body = (f"<h1>{E(g['name'])}の売れ筋ランキング（{date_jp}更新）</h1>"
                f"<p>{S['mall']}「{E(g['name'])}」ジャンルの{S['rank']}上位{len(r['items'])}位。前日からの順位変動と価格の変化を表示しています。</p>"
                + section("値下がりした商品", r["drops"], empty="前日比で値下がりした商品はありません。")
                + section("ランキング", r["items"]))
        (OUT / "genre" / f"{g['slug']}.html").write_text(
            page(cfg, f"{g['name']}の売れ筋ランキング {date_jp}｜{cfg['site_title']}", body, rel="../",
                 desc=f"{S['mall']}{g['name']}ジャンルの売れ筋ランキングを毎日更新。値下がり・急上昇商品もひと目でわかります。",
                 canonical=f"genre/{g['slug']}.html"), encoding="utf-8")

    # 日付別アーカイブ（その日の値下がり・急上昇を記録として残す）
    arch = (f"<h1>{date_jp}の記録</h1>"
            + section("この日に値下がりした商品", [i for _, i in all_drops[:30]])
            + section("この日に順位が急上昇した商品", [i for _, i in all_risers[:30]]))
    (OUT / "archive" / f"{day.isoformat()}.html").write_text(
        page(cfg, f"{date_jp}の{S['short']}値下がり・急上昇記録｜{cfg['site_title']}", arch, rel="../",
             canonical=f"archive/{day.isoformat()}.html"), encoding="utf-8")
    # 過去日のアーカイブページは data/ のスナップショットから再生成
    for d, snap in history_days:
        dj = f"{d.year}年{d.month}月{d.day}日"
        a = (f"<h1>{dj}の記録</h1>" + section("この日に値下がりした商品", snap.get("drops", []))
             + section("この日に順位が急上昇した商品", snap.get("risers", [])))
        (OUT / "archive" / f"{d.isoformat()}.html").write_text(
            page(cfg, f"{dj}の{S['short']}値下がり・急上昇記録｜{cfg['site_title']}", a, rel="../",
                 canonical=f"archive/{d.isoformat()}.html"), encoding="utf-8")
    days = sorted({day} | {d for d, _ in history_days}, reverse=True)
    links = "".join(f'<li><a href="{d.isoformat()}.html">{d.year}年{d.month}月{d.day}日</a></li>' for d in days)
    (OUT / "archive" / "index.html").write_text(
        page(cfg, f"過去の記録一覧｜{cfg['site_title']}", f"<h1>過去の記録</h1><ul>{links}</ul>", rel="../",
             canonical="archive/index.html"), encoding="utf-8")

    about = (f"<h1>このサイトについて</h1><p>{S['api']}から毎朝データを取得し、前日のデータと比較して"
             "値下がり・順位上昇・新登場の商品を自動でまとめています。価格は取得時点のもので、送料・クーポン・ポイントは含みません。</p>"
             f"<p>本サイトは{S['asp']}に参加しています（広告を含みます）。</p>")
    (OUT / "about.html").write_text(page(cfg, f"このサイトについて｜{cfg['site_title']}", about, canonical="about.html"), encoding="utf-8")

    # sitemap / robots / RSS
    base = cfg["base_url"].rstrip("/")
    urls = ["", "about.html", "archive/index.html"] + [f"genre/{g['slug']}.html" for g in cfg["genres"]] + [f"archive/{d.isoformat()}.html" for d in days]
    sm = "".join(f"<url><loc>{xml_escape(base + '/' + u)}</loc><lastmod>{day.isoformat()}</lastmod></url>" for u in urls)
    (OUT / "sitemap.xml").write_text(f'<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{sm}</urlset>', encoding="utf-8")
    (OUT / "robots.txt").write_text(f"User-agent: *\nAllow: /\nSitemap: {base}/sitemap.xml\n", encoding="utf-8")
    rss_items = "".join(
        f"<item><title>{d.year}年{d.month}月{d.day}日の{xml_escape(S['short'])}値下がり・急上昇まとめ</title><link>{base}/archive/{d.isoformat()}.html</link>"
        f"<guid>{base}/archive/{d.isoformat()}.html</guid><pubDate>{dt.datetime(d.year, d.month, d.day, 6, tzinfo=JST).strftime('%a, %d %b %Y %H:%M:%S %z')}</pubDate></item>"
        for d in days[:30])
    (OUT / "feed.xml").write_text(
        f'<?xml version="1.0" encoding="UTF-8"?><rss version="2.0"><channel><title>{xml_escape(cfg["site_title"])}</title>'
        f'<link>{base}/</link><description>{xml_escape(cfg["site_description"])}</description>{rss_items}</channel></rss>', encoding="utf-8")
    (OUT / ".nojekyll").write_text("")


# ---------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--demo", action="store_true")
    args = ap.parse_args()
    cfg = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
    if os.environ.get("SITE_BASE_URL"):
        cfg["base_url"] = os.environ["SITE_BASE_URL"]
    cfg["base_url"] = cfg["base_url"].rstrip("/")
    day = dt.datetime.now(JST).date()
    limit = cfg["items_per_genre"]

    latest_path = DATA / "latest.json"
    prev = {} if args.demo else (json.loads(latest_path.read_text(encoding="utf-8")) if latest_path.exists() else {})
    prev_items = prev.get("genres", {})
    if prev.get("date") == day.isoformat():
        prev_items = prev.get("prev_genres", {})  # 同じ日に再実行したときは前日分と比較する

    global S
    source = cfg.get("source", "rakuten")
    S = SOURCES[source]
    if source == "yahoo":
        y_app = os.environ.get("YAHOO_APP_ID")
        vc_id = os.environ.get("VC_AFFILIATE_ID") or cfg.get("vc_affiliate_id", "")
        if not args.demo and not y_app:
            sys.exit("YAHOO_APP_ID を設定してください（動作確認だけなら --demo）")
        genres = [g for g in cfg["genres"] if g.get("yahoo_id")]
        for g in genres:
            g["name"] = g.get("yahoo_name", g["name"])
    else:
        app_id, key = os.environ.get("RAKUTEN_APP_ID"), os.environ.get("RAKUTEN_ACCESS_KEY")
        aff = os.environ.get("RAKUTEN_AFFILIATE_ID") or cfg.get("rakuten_affiliate_id", "")  # 公開リンクに含まれるIDなので設定ファイルに置いてよい
        if not args.demo and not (app_id and key):
            sys.exit("RAKUTEN_APP_ID と RAKUTEN_ACCESS_KEY を設定してください（動作確認だけなら --demo）")
        genres = [g for g in cfg["genres"] if g.get("id")]
    cfg["genres"] = genres

    results, raw = {}, {}
    for g in cfg["genres"]:
        if args.demo:
            yesterday = demo_items(g, day.toordinal() - 1, limit)
            today = demo_items(g, day.toordinal(), limit)
        else:
            yesterday = prev_items.get(g["slug"], [])
            if source == "yahoo":
                today = fetch_genre_yahoo(g["yahoo_id"], y_app, vc_id, limit)
            else:
                today = fetch_genre(g["id"], app_id, key, aff, limit, cfg["base_url"])
            time.sleep(1.6)  # レート制限対策
        drops, risers, new = diff(today, yesterday)
        results[g["slug"]] = {"items": today, "drops": drops, "risers": risers, "new": new}
        raw[g["slug"]] = [{k: v for k, v in i.items() if not k.startswith("prev_")} for i in today]

    history = []
    if not args.demo:
        DATA.mkdir(exist_ok=True)
        snap_drops = sorted((i for r in results.values() for i in r["drops"]),
                            key=lambda i: (i["prev_price"] - i["price"]) / i["prev_price"], reverse=True)[:30]
        snap_risers = sorted((i for r in results.values() for i in r["risers"]),
                             key=lambda i: i["prev_rank"] - i["rank"], reverse=True)[:30]
        (DATA / "daily").mkdir(exist_ok=True)
        (DATA / "daily" / f"{day.isoformat()}.json").write_text(
            json.dumps({"date": day.isoformat(), "drops": snap_drops, "risers": snap_risers}, ensure_ascii=False), encoding="utf-8")
        latest_path.write_text(json.dumps({"date": day.isoformat(), "genres": raw, "prev_genres": prev_items},
                                          ensure_ascii=False), encoding="utf-8")
        for f in sorted((DATA / "daily").glob("*.json")):
            d = dt.date.fromisoformat(f.stem)
            if d != day:
                history.append((d, json.loads(f.read_text(encoding="utf-8"))))
    build(cfg, day, results, history)
    print(f"built {day} -> {OUT}")


if __name__ == "__main__":
    main()
