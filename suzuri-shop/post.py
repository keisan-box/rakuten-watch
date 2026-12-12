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


def pick_products(items, names, published=True):
    """names（SUZURI のアイテム name）に一致するものを選び、白系の見本色を使う。"""
    wanted = set(names)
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
            "published": published,
            "resizeMode": "contain",
        })
    return products


def variant_texture(png_path, v):
    """商品の形に合わせた専用キャンバス。デザインを縮小して中央付近に置き、端で切れないようにする。"""
    from io import BytesIO
    from PIL import Image
    W, H = v["canvas"]
    canvas = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    w = int(v["size"])
    d = Image.open(png_path).convert("RGBA").resize((w, w), Image.LANCZOS)
    canvas.alpha_composite(d, ((W - w) // 2, int(H * v.get("cy", 0.5) - w / 2)))
    buf = BytesIO()
    canvas.save(buf, format="PNG", optimize=True)
    return buf.getvalue()


def data_uri(png):
    return "data:image/png;base64," + base64.b64encode(png).decode()


def create_material(token, body):
    res, headers = api("POST", "/materials", token, body)
    return res.get("material", {}).get("id"), len(res.get("products", [])), headers


def save(posted):
    (ROOT / "posted.json").write_text(json.dumps(posted, ensure_ascii=False, indent=1), encoding="utf-8")


def main():
    cfg = load("config.json", {})
    phrases = {p["id"]: p for p in load("phrases.json", [])}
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

    queue = [pid for pid in phrases if pid not in posted and (ROOT / "designs" / f"{pid}.png").exists()]
    todo = queue[: int(cfg.get("per_day", 2))]
    variants = cfg.get("variants", [])

    # 旧形式の記録を移行
    for v in posted.values():
        if v.get("phone_material_id"):
            v.setdefault("variants", {})["phone"] = v.pop("phone_material_id")
            v.pop("phone_hidden", None)

    items = []
    if not dry:
        items, _ = api("GET", "/items", token)
        items = items.get("items", items if isinstance(items, list) else [])
    main_products = pick_products(items, cfg.get("items", []))

    def post_variant(pid, v, hide_in_main):
        rec = posted[pid].setdefault("variants", {})
        if v["key"] in rec:
            return
        p = phrases[pid]
        if dry:
            print(f"[dry-run] {v['key']} {pid} {title_of(p)}{v['suffix']}")
            return
        if hide_in_main and posted[pid].get("material_id"):
            api("PUT", f"/materials/{posted[pid]['material_id']}", token,
                {"products": pick_products(items, v["items"], published=False)})
        body = {
            "texture": data_uri(variant_texture(ROOT / "designs" / f"{pid}.png", v)),
            "title": title_of(p) + v["suffix"],
            "description": description_of(p, cfg),
            "price": int(cfg.get("tribun", 300)),
            "products": pick_products(items, v["items"]),
        }
        mid, n, _ = create_material(token, body)
        rec[v["key"]] = mid
        save(posted)
        print(f"{v['suffix']} {pid} → material {mid} / 商品 {n} 点")
        time.sleep(5)

    try:
        # 出品済みデザインで、専用デザインがまだのものを直す（元の商品は非公開にする）
        for pid in list(posted):
            for v in variants:
                post_variant(pid, v, hide_in_main=True)

        for pid in todo:
            p = phrases[pid]
            body = {
                "texture": data_uri((ROOT / "designs" / f"{pid}.png").read_bytes()),
                "title": title_of(p),
                "description": description_of(p, cfg),
                "price": int(cfg.get("tribun", 300)),
                "products": main_products,
            }
            if dry:
                print(f"[dry-run] {pid} {body['title']} / トリブン {body['price']}円")
                continue
            mid, n, headers = create_material(token, body)
            posted[pid] = {"material_id": mid, "products": n, "at": time.strftime("%Y-%m-%d"), "variants": {}}
            print(f"出品 {pid} {body['title']} → material {mid} / 商品 {n} 点")
            save(posted)
            time.sleep(5)
            for v in variants:
                post_variant(pid, v, hide_in_main=False)
    except urllib.error.HTTPError as e:
        print(f"失敗: HTTP {e.code} {e.read().decode(errors='replace')[:500]}")
        save(posted)
        sys.exit(1)

    print(f"出品待ち 残り {len(queue) - len(todo)} 件")


if __name__ == "__main__":
    main()
