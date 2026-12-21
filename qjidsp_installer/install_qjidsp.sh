#!/bin/bash
# =============================================================
#  QjiDSP インストーラー v2
#  Qji + CamillaDSP による3D音響空間拡張システム（音場 v1〜v8 対応）
#  ★ ~/qji/ フォルダーへ Qji本体一式 + DSP関連ファイルをまとめて導入します。
# =============================================================

# --- ターミナル未起動の場合、利用可能なターミナルで自分自身を再起動 ---
if [ -z "$TERM" ] || [ "$TERM" = "dumb" ]; then
    INSTALLER_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
    for term in xfce4-terminal lxterminal mate-terminal xterm gnome-terminal konsole qterminal; do
        if command -v "$term" &>/dev/null; then
            case "$term" in
                xfce4-terminal) exec "$term" --disable-server -T "QjiDSP インストーラー" -e "bash $0" ;;
                lxterminal)     exec "$term" --title "QjiDSP インストーラー" -e "bash $0" ;;
                mate-terminal)  exec "$term" --title "QjiDSP インストーラー" -e "bash $0" ;;
                gnome-terminal) exec "$term" --title "QjiDSP インストーラー" -- bash "$0" ;;
                konsole)        exec "$term" --title "QjiDSP インストーラー" -e "bash $0" ;;
                qterminal)      exec "$term" -e "bash $0" ;;
                xterm)          exec "$term" -fa "Monospace" -fs 12 -title "QjiDSP インストーラー" -geometry 90x40 -e bash "$0" ;;
            esac
        fi
    done
fi

set -e
trap 'ec=$?; echo ""; echo "----------------------------------------"; echo "エラーが発生しました（終了コード: $ec）。"; echo "上のログを確認してください。"; echo "----------------------------------------"; read -rp "Enterキーで閉じます..." _; exit 1' ERR

# ★ ~/qji/ フォルダーに統一（GitHub配布版の標準レイアウト）
QJI_DIR="$HOME/qji"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
LOG_FILE="$HOME/qjidsp_install_debug.log"
exec > >(tee "$LOG_FILE") 2>&1

RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
CYAN='\033[0;36m'
BOLD='\033[1m'
RESET='\033[0m'

banner() {
    clear
    echo -e "${CYAN}${BOLD}"
    echo "  ╔══════════════════════════════════════════╗"
    echo "  ║       🎛️  QjiDSP インストーラー           ║"
    echo "  ║   3D空間音響拡張 for Qji 奏在（音場 v1〜v8）║"
    echo "  ╚══════════════════════════════════════════╝"
    echo -e "${RESET}"
}

step() { echo -e "\n${CYAN}▶ $1${RESET}"; }
ok()   { echo -e "  ${GREEN}✓ $1${RESET}"; }
warn() { echo -e "  ${YELLOW}⚠  $1${RESET}"; }
err()  { echo -e "  ${RED}✗ $1${RESET}"; }

banner

# -------------------------------------------------------------
# ステップ0: インストール先の確認
# -------------------------------------------------------------
step "インストール先の確認"
if [ ! -d "$QJI_DIR" ]; then
    warn "$QJI_DIR がまだ存在しません。新規に作成します。"
    mkdir -p "$QJI_DIR"
elif [ -f "$QJI_DIR/qji.py" ]; then
    ok "既存のQjiを検出しました: $QJI_DIR"
else
    ok "$QJI_DIR フォルダーを検出しました（新規導入します）"
fi

echo ""
echo -e "${BOLD}インストール先: ${QJI_DIR}${RESET}"
echo "このスクリプトは以下を行います:"
echo "  1. 必要なシステムパッケージのインストール"
echo "  2. Pythonライブラリ／yt-dlp[default]の更新（YouTube Music再生に必須）"
echo "  3. CamillaDSP本体のインストール"
echo "  4. deno（YouTube Music再生の安定化に使用）のインストール"
echo "  5. 仮想サウンドカード(snd-aloop)の設定"
echo "  6. ${QJI_DIR}/ へQji本体一式＋DSP関連ファイル（音場v1〜v8・音場プリセット）・Sonia Intelligence・QjiDSPコントロール(GUI)を配置"
echo "  7. 既存ファイルをDSP対応版に更新（旧版は自動バックアップ）"
echo "  8. USB出力デジタルノイズ対策（USB-Noise-Guard）のセットアップ（任意・root権限）"
echo "  9. デスクトップに「QjiDSP コントロール」アイコンを作成"
echo ""
read -rp "続行しますか？ [Y/n] " answer
case "$answer" in
    [nN]*) echo "インストールを中止しました。"; exit 0 ;;
esac

# -------------------------------------------------------------
# ステップ1: 必要パッケージのインストール
# -------------------------------------------------------------
step "必要パッケージのインストール"

if command -v apt >/dev/null 2>&1; then
    sudo apt update
    sudo apt install -y ffmpeg alsa-utils libportaudio2 feh imagemagick sox python3-pip python3-dev python3-tk wget curl unzip git
elif command -v dnf >/dev/null 2>&1; then
    sudo dnf install -y ffmpeg alsa-utils portaudio feh ImageMagick sox python3-pip python3-devel python3-tkinter wget curl unzip git
else
    warn "対応していないパッケージマネージャーです。"
    echo "   ffmpeg, alsa-utils, feh, imagemagick, sox, python3-pip, python3-dev, python3-tk, wget, curl, unzip を手動でインストールしてください。"
fi
ok "基本パッケージの確認完了"

# -------------------------------------------------------------
# ステップ2: Pythonライブラリ／yt-dlpのインストール・更新
# -------------------------------------------------------------
step "Pythonライブラリ／yt-dlpのインストール・更新"

# ★ 「--break-system-packages を付けて試し、失敗したらエラーを握りつぶして
#   フラグ無しで再試行」という以前の作りだと、フラグ無し再試行時に出る
#   PEP668(externally-managed-environment)のエラーだけが表示されてしまい、
#   1回目が本当は何で失敗したのか(gitが無い等)が分からなくなる。
#   → pipがこのフラグに対応しているかを最初に一度だけ判定し、以降はエラーを
#   隠さずに1回だけ実行する。
PIP_FLAGS=""
if pip install --help 2>/dev/null | grep -q -- "--break-system-packages"; then
    PIP_FLAGS="--break-system-packages"
fi

pip install $PIP_FLAGS soundfile scipy mutagen pillow qrcode
pip install $PIP_FLAGS "git+https://github.com/HEnquist/pycamilladsp.git"
ok "soundfile / scipy / mutagen / pillow / qrcode / pycamilladsp のインストール完了"

# ★ yt-dlp は "yt-dlp[default]" で入れる。[default] を付けると、YouTubeの
#   署名解読に必要な部品(yt-dlp-ejs)も一緒に入る。付けないと、YouTube側の
#   仕様変更後に「403エラー」や「m4aばかりで再生できない」状態になる。
#   （JS実行環境のdenoは、後段のステップ4で導入する）
YTDLP_SPEC="yt-dlp[default]"

# pipが ~/.local/bin に入れた yt-dlp を、このスクリプト内で見つけられるようにする。
# （まっさらなOSでは ~/.local/bin が未作成でPATHに無く、「見つかりません」と誤判定して
#   sudoでの全体更新に進み、aptで入れたcertifiと衝突してエラー停止していた）
export PATH="$HOME/.local/bin:$PATH"
hash -r
if ! grep -qs 'HOME/.local/bin' "$HOME/.bashrc"; then
    printf '\nexport PATH="$HOME/.local/bin:$PATH"\n' >> "$HOME/.bashrc"
fi

# 1回目: ユーザー権限で更新（sudoなし）
if ! pip install -U $PIP_FLAGS "$YTDLP_SPEC"; then
    warn "ユーザー権限での yt-dlp 更新に失敗しました。sudo で再試行します。"
    sudo pip3 install --upgrade --ignore-installed $PIP_FLAGS "$YTDLP_SPEC"
fi

# ★ 機器によっては、以前 sudo で入れた(または apt で入れた)古い yt-dlp が
#   /usr/local/bin や /usr/bin に残っていて、上の更新(ユーザー側 ~/.local/bin)
#   より優先されてしまう。Qjiが呼び出すのは「PATH上で最初に見つかる yt-dlp」
#   なので、pipで入れた版と、実際に呼ばれる版が食い違っていないかを確認する。
PIP_YTDLP_VER="$(python3 -c 'import yt_dlp.version as v; print(v.__version__)' 2>/dev/null || true)"
PATH_YTDLP_VER="$(yt-dlp --version 2>/dev/null || true)"

if [ -n "$PIP_YTDLP_VER" ] && [ "$PIP_YTDLP_VER" != "$PATH_YTDLP_VER" ]; then
    warn "PATH上のyt-dlp(${PATH_YTDLP_VER:-見つかりません})が、pipで入れた版(${PIP_YTDLP_VER})と異なります。"
    warn "古い版が優先されている可能性があるため、システム全体へ sudo で更新します。"
    sudo pip3 install --upgrade --ignore-installed $PIP_FLAGS "$YTDLP_SPEC" || warn "sudo での yt-dlp 更新に失敗しました。続行します。"
    hash -r
    PIP_YTDLP_VER="$(python3 -c 'import yt_dlp.version as v; print(v.__version__)' 2>/dev/null || true)"
    PATH_YTDLP_VER="$(yt-dlp --version 2>/dev/null || true)"
    if [ -n "$PIP_YTDLP_VER" ] && [ "$PIP_YTDLP_VER" != "$PATH_YTDLP_VER" ]; then
        warn "まだ版が食い違っています。次で、どの yt-dlp が呼ばれているか確認してください:"
        warn "  which -a yt-dlp"
        warn "  （apt で入れた古い版は 'sudo apt remove yt-dlp' で削除できます）"
    fi
fi

if python3 -c 'import yt_dlp' >/dev/null 2>&1 && ! python3 -c 'import yt_dlp_ejs' >/dev/null 2>&1; then
    warn "yt-dlp-ejs が見つかりません。次を実行してください: pip install -U \"yt-dlp[default]\" $PIP_FLAGS"
fi
ok "yt-dlp を最新版に更新しました: ${PATH_YTDLP_VER:-（バージョン確認は後段で行います）}"

# -------------------------------------------------------------
# ステップ3: CamillaDSP本体のインストール
# -------------------------------------------------------------
step "CamillaDSPのインストール"

if command -v camilladsp >/dev/null 2>&1; then
    ok "CamillaDSPは既にインストールされています: $(camilladsp --version)"
else
    ARCH=$(uname -m)
    case "$ARCH" in
        x86_64)  CDSP_ASSET="camilladsp-linux-amd64.tar.gz" ;;
        aarch64) CDSP_ASSET="camilladsp-linux-aarch64.tar.gz" ;;
        armv7l)  CDSP_ASSET="camilladsp-linux-armv7.tar.gz" ;;
        *)
            err "未対応のアーキテクチャです: $ARCH"
            echo "   https://github.com/HEnquist/camilladsp/releases から手動でダウンロードしてください。"
            exit 1
            ;;
    esac
    echo "  アーキテクチャ: $ARCH → $CDSP_ASSET"
    TMP_DIR=$(mktemp -d)
    cd "$TMP_DIR"
    wget "https://github.com/HEnquist/camilladsp/releases/latest/download/${CDSP_ASSET}"
    tar xzf "$CDSP_ASSET"
    sudo mv camilladsp /usr/local/bin/
    cd - > /dev/null
    rm -rf "$TMP_DIR"
    ok "CamillaDSPのインストール完了: $(camilladsp --version)"
fi

# -------------------------------------------------------------
# ステップ4: deno のインストール（YouTube Music用yt-dlp補助）
# -------------------------------------------------------------
step "denoのインストール（YouTube Music再生の安定化用）"

if command -v deno >/dev/null 2>&1; then
    ok "denoは既にインストールされています: $(deno --version | head -n1)"
else
    curl -fsSL https://deno.land/install.sh | sh
    ok "denoのインストール完了"
fi

# PATHへの追加（.bashrcに未設定なら追記。既にある場合は何もしない）
DENO_ENV_MARK="# added by QjiDSP installer (deno)"
if ! grep -qs "$DENO_ENV_MARK" "$HOME/.bashrc" 2>/dev/null; then
    {
        echo ""
        echo "$DENO_ENV_MARK"
        echo 'export DENO_INSTALL="$HOME/.deno"'
        echo 'export PATH="$DENO_INSTALL/bin:$PATH"'
    } >> "$HOME/.bashrc"
    ok "~/.bashrc にdenoのPATH設定を追加しました（次回ターミナル起動時から有効）"
else
    ok "~/.bashrc には既にdenoのPATH設定があります"
fi
# 今回のインストール処理内でも使えるようにPATHを通す
export DENO_INSTALL="$HOME/.deno"
export PATH="$DENO_INSTALL/bin:$PATH"

if command -v deno >/dev/null 2>&1; then
    ok "deno 動作確認OK: $(deno --version | head -n1)"
    # ★ yt-dlpのYouTube署名解読(yt-dlp-ejs)は deno 2.3 以上が必要。
    #   古いdenoが既に入っている場合、上の「既にインストール済み」で素通りするため警告する。
    DENO_VER="$(deno --version | head -n1 | awk '{print $2}')"
    DENO_MAJOR="${DENO_VER%%.*}"
    DENO_REST="${DENO_VER#*.}"
    DENO_MINOR="${DENO_REST%%.*}"
    if [[ "$DENO_MAJOR" =~ ^[0-9]+$ && "$DENO_MINOR" =~ ^[0-9]+$ ]]; then
        if [ "$DENO_MAJOR" -lt 2 ] || { [ "$DENO_MAJOR" -eq 2 ] && [ "$DENO_MINOR" -lt 3 ]; }; then
            warn "deno ${DENO_VER} は古く、YouTube再生に必要な 2.3 以上を満たしていません。"
            warn "  次を実行して更新してください: deno upgrade"
        fi
    fi
else
    warn "denoコマンドが見つかりません。ターミナルを再起動後に再度お試しください。"
fi

# -------------------------------------------------------------
# ステップ5: 仮想サウンドカード(snd-aloop)の設定
# -------------------------------------------------------------
step "仮想サウンドカード(snd-aloop)の設定"

echo "snd-aloop" | sudo tee /etc/modules-load.d/snd-aloop.conf > /dev/null
sudo modprobe snd-aloop 2>/dev/null || true

if aplay -L 2>/dev/null | grep -qi loopback; then
    ok "Loopbackデバイスを確認しました"
else
    warn "Loopbackデバイスが見つかりません。再起動後に再度確認してください。"
fi

# -------------------------------------------------------------
# ステップ6: ファイルの配置（~/qji/ 配下に統一）
# -------------------------------------------------------------
step "Qji本体＋QjiDSPファイルの配置（${QJI_DIR}/ 配下）"

mkdir -p "$QJI_DIR/camilladsp_test"
for v in 1 2 3 4 5 6 7 8; do
    mkdir -p "$QJI_DIR/qjidsp_backup_v${v}"
done

# IRファイル・wobble・watchdog
cp "$SCRIPT_DIR/Musikvereinsaal_48k_tail.wav" "$QJI_DIR/camilladsp_test/"
cp "$SCRIPT_DIR/wobble_v1.py" "$QJI_DIR/camilladsp_test/"
cp "$SCRIPT_DIR/wobble_v2.py" "$QJI_DIR/camilladsp_test/"
cp "$SCRIPT_DIR/wobble_v3_static.py" "$QJI_DIR/camilladsp_test/"
cp "$SCRIPT_DIR/wobble_v4.py" "$QJI_DIR/camilladsp_test/"
cp "$SCRIPT_DIR/wobble_v5.py" "$QJI_DIR/camilladsp_test/"
# ★ qji.py側は「wobble_v5_harmonics_hp.py」というファイル名でv6(ヘッドホン用倍音モード)を
#   参照しているため、配布ファイル名(wobble_v5_harmonics.py)をその名前でも配置する。
cp "$SCRIPT_DIR/wobble_v5_harmonics.py" "$QJI_DIR/camilladsp_test/wobble_v5_harmonics_hp.py"
cp "$SCRIPT_DIR/cdsp_watchdog.py" "$QJI_DIR/camilladsp_test/cdsp_watchdog.py"
ok "IR/wobble/watchdogファイルを配置しました"

# ★ 音場 v7（倍音ホールモード）／v8（実態感ホール）と、音場プリセット（再生中の[e]キー）
#   wobble_v7.py / wobble_v8.py は、揺らぎ・音量連動のために qji_field_ctl.py を
#   「自分と同じフォルダー」から読み込む。そのため qji_field_ctl.py は必ず
#   camilladsp_test/ に置く（Qji本体もここから読み込む）。
#   配布ファイル名は qji_field_ctl.py だが、qji_field_ctl_jp.py という名前でも受け付ける。
cp "$SCRIPT_DIR/wobble_v7.py" "$QJI_DIR/camilladsp_test/"
cp "$SCRIPT_DIR/wobble_v8.py" "$QJI_DIR/camilladsp_test/"
FIELD_SRC=""
for _cand in qji_field_ctl.py qji_field_ctl_jp.py; do
    if [ -f "$SCRIPT_DIR/$_cand" ]; then FIELD_SRC="$SCRIPT_DIR/$_cand"; break; fi
done
if [ -n "$FIELD_SRC" ]; then
    FIELD_DST="$QJI_DIR/camilladsp_test/qji_field_ctl.py"
    if [ -f "$FIELD_DST" ] && ! cmp -s "$FIELD_SRC" "$FIELD_DST"; then
        cp "$FIELD_DST" "${FIELD_DST}.bak_$(date +%Y%m%d_%H%M%S)"
        ok "既存の qji_field_ctl.py をバックアップしました"
    fi
    cp "$FIELD_SRC" "$FIELD_DST"
    ok "音場プリセット(qji_field_ctl.py)・wobble_v7/v8 を配置しました"
else
    warn "qji_field_ctl.py が同梱パッケージに見つかりません。音場プリセット([e]キー)と v7/v8 の揺らぎは使えません。"
fi

# yamlファイル：IR(wav)ファイルのパスをホームディレクトリ非依存の {HOME} プレースホルダーに
# 変換してから配置する（qji.py起動時に {HOME} を実ホームパスへ自動展開する仕様のため）。
# ★ v5/v6のymlはCRLF改行が混入していたため、念のためLFへ統一しておく。
for v in 1 2 3 4 5 6 7 8; do
    sed -E 's#/home/[^/"]+/camilladsp_test#{HOME}/camilladsp_test#g' \
        "$SCRIPT_DIR/spatial_final_v${v}.yml" | tr -d '\r' \
        > "$QJI_DIR/qjidsp_backup_v${v}/spatial_final.yml"
done
ok "DSP設定ファイル(v1〜v8)を配置しました"

# --- Qji本体モジュール一式（既存があればタイムスタンプ付きでバックアップしてから上書き） ---
backup_and_install() {
    local fname="$1"
    if [ ! -f "$SCRIPT_DIR/$fname" ]; then
        warn "$fname が同梱パッケージに見つかりません。スキップします。"
        return
    fi
    if [ -f "$QJI_DIR/$fname" ]; then
        local backup_name="${fname}.bak_before_dsp_$(date +%Y%m%d_%H%M%S)"
        cp "$QJI_DIR/$fname" "$QJI_DIR/$backup_name"
        ok "既存の $fname をバックアップしました: $backup_name"
    fi
    cp "$SCRIPT_DIR/$fname" "$QJI_DIR/$fname"
    ok "$fname を更新しました"
}

backup_and_install "qji.py"
backup_and_install "qji_qobuzdsp.py"
backup_and_install "qji_qobuz_browser.py"
backup_and_install "qji_soundcloud.py"
backup_and_install "qji_soundcloud_browser.py"
backup_and_install "qji_ytmusic.py"
backup_and_install "qji_ytmusic_browser.py"
backup_and_install "usb_noise_guard.py"
backup_and_install "qji_gui.py"
backup_and_install "install_usb_audio_optimize.sh"

# --- Sonia Intelligence（ジャンル適応型EQ・音響プリセット・ホール選択）---
# qji.py は「自分と同じフォルダー」の sonia_intelligence/ を読み込む。
# 個人の学習データ(~/.config/sonia/ 以下)はここでは触らない。
if [ -d "$SCRIPT_DIR/sonia_intelligence" ]; then
    if [ -d "$QJI_DIR/sonia_intelligence" ]; then
        SI_BACKUP="$QJI_DIR/sonia_intelligence.bak_$(date +%Y%m%d_%H%M%S)"
        cp -a "$QJI_DIR/sonia_intelligence" "$SI_BACKUP"
        ok "既存の sonia_intelligence をバックアップしました: $SI_BACKUP"
    fi
    mkdir -p "$QJI_DIR/sonia_intelligence"
    cp "$SCRIPT_DIR"/sonia_intelligence/*.py "$QJI_DIR/sonia_intelligence/"
    [ -f "$SCRIPT_DIR/sonia_intelligence/DESIGN.md" ] && cp "$SCRIPT_DIR/sonia_intelligence/DESIGN.md" "$QJI_DIR/sonia_intelligence/"
    ok "Sonia Intelligence を配置しました: $QJI_DIR/sonia_intelligence"
else
    warn "sonia_intelligence フォルダーが同梱パッケージに見つかりません。ジャンル適応型EQ（SI）は無効になります。"
fi

# 古いバイトコードキャッシュが残っていると変更が反映されないことがあるため削除
if [ -d "$QJI_DIR/__pycache__" ]; then
    rm -rf "$QJI_DIR/__pycache__"
    ok "古いPythonキャッシュ(__pycache__)を削除しました"
fi

# import文の安全確認（qji_qobuz→qji_qobuzdspなど、旧名で残っている場合のみ書き換え）
if grep -q "^import qji_qobuz$" "$QJI_DIR/qji.py"; then
    sed -i "s/^import qji_qobuz\$/import qji_qobuzdsp as qji_qobuz/" "$QJI_DIR/qji.py"
    ok "qji.py の import 文を qji_qobuzdsp 対応に更新しました"
fi
if grep -q "modules.get('qji_qobuz')" "$QJI_DIR/qji.py"; then
    sed -i "s/modules.get('qji_qobuz')/modules.get('qji_qobuzdsp')/g" "$QJI_DIR/qji.py"
    ok "qji.py の sys.modules 参照を qji_qobuzdsp 対応に更新しました"
fi

# ★ qji.py内のDSP関連パス（camilladsp_test配下／qjidsp_backup_vN配下）は
#   os.path.expanduser("~") をそのまま使っているため、~/qji/ 配下に統一する場合は
#   qji/ を挟み込むよう書き換える。（音場v1〜v8・wobble・watchdog全パス対応）
python3 - "$QJI_DIR" << 'PYEOF'
import sys
qji_dir = sys.argv[1]
path = f"{qji_dir}/qji.py"
with open(path, "r") as f:
    content = f.read()

before_camilladsp = content.count("{_HOME}/camilladsp_test/")
before_backup = content.count("{_HOME}/qjidsp_backup_v")

content = content.replace("{_HOME}/camilladsp_test/", "{_HOME}/qji/camilladsp_test/")
content = content.replace("{_HOME}/qjidsp_backup_v", "{_HOME}/qji/qjidsp_backup_v")

# ★ yml内部の {HOME} プレースホルダー(IRファイル/wavパス用)を実ホームパスへ
#   展開する箇所は、上とは別方式（.replace('{HOME}', _HOME)）のため
#   個別に qji/ を足す必要がある。ここを見落とすと、Convフィルターの
#   wavファイルが「No such file or directory」で読み込めなくなる。
old_yml_replace = "_yml_content.replace('{HOME}', _HOME)"
new_yml_replace = "_yml_content.replace('{HOME}', _HOME + '/qji')"
yml_replace_count = content.count(old_yml_replace)
content = content.replace(old_yml_replace, new_yml_replace)

with open(path, "w") as f:
    f.write(content)

print(f"  qji.py内のDSPパスを ~/qji/ 配下に統一しました "
      f"(camilladsp_test系: {before_camilladsp}箇所 / qjidsp_backup_v系: {before_backup}箇所 / "
      f"yml内{{HOME}}展開: {yml_replace_count}箇所)")
if yml_replace_count == 0:
    print("  ⚠ yml内の{HOME}展開箇所が見つかりませんでした。qji.pyの実装が変わっている可能性があります。")
PYEOF

# ★ cdsp_watchdog.py も同様に os.path.expanduser("~") を直接使っており、
#   ~/qji/ 配下に統一しないと監視対象のspatial_final.ymlを見失うため書き換える。
python3 - "$QJI_DIR" << 'PYEOF'
import sys
qji_dir = sys.argv[1]
path = f"{qji_dir}/camilladsp_test/cdsp_watchdog.py"
with open(path, "r") as f:
    content = f.read()
old = 'CDSP_YML = f"{HOME}/camilladsp_test/spatial_final.yml"'
new = 'CDSP_YML = f"{HOME}/qji/camilladsp_test/spatial_final.yml"'
if old in content:
    content = content.replace(old, new)
    with open(path, "w") as f:
        f.write(content)
    print("  cdsp_watchdog.py内のパスを ~/qji/ 配下に統一しました")
else:
    print("  cdsp_watchdog.py は既に想定パスのため変更なし")
PYEOF

ok "ファイル配置・パス調整完了"

# --- バージョン情報／アップデートスクリプトの配置 ---
# update_qjidsp.sh が「今インストールされているバージョン」を確認するため
# に使う。~/qji/ に一緒に置いておくことで、qjidsp_installer/ フォルダを
# 残していなくても "cd ~/qji && bash update_qjidsp.sh" でアップデート確認
# できるようにする。
if [ -f "$SCRIPT_DIR/VERSION" ]; then
    cp "$SCRIPT_DIR/VERSION" "$QJI_DIR/VERSION"
else
    echo "unknown" > "$QJI_DIR/VERSION"
fi
if [ -f "$SCRIPT_DIR/update_qjidsp.sh" ]; then
    cp "$SCRIPT_DIR/update_qjidsp.sh" "$QJI_DIR/update_qjidsp.sh"
    chmod +x "$QJI_DIR/update_qjidsp.sh"
fi

# --- Last.fm APIキー設定テンプレートの配置 ---
# APIキーは ~/.config/qji_lastfm.json に自分で作成する（インストーラーはキーを作らない・書き換えない）
if [ -f "$SCRIPT_DIR/config_examples/qji_lastfm.json.example" ]; then
    mkdir -p "$QJI_DIR/config_examples"
    cp "$SCRIPT_DIR/config_examples/qji_lastfm.json.example" "$QJI_DIR/config_examples/"
fi

# --- デスクトップへ「QjiDSPアップデート確認」アイコンを生成 ---
# Qji本体の起動アイコンと同じように、絶対パスを埋め込んだ.desktopを
# その場でユーザーのデスクトップに生成する。qjidsp_installer/フォルダに
# 同梱のファイルをそのままコピーする方式(相対パス実行)だと、ファイル
# マネージャーによってはカレントディレクトリの扱いが異なり動かない
# ことがあるため、インストール時点で判明している絶対パスを直接書き込む。
UPDATE_DESKTOP_DIR="$(xdg-user-dir DESKTOP 2>/dev/null)"
[ -z "$UPDATE_DESKTOP_DIR" ] && UPDATE_DESKTOP_DIR="$HOME/Desktop"
mkdir -p "$UPDATE_DESKTOP_DIR"

UPDATE_DESKTOP_FILE="$UPDATE_DESKTOP_DIR/QjiDSPアップデート確認.desktop"
cat > "$UPDATE_DESKTOP_FILE" <<EOF
[Desktop Entry]
Version=1.0
Type=Application
Name=QjiDSP アップデート確認
Name[ja]=QjiDSP アップデート確認
GenericName=QjiDSP Update Checker
Comment=GitHub上の最新バージョンを確認し、必要ならQjiDSPをアップデートします
Exec=bash "${QJI_DIR}/update_qjidsp.sh"
Icon=system-software-update
Terminal=true
StartupNotify=false
Categories=System;Utility;
Keywords=Qji;QjiDSP;CamillaDSP;update;アップデート;
EOF
chmod +x "$UPDATE_DESKTOP_FILE"
if command -v gio >/dev/null 2>&1; then
    gio set "$UPDATE_DESKTOP_FILE" "metadata::trusted" true >/dev/null 2>&1 || true
fi

ok "VERSIONファイル／アップデートスクリプトを配置し、デスクトップに「QjiDSPアップデート確認」アイコンを作成しました"

# -------------------------------------------------------------
# ステップ7: USB出力デジタルノイズ対策（USB-Noise-Guard）のセットアップ
# -------------------------------------------------------------
# USBオートサスペンドの無効化とリアルタイム優先度の付与にはOS側の設定
# （udevルール作成・audioグループへの権限付与）が必要で、これにはroot権限
# が要る。接続中のUSB DACを自動検出してルールを作るため、DACを接続した
# 状態で実行する必要がある。失敗してもインストール全体は継続させたいため、
# `sudo bash ...` の結果は if で受け、set -e で全体が止まらないようにする。
step "USB出力デジタルノイズ対策（USB-Noise-Guard）のセットアップ"

if [ -f "$QJI_DIR/install_usb_audio_optimize.sh" ]; then
    chmod +x "$QJI_DIR/install_usb_audio_optimize.sh"
    echo ""
    echo "USB出力のデジタルノイズ対策（USBオートサスペンド無効化＋リアルタイム優先度の付与）には"
    echo "root権限でのOS設定が1回だけ必要です（接続中のUSB DACを自動検出してudevルールを作成します）。"
    read -rp "今すぐ設定しますか？（USB DACを接続した状態で実行してください） [Y/n] " usb_answer
    case "$usb_answer" in
        [nN]*)
            warn "スキップしました。後で手動で実行する場合: sudo bash ${QJI_DIR}/install_usb_audio_optimize.sh"
            ;;
        *)
            if sudo bash "$QJI_DIR/install_usb_audio_optimize.sh"; then
                ok "USB-Noise-Guardのセットアップが完了しました（一度ログアウト→ログインすると完全に有効になります）"
            else
                warn "USB-Noise-Guardのセットアップが完了しませんでした。後で手動実行してください:"
                warn "  sudo bash ${QJI_DIR}/install_usb_audio_optimize.sh"
            fi
            ;;
    esac
else
    warn "install_usb_audio_optimize.sh が同梱パッケージに見つかりません。USB-Noise-Guardのセットアップをスキップします。"
fi

# -------------------------------------------------------------
# ステップ8: 「QjiDSP コントロール」(GUI)のデスクトップアイコン作成
# -------------------------------------------------------------
step "QjiDSP コントロール（GUI）のデスクトップアイコンを作成"

if [ -f "$QJI_DIR/qji_gui.py" ]; then
    GUI_DESKTOP_DIR="$(xdg-user-dir DESKTOP 2>/dev/null)"
    [ -z "$GUI_DESKTOP_DIR" ] && GUI_DESKTOP_DIR="$HOME/Desktop"
    mkdir -p "$GUI_DESKTOP_DIR"

    # Qji本体・アップデート確認アイコンと同じ方式で、絶対パスを埋め込んで生成する
    GUI_DESKTOP_FILE="$GUI_DESKTOP_DIR/QjiDSPコントロール.desktop"
    cat > "$GUI_DESKTOP_FILE" <<EOF
[Desktop Entry]
Version=1.0
Type=Application
Name=QjiDSP コントロール
Name[ja]=QjiDSP コントロール
Name[en]=QjiDSP Control
GenericName=QjiDSP Controller
Comment=Qji（奏在）をボタンで起動・操作します（音源選択・音場切替・フィルター・音量）
Exec=python3 "${QJI_DIR}/qji_gui.py"
Path=${QJI_DIR}
Icon=multimedia-player
Terminal=false
StartupNotify=false
Categories=AudioVideo;Audio;Player;
Keywords=Qji;QjiDSP;CamillaDSP;コントロール;リモコン;
EOF
    chmod +x "$GUI_DESKTOP_FILE"
    if command -v gio >/dev/null 2>&1; then
        gio set "$GUI_DESKTOP_FILE" "metadata::trusted" true >/dev/null 2>&1 || true
    fi
    # アプリケーションメニューにも登録（失敗しても続行）
    python3 "$QJI_DIR/qji_gui.py" --install-launcher >/dev/null 2>&1 || true
    ok "デスクトップに「QjiDSP コントロール」アイコンを作成しました"

    python3 -c "import tkinter" >/dev/null 2>&1 \
        || warn "tkinter が見つかりません。次を実行してください: sudo apt install python3-tk（Fedora系: sudo dnf install python3-tkinter）"
    python3 -c "import PIL" >/dev/null 2>&1 \
        || warn "Pillow が見つかりません（ジャケット表示に必要）。次を実行してください: pip install pillow $PIP_FLAGS"
else
    warn "qji_gui.py が見つからないため、コントロールのアイコンは作成しませんでした。"
fi

# -------------------------------------------------------------
# ステップ8: デスクトップアイコンの更新確認
# -------------------------------------------------------------
step "デスクトップアイコンの確認"

DESKTOP_DIR="$(xdg-user-dir DESKTOP 2>/dev/null)"
[ -z "$DESKTOP_DIR" ] && DESKTOP_DIR="$HOME/Desktop"

if [ -d "$DESKTOP_DIR" ] && ls "$DESKTOP_DIR"/*.desktop >/dev/null 2>&1; then
    ok "デスクトップアイコンを確認しました（Qji本体の起動先: ${QJI_DIR}/qji.py）"
else
    warn "デスクトップアイコンが見つかりません。Qji本体インストーラーで作成されたアイコンをご利用ください。"
fi

# -------------------------------------------------------------
# ステップ8: 動作確認
# -------------------------------------------------------------
step "動作確認"

for pyfile in camilladsp_test/qji_field_ctl.py camilladsp_test/wobble_v7.py camilladsp_test/wobble_v8.py qji.py qji_qobuzdsp.py qji_qobuz_browser.py qji_soundcloud.py qji_soundcloud_browser.py qji_ytmusic.py qji_ytmusic_browser.py usb_noise_guard.py qji_gui.py sonia_intelligence/profile_db.py sonia_intelligence/filter_builder.py sonia_intelligence/acoustic_spaces.py sonia_intelligence/genre_presets.py sonia_intelligence/feedback_interpreter.py; do
    if [ -f "$QJI_DIR/$pyfile" ]; then
        python3 -c "import ast; ast.parse(open('$QJI_DIR/$pyfile').read())" \
            && ok "$pyfile 構文チェックOK" \
            || warn "$pyfile の構文チェックでエラーが出ました"
    fi
done

for v in 1 2 3 4 5 6 7 8; do
    if camilladsp "$QJI_DIR/qjidsp_backup_v${v}/spatial_final.yml" --check >/dev/null 2>&1; then
        ok "spatial_final_v${v}.yml 構文チェックOK"
    else
        warn "spatial_final_v${v}.yml の構文チェックでエラーが出ました（DAC名の違いによる可能性があります。初回のDAC選択時に自動調整されます）"
    fi
done

python3 -c "import camilladsp; print('  pycamilladsp 動作確認OK')" 2>/dev/null || \
    warn "pycamilladsp のインポートに失敗しました"

# Sonia Intelligence が読み込めるか確認（qji.py と同じ方法）
if python3 - "$QJI_DIR" << 'PYEOF' 2>/dev/null
import sys, os
sys.path.insert(0, os.path.join(sys.argv[1], "sonia_intelligence"))
from profile_db import SoniaIntelligence
from filter_builder import build_filter_chain
from acoustic_spaces import get_space
PYEOF
then
    ok "Sonia Intelligence 読み込み確認OK"
else
    warn "Sonia Intelligence を読み込めませんでした（SIなしで動作します。$QJI_DIR/sonia_intelligence を確認してください）"
fi

# ★ 音場v7/v8は、Auxフェーダー（Volumeフィルター）を再生中に動かします。
#   古いCamillaDSP／pycamilladspだと、v7/v8の設定が読めない・揺らぎが動かないことがあります。
#   CamillaDSP側は、上の spatial_final_v7/v8.yml の構文チェックが通っていれば問題ありません。
#   pycamilladsp側は、フェーダー番号つきの set_volume(引数2つ) に対応しているかを確認します。
#   （判定できない場合は何も言いません）
PYCDSP_RC=0
python3 - << 'PYEOF' 2>/dev/null || PYCDSP_RC=$?
import inspect, sys
try:
    from camilladsp import CamillaClient
    c = CamillaClient("127.0.0.1", 1)
    n = len(inspect.signature(c.volume.set_volume).parameters)
    sys.exit(0 if n >= 2 else 2)
except Exception:
    sys.exit(0)
PYEOF
if [ "$PYCDSP_RC" -eq 2 ]; then
    warn "pycamilladsp が古い可能性があります（v7/v8の揺らぎ・音量連動に必要なフェーダー指定に未対応）。"
    warn "  次を実行して更新してください: pip install -U \"git+https://github.com/HEnquist/pycamilladsp.git\" $PIP_FLAGS"
fi

command -v yt-dlp >/dev/null 2>&1 && ok "yt-dlp 動作確認OK: $(yt-dlp --version)" || warn "yt-dlpが見つかりません"
command -v deno >/dev/null 2>&1 && ok "deno 動作確認OK: $(deno --version | head -n1)" || warn "denoが見つかりません（ターミナル再起動後に再確認してください）"

# -------------------------------------------------------------
# 完了
# -------------------------------------------------------------
echo ""
echo -e "${GREEN}${BOLD}============================================================${RESET}"
echo -e "${GREEN}${BOLD}  🎉 QjiDSPのインストールが完了しました！${RESET}"
echo -e "${GREEN}${BOLD}============================================================${RESET}"
echo ""
if [ ! -f "$HOME/music_mood_db.json" ]; then
    warn "音楽ライブラリー（データベース）がまだ作られていません。ラジオ・Qobuz・AirPlay・DLNA はそのまま使えます。"
    warn "ローカル音源を再生するには、Qji本体の「音楽ライブラリー構築」を実行してください。"
fi
echo "  起動方法:"
echo "    デスクトップの「QjiDSP コントロール」アイコンから、ボタンでQjiを起動・操作できます"
echo "    （従来どおり、Qji本体のアイコンやターミナル（cd ${QJI_DIR} && python3 qji.py）からも起動できます）"
echo ""
echo "  起動後、出力デバイスで「Loopback」を選択すると、"
echo "  8つの3D音響モード（v1〜v8）を選べるようになります。"
echo "    1) 濃厚ホール（静）　2) 濃厚ホール（動）"
echo "    3) 素材の味（静）　　4) 素材の味（動）"
echo "    5) 倍音モード　　　　6) 倍音モード（ヘッドホン用）"
echo "    7) 倍音ホールモード　8) 実態感ホール"
echo ""
echo "  再生中の [e] キーで「音場プリセット」を使えます（ヴァイオリンを美しく・声を前に・揺らぎ・音量連動 など）。"
echo "  音場 v7 / v8 では、揺らぎと音量連動も働きます。"
echo ""
echo "  ご使用のDAC（オーディオインターフェース）は、"
echo "  DSPモード選択後に自動検出・選択できます。"
echo ""
echo "  USB出力デジタルノイズ対策（USB-Noise-Guard）:"
echo "    再生中に u（全体ON/OFF）/ k（オートサスペンド対策のみ）/"
echo "    j（RT優先度対策のみ）/ m（状態表示）キーでその場A/B比較ができます。"
echo "    設定をスキップした場合は後から sudo bash ${QJI_DIR}/install_usb_audio_optimize.sh"
echo ""
echo "  denoのPATHは ~/.bashrc に追加済みです。"
echo "  新しいターミナルを開くか、'source ~/.bashrc' を実行すると反映されます。"
echo ""
echo "  アップデートの確認:"
echo "    デスクトップの「QjiDSPアップデート確認」アイコンをダブルクリック"
echo "    (またはターミナルから: cd ${QJI_DIR} && bash update_qjidsp.sh)"
echo -e "${GREEN}${BOLD}============================================================${RESET}"
read -rp "Enterキーで閉じます..." _
