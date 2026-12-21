**🟢 初めてQjiDSPをお使いになる方へ**  
[まずはこちらをご覧ください →](https://github.com/yasuhito3/QjiDSP-Japanese/blob/main/QjiDSP_Quick_Start_Japanese.md) `QjiDSP Quick Start Guide`

# Qji（奏在）

Linux 向けのハイファイ音楽再生システムです。ローカルファイル再生に加え、Qobuz・SoundCloud・YouTube Music のストリーミング再生、CamillaDSP による3D空間音響拡張（音場 v1〜v8・音場プリセット）、ジャンル適応型EQ（Sonia Intelligence）、自動歪み軽減（Auto De-Clip）、USB出力デジタルノイズ対策などを統合しています。

> 個人のオーディオ環境（Mark Levinson アンプ、Amanero Combo384 USB DAC 等）で日常的に使うために開発・改良を重ねているプロジェクトです。

> 📌 **まず最初にお読みください**：本リポジトリのインストーラーだけで、Qji本体まで一式が入ります。原版のQjiを先に入れる必要はありません。**あとから原版のQjiを入れると、本体（`qji.py`）が古い版に戻ることがあります。** その場合は、本リポジトリのインストーラーをもう一度実行してください（旧版は自動でバックアップされます）。

> 💡 **ご利用の前に**：ローカルの音楽ファイルを再生するには、先に[Qji本体](https://github.com/yasuhito3/Qji-Network-Audio-Player)をインストールし、「音楽ライブラリー構築」でデータベースを作っておく必要があります（その後、本リポジトリのインストーラーを実行します）。
>
> 本リポジトリのインストーラーだけでも、Qjiは起動できます。音楽ライブラリーが無い場合は、**ラジオ・Qobuz・SoundCloud・YouTube Music・AirPlay・DLNA** をそのままお使いいただけます（ローカル音源の再生だけが使えません）。

---

## 特徴

- **QjiDSP コントロール（GUI）**：デスクトップのアイコンから起動し、音源選択・音場切替・フィルター・音量などをボタンで操作（ターミナル操作との併用も可能）。詳しくは[「QjiDSP コントロール（GUI）」](#qjidsp-コントロールgui)を参照
- **ローカル音楽再生**：ジャケット画像選曲、フォルダー再生、作曲家／演奏者／指揮者／ジャンル／ムード等の条件検索
- **ストリーミング対応**：Qobuz（Hi-Res）、SoundCloud（公式APIで直接取得）、YouTube Music（`yt-dlp` + `ytmusicapi`）
- **3D空間音響拡張（QjiDSP）**：CamillaDSP を用いた仮想サウンドカード（ALSA Loopback）経由のDSPパイプライン。8種類の音場を収録
  1. 濃厚ホール（静）— フル装備EQ・落ち着いた響き
  2. 濃厚ホール（動）— フル装備EQ・空気の流れ
  3. 素材の味（静）— シンプル・実在感重視
  4. 素材の味（動）— シンプル・和食系パンニング
  5. 倍音モード — ヴァイオリン共鳴・尺八系倍音強調
  6. 倍音モード（ヘッドホン用）— クロスフィード処理でヘッドホン再生に最適化
  7. 倍音ホールモード — 倍音モード（v5）ベース。籠もらず聴きやすい。揺らぎ・音量連動つき
  8. 実態感ホール — 倍音モード（v5）ベース。響きが濃く、実体感が強い。揺らぎ・音量連動つき
- **音場プリセット（再生中の `e` キー）**：「ヴァイオリンを美しく」「声を前に」「音場を広く／近く」「揺らぎ」「音量連動」などを、曲を止めずにその場で調整。曲・アルバム単位での記憶にも対応（ローカル再生・Qobuz）
- **Sonia Intelligence（SI）**：再生中のジャンルに応じてEQを自動調整。ホール（音響空間）の選択（`h` キー）や音響プリセット（`x` キー）にも使います（`sonia_intelligence/` フォルダーを同梱）
- **USB出力デジタルノイズ対策（USB-Noise-Guard）**：USBオートサスペンドの無効化とリアルタイム優先度の付与。起動時に自動で適用され、再生中に `u` / `k` / `j` / `m` キーでON/OFFの聴き比べができます（`usb_noise_guard.py` が必要）
- **ジャケット画像の連続表示**：フォルダー再生・Qobuzの連続再生中、曲間でジャケット画面を閉じずに切り替えるため、デスクトップが一瞬見えることがありません
- **Auto De-Clip**：ffmpeg の astats/ametadata フィルターでリアルタイムに歪みを検出し、ゲインを自動調整
- **音声操作（任意）**：Vosk による日本語音声認識（オフライン）
- **AirPlay / UPnP 受信**：shairport-sync / gmediarender 経由
- **プリセット保存**：音量・音響プリセット・ゲインプリセット等を名前付きで保存／呼び出し

---



## 動作環境

- Linux（Ubuntu / Linux Mint 系で動作確認）
- Python 3.10 以上
- ALSA（`snd-aloop` カーネルモジュールを使用）
- ffmpeg
- python3-tk と Pillow（QjiDSP コントロール用。インストーラーが導入します）
- （推奨）USB DAC 等のオーディオインターフェース。QjiDSP利用時は48kHz対応のDACを推奨

---



## インストール



### 0. Qji本体のインストール（ローカル音源を使う場合）

ローカルの音楽ファイルを再生するには、先にQji本体をインストールし、「音楽ライブラリー構築」を実行してください。ライブラリー（データベース）が必要です。
**順番は、Qji本体 → 音楽ライブラリー構築 → 本リポジトリのインストーラー** です。Qji本体のインストーラーは同じ場所のファイルを置き換えることがあるため、本リポジトリのインストーラーを最後に実行します（すでに実行済みの場合も、もう一度実行すれば2.0.0に戻ります）。

```bash
git clone https://github.com/yasuhito3/Qji-Network-Audio-Player.git
cd Qji-Network-Audio-Player
# Qji本体側のインストール手順に従ってください
```

**本リポジトリのインストーラーだけで使う場合**（Qji本体・音楽ライブラリーが無い場合）：

Qjiは起動し、次の機能をそのまま使えます。まっさらな Xubuntu 24.04 と 26.04 で、ラジオ・YouTube Music・ジャケット表示などの動作を確認しています。

| 使える | 使えない（Qji本体の音楽ライブラリーが必要） |
|---|---|
| ラジオ、Qobuz、SoundCloud、YouTube Music、AirPlay、DLNA/UPnP、DSP音場（V1〜V8）、音場プリセット、QjiDSP コントロール | ローカル音源の再生（条件選曲・ジャケット選曲・お気に入りなど） |

起動時に「音楽ライブラリーがまだ作られていません。このままQjiを使いますか？」と出たら、Enter（Y）で続けます。QjiDSP コントロールから起動した場合は、画面の確認で「はい」を選びます。



### 1. 本リポジトリ（QjiDSP拡張）を取得

```bash
git clone https://github.com/yasuhito3/QjiDSP-Japanese.git
cd QjiDSP-Japanese/qjidsp_installer
```

> 📦 インストーラー本体・DSP設定ファイル・IRファイル等は、すべて `qjidsp_installer/` **フォルダの中** にまとめてあります。
> GitHubの「Download ZIP」で取得した場合は、展開後にできる `QjiDSP-Japanese-main/` のようなフォルダの中の、
> さらに `qjidsp_installer/` フォルダまで進んでから、次のステップを実行してください。



### 2. インストーラーを実行

`qjidsp_installer/` フォルダの中で、次のいずれかを実行します。

```bash
bash install_qjidsp.sh
```

またはデスクトップ環境から `QjiDSPインストール.desktop` をダブルクリックしてください。

インストーラーは以下を行います。

- 必要パッケージ（ffmpeg, alsa-utils, git 等）のインストール
- Python ライブラリ（soundfile, scipy, pycamilladsp）と `yt-dlp[default]` の更新（YouTube 再生に必要な部品 `yt-dlp-ejs` を含みます。古い `yt-dlp` が優先されて残っている場合は、自動で検出して `sudo` で更新します）
- CamillaDSP 本体のダウンロード
- `deno`（YouTube の署名解読に使用。**2.3 以上が必要**）のインストール
- 仮想サウンドカード（`snd-aloop`）の有効化
- `~/qji/` へ本体一式・DSP設定ファイル（音場 v1〜v8）・音場プリセット・IR（残響）ファイルを配置

既存の `~/qji/` にインストール済みの場合、上書きされるファイルは自動的にタイムスタンプ付きでバックアップされます。

### 3. 起動

デスクトップの「**QjiDSP コントロール**」アイコンをダブルクリックすると、ボタンでQjiを起動・操作できます（[詳細](#qjidsp-コントロールgui)）。
従来どおり、デスクトップのQjiアイコンからも起動できます。

ターミナルから手動で起動する場合：

```bash
cd ~/qji && python3 qji.py
```

出力デバイスで「Loopback」を選択すると、8つの音場（v1〜v8）から選べます。それ以外のデバイスを選ぶと、DSPを介さない直接出力になります。

---



## アップデート

一度インストールすれば、以後は毎回ZIPを再ダウンロードしたり`git clone`し直したり
する必要はありません。インストール時に、Qji本体の起動アイコンと同じように
**デスクトップ**へ「QjiDSPアップデート確認」アイコンが自動的に作成されます。

- **デスクトップアイコンから**: 「QjiDSPアップデート確認」アイコンをダブルクリック
- **ターミナルから**: `cd ~/qji && bash update_qjidsp.sh`

このリポジトリの`VERSION`ファイルを確認し、新しいバージョンがあれば確認のうえ
自動的にダウンロードし、最新のファイルで`install_qjidsp.sh`を実行し直します
（上書きされる既存ファイルはインストーラーの仕様により自動的にタイムスタンプ付き
でバックアップされます）。すでに最新版の場合は、その旨を表示して終了します。

Qji Peak Monitorのアップデート確認と同じ方式です。

---



## QjiDSP コントロール（GUI）

2.0.0 から、Qji をボタンで起動・操作できる補助アプリ「**QjiDSP コントロール**」(`qji_gui.py`) を同梱しています。
インストーラーが、デスクトップに「QjiDSP コントロール」アイコンを作成します。ダブルクリックで起動します。

- 音を処理するのは従来どおり Qji 本体です。コントロールは Qji の状態を見て指示を送るリモコンなので、**閉じても再生は止まりません**。
- 従来のターミナル操作（キー入力）も、そのまま使えます。両方を併用できます。

### 画面の構成

| タブ | できること |
|---|---|
| 音源 | 全曲ランダム、条件で選ぶ（テンポ・作曲家・演奏者・指揮者・ジャンル・ムード）、キーワード検索・複数条件・お気に入り、Qobuz・AirPlay・DLNA/UPnP の開始 |
| ジャケット選曲 | ジャケット画像の一覧からアルバムを選んで再生。複数のアルバムを「予約」して続けて再生。いまの曲のフォルダー再生 |
| ラジオ | 局の選択・再生・切替・停止、自分の局の追加・削除 |
| 各種操作 | 次の曲・停止・メニューへ戻る、フィルター（`c` キー相当）、出力カードの再設定（`X` キー相当）、ジャケット画面の再表示など |
| DSP音場調整 | 音場 V1〜V8 の切替、DSPバイパス、音場プリセット（`e` キー相当） |
| 保存と記憶 | 現在の設定の保存・記憶 |

### 起動の手順

1. デスクトップの「QjiDSP コントロール」アイコンをダブルクリックします。
2. 上部で、DSPモードと音場（初期値は V8）、出力デバイスを選び、「▶ Qji を起動」を押します。
3. Qji が起動すると、操作用のタブが表示されます。

アイコンが無い場合は、次のコマンドで起動できます。

```bash
cd ~/qji && python3 qji_gui.py
```

アプリケーションメニューへの登録だけをやり直したい場合は `python3 qji_gui.py --install-launcher`（解除は `--uninstall-launcher`）を実行してください。

### 動作に必要なもの

`python3-tk` と `Pillow`（ジャケット表示用）です。インストーラーが導入しますが、見つからない場合は次を実行してください。

```bash
sudo apt install python3-tk
pip install pillow --break-system-packages
```

### 対応範囲

SoundCloud と YouTube Music は、コントロールからの操作に対応していません（従来どおり、ターミナルの Qji から利用できます）。
Qobuz は、曲の選択は従来のブラウザー画面で行い、コントロールでは再生・音場などの操作を行います。

---

## 音場 v7 / v8 と音場プリセット（`e` キー）

### 音場 v7 / v8

| 音場 | 特徴 |
|---|---|
| 7. 倍音ホールモード | 倍音モード（v5）ベースのホール。EQ中心で響きは控えめ。籠もらず聴きやすい |
| 8. 実態感ホール | 倍音モード（v5）ベースのホール。響きが濃く、実体感が強い |

どちらも、ホールの響きの量を再生中に少しずつ動かす「揺らぎ」と、再生音量が大きいほど響きを増やす「音量連動」が働きます（`wobble_v7.py` / `wobble_v8.py`）。再生中の `1`〜`8` キー、ホーム画面の `D` キーで、曲を止めずに切り替えられます。

### 音場プリセット（再生中の `e` キー）

`e` を押してから、次のキーを押します（数秒以内に押さないとキャンセルされます）。

| キー | 内容 |
|---|---|
| `w` / `n` | 音場を広く／近く |
| `o` | ヴォーカルを前に |
| `f` / `l` | 揺らぎ／音量連動 の ON/OFF（v7・v8のみ） |
| `v` `u` `b` `c` `t` `h` `d` `p` `q` | クラシック：ヴァイオリン／ヴァイオリン（しっとり）／オーボエ／クラリネット／フルート／ホルン・金管／チェロ・低弦／ピアノ／弦楽四重奏 |
| `a` → `1`〜`8` | 声楽：ソプラノ／アルト・メゾ／テノール／バリトン／バス／合唱／女声（ジャズ・ポップス）／男声（ジャズ・ポップス） |
| `j` / `s` | ジャズ：ベース（ピチカート）／サックス |
| `z` | SIのEQを使わない／使う の切り替え |
| `m` | 記憶：`1` この曲／`2` このアルバム全体に記憶、`3` `4` で消去 |
| `?` | 現在の設定を表示 |
| `r` | 既定に戻す |

- 同じ楽器キーを続けて押すと、弱 → 中 → 強 → 解除の順に変わります。
- 揺らぎ・音量連動・音場の広さ（`w` `n` `f` `l`）は、押した瞬間に反映されます。楽器のEQは、次の曲か `r`（再読込）から反映されます。
- 記憶は `~/qji_field_prefs.json` に保存されます。優先順位は「曲の記憶 ＞ アルバムの記憶 ＞ 曲名などからの自動ルール ＞ 既定」です。
- 既定：音場 v7 または v8 で、フィルターが Musikverein のとき、「ヴァイオリンを美しく（弱）」が自動で選ばれます。揺らぎと音量連動は、起動時にONです。
- ローカル再生に加え、Qobuz の再生中にも `e`（音場プリセット）・`x`（SI音響プリセット）・`r`（今の曲を頭から再生し直す）が使えます。
- 音場プリセットを使うには `qji_field_ctl.py` が必要です。インストーラーが `~/qji/camilladsp_test/` に配置します。

---



## 任意設定



### Last.fm（ライブラリー構築のムード判定を強化・任意）

音楽ライブラリー構築のとき、Last.fm のAPIキーがあると、ムード判定の精度が上がります。キーが無くても、ライブラリー構築は動きます（判定の精度が下がるだけです）。

1. https://www.last.fm/api/account/create でAPIキー（32桁の英数字）を取得します。
2. 次のコマンドで、自分のパソコンだけに保存します。

```bash
mkdir -p ~/.config
echo '{"api_key": "ここにAPIキー"}' > ~/.config/qji_lastfm.json
chmod 600 ~/.config/qji_lastfm.json
```

`~/qji/config_examples/qji_lastfm.json.example` に、書き方の見本があります。

> ⚠️ **APIキーを、プログラムの中や GitHub に書かないでください。** キーは `~/.config/qji_lastfm.json` だけに保存します。もし公開してしまったときは、https://www.last.fm/api/account/create で新しいAPIアカウントを作って新しいキーに入れ替え、古いキーは使わないでください（https://www.last.fm/api/accounts に古いアカウントを削除する操作があれば、それで削除してください）。

### YouTube Music（ライブラリ連携）

「いいね」した曲やライブラリへアクセスする場合のみ、ブラウザ認証を設定してください。

```bash
mkdir -p ~/.config
python3 -c "import os, ytmusicapi; ytmusicapi.setup(filepath=os.path.expanduser('~/.config/qji_ytmusic_auth.json'))"
```

実行すると、ブラウザ（Chrome / Firefox）で music.youtube.com にログインした状態でコピーした「リクエストヘッダー」の貼り付けを求められます。貼り付けたあと `Ctrl-D` で確定してください。

未設定でも `yt-dlp` 検索で再生自体は可能です。

> 🔒 **セキュリティーについて**
> - 認証ファイルにはログイン済みの Cookie が含まれるため、Qji は読み込み時に所有者とパーミッションを確認し、必要なら `600`（自分だけが読める）に自動修正します。
> - YouTube Music のブラウザUI（ポート 8082）は、**このPC自身（127.0.0.1）からのみ**接続できます。同じネットワーク内のスマートフォン等からは開けません。
> - 再生できるのは YouTube / YouTube Music の URL だけです。ジャケット画像も YouTube / Google の画像配信ホストからのみ取得します。
> - `ytmusicapi` などが未インストールの場合、自動インストールの前に実行するコマンドを表示して確認します（既定は「いいえ」）。

### SoundCloud

ログインや認証の設定は不要です。検索・再生に必要な `client_id` は、SoundCloud のウェブサイトから自動で取得・更新されます（`~/.config/qji_soundcloud.json` に保存され、ファイルの権限は `600` です）。

曲もプレイリスト（`/sets/…`）も、SoundCloud の API で直接取得します。`yt-dlp` は、API で取得できなかったときの予備としてだけ使います。

> 🔒 **セキュリティーについて**
> - SoundCloud のブラウザUI（ポート 8081）は、**このPC自身（127.0.0.1）からのみ**接続できます。同じネットワーク内のスマートフォン等からは開けません。あわせて、他のサイトからの操作（CSRF・DNSリバインディング）を拒否する確認を行っています。
> - 再生できるのは SoundCloud（`soundcloud.com`）の URL だけです。ジャケット画像も SoundCloud の画像配信ホストからのみ取得します。
> - SoundCloud が返したストリームURLは、SoundCloud の配信ホストの `https` に限って使います。ffmpeg には `-protocol_whitelist` を付け、`file:` などローカルのものを読ませません。
> - 曲名などの外部文字列から、端末の制御シーケンスを取り除いてから表示します。
> - 再生リクエストの受け渡しファイルやジャケット画像の一時ファイルは、共有の `/tmp` ではなく、自分専用のフォルダー（`$XDG_RUNTIME_DIR/qji`、なければ `/tmp/qji-<UID>`）に権限 `600` で置きます。
> - `yt-dlp` 用の Cookie ファイルを指定している場合は、読み込み時に所有者とパーミッションを確認し、必要なら `600` に自動修正します。
> - `requests` が未インストールの場合、自動インストールの前に実行するコマンドを表示して確認します（既定は「いいえ」）。

> ℹ️ **再生について**
> - DSPモード（出力デバイスで「Loopback」を選んだとき）は、ffmpeg 側で 48000Hz に変換して CamillaDSP へ渡します。直接出力のときは、SoundCloud 本来の 44.1kHz のまま出力します。
> - ピークモニターの表示は、SoundCloud の再生でも使えます。
> - SoundCloud 側で **DRM 保護**されている曲は、ffmpeg では再生できません。その曲は自動でスキップされます（別のアップロード音源が再生できることもあります）。

### 音声操作（Vosk）

日本語音声認識モデルを以下に配置すると有効になります（未配置の場合は自動的に無効化されます）。

```
~/vosk-model-ja-0.22
```

モデルは [alphacep/vosk-api](https://alphacephei.com/vosk/models) 等から取得してください。

### Qji Peak Monitor（ステレオVUメーター）

⚠️ **本インストーラー（**`install_qjidsp.sh`**）には含まれていません。** 独立したオプションのリポジトリとして公開しています：
👉 **[Qji Peak Monitor](https://github.com/yasuhito3/Qji-peak-monitor)**

Qjiの最終出力段をリアルタイムに可視化する、スタンドアロンのステレオピーク（VU）メーターです。
QjiDSP経由で聴く際に生じる下流バッファ分のズレを補正する「ディスプレイディレイ」機能も備えています。
インストール方法・使い方は、そちらのリポジトリのREADMEを参照してください。

---



## コマンドラインオプション

```
python3 qji.py --tempo 120 --tempo-tol 10       # テンポ指定再生
python3 qji.py --composer "モーツァルト"          # 作曲家指定再生
python3 qji.py --genre クラシック --mood 安らぎ     # 条件複合検索
python3 qji.py --device hw:2,0                  # 出力デバイス指定
python3 qji.py --no-voice                       # 音声認識を無効化して起動
```

---



## トラブルシューティング

**DSPモードで音が出ない場合**、以下を確認してください。

```bash
cat /tmp/camilladsp.log /tmp/wobble.log /tmp/cdsp_watchdog.log
```

`Invalid filter ... No such file or directory` のようなエラーが出ている場合、IR（残響）ファイルのパスが正しく展開されていません。`~/qji/camilladsp_test/` 以下にファイルが存在するか確認してください。

音場 v7 / v8 に切り替えたとき「必要なファイルが見つかりません」と出る場合は、`~/qji/qjidsp_backup_v7/`（または `v8`）の `spatial_final.yml` と、`~/qji/camilladsp_test/` の `wobble_v7.py`（または `wobble_v8.py`）、`qji_field_ctl.py` が揃っているか確認してください。切り替えは行われず、再生はそのまま続きます。インストーラー（`install_qjidsp.sh`）を再実行すると、すべて配置されます。

Loopback → DAC の経路だけを単体で確認したい場合：

```bash
speaker-test -D hw:CARD=Loopback,DEV=0 -c 2 -r 48000 -F S32_LE
```

**AirPlay で、接続でき、ジャケットも出るのに、音が出ない場合**

ファイアウォール（`ufw`）が AirPlay の音を遮断している可能性があります。接続とジャケットは TCP（ポート 5000）で通りますが、音そのものは UDP（ポート 6000〜6011）で届くためです。iPhone / Mac は音を **IPv6 のリンクローカルアドレス（`fe80::`）** で送ることが多く、IPv4 の許可だけでは足りません。

Qji は AirPlay の起動時に `ufw` が有効かどうかを調べ、足りないルールがあれば、実行するコマンドを表示します（設定は変更しません）。表示されたコマンドを実行してください。手動で設定する場合は、次のとおりです（`192.168.0.0/16` はお使いのLANに合わせて変更してください）。

```bash
sudo ufw allow from 192.168.0.0/16 to any port 5000 proto tcp
sudo ufw allow from 192.168.0.0/16 to any port 6000:6011 proto udp
sudo ufw allow from fe80::/10 to any port 5000 proto tcp
sudo ufw allow from fe80::/10 to any port 6000:6011 proto udp
```

`fe80::/10` は、ルーターを越えない、同じLAN内だけを指します。IPv6 を無効にしている場合は、後ろの2行は不要です。受信機「Qji」が iPhone / Mac の一覧に出ない場合は、`sudo ufw allow 5353/udp` も試してください。

遮断されているかどうかは、次のコマンドで確かめられます。AirPlay で再生を試したあとに実行し、`PROTO=UDP` と `DPT=6001`〜`6011` の行が出ていれば、これが原因です。

```bash
sudo ufw logging on
sudo journalctl -k --since "10 min ago" | grep "UFW BLOCK" | grep "PROTO=UDP"
```

この案内を表示したくない場合は、案内に出る質問で `s` を入力してください（`~/.config/qji_ufw_airplay_notice_off` が作られます。このファイルを削除すると、再び表示されます）。

**YouTube Music が再生できない場合**（`403` エラーが出る、すぐに曲が終わってしまう、など）

YouTube 側の仕様変更により、`yt-dlp` が古いままだと再生できなくなります。まず、次のコマンドで `yt-dlp` を更新してください。

```bash
pip install -U "yt-dlp[default]" --break-system-packages
```

`[default]` を付けるのが重要です（YouTube の署名解読に必要な `yt-dlp-ejs` も一緒に入ります）。

更新したのに直らない場合は、**古い `yt-dlp` が優先して呼ばれている**可能性があります（以前に `sudo` で入れた版や、`apt` で入れた版が残っている場合など）。次のコマンドで確認してください。

```bash
which -a yt-dlp      # 見つかった yt-dlp の一覧（先頭のものが使われます）
yt-dlp --version     # 実際に使われる版
```

先頭に出た `yt-dlp` の版が古い場合は、システム全体へ更新します。

```bash
sudo pip3 install --upgrade "yt-dlp[default]" --break-system-packages
```

`apt` で入れた古い版が残っている場合は、`sudo apt remove yt-dlp` で削除してから上のコマンドを実行してください。

あわせて `deno` が **2.3 以上**であることも確認してください。

```bash
deno --version       # 古い場合は: deno upgrade
```

なお、インストーラー（`install_qjidsp.sh`）を再実行すると、上記の更新と確認を自動で行います。

---



**SoundCloud が再生できない場合**

再生を始めると、画面に再生可否の手がかりが出ます。

- `📡 利用可能: …` ── その曲で再生できる配信形式の一覧です。暗号化（DRM）のため除外した形式があれば、その件数も出ます。1つの形式が失敗（`HTTP 404` など）しても、次の形式を自動で試します。
- `🔒 DRM 保護の曲のため再生できません（スキップします）` ── SoundCloud 側で DRM 保護された曲です。ffmpeg では再生できないため、仕様としてスキップされます。`yt-dlp` を更新しても変わりません。
- `許可されていない配信元のため…` ── SoundCloud が新しい配信ホストを使い始めた可能性があります。表示されたホスト名を添えて、Issue でお知らせください。
- `HTTP 401` / `403` が続く ── 取得済みの `client_id` が失効している可能性があります。通常は自動で更新されますが、直らない場合は、次のコマンドで保存済みの `client_id` を消してから、もう一度再生してください。

```bash
python3 - <<'EOF'
import json, pathlib
p = pathlib.Path.home()/'.config'/'qji_soundcloud.json'
c = json.loads(p.read_text()); c.pop('client_id', None); c.pop('client_id_fetched_at', None)
p.write_text(json.dumps(c, ensure_ascii=False, indent=2))
EOF
```

SoundCloud の再生は `yt-dlp` に頼っていないため、`yt-dlp` が古くても、通常は影響しません（予備の経路でだけ使います）。

---



## ディレクトリ構成（インストール後）

```
~/qji/
├── qji.py                      # 本体
├── qji_gui.py                  # QjiDSP コントロール（GUI補助アプリ）
├── sonia_intelligence/         # Sonia Intelligence（ジャンル適応型EQ・音響空間・プリセット）
├── usb_noise_guard.py          # USB出力デジタルノイズ対策
├── install_usb_audio_optimize.sh  # USB-Noise-Guardの初期設定（sudoで1回だけ実行）
├── VERSION                     # インストール済みバージョン(update_qjidsp.shが参照)
├── update_qjidsp.sh            # アップデート確認スクリプト(本体)
├── qji_qobuzdsp.py             # Qobuz モジュール
├── qji_qobuz_browser.py        # Qobuz ブラウザUI
├── qji_soundcloud.py           # SoundCloud モジュール
├── qji_soundcloud_browser.py   # SoundCloud ブラウザUI
├── qji_ytmusic.py              # YouTube Music モジュール
├── qji_ytmusic_browser.py      # YouTube Music ブラウザUI
├── config_examples/
│   └── qji_lastfm.json.example # Last.fm APIキー設定の見本（実際のキーは ~/.config/ に保存）
├── camilladsp_test/
│   ├── spatial_final.yml       # 現在有効なDSP設定（起動時に生成）
│   ├── wobble_v1〜v5.py        # 揺らぎLFOスクリプト
│   ├── wobble_v5_harmonics_hp.py
│   ├── wobble_v7.py / wobble_v8.py   # v7・v8の揺らぎ・音量連動
│   ├── qji_field_ctl.py        # 音場プリセット（eキー）の制御。wobble_v7/v8とQji本体が共有
│   ├── cdsp_watchdog.py        # CamillaDSP死活監視
│   └── Musikvereinsaal_48k_tail.wav  # 残響IRファイル
└── qjidsp_backup_v1〜v8/
    └── spatial_final.yml       # 音場 v1〜v8（テンプレート）
```

---



## 謝辞・使用ライブラリ

- [CamillaDSP](https://github.com/HEnquist/camilladsp) / [pycamilladsp](https://github.com/HEnquist/pycamilladsp)
- [ffmpeg](https://ffmpeg.org/)
- [mutagen](https://github.com/quodlibet/mutagen)
- [yt-dlp](https://github.com/yt-dlp/yt-dlp) / [ytmusicapi](https://github.com/sigma67/ytmusicapi)
- [Vosk](https://alphacephei.com/vosk/)
- [deno](https://deno.com/)
- [shairport-sync](https://github.com/mikebrady/shairport-sync)

残響IR（`Musikvereinsaal_48k_tail.wav`）の出典・利用条件、および依存ライブラリのライセンス（`mutagen`はGPLv2+など、
ソースコードは同梱せずpip経由で別インストールする形を取っています）については [NOTICE.md](./NOTICE.md) を参照してください。

## ライセンス

[LICENSE](./LICENSE) を参照してください。