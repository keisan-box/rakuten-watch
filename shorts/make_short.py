#!/usr/bin/env python3
"""通販サイト（楽天市場 / Yahoo!ショッピング）の人気商品の前日差分データから、縦型ショート動画（1080x1920, 約30秒）を自動で作る。

入力: ../data/latest.json（generate.py が毎朝保存する当日分と前日分）
出力: out/<日付>.mp4 と out/<日付>.json（タイトル・説明文などのメタデータ）

必要なもの: Python 3.10+, Pillow, ffmpeg, 日本語フォント（Noto Sans CJK）
ナレーション: VOICEVOX エンジン（http://localhost:50021）があれば読み上げ、無ければ字幕のみ

使い方:
  python shorts/make_short.py              # data/latest.json から作る
  python shorts/make_short.py --demo       # ダミーデータで試作
  python shorts/make_short.py --format risers   # 企画を指定（drops / risers / new / spotlight）
"""
import argparse
import datetime as dt
import io
import json
import random
import re
import subprocess
import sys
import urllib.parse
import urllib.request
import wave
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
OUT = HERE / "out"
JST = dt.timezone(dt.timedelta(hours=9))
W, H, FPS = 1080, 1920, 30
SR = 24000  # VOICEVOX の出力サンプリングレート

# 取得元ごとの表記（../config.json の "source" で切り替わる）
STORES = {
    "rakuten": {"name": "楽天市場", "short": "楽天", "speak": "楽天", "rank": "ランキング",
                "asp": "楽天アフィリエイト", "credit": "Supported by Rakuten Developers",
                "tags": ["楽天", "楽天市場", "楽天ランキング"]},
    "yahoo": {"name": "Yahoo!ショッピング", "short": "Yahoo!ショッピング", "speak": "ヤフーショッピング", "rank": "人気順",
              "asp": "バリューコマース（Yahoo!ショッピングのアフィリエイト）", "credit": "Webサービス by Yahoo! JAPAN",
              "tags": ["Yahooショッピング", "ヤフショ", "PayPay"]},
}
ST = STORES["rakuten"]

# 色
BG1, BG2 = (15, 23, 42), (30, 41, 59)
ACCENT = (249, 115, 22)
WHITE, MUTED = (248, 250, 252), (148, 163, 184)
GREEN, RED = (34, 197, 94), (239, 68, 68)

FONT_CANDIDATES = [
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
    "/usr/share/fonts/noto-cjk/NotoSansCJK-Bold.ttc",
    "/usr/share/fonts/opentype/ipafont-gothic/ipag.ttf",
]
_font_cache = {}


def font(size):
    if size not in _font_cache:
        for p in FONT_CANDIDATES:
            if Path(p).exists():
                _font_cache[size] = ImageFont.truetype(p, size, index=0)
                break
        else:
            sys.exit("日本語フォントが見つかりません（fonts-noto-cjk を入れてください）")
    return _font_cache[size]


# ---------------------------------------------------------------- データ
def clean_name(name, n=38):
    s = re.sub(r"[【\[［(（<＜《〔][^】\]］)）>＞》〕]*[】\]］)）>＞》〕]", " ", name)
    s = re.sub(r"(送料無料|ポイント\d+倍|クーポン[^ ]*|(?:楽天|ヤフー|Yahoo!?)\d+位|ランキング\d*位?|あす楽|★+|☆+|\d+%OFF)", " ", s)
    s = re.sub(r"\s+", " ", s).strip(" 　/｜|・-")
    return (s[:n] + "…") if len(s) > n else (s or name[:n])


def short_genre(g):
    return re.split(r"[・/]", g)[0]


def spoken_name(name):
    """読み上げ用の短い商品名（記号や型番っぽい部分を省く）"""
    s = clean_name(name, 60)
    s = re.sub(r"[A-Za-z0-9\-_/]{8,}", " ", s)
    s = re.split(r"[ 　、,，]", s)
    out = ""
    for w in s:
        if not w:
            continue
        if len(out) + len(w) > 14:
            break
        out += w
    return out or clean_name(name, 14)


def load_data(demo):
    cfg_site = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
    genres = {g["slug"]: g for g in cfg_site["genres"]}
    if demo:
        return demo_data(cfg_site), genres, cfg_site
    p = ROOT / "data" / "latest.json"
    if not p.exists():
        sys.exit("data/latest.json がありません。先に generate.py を実行してください（試すだけなら --demo）")
    d = json.loads(p.read_text(encoding="utf-8"))
    return d, genres, cfg_site


def demo_data(cfg_site):
    names = {
        "food": ["訳あり 無塩ミックスナッツ 1kg 素焼き", "北海道産 ゆめぴりか 10kg 令和7年産", "国産 うなぎ蒲焼き 3尾セット", "ふるさと 濃厚 チーズケーキ 5号"],
        "appliances": ["電気ケトル 1.0L 温度調節 保温機能付き", "コードレス掃除機 軽量 サイクロン", "加湿器 スチーム式 大容量 4L"],
        "pc": ["ワイヤレスマウス 静音 Bluetooth 充電式", "USB-C ハブ 8in1 4K HDMI", "モバイルバッテリー 10000mAh 薄型"],
        "beauty": ["オールインワンジェル 大容量 300g", "ヘアオイル 洗い流さないトリートメント", "日焼け止め SPF50+ 顔 からだ用"],
        "daily": ["トイレットペーパー 2倍巻き 48ロール", "洗濯洗剤 詰め替え 超特大 2.5kg", "ボールペン 0.5mm 10本セット"],
        "kitchen": ["フライパン 26cm IH対応 焦げ付かない", "保存容器 ガラス 5点セット", "包丁 三徳 ステンレス 日本製"],
        "pet": ["猫砂 おから 7L×6袋", "ドッグフード 国産 無添加 3kg"],
        "outdoor": ["折りたたみ アウトドアチェア 軽量", "ヨガマット 10mm 厚手"],
        "baby": ["おしりふき 純水99% 80枚×12個", "ベビー 肌着 5枚セット 綿100%"],
        "all": ["訳あり 無塩ミックスナッツ 1kg 素焼き", "トイレットペーパー 2倍巻き 48ロール", "北海道産 ゆめぴりか 10kg 令和7年産"],
    }
    rnd = random.Random(42)
    today, prev = {}, {}
    for g in cfg_site["genres"]:
        pool = names.get(g["slug"], ["人気商品"])
        t, p = [], []
        for i in range(30):
            nm = pool[i % len(pool)] + ("" if i < len(pool) else f" タイプ{i}")
            code = f"demo:{g['slug']}-{i}"
            base = 980 + (i * 1373 + len(g["slug"]) * 211) % 12000
            t.append({"rank": i + 1, "code": code, "name": nm, "price": base, "url": "#", "img": "",
                      "shop": "デモショップ", "review": 4.3, "reviews": 120 + i, "point": 1})
            prank = min(30, max(1, i + 1 + rnd.choice([0, 0, 1, -1, 4, 9, 15])))
            pprice = base + rnd.choice([0, 0, 0, 200, 500, 1200]) if i % 3 == 0 else base
            if not (g["slug"] == "food" and i == 7):  # 1件は新登場にする
                p.append({"rank": prank, "code": code, "name": nm, "price": pprice})
        today[g["slug"]], prev[g["slug"]] = t, p
    return {"date": dt.datetime.now(JST).date().isoformat(), "genres": today, "prev_genres": prev}


def candidates(data, genres):
    """ジャンル横断で 値下がり / 急上昇 / 新登場 の候補を作る（重複商品は除く）"""
    drops, risers, new = [], [], []
    for slug, items in data["genres"].items():
        prev = {i["code"]: i for i in data.get("prev_genres", {}).get(slug, [])}
        g = genres.get(slug, {"name": slug, "slug": slug})
        for it in items:
            it = dict(it, genre=g["name"], genre_slug=slug)
            p = prev.get(it["code"])
            if p:
                if p["price"] > it["price"] > 0:
                    drops.append(dict(it, prev_price=p["price"], pct=(p["price"] - it["price"]) / p["price"]))
                if p["rank"] - it["rank"] >= 3:
                    risers.append(dict(it, prev_rank=p["rank"], up=p["rank"] - it["rank"]))
            elif prev:
                new.append(it)
    drops.sort(key=lambda i: (-i["pct"], i["rank"]))
    risers.sort(key=lambda i: (-i["up"], i["rank"]))
    new.sort(key=lambda i: i["rank"])
    return dedupe(drops), dedupe(risers), dedupe(new)


def dedupe(items):
    seen, out = set(), []
    for i in items:
        key = i["code"].split(":")[-1] if not i["code"].startswith("demo:") else i["code"]
        if key in seen:
            continue
        seen.add(key)
        out.append(i)
    return out


def choose(fmt_pref, data, genres, cfg, day):
    n = cfg["items_per_video"]
    drops, risers, new = candidates(data, genres)
    pools = {"drops": drops, "risers": risers, "new": new}
    order = [fmt_pref] + [f for f in ("drops", "risers", "new", "spotlight") if f != fmt_pref]
    for f in order:
        if f == "spotlight":
            slugs = [s for s in data["genres"] if s != "all" and data["genres"][s]] or list(data["genres"])
            slug = slugs[day.toordinal() % len(slugs)]
            g = genres.get(slug, {"name": slug})
            prev = {i["code"]: i for i in data.get("prev_genres", {}).get(slug, [])}
            items = []
            for it in data["genres"][slug][:n]:
                p = prev.get(it["code"])
                # 前日データが無い日（初日など）は順位の変化を出さない
                pr = (p["rank"] if p else None) if prev else "unknown"
                items.append(dict(it, genre=g["name"], genre_slug=slug, prev_rank=pr))
            return "spotlight", items, g["name"]
        if len(pools[f]) >= 3:
            return f, pools[f][:n], None
    raise SystemExit("動画にできるデータがありません")


# ---------------------------------------------------------------- 台本
def script(fmt, items, genre_name, day, cfg):
    rnd = random.Random(day.toordinal())
    md = f"{day.month}月{day.day}日"
    k = len(items)
    if fmt == "drops":
        top = max(round(i["pct"] * 100) for i in items)
        title_lines = ["昨日より", "値下がりした", f"人気商品TOP{k}"]
        intro = rnd.choice([f"{md}、{ST['speak']}で値下がりした売れ筋トップ{k}！",
                            f"{ST['speak']}の売れ筋、昨日より安くなった商品トップ{k}なのだ。",
                            f"{md}の値下がりチェック！最大{top}パーセントオフなのだ。"])
        title = f"【{day.month}/{day.day}】{ST['short']}の売れ筋で値下がりした商品TOP{k}｜最大{top}%オフ #shorts"
    elif fmt == "risers":
        title_lines = ["昨日から", "順位が急上昇", f"した商品TOP{k}"]
        intro = rnd.choice([f"{md}、{ST['speak']}で順位が急上昇した商品トップ{k}！",
                            f"今、{ST['speak']}で急に売れ始めた商品トップ{k}なのだ。"])
        title = f"【{day.month}/{day.day}】{ST['short']}で今売れ始めた急上昇商品TOP{k} #shorts"
    elif fmt == "new":
        title_lines = ["今日", "ランキングに", "初登場した商品"]
        intro = rnd.choice([f"{md}、{ST['speak']}の{ST['rank']}上位に初登場した商品なのだ。",
                            f"今日ランキングに入ってきた注目商品なのだ。"])
        title = f"【{day.month}/{day.day}】{ST['short']}の{ST['rank']}上位に今日初登場した商品 #shorts"
    else:
        title_lines = [f"{genre_name}", "今日の売れ筋", f"ベスト{k}"]
        intro = rnd.choice([f"{md}、{ST['speak']}の{short_genre(genre_name)}売れ筋ベスト{k}！",
                            f"今日の{short_genre(genre_name)}で一番売れてるのはどれ？"])
        title = f"【{day.month}/{day.day}】{ST['short']} {genre_name}の売れ筋ベスト{k} #shorts"

    scenes = [{"kind": "intro", "say": intro, "lines": title_lines}]
    # カウントダウン形式（最後に1位）
    for pos in range(k, 0, -1):
        it = items[pos - 1]
        nm = spoken_name(it["name"])
        if fmt == "drops":
            say = f"{pos}位、{nm}。{round(it['pct'] * 100)}パーセントオフで{it['price']}円。"
        elif fmt == "risers":
            say = f"ナンバー{pos}、{nm}。{it['prev_rank']}位から{it['rank']}位にアップ。"
        elif fmt == "new":
            say = f"ナンバー{pos}、{short_genre(it['genre'])}の{ST['rank']}{it['rank']}位に初登場、{nm}。"
        else:
            move = ""
            if it.get("prev_rank") == "unknown":
                pass
            elif it.get("prev_rank") is None:
                move = "初登場。"
            elif it["prev_rank"] > it["rank"]:
                move = f"昨日の{it['prev_rank']}位からアップ。"
            say = f"{pos}位、{nm}。{it['price']}円。{move}"
        scenes.append({"kind": "item", "pos": pos, "item": it, "say": say})
    outro = rnd.choice(["全ジャンルの一覧はプロフィールのリンクから。毎朝更新なのだ。",
                        "ほかのジャンルはプロフィールのリンクからなのだ。また明日！",
                        "チャンネル登録で毎朝チェックなのだ。"])
    scenes.append({"kind": "outro", "say": outro})

    lines = []
    for s in scenes[1:-1]:
        it = s["item"]
        if fmt == "drops":
            lines.append(f"{s['pos']}位 {clean_name(it['name'], 30)}（{it['genre']}）{it['prev_price']:,}円→{it['price']:,}円")
        elif fmt == "risers":
            lines.append(f"{s['pos']}位 {clean_name(it['name'], 30)}（{it['genre']}）{it['prev_rank']}位→{it['rank']}位")
        else:
            lines.append(f"{s['pos']}位 {clean_name(it['name'], 30)}（{it['genre']}）{it['price']:,}円")
    site = cfg.get("site_url") or ""
    desc = "\n".join([
        f"{md}朝6時ごろの{ST['name']}の{ST['rank']}を自動集計し、前日と比べて変化があった商品をまとめました。",
        "",
        *reversed(lines),
        "",
        (f"▼全ジャンルの値下がり・急上昇の一覧（毎朝更新）\n{site}\n" if site else ""),
        f"【PR】このチャンネルは{ST['asp']}を利用しています。価格・在庫は集計時点のもので、最新情報は販売ページでご確認ください。",
        f"データ: {ST['credit']}",
        f"ナレーション: {cfg['speaker_credit']}",
        "",
        " ".join("#" + t for t in ST["tags"] + cfg["hashtags"]),
    ])
    return scenes, title[:100], desc[:4900]


# ---------------------------------------------------------------- 音声
def tts(text, cfg):
    base = cfg["voicevox_url"].rstrip("/")
    sp = cfg["speaker_id"]
    q = urllib.parse.urlencode({"text": text, "speaker": sp})
    with urllib.request.urlopen(urllib.request.Request(f"{base}/audio_query?{q}", method="POST"), timeout=60) as r:
        query = json.load(r)
    query["speedScale"] = cfg.get("speed_scale", 1.2)
    query["outputSamplingRate"] = SR
    query["outputStereo"] = False
    req = urllib.request.Request(f"{base}/synthesis?speaker={sp}", data=json.dumps(query).encode(),
                                 headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=120) as r:
        wav = r.read()
    with wave.open(io.BytesIO(wav)) as w:
        assert w.getframerate() == SR and w.getnchannels() == 1 and w.getsampwidth() == 2
        return w.readframes(w.getnframes())


def voicevox_ok(cfg):
    try:
        with urllib.request.urlopen(cfg["voicevox_url"].rstrip("/") + "/version", timeout=5):
            return True
    except Exception:
        return False


# ---------------------------------------------------------------- 描画
def gradient():
    im = Image.new("RGB", (W, H))
    top, bot = BG1, BG2
    for y in range(H):
        t = y / H
        c = tuple(int(top[k] + (bot[k] - top[k]) * t) for k in range(3))
        ImageDraw.Draw(im).line([(0, y), (W, y)], fill=c)
    return im


BG = None


def text_w(d, s, f):
    return d.textlength(s, font=f)


def wrap(d, s, f, maxw, max_lines):
    lines, cur = [], ""
    for ch in s:
        if text_w(d, cur + ch, f) > maxw:
            lines.append(cur)
            cur = ch
            if len(lines) == max_lines:
                break
        else:
            cur += ch
    else:
        if cur:
            lines.append(cur)
    if len(lines) == max_lines and "".join(lines) != s:
        lines[-1] = lines[-1][:-1] + "…"
    return lines[:max_lines]


def center(d, y, s, f, fill):
    d.text(((W - text_w(d, s, f)) / 2, y), s, font=f, fill=fill)


def chip(d, x, y, s, f, bg, fg, pad=(22, 10), anchor_center=False):
    tw = text_w(d, s, f)
    bw, bh = tw + pad[0] * 2, f.size + pad[1] * 2 + 6
    if anchor_center:
        x = (W - bw) / 2
    d.rounded_rectangle([x, y, x + bw, y + bh], radius=bh / 2, fill=bg)
    d.text((x + pad[0], y + pad[1]), s, font=f, fill=fg)
    return bw, bh


def fetch_image(url, cache):
    if not url:
        return None
    if url in cache:
        return cache[url]
    big = re.sub(r"_ex=\d+x\d+", "_ex=500x500", url)  # 楽天の画像は大きいサイズを指定できる
    big = re.sub(r"(yimg\.jp/i/)[a-m]/", r"\1n/", big)  # Yahoo!ショッピングの画像は n が 600px
    img = None
    for u in dict.fromkeys((big, url)):
        try:
            req = urllib.request.Request(u, headers={"User-Agent": "daily-ranking-shorts/1.0"})
            with urllib.request.urlopen(req, timeout=20) as r:
                img = Image.open(io.BytesIO(r.read())).convert("RGB")
            break
        except Exception:
            continue
    cache[url] = img
    return img


def product_box(it, size, cfg, cache):
    box = Image.new("RGB", (size, size), (255, 255, 255))
    img = fetch_image(it.get("img", ""), cache) if cfg.get("use_product_images") else None
    if img:
        img.thumbnail((size - 40, size - 40), Image.LANCZOS)
        box.paste(img, ((size - img.width) // 2, (size - img.height) // 2))
    else:
        d = ImageDraw.Draw(box)
        d.rectangle([0, 0, size, size], fill=(241, 245, 249))
        g = it.get("genre", "")
        f = font(64)
        for k, ln in enumerate(wrap(d, g, f, size - 80, 3)):
            d.text(((size - text_w(d, ln, f)) / 2, size / 2 - 60 + k * 80), ln, font=f, fill=(100, 116, 139))
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, size, size], radius=36, fill=255)
    return box, mask


def footer(d, day, total_scenes, idx):
    f = font(30)
    center(d, 1490, f"PR｜{ST['name']}の{ST['rank']}を自動集計（{day.month}/{day.day} 朝時点）", f, MUTED)
    # シーンの進み具合（ドット）
    n = total_scenes
    x0 = W / 2 - (n - 1) * 15
    for i in range(n):
        r = 7
        c = ACCENT if i == idx else (71, 85, 105)
        d.ellipse([x0 + i * 30 - r, 150 - r, x0 + i * 30 + r, 150 + r], fill=c)


def caption(d, s):
    f = font(40)
    lines = wrap(d, s, f, W - 200, 3)
    y0 = 1290 - (len(lines) - 1) * 26
    for k, ln in enumerate(lines):
        x = (W - text_w(d, ln, f)) / 2
        y = y0 + k * 54
        d.text((x, y), ln, font=f, fill=WHITE, stroke_width=6, stroke_fill=(2, 6, 23))


def ease(t):
    t = max(0.0, min(1.0, t))
    return 1 - (1 - t) ** 3


def render_scene(sc, fmt, day, idx, total, t, cfg, cache, genre_name):
    """t: シーン開始からの秒数。アニメーション後は同じ絵になる"""
    im = BG.copy()
    d = ImageDraw.Draw(im)
    a = ease(t / 0.45)
    dy = int((1 - a) * 80)
    footer(d, day, total, idx)
    if sc["kind"] == "intro":
        chip(d, 0, 250, f"{day.year}年{day.month}月{day.day}日", font(44), ACCENT, (255, 255, 255), anchor_center=True)
        f = font(118)
        while max(text_w(d, ln, f) for ln in sc["lines"]) > W - 120 and f.size > 60:
            f = font(f.size - 6)
        for k, ln in enumerate(sc["lines"]):
            ak = ease((t - 0.15 * k) / 0.45)
            y = 440 + k * 170 + int((1 - ak) * 90)
            col = ACCENT if k == len(sc["lines"]) - 1 else WHITE
            if ak > 0:
                center(d, y, ln, f, col)
        center(d, 1000, f"{ST['name']}の売れ筋を前日と比べて自動集計", font(40), MUTED)
    elif sc["kind"] == "outro":
        f = font(80)
        center(d, 420 + dy, "全ジャンルの一覧は", f, WHITE)
        center(d, 540 + dy, "プロフィールのリンクから", f, ACCENT)
        center(d, 740 + dy, "毎朝6時すぎに自動更新", font(50), MUTED)
        chip(d, 0, 860 + dy, "チャンネル登録で毎日チェック", font(52), (220, 38, 38), (255, 255, 255), pad=(40, 18), anchor_center=True)
    else:
        it = sc["item"]
        pos = sc["pos"]
        # 順位
        rank_f = font(96)
        label = f"No.{pos}" if fmt in ("risers", "new") else f"第{pos}位"
        chip(d, 70, 200, label, rank_f, ACCENT if pos > 1 else (234, 179, 8), (255, 255, 255), pad=(36, 6))
        g = short_genre(it["genre"])
        chip(d, W - 70 - text_w(d, g, font(42)) - 44, 230, g, font(42), (51, 65, 85), WHITE)
        # 商品画像
        size = 500
        box, mask = product_box(it, size, cfg, cache)
        im.paste(box, ((W - size) // 2, 370 + dy), mask)
        # 商品名
        f = font(44)
        for k, ln in enumerate(wrap(d, clean_name(it["name"], 60), f, W - 160, 2)):
            center(d, 895 + k * 58 + dy, ln, f, WHITE)
        # 数字（アニメーション）
        an = ease((t - 0.3) / 0.9)
        y = 1030 + dy
        if fmt == "drops":
            old, new = it["prev_price"], it["price"]
            cur = int(old - (old - new) * an)
            s1 = f"{old:,}円"
            f1 = font(50)
            x1 = 120
            d.text((x1, y + 30), s1, font=f1, fill=MUTED)
            d.line([(x1 - 6, y + 62), (x1 + text_w(d, s1, f1) + 6, y + 62)], fill=RED, width=5)
            f2 = font(96)
            s2 = f"{cur:,}円"
            d.text((W - 120 - text_w(d, s2, f2), y), s2, font=f2, fill=WHITE)
            if an > 0.95:
                chip(d, 0, y + 125, f"{round(it['pct'] * 100)}%オフ（{old - new:,}円安）", font(44), GREEN, (255, 255, 255), anchor_center=True)
        elif fmt == "risers":
            prev_r, r = it["prev_rank"], it["rank"]
            cur = int(round(prev_r - (prev_r - r) * an))
            f2 = font(96)
            s = f"{prev_r}位 → {cur}位"
            center(d, y, s, f2, WHITE)
            if an > 0.95:
                chip(d, 0, y + 125, f"▲{it['up']}ランクアップ", font(40), GREEN, (255, 255, 255), anchor_center=True)
        else:
            f2 = font(96)
            s = f"{it['price']:,}円"
            center(d, y, s, f2, WHITE)
            if fmt != "new" and it.get("prev_rank") == "unknown":
                tag = ""
            elif fmt == "new" or it.get("prev_rank") is None:
                tag = f"初登場 {it['rank']}位"
            elif it["prev_rank"] > it["rank"]:
                tag = f"▲ 昨日{it['prev_rank']}位から"
            elif it["prev_rank"] < it["rank"]:
                tag = f"▼ 昨日{it['prev_rank']}位"
            else:
                tag = "昨日と同じ順位"
            if an > 0.5 and tag:
                chip(d, 0, y + 125, tag, font(40), GREEN if "▼" not in tag else (71, 85, 105), (255, 255, 255), anchor_center=True)
    caption(d, sc["say"])
    return im


# ---------------------------------------------------------------- 書き出し
def build(fmt_pref, demo, outdir):
    global BG, ST
    cfg = json.loads((HERE / "config.json").read_text(encoding="utf-8"))
    data, genres, cfg_site = load_data(demo)
    ST = STORES.get(cfg_site.get("source", "rakuten"), STORES["rakuten"])
    day = dt.date.fromisoformat(data["date"])
    if fmt_pref is None:
        fmt_pref = cfg["weekday_formats"][day.weekday()]
    fmt, items, genre_name = choose(fmt_pref, data, genres, cfg, day)
    scenes, title, desc = script(fmt, items, genre_name, day, cfg)
    BG = gradient()

    use_tts = voicevox_ok(cfg)
    if not use_tts:
        print("VOICEVOX に接続できないため、ナレーションなし（字幕のみ）で作ります", file=sys.stderr)
    pcm = bytearray()
    durs = []
    for sc in scenes:
        audio = tts(sc["say"], cfg) if use_tts else b""
        base = {"intro": 3.0, "item": 4.2, "outro": 3.2}[sc["kind"]]
        lead = b"\x00" * (int(0.12 * SR) * 2)
        seg = lead + audio
        dur = max(base if not use_tts else 1.6, len(seg) / 2 / SR + 0.35)
        n = int(dur * SR)
        pcm += seg + b"\x00" * (n * 2 - len(seg))
        durs.append(n / SR)
    total = sum(durs)
    if total > 58:
        print(f"警告: 動画が {total:.1f} 秒あります（ショートは60秒以内）", file=sys.stderr)

    outdir.mkdir(parents=True, exist_ok=True)
    stem = outdir / day.isoformat()
    wav_path = stem.with_suffix(".wav")
    with wave.open(str(wav_path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(bytes(pcm))

    mp4 = stem.with_suffix(".mp4")
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS),
           "-i", "-", "-i", str(wav_path)]
    bgm = cfg.get("bgm_file")
    if bgm and (HERE / bgm).exists():
        cmd += ["-stream_loop", "-1", "-i", str(HERE / bgm), "-filter_complex",
                f"[2:a]volume={cfg.get('bgm_volume', 0.12)}[b];[1:a][b]amix=inputs=2:duration=first:dropout_transition=0[a]",
                "-map", "0:v", "-map", "[a]"]
    else:
        cmd += ["-map", "0:v", "-map", "1:a"]
    cmd += ["-c:v", "libx264", "-preset", "medium", "-crf", "20", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "160k", "-ar", "48000", "-shortest", "-movflags", "+faststart", str(mp4)]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    cache = {}
    frames_done = 0
    acc = 0.0
    for idx, (sc, dur) in enumerate(zip(scenes, durs)):
        acc += dur
        n = round(acc * FPS) - frames_done
        anim_frames = int(1.3 * FPS)
        still = None
        for f in range(n):
            if f < anim_frames or still is None:
                frame = render_scene(sc, fmt, day, idx, len(scenes), f / FPS, cfg, cache, genre_name)
                if f >= anim_frames - 1 and still is None:
                    still = render_scene(sc, fmt, day, idx, len(scenes), 9.0, cfg, cache, genre_name).tobytes()
                proc.stdin.write(frame.tobytes() if f < anim_frames - 1 else still)
            else:
                proc.stdin.write(still)
        frames_done += n
    proc.stdin.close()
    if proc.wait() != 0:
        sys.exit("ffmpeg に失敗しました")
    wav_path.unlink()

    tags = ST["tags"] + cfg["hashtags"] + ["Shorts"]
    meta = {"date": day.isoformat(), "format": fmt, "title": title, "description": desc, "tags": tags,
            "duration": round(total, 1), "file": mp4.name, "narration": use_tts}
    stem.with_suffix(".json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    # 確認用のサムネ（2シーン目）
    render_scene(scenes[1], fmt, day, 1, len(scenes), 5, cfg, cache, genre_name).save(stem.with_suffix(".jpg"), quality=85)
    print(f"作成: {mp4}（{fmt}, {total:.1f}秒, ナレーション{'あり' if use_tts else 'なし'}）")
    return meta


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--demo", action="store_true")
    ap.add_argument("--format", choices=["drops", "risers", "new", "spotlight"])
    ap.add_argument("--out", default=str(OUT))
    a = ap.parse_args()
    build(a.format, a.demo, Path(a.out))


if __name__ == "__main__":
    main()
