# 毎日更新 楽天売れ筋＆値下がりウォッチ

楽天市場のジャンル別ランキングを毎朝 6:17（日本時間）に自動取得し、前日と比べた
「値下がり」「順位急上昇」「新登場」をまとめた静的サイトを GitHub Pages に公開します。
費用はかかりません（GitHub の公開リポジトリなら Actions・Pages とも無料）。

## 仕組み
- `generate.py` … 楽天ランキングAPIから取得 → `data/` の前日分と比較 → `_site/` にHTMLを出力（Python標準ライブラリのみ）
- `.github/workflows/daily.yml` … 毎朝実行し、`data/` をコミットして Pages にデプロイ
- 日付ごとの記録ページが毎日1ページずつ増え、sitemap.xml / feed.xml も自動更新
- 毎日のコミットがあるので、GitHub の「60日無活動で定期実行停止」にもかからない

## 取得元の切り替え
`config.json` の `"source"` を `"yahoo"` か `"rakuten"` にします（2026年12月時点は楽天ウェブサービスの新規アプリ登録が停止中のため yahoo）。
- yahoo: シークレット `YAHOO_APP_ID`（Yahoo!デベロッパーネットワークのClient ID）。バリューコマースのアフィリエイトIDは `config.json` の `vc_affiliate_id` に入れる。
- ジャンルは `yahoo_id`（Yahoo!ショッピングのカテゴリID）があるものだけ使われる。

## 初回セットアップ（1回だけ）
1. 楽天ウェブサービス（https://webservice.rakuten.co.jp/ ）でアプリを登録し、アプリIDとアクセスキーを取得
2. 楽天アフィリエイト（https://affiliate.rakuten.co.jp/ ）でアフィリエイトIDを確認
3. このフォルダを GitHub の **公開** リポジトリにプッシュ
4. リポジトリの Settings → Secrets and variables → Actions に次の3つを登録
   - `RAKUTEN_APP_ID` / `RAKUTEN_ACCESS_KEY` / `RAKUTEN_AFFILIATE_ID`
5. Settings → Pages → Source を「GitHub Actions」にする
6. Actions タブで `daily-update` を手動実行（Run workflow）→ 以後は毎朝自動

## 動作確認
`python generate.py --demo` でダミーデータのサイトを `_site/` に作れます。

## 注意
- 楽天ウェブサービスの規約によりフッターのクレジット表記は消さないでください。
- 「PR」表記（ステマ規制対応）も残してください。

## YouTubeショート自動投稿（任意）
`shorts/` に、毎朝のデータから縦型ショート動画を作って YouTube に投稿する仕組みがあります。
サイト更新（daily-update）が成功すると `daily-shorts` が自動で動きます。設定は [shorts/README.md](shorts/README.md) を見てください。
