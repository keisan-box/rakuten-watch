# ゆる語録商店（SUZURI 自動出品）

SUZURI（在庫なし・注文ごとに印刷して発送）に、日本語の文字デザインのグッズを
毎朝 2 点ずつ自動で出品します。費用は 0 円です（売れたときだけ、設定したトリブン＝利益が入ります）。

## 中身
- `phrases.json` … デザインの文言 60 点（style: yoko / tate / hanko / dot、カテゴリ、英語サブタイトル）
- `render.py` … 文言から 3000x3000 の透過PNGを作る（`designs/`）。`--preview` で一覧画像
- `post.py` … SUZURI API で出品し `posted.json` に記録。`--dry-run` で確認だけ
- `config.json` … 1日の出品数、トリブン（円）、作るアイテムの種類、説明文の末尾
- `.github/workflows/daily.yml` … 毎朝 9:43（日本時間）に自動実行
- `fonts/` … Google Fonts の OFL フォント（グッズ印刷を含む商用利用OK）

## 初回セットアップ（1回だけ・本人が行う部分）
1. https://suzuri.jp で無料登録（メール or Google 等）。ショップ名は「ゆる語録商店」を推奨
2. 振込先口座を登録（売上の受け取り用。マイページ → 振込申請）
3. https://suzuri.jp/developer/apps を開き、表示される **APIキー** をコピー
4. （済）keisan-box/rakuten-watch の suzuri-shop/ に配置済み。ワークフローは .github/workflows/suzuri.yml
5. Settings → Secrets and variables → Actions に `SUZURI_TOKEN` として APIキーを登録
6. Actions タブで `suzuri-daily` を手動実行（Run workflow）→ 以後は毎朝自動

## 新しいデザインを足すとき
`phrases.json` に追記してプッシュするだけ。翌朝 `render.py` が画像を作り、順番に出品されます。
60 点はおよそ 30 日で出し切るので、それまでに追加すると途切れません。

## 注意
- 他人の作品・キャラクター・商標・有名人の決めゼリフは使わない（SUZURIの規約違反・権利侵害になります）
- API の作成回数には上限があり、上限に当たった日は翌日に自動で続きから再開します
