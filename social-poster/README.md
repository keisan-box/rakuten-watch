# SNS自動投稿（X・Bluesky・Threads）

BOOTHの商品、楽天の値下がりサイト、計算ツールサイトへ人を呼ぶための投稿を、
GitHub Actions で毎日2回（7:13 と 20:07、日本時間）自動で出します。費用はかかりません。

## 何を投稿するか
| 時間 | 内容 |
|---|---|
| 朝 | 楽天の値下がり上位3品＋サイトへのリンク（#PR付き）。データが無い日はAIプロンプト |
| 夜 | 曜日で入れ替え：月水金＝AIプロンプト、火木日＝計算ツール紹介、土＝BOOTH商品の紹介 |

- AIプロンプトは50個を順番に使い切ってから2周目へ（2周目は見出しの型を変える）。4回に1回だけBOOTHへのリンクを添える
- 宣伝は週1〜2回だけで、残りは役に立つ情報。スパム扱いされにくい配分にしています
- フォロー・いいね・リプライの自動化はしません（X・Blueskyとも規約違反や凍結の原因になるため）
- URLがまだ決まっていないもの（`config.json` で空欄や USERNAME のまま）はリンクなしで投稿、またはその回を別ネタに差し替えます

## 投稿先と方式（`config.json` の `platforms`）
- `bluesky: true` … 公式APIで完全自動（無料）
- `threads: true` … 公式APIで完全自動（無料）。トークンは毎週自動で延長
- `x: "intent"` … **無料の半自動**。毎回 GitHub の Issue に「タップしてXで投稿する」リンクが届き、押すと下書き入りの投稿画面が開くので「ポスト」を押すだけ
- `x: "api"` … 完全自動。ただしX APIは2026年2月から有料（リンクなし投稿 約2円/件、リンク付き 約30円/件）。この方式ではリンクを外し「リンクはプロフィールから」と書いて投稿します
- `x: "off"` … Xには出さない

## 初回セットアップ（本人の作業あり）
1. **GitHub**：済み（`keisan-box/rakuten-watch` の `social-poster/` に設置。Secrets はこのリポジトリに登録）
2. **Bluesky**：アカウント作成 → 設定 → プライバシーとセキュリティ → アプリパスワード → 作成
   - `config.json` の `bluesky_handle` にハンドル（設定済み: shigoto-ailab.bsky.social）、Secrets に `BLUESKY_APP_PASSWORD` を登録
3. **X（intent方式）**：アカウント作成とプロフィール設定だけ。スマホに GitHub アプリを入れ、このリポジトリの通知をオンに
   - プロフィールのリンク欄には計算ツールサイトのトップ（他サイトにもリンクあり）を入れる
   - api方式にする場合だけ：console.x.com で開発者登録 → アプリ（自動作成）の認証設定でネイティブアプリ・コールバック https://keisan-box.github.io/ → 「アクセストークン 生成」で出るリフレッシュトークンを Secret `X_REFRESH_TOKEN` に、任意の長いランダム文字列を `X_TOKEN_KEY` に登録 → クレジット購入と上限設定 → `config.json` の `x` を `"api"` に。2026年12月以降のアプリは OAuth 1.0a 不可のため OAuth 2.0 で、更新されたリフレッシュトークンは暗号化して `x_token.enc` に自動保存
4. **Threads（任意）**：Meta for Developers でアプリ作成（Threads API）→ 長期アクセストークンを取得 → `THREADS_TOKEN` に登録。自動延長用に、このリポジトリの Secrets 書き込み権限つきの GitHub トークンを `GH_PAT` に登録 → `config.json` の `threads` を `true` に
5. `config.json` の `links`：設定済み（BOOTHショップ、ツールサイト、楽天サイト）。ツールとゲームの一覧はツールサイトから毎回自動で読み込み
6. Actions タブで `sns-post` を手動実行して動作確認 → 以後は毎日自動

Secrets の場所：リポジトリの Settings → Secrets and variables → Actions → New repository secret

## 動作確認（投稿せずに文面だけ見る）
```
python post.py --slot morning --dry-run
python post.py --slot evening --date 2026-12-12 --dry-run
```

## ファイル
- `post.py` … 文面づくりと投稿（標準ライブラリのみ）
- `config.json` … リンク、投稿先、曜日ごとの内容、宣伝文
- `content/prompts.txt` / `content/tools.json` … ネタ元（BOOTH商品とツールサイトからコピー。ツールを増やしたらここも更新）
- `state.json` … 投稿済みのネタと履歴（自動でコミットされる。重複投稿の防止）
- リポジトリ直下の `.github/workflows/sns-post.yml` … 毎日2回の実行
- リポジトリ直下の `.github/workflows/threads-token.yml` … Threadsトークンの週1延長
