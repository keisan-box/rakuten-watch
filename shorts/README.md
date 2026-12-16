# 毎朝のYouTubeショート自動投稿

ランキングサイトが毎朝集めたデータ（`data/latest.json`）から、縦型ショート動画（約30〜40秒）を自動で作って YouTube に投稿します。費用はかかりません。

取得元（楽天市場 / Yahoo!ショッピング）は親フォルダの `config.json` の `source` に従い、動画の文言・クレジット・PR表記も自動で切り替わります。

## 何が起きるか（毎朝）
1. 6:17ごろ `daily-update` がランキングを取得してサイトを更新
2. 成功すると `daily-shorts` が動き、その日の差分から動画を作成
   - 企画は曜日で切り替え：月・木＝値下がりTOP5／火・土＝急上昇TOP5／水・日＝ジャンル別ベスト5（毎回ジャンルが変わる）／金＝新登場
   - 条件に合う商品が3つ未満なら自動で別の企画に切り替え
   - ナレーションは VOICEVOX（ずんだもん）。字幕も入るので音なしでも見られます
3. YouTube にアップロードし、`shorts/uploaded.json` に記録（同じ日の二重投稿を防ぐ）

作った動画は Actions の実行結果ページ「Artifacts → short-video」から7日間ダウンロードできます。

## 初回セットアップ（1回だけ・約30分）

### 1. YouTubeチャンネルを作る
- Googleアカウントで https://www.youtube.com/ にログイン → 右上アイコン →「チャンネルを作成」
- チャンネル名の例：「毎朝の値下がりウォッチ」
- YouTube Studio →「カスタマイズ」→「基本情報」→「リンク」にランキングサイトのURLを追加
  （ショートの説明欄のリンクは押せないため、プロフィールのリンクが入口になります）

### 2. Google Cloud で YouTube API を使えるようにする
1. https://console.cloud.google.com/ で新しいプロジェクトを作成（名前は自由）
2. 「APIとサービス」→「ライブラリ」→ **YouTube Data API v3** を有効にする
3. 「OAuth同意画面」：ユーザーの種類は「外部」、アプリ名とメールアドレスを入力、スコープに `.../auth/youtube.upload` を追加、テストユーザーに自分のGmailを追加
4. **公開ステータスを「本番環境」にする**（「テスト」のままだと7日でログインが切れて投稿が止まります。自分だけで使うので Google の審査は不要です）
5. 「認証情報」→「認証情報を作成」→「OAuth クライアント ID」→ 種類「ウェブ アプリケーション」
   - 承認済みのリダイレクトURIに `https://developers.google.com/oauthplayground` を追加
   - 表示された **クライアントID** と **クライアントシークレット** を控える

### 3. リフレッシュトークンを取る（ブラウザだけでできます）
1. https://developers.google.com/oauthplayground を開く
2. 右上の歯車 →「Use your own OAuth credentials」にチェック → 2で控えたIDとシークレットを入力
3. 左の入力欄に `https://www.googleapis.com/auth/youtube.upload` と入れて「Authorize APIs」
4. YouTubeチャンネルのアカウントでログイン（「Googleで確認されていません」と出たら「詳細」→「（アプリ名）に移動」）
5. 「Exchange authorization code for tokens」→ 表示された **Refresh token** を控える

### 4. GitHub に登録する
リポジトリの Settings → Secrets and variables → Actions
- Secrets：`YT_CLIENT_ID` / `YT_CLIENT_SECRET` / `YT_REFRESH_TOKEN`
- Variables：`YT_PRIVACY` = `private`（監査が通るまで。通ったら `public` に変更）

Actions タブ →「daily-shorts」→「Run workflow」で試せます。

### 5. API の監査（Audit）を申請する ← 重要
Google の決まりで、**監査を通っていないプロジェクトからAPIで投稿した動画は「非公開」に固定**され、あとから公開に変えられません。
- 申請フォーム：https://support.google.com/youtube/contact/yt_api_form
- 内容の例：「自分のチャンネル専用。毎朝、通販サイトの人気商品の前日比データから自分で作ったグラフ動画を1本アップロードする。ユーザーは自分1人。」
- 審査には数週間かかることがあります。通るまでは `private` で動作確認だけしておき、通ったら `YT_PRIVACY` を `public` に

## 収益化について（正直な見通し）
- 2027年2月から、ショートの広告収益には「90日で1,000万回再生」が必要になります（YouTube公式発表）。広告収入はかなり先の話です
- 現実的な収益源は **プロフィールのリンク → ランキングサイト → アフィリエイト（楽天アフィリエイト / バリューコマース）** の流れです
- YouTubeパートナープログラムに入れたら、**YouTubeショッピング アフィリエイト**（日本では楽天市場・Yahoo!ショッピングが提携先）で動画に商品を直接タグ付けできるようになります
- 「同じような動画の量産」は収益化審査で不利です。このため企画を曜日で変え、毎日違う実データ・自作グラフ・台本で作っています。余裕があれば、月1回くらい自分の声や感想を入れた動画を手動で足すと審査に強くなります

## 調整できること（`shorts/config.json`）
| 項目 | 内容 |
|---|---|
| `site_url` | 説明欄に載せるサイトURL（サイト公開後に入れる） |
| `speaker_id` | VOICEVOX の声（3=ずんだもん、2=四国めたん、8=春日部つむぎ など）。変えたら `speaker_credit` も合わせて変更 |
| `speed_scale` | 読み上げ速度 |
| `use_product_images` | 商品画像を入れるか（APIで取得した商品画像） |
| `bgm_file` | BGMファイル（`shorts/` に置いたファイル名。利用規約で商用OKのものだけ） |
| `weekday_formats` | 曜日ごとの企画（月曜から順） |

## ルール（消さないでください）
- 説明欄の【PR】表記、データ提供元のクレジット（「Supported by Rakuten Developers」または「Webサービス by Yahoo! JAPAN」）、「VOICEVOX:ずんだもん」のクレジット
- 動画内の「PR」表記

## ローカルで試す
```
docker run -d -p 50021:50021 voicevox/voicevox_engine:cpu-latest   # 任意（無ければ字幕のみ）
python shorts/make_short.py --demo
```
