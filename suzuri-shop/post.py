"""designs/ の画像を SUZURI API で毎日少しずつ出品する（Python標準ライブラリのみ）。

環境変数 SUZURI_TOKEN に SUZURI の APIキー（read+write）を入れて実行。
  python post.py              … config.json の per_day 件だけ出品し posted.json に記録
  python post.py --dry-run    … 送信せず、出品内容を表示するだけ
  python post.py --list-items … SUZURI で作れるアイテム一覧（id と name）を表示
API仕様: https://suzuri.jp/developer
"""
import base64
import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
API = "https://suzuri.jp/api/v1"

CATEGORY_TEXT = {
    "work": "仕事や会議に疲れた日にちょうどいい、ゆるい働き方語録シリーズ。",
    "life": "がんばりすぎない毎日のための、ゆる語録シリーズ。",
    "game": "ゲーム画面風のドット文字で、今の気分をステータス表示。",
    "food": "大きな日本語の文字が目を引く、食べ物シリーズ。おみやげにも。",
    "kanji": "力強い縦書きの漢字デザイン。和のおみやげやプレゼントにも。",
    "animal": "犬好き・猫好きのための、ひとことデザイン。",
    "oshi": "推し活のおともに。さりげなく推しへの愛を表明できるデザイン。",
}


def load(name, default):
    p = ROOT / name
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else default


def api(method, path, token, body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(API + path, data=data, method=method)
    req.add_header("Authorization", f"Bearer {token}")
    req.add_header("Content-Type", "application/json")
    req.add_header("User-Agent", "suzuri-shop-bot/1.0")
    with urllib.request.urlopen(req, timeout=120) as r:
        return json.loads(r.read().decode() or "{}"), dict(r.headers)


def title_of(p):
    return "".join(p["lines"]) + f"（{p['en'].title()}）"


def description_of(p, cfg):
    text = "".join(p["lines"])
    lines = [
        f"「{text}」 {p['en']}",
        CATEGORY_TEXT.get(p["category"], ""),
        "白や明るい色のアイテムに映える黒一色のデザインです。",
        cfg.get("shop_footer", ""),
    ]
    return "\n".join(l for l in lines if l)


def pick_products(items, cfg):
    """config の items（SUZURI のアイテム name）に一致するものを選び、白系の見本色を使う。"""
    wanted = set(cfg.get("items", []))
    products = []
    for it in items:
        if wanted and it.get("name") not in wanted:
            continue
        variants = [v for v in (it.get("variants") or []) if v.get("enabled", True)]
        if not variants:
            continue
        light = [v for v in variants if v.get("isLightColor")]
        exemplary = [v for v in light if v.get("exemplary")]
        v = (exemplary or light or variants)[0]
        products.append({
            "itemId": it["id"],
            "exemplaryItemVariantId": v["id"],
            "published": True,
            "resizeMode": "contain",
        })
    return products


def main():
    cfg = load("config.json", {})
    phrases = load("phrases.json", [])
    posted = load("posted.json", {})
    dry = "--dry-run" in sys.argv
    token = os.environ.get("SUZURI_TOKEN", "")
    if not token and not dry:
        sys.exit("SUZURI_TOKEN が設定されていません")

    if "--list-items" in sys.argv:
        items, _ = api("GET", "/items", token)
        for it in items.get("items", items if isinstance(items, list) else []):
            print(it.get("id"), it.get("name"), it.get("humanizeName"))
        return

    queue = [p for p in phrases if p["id"] not in posted and (ROOT / "designs" / f"{p['id']}.png").exists()]
    if not queue:
        print("出品待ちのデザインはありません。phrases.json に追加して render.py を実行してください。")
        return
    todo = queue[: int(cfg.get("per_day", 2))]

    products = []
    if not dry:
        items, _ = api("GET", "/items", token)
        items = items.get("items", items if isinstance(items, list) else [])
        products = pick_products(items, cfg)
        print(f"対象アイテム {len(products)} 種")

    for p in todo:
        png = (ROOT / "designs" / f"{p['id']}.png").read_bytes()
        body = {
            "texture": "data:image/png;base64," + base64.b64encode(png).decode(),
            "title": title_of(p),
            "description": description_of(p, cfg),
            "price": int(cfg.get("tribun", 300)),
        }
        if products:
            body["products"] = products
        if dry:
            print(f"[dry-run] {p['id']} {body['title']} / トリブン {body['price']}円")
            print("  " + body["description"].replace("\n", "\n  "))
            continue
        try:
            res, headers = api("POST", "/materials", token, body)
        except urllib.error.HTTPError as e:
            msg = e.read().decode(errors="replace")[:500]
            print(f"失敗 {p['id']}: HTTP {e.code} {msg}")
            if e.code in (401, 403, 429):
                break  # 認証切れ・上限。翌日に再挑戦
            continue
        mat = res.get("material", {})
        posted[p["id"]] = {
            "material_id": mat.get("id"),
            "products": len(res.get("products", [])),
            "at": time.strftime("%Y-%m-%d"),
        }
        print(f"出品 {p['id']} {body['title']} → material {mat.get('id')} / 商品 {posted[p['id']]['products']} 点"
              f" (残りAPI枠 {headers.get('X-Ratelimit-Remaining', '?')})")
        (ROOT / "posted.json").write_text(json.dumps(posted, ensure_ascii=False, indent=1), encoding="utf-8")
        time.sleep(5)

    print(f"出品待ち 残り {len(queue) - len(todo)} 件")


if __name__ == "__main__":
    main()
