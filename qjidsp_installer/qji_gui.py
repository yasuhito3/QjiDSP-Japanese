#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
QjiDSP コントロール — Qji(奏在)の GUI 補助アプリ

ボタンで Qji を起動し、起動後は音場(V1〜V8)・DSPバイパス・次へ/停止などを操作します。
Qji 本体(qji.py)が持つ API (Now Playing サーバーの /api/state と /cmd) を呼ぶだけのリモコンで、
音声処理には一切関わりません。このアプリを閉じても、Qji は動き続けます。

使い方:   python3 qji_gui.py
必要なもの: python3-tk と Pillow   (無ければ  sudo apt install python3-tk python3-pil )
接続情報:  ~/.qji/gui.json  (Qji が起動時に書き出します)
"""
import json
import os
import queue
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import urllib.parse

try:
    import tkinter as tk
    from tkinter import filedialog, messagebox, ttk
except ImportError:
    print("tkinter が見つかりません。次のコマンドで導入してから、もう一度実行してください:\n"
          "    sudo apt install python3-tk")
    sys.exit(1)

APP_TITLE = 'QjiDSP コントロール'
GUI_VERSION = '2.0.0'                     # QjiDSP の製品バージョン(リポジトリの VERSION と同じ値)
WINDOW_TITLE = f'{APP_TITLE} {GUI_VERSION}'
INFO_PATH = os.path.expanduser('~/.qji/gui.json')
SETTINGS_PATH = os.path.expanduser('~/.qji/gui_settings.json')
START_VENUE = 8   # 起動欄の音場の初期選択(V8に固定)。None にすると「前回の選択 → 最初の導入済みの音場」に戻る

# ---- 配色(Qjiのリモコン画面に合わせた暗いテーマ) ----
BG, PANEL, FG, SUB = '#111418', '#1b1f26', '#eceff4', '#9aa4b2'
BTN, BTN_ACTIVE, ACCENT, AMBER, RED = '#2b313b', '#3a4350', '#2a9d6a', '#d19a28', '#d9534f'

VENUE_NAMES = {
    1: '濃厚ホール(静)', 2: '濃厚ホール(動)', 3: '素材の味(静)', 4: '素材の味(動)',
    5: '倍音モード', 6: '倍音モード(HP)', 7: '倍音ホールモード', 8: '実態感ホール',
}
_WOBBLE = {1: 'wobble_v1.py', 2: 'wobble_v2.py', 3: 'wobble_v3_static.py', 4: 'wobble_v4.py',
           5: 'wobble_v5.py', 6: 'wobble_v5_harmonics_hp.py', 7: 'wobble_v7.py', 8: 'wobble_v8.py'}
VENUE_DESC = {
    1: 'フル装備EQ・落ち着いた響き', 2: 'フル装備EQ・空気の流れ',
    3: 'シンプル・実在感重視', 4: 'シンプル・和食系パンニング',
    5: 'ヴァイオリン共鳴・尺八系倍音強調', 6: '密閉型/開放型ヘッドホン向けに最適化',
    7: 'v5を基調としたホール。籠もらず聴きやすい', 8: 'v5を基調としたホール。響きが濃く、実体感が強い',
}
JACKET_PX = 150
# 「条件で選ぶ」(第2段階): (kind, 表示名)。kind は Qji の source / source_options の kind と同じ
COND_KINDS = [('tempo', 'テンポ'), ('composer', '作曲家'), ('performer', '演奏者'),
              ('conductor', '指揮者'), ('genre', 'ジャンル'), ('mood', 'ムード')]
COND_NAMES = dict(COND_KINDS, mood_group='ムード', keyword='キーワード', multi='複数条件', favorites='お気に入り', favorite_track='お気に入り', radio='ラジオ')
REASON_NAMES = {'title': 'タイトル', 'artist': 'アーティスト', 'composer': '作曲者', 'performer': '演奏者', 'conductor': '指揮者',
                'genre': 'ジャンル', 'mood': 'ムード', 'filename': 'ファイル名', 'path': 'フォルダ'}
SRCH_KINDS = [('keyword', 'キーワード'), ('multi', '複数条件'), ('favorites', 'お気に入り')]
MULTI_ROWS = [('tempo', 'テンポ'), ('composer', '作曲家'), ('performer', '演奏者'), ('conductor', '指揮者'),
              ('genre', 'ジャンル'), ('mood', 'ムード'), ('keyword', 'キーワード')]
ALLOWED_DEVICES = ['hw:0,0', 'hw:1,0', 'hw:2,0', 'hw:3,0']   # qji.py の --device が受け付ける値
BLANK_CHOICE = '（ターミナルで選ぶ）'


# ======================================================================
#  ロジック部(画面に依存しない。単体でテストできる)
# ======================================================================
def plain(s):
    """Tk が描画に失敗しうる絵文字・記号を取り除く(Tk 8.6 + カラー絵文字の既知の不具合を避ける)"""
    s = re.sub('[\U00010000-\U0010FFFF\u200d\ufe0f]', '', s or '')
    s = re.sub('[\u2600-\u27bf\u2b00-\u2bff]', '', s)
    return s.strip()


def pid_alive(pid):
    try:
        os.kill(int(pid), 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except Exception:
        return False
    return True


def _proc_cmdline(pid):
    """プロセスの起動コマンド(小文字)。Linux の /proc で調べる。調べられない環境(macOS など)では None。
    終了済みで後始末待ちのプロセス(ゾンビ)は、起動コマンドが空になる。"""
    if not os.path.isdir('/proc'):
        return None
    try:
        with open(f'/proc/{int(pid)}/cmdline', 'rb') as f:
            return f.read().replace(b'\0', b' ').decode('utf-8', 'replace').lower()
    except FileNotFoundError:
        return ''
    except Exception:
        return None


def pid_is_qji(pid):
    """その番号のプロセスが、Qji 本体に見えるか。Qji が異常終了(強制終了・端末を閉じた・停電など)すると接続情報(gui.json)が残り、
    その番号が別のプログラムに使い回されることがある。番号が生きているだけでは「Qji が動いている」とは言えない。
    Linux では、プロセスの起動コマンドに qji を含むか(このコントローラー自身 qji_gui は除く)を見る。
    調べられない環境(macOS など)では、従来どおり、生きていれば True。
    ※ 接続そのものには使わない(接続は、実際に応答するかで決まる)。「起動しているか」の最後の判断にだけ使う。"""
    if not pid_alive(pid):
        return False
    cmd = _proc_cmdline(pid)
    if cmd is None:
        return True
    return bool(cmd.strip()) and 'qji' in cmd and 'qji_gui' not in cmd


def read_info():
    """~/.qji/gui.json を読む。ファイルが無い/壊れている/書いたプロセスが既にいない(終了済みのゾンビを含む)場合は None"""
    try:
        with open(INFO_PATH, 'r', encoding='utf-8') as f:
            d = json.load(f)
        if not pid_alive(d.get('pid')):
            return None
        if _proc_cmdline(d.get('pid')) == '':
            return None                  # 終了済みで後始末待ち(ゾンビ)。もう動いていない
        return d
    except Exception:
        return None


class QjiClient:
    """Qji の API を呼ぶ(プロキシ設定は無視して、必ず 127.0.0.1 へ直接つなぐ)"""
    _opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def __init__(self, info):
        self.info = info

    def request(self, method, path, data=None, timeout=5):
        i = self.info
        url = f"http://{i.get('host', '127.0.0.1')}:{i['port']}{path}"
        headers = {}
        if i.get('require_token', True):
            headers['Cookie'] = f"{i.get('cookie_name', 'qji_np')}={i['token']}"
        body = None
        if data is not None:
            body = json.dumps(data).encode('utf-8')
            headers['Content-Type'] = 'application/json'
        req = urllib.request.Request(url, data=body, headers=headers, method=method)
        with self._opener.open(req, timeout=timeout) as r:
            return json.loads(r.read().decode('utf-8'))

    def fetch_bytes(self, path, timeout=5):
        i = self.info
        headers = {}
        if i.get('require_token', True):
            headers['Cookie'] = f"{i.get('cookie_name', 'qji_np')}={i['token']}"
        req = urllib.request.Request(f"http://{i.get('host', '127.0.0.1')}:{i['port']}{path}", headers=headers)
        with self._opener.open(req, timeout=timeout) as r:
            return r.read()


def make_jacket_png(raw, size=JACKET_PX):
    """ジャケット画像のバイト列 → 表示用のPNGバイト列。Pillow があれば縮小して変換(jpg対応)。
    Pillow が無い場合は、PNG/GIF だけそのまま返す(Tk はjpgを直接は読めない)。"""
    try:
        import io
        from PIL import Image
        im = Image.open(io.BytesIO(raw)).convert('RGB')
        im.thumbnail((size, size))
        buf = io.BytesIO()
        im.save(buf, 'PNG')
        return buf.getvalue()
    except ImportError:
        if raw[:8] == b'\x89PNG\r\n\x1a\n' or raw[:3] == b'GIF':
            return raw
    except Exception:
        pass
    return None


LAUNCHER_PATH = os.path.expanduser('~/.local/share/applications/qji-gui.desktop')


def install_launcher():
    """アプリケーションメニューに「QjiDSP コントロール」を登録する"""
    here = os.path.dirname(os.path.abspath(__file__))
    script = os.path.abspath(__file__)
    os.makedirs(os.path.dirname(LAUNCHER_PATH), exist_ok=True)
    with open(LAUNCHER_PATH, 'w', encoding='utf-8') as f:
        f.write('[Desktop Entry]\nType=Application\nName=QjiDSP コントロール\nName[en]=QjiDSP Control\n'
                'Comment=Qji(奏在)をボタンで起動・操作します\n'
                f'Exec="{sys.executable}" "{script}"\nPath={here}\nTerminal=false\n'
                'Categories=AudioVideo;Audio;Player;\nStartupNotify=false\n')
    os.chmod(LAUNCHER_PATH, 0o755)
    return LAUNCHER_PATH


def uninstall_launcher():
    try:
        os.remove(LAUNCHER_PATH)
        return True
    except OSError:
        return False


def _layout_roots():
    """音場の設定ファイル(qjidsp_backup_vN/・camilladsp_test/)がある親フォルダーの候補。
    インストーラー版は ~/qji/ の下、手動で置いた場合は ~/ の直下にあるため、両方を順に探す。"""
    h = os.path.expanduser('~')
    here = os.path.dirname(os.path.abspath(__file__))
    roots = []
    for r in (here, os.path.join(h, 'qji'), h):
        if r not in roots:
            roots.append(r)
    return roots


def venue_files(n):
    rel = [f'qjidsp_backup_v{n}/spatial_final.yml', f'camilladsp_test/{_WOBBLE[n]}']
    for r in _layout_roots():
        paths = [os.path.join(r, x) for x in rel]
        if all(os.path.exists(p) for p in paths):
            return paths
    r = os.path.expanduser('~')          # どこにも無い: 従来の場所を返す(venue_available が False になる)
    return [os.path.join(r, x) for x in rel]


def venue_available(n):
    return all(os.path.exists(p) for p in venue_files(n))


def list_alsa_cards():
    """([(hw:N,0, 名前), ...], Loopbackがあるか)  ※Loopbackは一覧に含めない"""
    cards, loop = [], False
    try:
        with open('/proc/asound/cards', 'r') as f:
            for line in f:
                m = re.match(r'^\s*(\d+)\s+\[([^\]]+)\]:\s+\S+\s+-\s+(.+)', line)
                if m:
                    if 'Loopback' in m.group(2):
                        loop = True
                    else:
                        cards.append((f'hw:{m.group(1)},0', m.group(3).strip()))
    except OSError:
        pass
    return cards, loop


def list_dacs(qji_path):
    """qji.py --list-dacs の最終行(JSON)を読む。失敗したら空リスト"""
    try:
        r = subprocess.run([sys.executable, qji_path, '--list-dacs'], capture_output=True, text=True,
                           timeout=90, cwd=os.path.dirname(os.path.abspath(qji_path)))
        for line in reversed(r.stdout.strip().splitlines()):
            if line.strip().startswith('['):
                return json.loads(line.strip())
    except Exception:
        pass
    return []


def find_qji(settings):
    here = os.path.dirname(os.path.abspath(__file__))
    home = os.path.expanduser('~')
    for p in (settings.get('qji_path'), os.path.join(here, 'qji.py'), os.path.join(home, 'qji.py'),
              os.path.join(home, 'Qji', 'qji.py'), os.path.join(home, 'qji', 'qji.py'),
              os.path.join(os.getcwd(), 'qji.py')):
        if p and os.path.isfile(p):
            return p
    return None


def build_qji_argv(qji_path, mode, venue=None, dac=None, device=None, voice=False):
    argv = [sys.executable, qji_path]
    if mode == 'dsp':
        argv += ['--dsp', str(venue)]
        if dac:
            argv += ['--dac', dac]
    elif device:
        argv += ['--device', device]
    if not voice:
        argv.append('--no-voice')
    return argv


TERMINALS = [
    ('xfce4-terminal', lambda t, a: ['xfce4-terminal', '--title', t, '-x'] + a),
    ('gnome-terminal', lambda t, a: ['gnome-terminal', '--title', t, '--'] + a),
    ('mate-terminal', lambda t, a: ['mate-terminal', '--title', t, '-x'] + a),
    ('konsole', lambda t, a: ['konsole', '-e'] + a),
    ('xterm', lambda t, a: ['xterm', '-T', t, '-e'] + a),
    ('x-terminal-emulator', lambda t, a: ['x-terminal-emulator', '-e'] + a),
]


def build_terminal_command(argv, title='Qji 奏在'):
    for name, make in TERMINALS:
        if shutil.which(name):
            return make(title, argv)
    return None


def load_settings():
    try:
        with open(SETTINGS_PATH, 'r', encoding='utf-8') as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def save_settings(d):
    try:
        os.makedirs(os.path.dirname(SETTINGS_PATH), mode=0o700, exist_ok=True)
        with open(SETTINGS_PATH, 'w', encoding='utf-8') as f:
            json.dump(d, f, ensure_ascii=False, indent=1)
    except Exception:
        pass


def _match_topmost(top, parent):
    """親ウィンドウが最前面のとき、ダイアログも最前面にする(親より後ろに隠れて、操作できなくなるのを防ぐ)"""
    try:
        if parent.winfo_toplevel().attributes('-topmost'):
            top.attributes('-topmost', True)
    except Exception:
        pass


def choose_dialog(parent, title, text, choices, width=470):
    """ボタンが複数あるダイアログ。choices = [(ラベル, 値, 強調するか), ...]。選んだ値、閉じたときは None を返す。"""
    top = tk.Toplevel(parent)
    _match_topmost(top, parent)
    top.title(title)
    top.configure(bg=PANEL)
    top.transient(parent)
    top.resizable(False, False)
    result = [None]
    tk.Label(top, text=text, bg=PANEL, fg=FG, justify='left', anchor='w', wraplength=width,
             font=('TkDefaultFont', 11)).pack(fill='x', padx=18, pady=(16, 12))
    row = tk.Frame(top, bg=PANEL)
    row.pack(fill='x', padx=14, pady=(0, 14))

    def pick(v):
        result[0] = v
        top.destroy()
    for label, value, accent in choices:
        tk.Button(row, text=label, command=lambda v=value: pick(v), bg=ACCENT if accent else BTN, fg=FG,
                  activebackground=BTN_ACTIVE, activeforeground=FG, relief='flat', bd=0, highlightthickness=0,
                  padx=12, pady=8, cursor='hand2').pack(side='left', expand=True, fill='x', padx=4)
    top.update_idletasks()
    try:
        x = parent.winfo_rootx() + max(0, (parent.winfo_width() - top.winfo_width()) // 2)
        y = parent.winfo_rooty() + max(0, (parent.winfo_height() - top.winfo_height()) // 3)
        top.geometry(f'+{x}+{y}')
    except Exception:
        pass
    try:
        top.grab_set()
    except Exception:
        pass
    parent.wait_window(top)
    return result[0]


def ask_text_dialog(parent, title, text, maxlen=30):
    """1行の文字入力ダイアログ。入力した文字列、取り消したときは None を返す。"""
    top = tk.Toplevel(parent)
    _match_topmost(top, parent)
    top.title(title)
    top.configure(bg=PANEL)
    top.transient(parent)
    top.resizable(False, False)
    result = [None]
    tk.Label(top, text=text, bg=PANEL, fg=FG, justify='left', anchor='w', wraplength=420,
             font=('TkDefaultFont', 11)).pack(fill='x', padx=18, pady=(16, 8))
    var = tk.StringVar()
    ent = tk.Entry(top, textvariable=var, bg=BTN, fg=FG, insertbackground=FG, relief='flat', bd=0,
                   highlightthickness=1, highlightbackground=BTN_ACTIVE, highlightcolor=ACCENT,
                   font=('TkDefaultFont', 12))
    ent.pack(fill='x', padx=18, pady=(0, 12), ipady=5)

    def limit(*_):
        if len(var.get()) > maxlen:
            var.set(var.get()[:maxlen])
    var.trace_add('write', limit)

    def ok(_e=None):
        result[0] = var.get().strip() or None
        top.destroy()
    row = tk.Frame(top, bg=PANEL)
    row.pack(fill='x', padx=14, pady=(0, 14))
    for label, cmd, accent in (('保存', ok, True), ('キャンセル', top.destroy, False)):
        tk.Button(row, text=label, command=cmd, bg=ACCENT if accent else BTN, fg=FG, activebackground=BTN_ACTIVE,
                  activeforeground=FG, relief='flat', bd=0, highlightthickness=0, padx=12, pady=8,
                  cursor='hand2').pack(side='left', expand=True, fill='x', padx=4)
    ent.bind('<Return>', ok)
    top.bind('<Escape>', lambda e: top.destroy())
    top.update_idletasks()
    try:
        x = parent.winfo_rootx() + max(0, (parent.winfo_width() - top.winfo_width()) // 2)
        y = parent.winfo_rooty() + max(0, (parent.winfo_height() - top.winfo_height()) // 3)
        top.geometry(f'+{x}+{y}')
    except Exception:
        pass
    ent.focus_set()
    try:
        top.grab_set()
    except Exception:
        pass
    parent.wait_window(top)
    return result[0]


def ask_station_dialog(parent, title='ラジオ局を追加'):
    """名前・URL・説明(任意)を入れるダイアログ。{'name','url','description'}、取り消したときは None を返す。"""
    top = tk.Toplevel(parent)
    _match_topmost(top, parent)
    top.title(title)
    top.configure(bg=PANEL)
    top.transient(parent)
    top.resizable(False, False)
    result = [None]
    tk.Label(top, text='インターネットラジオ(Icecast / Shoutcast など)のストリームURLを入れてください。\nhttp:// または https:// で始まるものが使えます。',
             bg=PANEL, fg=FG, justify='left', anchor='w', wraplength=440, font=('TkDefaultFont', 10)).pack(fill='x', padx=18, pady=(16, 8))
    vars_ = {}
    ents = {}
    for key, label, maxlen in (('name', '局の名前', 60), ('url', 'ストリームURL', 500), ('description', '説明(省略可)', 120)):
        tk.Label(top, text=label, bg=PANEL, fg=SUB, anchor='w', font=('TkDefaultFont', 10)).pack(fill='x', padx=18)
        v = tk.StringVar()
        vars_[key] = v
        e = tk.Entry(top, textvariable=v, bg=BTN, fg=FG, insertbackground=FG, relief='flat', bd=0, highlightthickness=1,
                     highlightbackground=BTN_ACTIVE, highlightcolor=ACCENT, font=('TkDefaultFont', 11), width=52)
        e.pack(fill='x', padx=18, pady=(0, 8), ipady=4)
        ents[key] = e
    err = tk.Label(top, text='', bg=PANEL, fg=AMBER, anchor='w', justify='left', wraplength=440, font=('TkDefaultFont', 10))
    err.pack(fill='x', padx=18)

    def ok(_e=None):
        name, url, desc = vars_['name'].get().strip(), vars_['url'].get().strip(), vars_['description'].get().strip()
        problem = radio_form_problem(name, url, desc)
        if problem:
            err.config(text=problem)
            return
        result[0] = {'name': name, 'url': url, 'description': desc}
        top.destroy()
    row = tk.Frame(top, bg=PANEL)
    row.pack(fill='x', padx=14, pady=(8, 14))
    for label, cmd, accent in (('追加', ok, True), ('キャンセル', top.destroy, False)):
        tk.Button(row, text=label, command=cmd, bg=ACCENT if accent else BTN, fg=FG, activebackground=BTN_ACTIVE,
                  activeforeground=FG, relief='flat', bd=0, highlightthickness=0, padx=12, pady=8,
                  cursor='hand2').pack(side='left', expand=True, fill='x', padx=4)
    for e in ents.values():
        e.bind('<Return>', ok)
    top.bind('<Escape>', lambda e: top.destroy())
    top.update_idletasks()
    try:
        x = parent.winfo_rootx() + max(0, (parent.winfo_width() - top.winfo_width()) // 2)
        y = parent.winfo_rooty() + max(0, (parent.winfo_height() - top.winfo_height()) // 3)
        top.geometry(f'+{x}+{y}')
    except Exception:
        pass
    ents['name'].focus_set()
    try:
        top.grab_set()
    except Exception:
        pass
    parent.wait_window(top)
    return result[0]


def radio_form_problem(name, url, desc):
    """追加フォームの入力の確認(Qji側の検査と同じ基準)。問題があれば説明文、なければ ''"""
    if not name:
        return '局の名前を入れてください。'
    if len(name) > 60:
        return '局の名前は60文字までです。'
    if len(desc) > 120:
        return '説明は120文字までです。'
    if not url:
        return 'ストリームURLを入れてください。'
    if len(url) > 500 or any(c.isspace() for c in url):
        return 'URLが正しくありません(空白を含まない500文字までのURLにしてください)。'
    try:
        u = urllib.parse.urlsplit(url)
        host, _port = u.hostname, u.port
    except ValueError:
        return 'URLが正しくありません。'
    if u.scheme.lower() not in ('http', 'https') or not host:
        return 'URLは http:// または https:// で始まるものにしてください。'
    return ''


# ======================================================================
#  画面部
# ======================================================================
class App:
    def __init__(self, root):
        self.root = root
        self.settings = load_settings()
        self.qji_path = find_qji(self.settings)
        self.q = queue.Queue()
        self.stop_ev = threading.Event()
        self.state = None
        self.connected = False
        self.cmd_busy = False
        self.dac_fetching = False   # 出力カードの候補を問い合わせている最中
        self.dac_opts = []          # 「各種操作」の出力カード候補(Qjiから取得)
        self.dac_loaded = False     # 候補を取得済みか(つながったら自動で1回取る)
        self.dac_prev_key = None    # 取り直す前に選んでいたカード
        self.dragging = False
        self.misses = 0
        self.hover = None
        self.field_keys = []
        self.filter_keys = []
        self.apf_sig = None
        self.apf_names = []
        self.pref_level = 2   # DSP音場調整を選んだときの強さ(既定は中)
        self.jacket_key = None
        self.jacket_img = None
        self.launching_until = 0.0
        self.dacs = []

        root.title(WINDOW_TITLE)
        root.configure(bg=BG)
        root.minsize(560, 0)
        # 既定で、ほかのウィンドウより手前に表示する(ヘッダーのチェックで切り替え。設定は gui_settings.json の topmost に保存)
        self.topmost_var = tk.BooleanVar(value=bool(self.settings.get('topmost', True)))
        self._apply_topmost()
        self._style()
        self._build()
        self._load_dacs_async()
        root.protocol('WM_DELETE_WINDOW', self.on_close)
        threading.Thread(target=self._poll_loop, daemon=True).start()
        self.root.after(100, self._pump)
        self.refresh_launch_options()

    # ---------- 見た目 ----------
    def _style(self):
        st = ttk.Style()
        try:
            st.theme_use('clam')
        except tk.TclError:
            pass
        st.configure('TCombobox', fieldbackground=BTN, background=BTN, foreground=FG,
                     arrowcolor=FG, bordercolor=BTN_ACTIVE, lightcolor=BTN, darkcolor=BTN)
        st.map('TCombobox', fieldbackground=[('readonly', BTN), ('disabled', PANEL)],
               foreground=[('disabled', SUB)], selectbackground=[('readonly', BTN)],
               selectforeground=[('readonly', FG)])
        st.configure('TNotebook', background=BG, borderwidth=0, bordercolor=BG, lightcolor=BG, darkcolor=BG,
                     tabmargins=(12, 4, 12, 0))
        st.configure('TNotebook.Tab', background=BTN, foreground=SUB, padding=(18, 7), borderwidth=0,
                     bordercolor=BG, lightcolor=BTN, darkcolor=BTN)
        st.map('TNotebook.Tab', background=[('selected', PANEL)], foreground=[('selected', FG)],
               lightcolor=[('selected', PANEL)], darkcolor=[('selected', PANEL)], bordercolor=[('selected', BG)])
        st.configure('Qji.Horizontal.TScale', background=ACCENT, troughcolor=BTN, bordercolor=PANEL,
                     lightcolor=ACCENT, darkcolor=ACCENT)
        st.map('Qji.Horizontal.TScale', background=[('active', '#35b87c'), ('disabled', BTN_ACTIVE)])
        self.root.option_add('*TCombobox*Listbox.background', BTN)
        self.root.option_add('*TCombobox*Listbox.foreground', FG)
        self.root.option_add('*TCombobox*Listbox.selectBackground', ACCENT)
        self.root.option_add('*Font', ('TkDefaultFont', 11))

    def _label(self, parent, text='', fg=FG, bg=PANEL, size=11, bold=False, **kw):
        return tk.Label(parent, text=text, fg=fg, bg=bg,
                        font=('TkDefaultFont', size, 'bold' if bold else 'normal'), **kw)

    def _button(self, parent, text, cmd, bg=BTN, **kw):
        kw.setdefault('pady', 8)
        return tk.Button(parent, text=text, command=cmd, bg=bg, fg=FG, activebackground=BTN_ACTIVE,
                         activeforeground=FG, disabledforeground=SUB, relief='flat', bd=0,
                         highlightthickness=0, padx=10, cursor='hand2', **kw)

    def _scroll_page(self, page):
        """ページを縦にスクロールできるようにして、中身を入れる枠を返す。
        内容が画面(モニターの高さ)に収まるときは、これまでどおり全部が見え、スクロールバーは出ない。
        収まらないときだけ、右にスクロールバーが出る(ウィンドウを大きくすれば、その分だけ広く見える)。"""
        cv = tk.Canvas(page, bg=BG, highlightthickness=0, bd=0, yscrollincrement=30, height=1)
        sb = tk.Scrollbar(page, orient='vertical', command=cv.yview, bg=BTN, troughcolor=BG, bd=0, highlightthickness=0)
        inner = tk.Frame(cv, bg=BG)
        win = cv.create_window((0, 0), window=inner, anchor='nw')
        cv.configure(yscrollcommand=sb.set)
        cv.pack(side='left', fill='both', expand=True)
        shown = [False]

        def on_inner(_e=None):
            h = inner.winfo_reqheight()
            cv.configure(scrollregion=(0, 0, 1, h))
            # 画面の高さから、見出し・タブ・状態表示・タスクバーなどの分を引いた範囲まで、ウィンドウを伸ばす
            cv.configure(height=min(h, max(280, cv.winfo_screenheight() - 330)))
            # 内容が後から伸びて、見える範囲がすでに上限のときは、見える範囲の大きさが変わらず on_cv が呼ばれない。
            # (予約が増えて説明文の行が増えたときなど)スクロールバーが出ないまま下が切れてしまうので、ここでも見直す
            cv.after_idle(update_sb)

        def update_sb():
            need = inner.winfo_reqheight() > cv.winfo_height() + 1
            if need and not shown[0]:
                sb.pack(side='right', fill='y', before=cv)
                shown[0] = True
            elif not need and shown[0]:
                sb.pack_forget()
                shown[0] = False
                cv.yview_moveto(0)

        def on_cv(e):
            cv.itemconfigure(win, width=e.width)
            update_sb()
        inner.bind('<Configure>', on_inner)
        cv.bind('<Configure>', on_cv)
        cv._qji_need_scroll = lambda: shown[0]
        page._qji_canvas = cv
        return inner

    def _bind_page_wheel(self, page):
        """スクロールできるページで、マウスホイールをページの上下スクロールに使う(中の部品の上でも)。
        一覧(Listbox)や文字入力欄は自分のスクロールを保つ。ドロップダウンは、スクロールできるときだけページを動かす
        (ホイールで選択が勝手に変わらないように)。スライダーは従来どおり。"""
        cv = getattr(page, '_qji_canvas', None)
        if cv is None:
            return

        def wheel(e):
            if not cv._qji_need_scroll():
                return None                      # 収まっているときは、何も変えない
            d = -1 if (getattr(e, 'num', 0) == 4 or getattr(e, 'delta', 0) > 0) else 1
            cv.yview_scroll(d * 2, 'units')
            return 'break'

        def walk(w):
            if isinstance(w, (tk.Listbox, tk.Text, tk.Scale, ttk.Scale)):
                return
            if isinstance(w, tk.Canvas) and w is not cv:
                return                           # ジャケット一覧など、自分でホイールを使う Canvas
            if not getattr(w, '_qji_wheel', False):
                for ev in ('<MouseWheel>', '<Button-4>', '<Button-5>'):
                    w.bind(ev, wheel, add='+')
                w._qji_wheel = True
            for c in w.winfo_children():
                walk(c)
        walk(cv)

    def _frame(self, title, parent=None):
        f = tk.LabelFrame(parent or self.root, text=f' {title} ', bg=PANEL, fg=SUB, bd=1, relief='solid',
                          highlightthickness=0, padx=12, pady=10, font=('TkDefaultFont', 10))
        f.pack(fill='x', padx=12, pady=(0, 10))
        return f

    def _build(self):
        head = tk.Frame(self.root, bg=BG)
        head.pack(fill='x', padx=12, pady=(10, 8))
        self._label(head, 'QjiDSP コントロール', bg=BG, size=15, bold=True).pack(side='left')
        self.conn_lbl = self._label(head, '', bg=BG, fg=SUB)
        self.conn_lbl.pack(side='right')
        self.topmost_chk = tk.Checkbutton(head, text='📌 最前面', variable=self.topmost_var, command=self._toggle_topmost,
                                          bg=BG, fg=SUB, selectcolor=BTN, activebackground=BG, activeforeground=FG,
                                          highlightthickness=0, bd=0, cursor='hand2', takefocus=0, font=('TkDefaultFont', 10))
        self.topmost_chk.pack(side='right', padx=(0, 14))
        # Qjiを終了する(接続中だけ表示)。終了してもこのアプリは開いたまま、「① 起動」からまた始められる
        self.quit_btn = self._button(head, '■ Qjiを終了', self.on_quit_qji, pady=2)
        self.quit_requested = False
        self.quit_ts = 0.0

        # ---- ① 起動 ----
        self.launch_frame = self._frame('① 起動')
        lf = self.launch_frame
        self.mode_var = tk.StringVar(value=self.settings.get('mode', 'dsp'))
        row = tk.Frame(lf, bg=PANEL)
        row.pack(fill='x')
        self.rb_dsp = tk.Radiobutton(row, text='DSPモード(3D音場)', variable=self.mode_var, value='dsp',
                                     command=self.refresh_launch_options, bg=PANEL, fg=FG,
                                     selectcolor=BTN, activebackground=PANEL, activeforeground=FG,
                                     highlightthickness=0)
        self.rb_dsp.pack(side='left', padx=(0, 18))
        self.rb_norm = tk.Radiobutton(row, text='DSPなし(通常出力)', variable=self.mode_var, value='normal',
                                      command=self.refresh_launch_options, bg=PANEL, fg=FG,
                                      selectcolor=BTN, activebackground=PANEL, activeforeground=FG,
                                      highlightthickness=0)
        self.rb_norm.pack(side='left')

        grid = tk.Frame(lf, bg=PANEL)
        grid.pack(fill='x', pady=(8, 2))
        grid.columnconfigure(1, weight=1)
        self._label(grid, '最初の音場').grid(row=0, column=0, sticky='w', pady=3)
        self.venue_cb = ttk.Combobox(grid, state='readonly', width=34)
        self.venue_cb.grid(row=0, column=1, sticky='ew', padx=(10, 0), pady=3)
        self._label(grid, '出力DAC').grid(row=1, column=0, sticky='w', pady=3)
        dacrow = tk.Frame(grid, bg=PANEL)
        dacrow.grid(row=1, column=1, sticky='ew', padx=(10, 0), pady=3)
        dacrow.columnconfigure(0, weight=1)
        self.dac_cb = ttk.Combobox(dacrow, state='readonly', width=34)
        self.dac_cb.grid(row=0, column=0, sticky='ew')
        self.dac_refresh = self._button(dacrow, '更新', self._load_dacs_async, pady=3)
        self.dac_refresh.grid(row=0, column=1, padx=(6, 0))
        self._label(grid, '出力デバイス').grid(row=2, column=0, sticky='w', pady=3)
        self.dev_cb = ttk.Combobox(grid, state='readonly', width=34)
        self.dev_cb.grid(row=2, column=1, sticky='ew', padx=(10, 0), pady=3)

        self.voice_var = tk.BooleanVar(value=bool(self.settings.get('voice', False)))
        self.voice_chk = tk.Checkbutton(lf, text='音声認識を使う(起動時にターミナルで確認されます)',
                                        variable=self.voice_var, bg=PANEL, fg=FG, selectcolor=BTN,
                                        activebackground=PANEL, activeforeground=FG, highlightthickness=0)
        self.voice_chk.pack(anchor='w', pady=(4, 2))

        self.warn_lbl = self._label(lf, '', fg=AMBER, size=10, wraplength=520, justify='left')
        self.warn_lbl.pack(anchor='w')

        prow = tk.Frame(lf, bg=PANEL)
        prow.pack(fill='x', pady=(4, 6))
        self.path_lbl = self._label(prow, '', fg=SUB, size=9, anchor='w')
        self.path_lbl.pack(side='left', fill='x', expand=True)
        self.path_btn = self._button(prow, '場所を選ぶ…', self.choose_qji, pady=2)
        self.path_btn.pack(side='right')

        self.launch_btn = self._button(lf, '▶  Qji を起動', self.on_launch, bg=ACCENT)
        self.launch_btn.pack(fill='x')

        # ---- ② 操作 ----
        self.nb = ttk.Notebook(self.root)   # 接続したときだけ表示する(6つのタブ)
        self._pg = []
        for _t in ('音源', 'ジャケット選曲', 'ラジオ', '各種操作', 'DSP音場調整', '保存と記憶'):
            _p = tk.Frame(self.nb, bg=BG)
            self.nb.add(_p, text=_t)
            self._pg.append(_p)
        # 内容が画面に収まらないとき(小さい画面)に、下のボタンまでスクロールで届くよう、各タブをスクロールできるページにする。
        # 収まるときは、これまでどおり全部が見えて、スクロールバーは出ない
        self._build_sources(self._scroll_page(self._pg[0]))
        self._build_jacket(self._scroll_page(self._pg[1]))
        self._build_radio(self._scroll_page(self._pg[2]))
        self.ctl_frame = self._frame('各種操作', self._scroll_page(self._pg[3]))   # 項目が多いので、画面に収まらないときはスクロールできる
        cf = self.ctl_frame
        top = tk.Frame(cf, bg=PANEL)
        top.pack(fill='x', pady=(0, 8))
        jf = tk.Frame(top, width=JACKET_PX, height=JACKET_PX, bg=BTN)
        jf.pack_propagate(False)
        jf.pack(side='left')
        self.jacket_lbl = tk.Label(jf, text='♪', fg=SUB, bg=BTN, font=('TkDefaultFont', 28))
        self.jacket_lbl.pack(fill='both', expand=True)
        info = tk.Frame(top, bg=PANEL)
        info.pack(side='left', fill='both', expand=True, padx=(14, 0))
        self.title_lbl = self._label(info, '—', size=14, bold=True, anchor='w', justify='left', wraplength=340)
        self.title_lbl.pack(fill='x', anchor='n')
        self.sub_lbl = self._label(info, '', fg=SUB, anchor='w', justify='left', wraplength=340)
        self.sub_lbl.pack(fill='x', anchor='n', pady=(4, 0))
        self.album_lbl = self._label(info, '', fg=SUB, size=10, anchor='w', justify='left', wraplength=340)
        self.album_lbl.pack(fill='x', anchor='n', pady=(4, 0))

        # 出力カード(端末の [X]「DSP出力デバイスの再認識」と同じ働き): DACをつなぎ直したあとに掴み直す
        self._label(cf, '出力カード(DAC)', fg=SUB, size=10).pack(anchor='w')
        orow = tk.Frame(cf, bg=PANEL)
        orow.pack(fill='x', pady=(2, 2))
        orow.columnconfigure(0, weight=1)
        self.dac_sel = ttk.Combobox(orow, state='disabled', width=34)
        self.dac_sel.grid(row=0, column=0, sticky='ew', padx=(3, 0))
        self.dac_list_btn = self._button(orow, '更新', self._dac_fetch, pady=3)
        self.dac_list_btn.grid(row=0, column=1, padx=(6, 3))
        self.dac_btn = self._button(cf, '🔄  出力カードを再設定(選んだカードでDSPを再起動)', self.on_dac, pady=6)
        self.dac_btn.pack(fill='x', padx=3, pady=(2, 2))
        self.dac_lbl = self._label(cf, '—', size=10, anchor='w', justify='left', wraplength=520)
        self.dac_lbl.pack(fill='x', padx=3)
        self.dac_note = self._label(cf, '', fg=SUB, size=9, anchor='w', justify='left', wraplength=520)
        self.dac_note.pack(fill='x', padx=3, pady=(0, 8))

        self._label(cf, '音場', fg=SUB, size=10).pack(anchor='w')
        vg = tk.Frame(cf, bg=PANEL)
        vg.pack(fill='x', pady=(2, 4))
        self.venue_btns = {}
        for n in range(1, 9):
            b = self._button(vg, f'V{n}\n{VENUE_NAMES[n]}', lambda n=n: self.on_venue(n), width=12)
            b.grid(row=(n - 1) // 4, column=(n - 1) % 4, sticky='nsew', padx=3, pady=3)
            b.bind('<Enter>', lambda e, n=n: self._set_hover(n))
            b.bind('<Leave>', lambda e: self._set_hover(None))
            self.venue_btns[n] = b
        for c in range(4):
            vg.columnconfigure(c, weight=1, uniform='v')
        self.desc_lbl = self._label(cf, '', fg=SUB, size=10, anchor='w', justify='left', wraplength=520)
        self.desc_lbl.pack(fill='x', padx=3, pady=(0, 6))
        self.bypass_btn = self._button(cf, 'DSPバイパス(素通し)', self.on_bypass)
        self.bypass_btn.pack(fill='x', padx=3, pady=(0, 8))

        self._label(cf, 'フィルター', fg=SUB, size=10).pack(anchor='w')
        self.filter_cb = ttk.Combobox(cf, state='disabled', height=12)
        self.filter_cb.pack(fill='x', padx=3, pady=(2, 2))
        self.filter_cb.bind('<<ComboboxSelected>>', self.on_filter)
        self.filter_note = self._label(cf, '', fg=SUB, size=9, anchor='w', justify='left', wraplength=520)
        self.filter_note.pack(fill='x', padx=3, pady=(0, 8))

        self.vol_head = self._label(cf, '音量の応急調整(減衰)', fg=SUB, size=10, anchor='w')
        self.vol_head.pack(fill='x')
        vrow = tk.Frame(cf, bg=PANEL)
        vrow.pack(fill='x')
        self.vol_var = tk.DoubleVar(value=0.0)
        self.vol_scale = tk.Scale(vrow, from_=-30.0, to=0.0, resolution=0.5, orient='horizontal',
                                  variable=self.vol_var, showvalue=False, bg=PANEL, fg=FG, troughcolor=BTN,
                                  highlightthickness=0, bd=0, activebackground=ACCENT,
                                  command=self._on_vol_move)
        self.vol_scale.pack(side='left', fill='x', expand=True)
        self.vol_scale.bind('<ButtonPress-1>', lambda e: setattr(self, 'dragging', True))
        self.vol_scale.bind('<ButtonRelease-1>', self._on_vol_release)
        self.vol_lbl = self._label(vrow, '0.0 dB', width=8, anchor='e')
        self.vol_lbl.pack(side='right')
        self.vol_note = self._label(cf, '', fg=SUB, size=9, anchor='w', justify='left', wraplength=520)
        self.vol_note.pack(fill='x', pady=(0, 8))

        trow = tk.Frame(cf, bg=PANEL)
        trow.pack(fill='x')
        self.next_btn = self._button(trow, '⏭  次の曲へ', lambda: self.send_cmd('next'))
        self.next_btn.pack(side='left', fill='x', expand=True, padx=(0, 4))
        self.stop_btn = self._button(trow, '■  停止', lambda: self.send_cmd('stop'))
        self.stop_btn.pack(side='left', fill='x', expand=True, padx=(4, 0))
        # AirPlay・DLNA の受信中は「次の曲へ」「停止」を押せなくする(押すと受信が途切れる/終わるため)。その説明(受信中だけ出す)
        self.recv_note = self._label(cf, 'AirPlay・DLNA の受信中は、曲の操作(次の曲・停止)を、送る側の機器(iPhone・Mac・BubbleUPnP など)で行います。\n'
                                         '受信を止めるときは、「音源」タブの「再生を止めてメニューに戻る」を押してください。',
                                     fg=SUB, size=9, anchor='w', justify='left', wraplength=520)
        self._recv_note_shown = False
        self.folder_btn = self._button(cf, '📁  いまの曲のフォルダーを再生(終わったら元の再生に戻る)', self.on_folder_mode)
        self.folder_btn.pack(fill='x', pady=(6, 0))
        # ジャケット再表示(端末の [i] キーと同じ): 画像をEsc/qで消したあと、ここから出し直す
        self.cover_btn = self._button(cf, '🖼  ジャケットを表示(Esc か q で消せます)', lambda: self.send_cmd('jacket_show'))
        self.cover_btn.pack(fill='x', pady=(6, 0), before=self.folder_btn)
        # Qobuz画面のときだけ出す部品(普段は隠す): 前の曲へ / ブラウザー画面を開く / Qobuzを終了してメニューへ
        self.prev_btn = self._button(trow, '⏮  前の曲へ', lambda: self.send_cmd('prev'))
        self.qobuz_row = tk.Frame(cf, bg=PANEL)
        self.qobuz_browser_btn = self._button(self.qobuz_row, '🌐  Qobuzのブラウザー画面を開く', lambda: self.send_cmd('qobuz_browser'))
        self.qobuz_browser_btn.pack(side='left', fill='x', expand=True, padx=(0, 4))
        self.qobuz_leave_btn = self._button(self.qobuz_row, 'Qobuzを終了してメニューへ', self.on_to_menu)
        self.qobuz_leave_btn.pack(side='left', fill='x', expand=True, padx=(4, 0))
        self.qobuz_note = self._label(cf, '', fg=SUB, size=9, anchor='w', justify='left', wraplength=520)
        self._qobuz_shown = False
        self._make_gapless(cf, 'ctl')
        self._bind_page_wheel(self._pg[3])      # マウスホイールで、このページを上下にスクロール

        # ---- ③ DSP音場調整([e]) ----
        self.field_frame = self._frame('DSP音場調整([e])', self._scroll_page(self._pg[4]))
        ff = self.field_frame
        self.field_head = self._label(ff, '', size=11, bold=True, anchor='w', justify='left', wraplength=520)
        self.field_head.pack(fill='x')
        frow = tk.Frame(ff, bg=PANEL)
        frow.pack(fill='x', pady=(8, 2))
        frow.columnconfigure(1, weight=1)
        self._label(frow, 'プリセット').grid(row=0, column=0, sticky='w')
        self.field_cb = ttk.Combobox(frow, state='readonly', height=14)
        self.field_cb.grid(row=0, column=1, sticky='ew', padx=(10, 0))
        self.field_cb.bind('<<ComboboxSelected>>', self.on_field_scene)
        lrow = tk.Frame(ff, bg=PANEL)
        lrow.pack(fill='x', pady=(6, 2))
        self._label(lrow, '強さ').pack(side='left')
        self.level_var = tk.IntVar(value=2)
        self.level_rbs = []
        for v, nm in ((1, '弱'), (2, '中'), (3, '強')):
            rb = tk.Radiobutton(lrow, text=nm, variable=self.level_var, value=v, command=self.on_field_level,
                                bg=PANEL, fg=FG, selectcolor=BTN, activebackground=PANEL,
                                activeforeground=FG, disabledforeground=SUB, highlightthickness=0)
            rb.pack(side='left', padx=(12, 0))
            self.level_rbs.append(rb)
        crow = tk.Frame(ff, bg=PANEL)
        crow.pack(fill='x', pady=(2, 4))
        self.flutter_var, self.loud_var, self.sioff_var = tk.BooleanVar(), tk.BooleanVar(), tk.BooleanVar()
        self.field_chks = []
        for var, text, key in ((self.flutter_var, '揺らぎ', 'flutter'), (self.loud_var, '音量連動', 'loud'),
                               (self.sioff_var, 'SIのEQなし', 'si_off')):
            c = tk.Checkbutton(crow, text=text, variable=var, command=lambda k=key, v=var: self.send_field(**{k: bool(v.get())}),
                               bg=PANEL, fg=FG, selectcolor=BTN, activebackground=PANEL, activeforeground=FG,
                               disabledforeground=SUB, highlightthickness=0)
            c.pack(side='left', padx=(0, 16))
            self.field_chks.append((key, c))
        self.field_reset_btn = self._button(crow, '既定に戻す', lambda: self.send_field(_reset=True), pady=3)
        self.field_reset_btn.pack(side='right')
        self.field_note = self._label(ff, '', fg=SUB, size=9, anchor='w', justify='left', wraplength=520)
        self.field_note.pack(fill='x')

        # ---- ④ 保存と記憶 ----
        self.save_frame = self._frame('保存と記憶', self._scroll_page(self._pg[5]))
        sf = self.save_frame
        self._label(sf, '音源プロファイル([s])', size=11, bold=True, anchor='w').pack(fill='x')
        prow = tk.Frame(sf, bg=PANEL)
        prow.pack(fill='x', pady=(2, 10))
        self._label(prow, 'フィルター・入力ゲイン・出力ゲイン・SI など、いまの全設定を\nこの曲/アルバムに保存します。', fg=SUB,
                    size=10, anchor='w', justify='left').pack(side='left', fill='x', expand=True)
        self.profile_btn = self._button(prow, '保存…', self.on_profile_save, pady=6)
        self.profile_btn.pack(side='right')
        self._label(sf, 'DSP音場調整([e]→[m])の記憶', size=11, bold=True, anchor='w').pack(fill='x')
        self.mem_lbl = self._label(sf, '', fg=SUB, size=10, anchor='w', justify='left', wraplength=520)
        self.mem_lbl.pack(fill='x', pady=(2, 6))
        mg = tk.Frame(sf, bg=PANEL)
        mg.pack(fill='x')
        self.mem_btns = {}
        for i, (op, text) in enumerate((('save_track', 'この曲に記憶'), ('save_album', 'アルバムに記憶'),
                                        ('forget_track', 'この曲の記憶を消す'),
                                        ('forget_album', 'アルバムの記憶を消す'))):
            b = self._button(mg, text, lambda op=op: self.on_field_memory(op), pady=6)
            b.grid(row=i // 2, column=i % 2, sticky='nsew', padx=3, pady=3)
            self.mem_btns[op] = b
        mg.columnconfigure(0, weight=1, uniform='m')
        mg.columnconfigure(1, weight=1, uniform='m')
        # AirPlay 音場メモリー([m]) — 名前を付けた音場設定の保存/呼び出し/削除
        self._label(sf, 'AirPlay 音場メモリー([m])', size=11, bold=True, anchor='w').pack(fill='x', pady=(12, 0))
        self.apf_cur = self._label(sf, '', fg=SUB, size=10, anchor='w', justify='left', wraplength=520)
        self.apf_cur.pack(fill='x', pady=(2, 4))
        lbf = tk.Frame(sf, bg=PANEL)
        lbf.pack(fill='x')
        self.apf_list = tk.Listbox(lbf, height=5, bg=BTN, fg=FG, selectbackground=ACCENT, selectforeground=FG,
                                   activestyle='none', highlightthickness=0, bd=0, exportselection=False,
                                   font=('TkDefaultFont', 10))
        sb = tk.Scrollbar(lbf, command=self.apf_list.yview, bg=BTN, troughcolor=PANEL, bd=0, highlightthickness=0)
        self.apf_list.config(yscrollcommand=sb.set)
        self.apf_list.pack(side='left', fill='x', expand=True)
        sb.pack(side='right', fill='y')
        self.apf_list.bind('<<ListboxSelect>>', lambda e: self._apply_airplay((self.state or {}).get('airplay')))
        self.apf_list.bind('<Double-Button-1>', lambda e: self.root.after(50, self.on_apf_recall))
        arow = tk.Frame(sf, bg=PANEL)
        arow.pack(fill='x', pady=(6, 0))
        self.apf_btns = {}
        for key, text, cmd in (('save', 'いまの設定を保存…', self.on_apf_save), ('recall', '呼び出す', self.on_apf_recall),
                               ('delete', '削除', self.on_apf_delete)):
            b = self._button(arow, text, cmd, pady=6)
            b.pack(side='left', expand=True, fill='x', padx=3)
            self.apf_btns[key] = b
        self.apf_note = self._label(sf, '', fg=SUB, size=9, anchor='w', justify='left', wraplength=520)
        self.apf_note.pack(fill='x', pady=(4, 0))
        self.save_note = self._label(sf, '', fg=SUB, size=9, anchor='w', justify='left', wraplength=520)
        self.save_note.pack(fill='x', pady=(4, 0))

        self.status_lbl = self._label(self.root, '', bg=BG, fg=SUB, size=10, anchor='w', justify='left',
                                      wraplength=540)
        self.status_lbl.pack(fill='x', padx=14, pady=(0, 10))
        for _i in (0, 1, 2, 4, 5):             # ほかのタブも、ホイールでページをスクロール(すべての部品を作り終えてから)
            self._bind_page_wheel(self._pg[_i])
        self.apply_state(None)

    # ---------- 起動まわり ----------
    def _load_dacs_async(self):
        if not self.qji_path:
            return
        self.dac_refresh.config(state='disabled')
        self.dac_cb.config(values=['読み込み中…'])
        self.dac_cb.set('読み込み中…')

        def work():
            self.q.put(('dacs', list_dacs(self.qji_path)))
        threading.Thread(target=work, daemon=True).start()

    def _fill_dacs(self, dacs):
        self.dacs = dacs
        vals = [BLANK_CHOICE] + [f"{d['device']}   {plain(d['name'])}" for d in dacs]
        self.dac_cb.config(values=vals)
        want = self.settings.get('dac')
        idx = 0
        devs = [d['device'] for d in dacs]
        if want in devs:
            idx = devs.index(want) + 1
        elif 'plughw:2,0' in devs:
            idx = devs.index('plughw:2,0') + 1
        elif devs:
            idx = 1
        self.dac_cb.current(idx)
        self.dac_refresh.config(state='normal' if not self.connected else 'disabled')

    def refresh_launch_options(self):
        """起動設定の部品の入り/切りと、注意書き"""
        cards, loop = list_alsa_cards()
        # 音場
        vals = [f'V{n}  {VENUE_NAMES[n]}' + ('' if venue_available(n) else '   (未導入)') for n in range(1, 9)]
        cur = self.venue_cb.current()
        self.venue_cb.config(values=vals)
        if cur < 0:
            saved = int(self.settings.get('venue', 0) or 0)
            avail = [n for n in range(1, 9) if venue_available(n)]
            if START_VENUE in avail:          # V8に固定(前回V1で起動していても、まっさらな環境でも、同じ初期選択になる)
                pick = START_VENUE
            else:                             # V8が未導入の環境だけ、前回の選択 → 最初の導入済み
                pick = saved if saved in avail else (avail[0] if avail else 1)
            cur = pick - 1
        self.venue_cb.current(cur)
        # 通常出力のデバイス
        devs = [(h, n) for h, n in cards if h in ALLOWED_DEVICES]
        self._dev_values = [h for h, _ in devs]
        self.dev_cb.config(values=[BLANK_CHOICE] + [f'{h}   {n}' for h, n in devs])
        if self.dev_cb.current() < 0:
            want = self.settings.get('device')
            self.dev_cb.current(self._dev_values.index(want) + 1 if want in self._dev_values else 0)

        dsp = self.mode_var.get() == 'dsp'
        locked = self.connected
        self.venue_cb.config(state='disabled' if (locked or not dsp) else 'readonly')
        self.dac_cb.config(state='disabled' if (locked or not dsp) else 'readonly')
        self.dev_cb.config(state='disabled' if (locked or dsp) else 'readonly')
        for w in (self.rb_dsp, self.rb_norm, self.voice_chk, self.path_btn):
            w.config(state='disabled' if locked else 'normal')
        self.dac_refresh.config(state='disabled' if (locked or not dsp or not self.qji_path) else 'normal')

        warn = []
        if dsp and not loop:
            warn.append('ALSA Loopback が見つかりません。DSPモードを使うには、Loopback の設定が必要です。')
        if not self.qji_path:
            warn.append('qji.py が見つかりません。「場所を選ぶ…」で指定してください。')
        if not build_terminal_command(['true']):
            warn.append('ターミナルが見つかりません(xfce4-terminal / gnome-terminal / konsole / xterm など)。')
        self.warn_lbl.config(text='\n'.join(warn))
        self.path_lbl.config(text=f'qji.py: {self.qji_path}' if self.qji_path else 'qji.py: (未指定)')
        self.launch_btn.config(state='disabled' if (locked or not self.qji_path) else 'normal')

    def on_quit_qji(self):
        if not self.connected:
            return
        if not messagebox.askokcancel(APP_TITLE, 'Qji(ターミナル側)を終了します。再生も止まります。\n\n'
                                                 'このコントロールアプリは開いたままです。もう一度使うときは、\n'
                                                 '「① 起動」の「▶ Qji を起動」を押してください。\n\nQjiを終了しますか?'):
            return
        self.quit_requested = True
        self.quit_ts = time.time()
        self.send_cmd('quit')

    def _apply_topmost(self):
        """ウィンドウを最前面にする/戻す。ウィンドウマネージャーが対応していない環境では、何も起きない(エラーにしない)"""
        try:
            self.root.attributes('-topmost', bool(self.topmost_var.get()))
        except Exception:
            pass

    def _toggle_topmost(self):
        self._apply_topmost()
        self.settings['topmost'] = bool(self.topmost_var.get())
        save_settings(self.settings)
        self.set_status('常に最前面にしました。' if self.topmost_var.get() else '最前面をやめました(ほかのウィンドウの後ろに回れます)。')

    def choose_qji(self):
        p = filedialog.askopenfilename(title='qji.py を選んでください', filetypes=[('Python', '*.py')])
        if p:
            self.qji_path = p
            self.settings['qji_path'] = p
            save_settings(self.settings)
            self.refresh_launch_options()
            self._load_dacs_async()

    def on_launch(self):
        if self.connected:
            messagebox.showinfo(APP_TITLE, 'Qji はすでに起動しています。')
            return
        info = read_info()
        if info:
            # 接続情報が残っていて、その番号のプロセスが生きている。本当に Qji が応答するかを確かめる(残っているだけなら、起動してよい)
            try:
                QjiClient(info).request('GET', '/api/state', timeout=2)
                alive = True
            except Exception:
                alive = False
            if alive:
                messagebox.showinfo(APP_TITLE, 'Qji はすでに起動しています。\n(つながるまで、数秒かかることがあります)')
                return
            if not pid_is_qji(info.get('pid')):
                pass      # 応答がなく、その番号は Qji ではない別のプログラム: 接続情報が残っていただけ。そのまま起動する
            elif time.time() < self.launching_until or time.time() - float(info.get('started') or 0) < 90:
                messagebox.showinfo(APP_TITLE, 'Qji は起動中です。ターミナルの表示が進むまで、お待ちください。')
                return
            elif not messagebox.askyesno(APP_TITLE, f"Qji らしいプロセス(PID {info.get('pid')})が残っていますが、応答がありません。\n"
                                                    'ターミナルに Qji が表示されていれば、[q] などで終了してください。\n\n'
                                                    'それでも、新しく起動しますか?(残っているプロセスは終了させません)'):
                return
        mode = self.mode_var.get()
        venue = self.venue_cb.current() + 1
        dac = None
        di = self.dac_cb.current()
        if mode == 'dsp':
            if not venue_available(venue):
                messagebox.showwarning(APP_TITLE, f'V{venue} は必要なファイルが見つからないため、起動できません。\n'
                                                  'QjiDSPインストーラーで導入するか、別の音場を選んでください。')
                return
            if 1 <= di <= len(self.dacs):
                dac = self.dacs[di - 1]['device']
        device = None
        vi = self.dev_cb.current()
        if mode != 'dsp' and 1 <= vi <= len(self._dev_values):
            device = self._dev_values[vi - 1]
        argv = build_qji_argv(self.qji_path, mode, venue, dac, device, self.voice_var.get())
        cmd = build_terminal_command(argv)
        if not cmd:
            messagebox.showerror(APP_TITLE, 'ターミナルが見つかりません。\nxfce4-terminal などを導入してください。')
            return
        child_env = None
        if not os.path.exists(os.path.expanduser('~/music_mood_db.json')):
            # 音楽ライブラリー未作成: ローカル音源は使えないが、ラジオ・Qobuz・AirPlay・DLNAなどは使える
            if not messagebox.askyesno(APP_TITLE,
                    '音楽ライブラリー(データベース)がまだ作られていません。\n\n'
                    'ローカル音源の再生には、Qji本体の「音楽ライブラリー構築」が必要です。\n'
                    'ラジオ・Qobuz・AirPlay・DLNA などは、このままお使いいただけます。\n\n'
                    'このまま Qji を起動しますか？'):
                return
            child_env = dict(os.environ, QJI_NO_LIBRARY_OK='1')
        try:
            subprocess.Popen(cmd, cwd=os.path.dirname(os.path.abspath(self.qji_path)), start_new_session=True, env=child_env)
        except Exception as e:
            messagebox.showerror(APP_TITLE, f'起動できませんでした:\n{e}')
            return
        self.settings.update(mode=mode, venue=venue, dac=dac, device=device, voice=self.voice_var.get(),
                             qji_path=self.qji_path)
        save_settings(self.settings)
        self.launching_until = time.time() + 180
        self.set_status('Qji を起動しています。ターミナルの表示が進むまでお待ちください…')

    # ---------- 表示の補助 ----------
    def _set_hover(self, n):
        self.hover = n
        self._update_desc()

    def _update_desc(self):
        n = self.hover
        if n is None:
            v = (self.state or {}).get('venue')
            if v == '0':
                self.desc_lbl.config(text='現在: DSPバイパス — DSPを通さない素通しの音です。')
                return
            n = int(v) if v and v.isdigit() else None
            if n is None or n not in VENUE_NAMES:
                self.desc_lbl.config(text='')
                return
            self.desc_lbl.config(text=f'現在: V{n} {VENUE_NAMES[n]} — {VENUE_DESC[n]}')
        else:
            self.desc_lbl.config(text=f'V{n} {VENUE_NAMES[n]} — {VENUE_DESC[n]}')

    def _load_jacket_async(self, info, recheck=False):
        def fetch():
            png = None
            for _ in range(3):   # 書き込み途中などで失敗したときは、少し待って取り直す
                try:
                    png = make_jacket_png(QjiClient(info).fetch_bytes('/jacket'))
                    if png:
                        break
                except Exception:
                    pass
                time.sleep(1.2)
            return png

        def work():
            self.q.put(('jacket', fetch()))
            if recheck:   # 古いqji.py向け: 画像の更新が遅れた場合に備えて、もう一度確認する
                time.sleep(2.5)
                self.q.put(('jacket', fetch()))
        threading.Thread(target=work, daemon=True).start()

    def _show_jacket(self, png):
        img = None
        if png:
            try:
                img = tk.PhotoImage(data=png)
                big = max(img.width(), img.height())
                if big > JACKET_PX:   # Pillow が無い場合の保険(PNG/GIFを整数倍で縮小)
                    k = -(-big // JACKET_PX)
                    img = img.subsample(k, k)
            except Exception:
                img = None
        self.jacket_img = img   # 参照を保持しないと画像が消える
        if img:
            self.jacket_lbl.config(image=img, text='')
        else:
            self.jacket_lbl.config(image='', text='♪')

    # ---------- DSP音場調整([e]) ----------
    def _apply_field(self, fd):
        """状態(または操作の応答)に含まれる field の内容を、③の欄に反映する"""
        widgets = [self.field_cb, self.field_reset_btn] + self.level_rbs + [c for _, c in self.field_chks]
        if not fd or not fd.get('available'):
            self.field_head.config(text='DSP音場調整は使えません(qji_field_ctl.py が見つかりません)')
            self.field_note.config(text='')
            for w in widgets:
                w.config(state='disabled')
            return
        keys = [x['key'] for x in fd['scenes']]
        if keys != self.field_keys:
            self.field_keys = keys
            self.field_cb.config(values=['（なし）'] + [plain(x['label']) for x in fd['scenes']])
        scene = fd.get('scene')
        want = 0 if not scene else (keys.index(scene) + 1 if scene in keys else 0)
        if self.field_cb.current() != want:
            self.field_cb.current(want)
        self.field_head.config(text=f"現在: {fd.get('label', '')}"
                               + (f"   [{fd['source_label']}]" if fd.get('source_label') else ''))
        if scene:
            self.level_var.set(fd.get('level', 2))
        else:
            self.level_var.set(self.pref_level)
        self.field_cb.config(state='readonly')
        self.field_reset_btn.config(state='normal')
        for rb in self.level_rbs:
            rb.config(state='normal' if scene else 'disabled')
        link = bool(fd.get('wobble_link'))
        for key, c in self.field_chks:
            c.config(state='normal' if (link or key == 'si_off') else 'disabled')
        self.flutter_var.set(bool(fd.get('flutter')))
        self.loud_var.set(bool(fd.get('loud')))
        self.sioff_var.set(bool(fd.get('si_off')))
        notes = []
        if not fd.get('wobble_effective'):
            notes.append('揺らぎ・音量連動は、V7/V8 のときだけ効きます。')
        if (self.state or {}).get('venue') == '7' and scene:
            notes.append('V7 では、楽器・声楽のプリセットは EQ 中心です(響きは足しません)。')
        notes.append('楽器・声楽の EQ 分は、次の曲から反映されます。')
        self.field_note.config(text='\n'.join(notes))

    def on_field_scene(self, _e=None):
        i = self.field_cb.current()
        if i <= 0 or i > len(self.field_keys):
            self.send_field(scene=None)
        else:
            self.send_field(scene=self.field_keys[i - 1], level=self.pref_level)

    def on_field_level(self):
        self.pref_level = int(self.level_var.get())
        self.send_field(level=self.pref_level)

    def send_field(self, **kw):
        info = read_info()
        if not info:
            self.set_status('Qji に接続できません。')
            return
        action = 'field_reset' if kw.pop('_reset', False) else 'field_set'

        def work():
            try:
                r = QjiClient(info).request('POST', '/cmd', dict(action=action, **kw), timeout=10)
                self.q.put(('field_done', r))
            except Exception as e:
                self.q.put(('field_err', str(e)))
        threading.Thread(target=work, daemon=True).start()

    def _field_message(self, r):
        res = r.get('result')
        if res == 'ok':
            m = f"DSP音場調整: {(r.get('field') or {}).get('label', '')}"
            return m + ('    ※EQ分は次の曲から反映されます。' if r.get('eq_pending') else '')
        if res == 'noop':
            return 'すでにその状態です。'
        return {'field_unavailable': 'DSP音場調整は使えません(qji_field_ctl.py が見つかりません)。',
                'not_supported': 'この構成では使えない項目です。',
                'invalid_scene': '不明なプリセットです。', 'invalid_level': '強さが範囲外です。',
                'invalid_value': '値が正しくありません。'}.get(r.get('error'), f"DSP音場調整の変更に失敗しました: {r.get('error')}")

    # ---------- フィルター([c]) ----------
    def _apply_filter(self, fd):
        if not fd:
            self.filter_cb.config(state='disabled')
            self.filter_note.config(text='')
            return
        keys = [x['key'] for x in fd['presets']]
        if keys != self.filter_keys:
            self.filter_keys = keys
            self.filter_cb.config(values=[plain(x['label']) for x in fd['presets']])
        if fd.get('preset') in keys:
            want = keys.index(fd['preset'])
            if self.filter_cb.current() != want:
                self.filter_cb.current(want)
        else:
            self.filter_cb.set(plain(fd.get('label', '')))
        can = bool(fd.get('can_change'))
        self.filter_cb.config(state='readonly' if can else 'disabled')
        self.filter_note.config(text=(
            '変更すると、AirPlay の接続を保ったまま再起動します(音が一瞬途切れます)。' if fd.get('mode') == 'airplay' else
            '変更すると、ラジオを接続し直して反映します(再接続に十数秒かかります)。' if fd.get('mode') == 'radio' else
            '変更すると、曲を頭から再生し直します。Qobuzでは手動選択になり、以後はアルバムごとの自動判定が止まります。' if fd.get('mode') == 'qobuz' else
            '変更すると、曲を頭から再生し直します。') if can else
            'Qobuzは曲の再生中だけ変更できます。' if fd.get('mode') == 'qobuz' else
            'ローカル曲・AirPlay・ラジオ・Qobuzの再生中だけ変更できます(DLNAなどは Qji の [c] キーで)。')

    def on_filter(self, _e=None):
        i = self.filter_cb.current()
        if not (0 <= i < len(self.filter_keys)):
            return
        label = self.filter_cb.get()
        key = self.filter_keys[i]
        _fmode = (self.state or {}).get('filter', {}).get('mode')
        if _fmode in ('airplay', 'radio', 'qobuz'):
            _why = ('AirPlay の接続を保ったまま再起動するため、音が一瞬途切れます。' if _fmode == 'airplay' else
                    'ラジオを接続し直して反映するため、再接続のあいだ(十数秒)音が止まります。' if _fmode == 'radio' else
                    'いまの曲を頭から再生し直します(Qobuzの曲は、アルバムへの記憶はできません)。\n'
                    'フィルターは手動選択になり、以後はアルバムごとの自動判定が止まります。')
            if not messagebox.askokcancel(APP_TITLE, f'フィルターを「{label}」に変更します。\n{_why}\nよろしいですか?'):
                self._apply_filter((self.state or {}).get('filter'))
                return
            info = read_info()
            if not info:
                self.set_status('Qji に接続できません。')
                return

            def work_ap():
                try:
                    r = QjiClient(info).request('POST', '/cmd', {'action': 'filter_preset', 'preset': key}, timeout=15)
                    self.q.put(('filter_done', r))
                except Exception as e:
                    self.q.put(('filter_err', str(e)))
            threading.Thread(target=work_ap, daemon=True).start()
            return
        sticky = key in ((self.state or {}).get('filter', {}).get('sticky') or
                         ('bypass', 'calm', 'deep', 'spatial', 'vinyl_emotion', 'radio'))
        if sticky:
            msg = (f'フィルターを「{label}」に変更し、曲を頭から再生し直します。\n'
                   'このフィルターは、次に変更するまで保たれます。\n\n'
                   'このアルバムにも記憶しますか?\n'
                   '  はい: 記憶する    いいえ: 記憶しない    キャンセル: 変更しない')
        else:
            msg = (f'フィルターを「{label}」に変更し、曲を頭から再生し直します。\n\n'
                   'このアルバムに記憶しますか?\n'
                   '  はい: 記憶する(以後も保たれます)\n'
                   '  いいえ: 記憶しない(再生し直しや次の曲で、自動判定により元に戻ることがあります)\n'
                   '  キャンセル: 変更しない')
        ans = messagebox.askyesnocancel(APP_TITLE, msg)
        if ans is None:
            self._apply_filter((self.state or {}).get('filter'))   # 取り消し: 表示を実際の状態に戻す
            return
        info = read_info()
        if not info:
            self.set_status('Qji に接続できません。')
            return
        remember = bool(ans)

        def work():
            try:
                r = QjiClient(info).request('POST', '/cmd', {'action': 'filter_preset', 'preset': key,
                                                             'remember': remember}, timeout=15)
                self.q.put(('filter_done', r))
            except Exception as e:
                self.q.put(('filter_err', str(e)))
        threading.Thread(target=work, daemon=True).start()

    def _filter_message(self, r):
        res = r.get('result')
        if res == 'ok':
            m = f"フィルター: {plain((r.get('filter') or {}).get('label', ''))}"
            m += ('(AirPlay の接続を保ったまま再起動します)' if r.get('mode') == 'airplay' else
                  '(ラジオを接続し直して反映します。十数秒かかります)' if r.get('mode') == 'radio' else
                  '(曲を頭から再生し直します)' if r.get('replayed', True) else '')
            if r.get('remember_error'):
                m += {'no_album': '    ※記憶できませんでした(アルバム情報がありません)。',
                      'no_db': '    ※記憶できませんでした(music_mood_db.json が見つかりません)。',
                      'not_found': '    ※記憶できませんでした(DBに該当曲がありません)。'}.get(
                          r['remember_error'], f"    ※記憶に失敗しました: {r['remember_error']}")
            elif 'remembered' in r:
                m += f"    このアルバムの{r['remembered']}曲に記憶しました。"
            return m
        if res == 'noop':
            return 'すでにそのフィルターです。'
        return {'not_local_playback': 'ローカル曲・AirPlay・ラジオ・Qobuz(再生中)だけ変更できます。',
                'invalid_preset': '不明なフィルターです。'}.get(r.get('error'), f"フィルターの変更に失敗しました: {r.get('error')}")

    # ---------- 保存と記憶([s]・[m]) ----------
    def _apply_save(self, st):
        st = st or {}
        _f = st.get('filter') or {}
        local = (_f.get('mode') == 'local') if 'mode' in _f else bool(_f.get('can_change'))   # [s]保存はローカル再生のみ
        self.profile_btn.config(state='normal' if local else 'disabled')
        fd = st.get('field') or {}
        mem = fd.get('memory')
        if mem is None:
            for b in self.mem_btns.values():
                b.config(state='disabled')
            self.mem_lbl.config(text='')
            self.save_note.config(text='DSP音場調整の記憶は、新しい qji_field_ctl.py に差し替えると使えます。'
                                  if fd.get('available') else 'qji_field_ctl.py が見つかりません。')
            return
        can = bool(mem.get('can_save'))
        if can:
            self.mem_lbl.config(text=f"記憶:  この曲 {'あり' if mem.get('track') else 'なし'}   /   "
                                     f"アルバム「{plain(mem.get('album_name', ''))}」 {'あり' if mem.get('album') else 'なし'}")
        else:
            self.mem_lbl.config(text='')
        self.mem_btns['save_track'].config(state='normal' if can else 'disabled')
        self.mem_btns['save_album'].config(state='normal' if can else 'disabled')
        self.mem_btns['forget_track'].config(state='normal' if (can and mem.get('track')) else 'disabled')
        self.mem_btns['forget_album'].config(state='normal' if (can and mem.get('album')) else 'disabled')
        self.save_note.config(text='' if (can or local) else '再生中のローカル曲があるときだけ使えます。')

    # ---------- AirPlay 音場メモリー([m]) ----------
    def _apply_airplay(self, ap):
        ap = ap or {}
        active = bool(ap.get('active'))
        presets = ap.get('presets') or []
        sig = tuple((p.get('name'), p.get('summary', '')) for p in presets)
        if sig != self.apf_sig:   # 一覧が変わったときだけ作り直す(選択は名前で引き継ぐ)
            keep = self._apf_selected_name()
            self.apf_sig = sig
            self.apf_names = [p.get('name') for p in presets]
            self.apf_list.delete(0, 'end')
            for p in presets:
                self.apf_list.insert('end', f"{p.get('name')}    {plain(p.get('summary', ''))}")
            if keep in self.apf_names:
                self.apf_list.selection_set(self.apf_names.index(keep))
        self.apf_cur.config(text=f"いまの設定:  {plain(ap.get('current', ''))}" if active else '')
        has_sel = self._apf_selected_name() is not None
        self.apf_btns['save'].config(state='normal' if active else 'disabled')
        self.apf_btns['recall'].config(state='normal' if (active and has_sel) else 'disabled')
        self.apf_btns['delete'].config(state='normal' if (active and has_sel) else 'disabled')
        if not active:
            note = 'AirPlay 受信中だけ使えます。'
        elif not presets:
            note = 'まだ保存された設定はありません。「いまの設定を保存…」で、名前を付けて保存できます。'
        elif not has_sel:
            note = '一覧から名前を選ぶと、「呼び出す」「削除」が使えます(ダブルクリックで呼び出し)。'
        else:
            note = '呼び出すと、AirPlay の接続を保ったまま再起動します(音が一瞬途切れます)。'
        self.apf_note.config(text=note)

    def _apf_selected_name(self):
        sel = self.apf_list.curselection()
        if sel and sel[0] < len(self.apf_names):
            return self.apf_names[sel[0]]
        return None

    def on_apf_save(self):
        name = ask_text_dialog(self.root, '名前を付けて保存',
                               'いまの音場設定に名前を付けて保存します(最大30文字)。\n例: jazz、クラシック', 30)
        if name:
            self.post_cmd('airplay_preset', {'action': 'airplay_preset', 'op': 'save', 'name': name})

    def on_apf_recall(self):
        n = self._apf_selected_name()
        if n and messagebox.askokcancel(APP_TITLE, f'「{n}」を呼び出します。\nAirPlay の接続を保ったまま再起動するため、'
                                                   '音が一瞬途切れます。\nよろしいですか?'):
            self.post_cmd('airplay_preset', {'action': 'airplay_preset', 'op': 'recall', 'name': n}, timeout=30)

    def on_apf_delete(self):
        n = self._apf_selected_name()
        if n and messagebox.askokcancel(APP_TITLE, f'「{n}」を削除します。よろしいですか?'):
            self.post_cmd('airplay_preset', {'action': 'airplay_preset', 'op': 'delete', 'name': n})

    def post_cmd(self, kind, payload, timeout=15):
        info = read_info()
        if not info:
            self.set_status('Qji に接続できません。')
            return

        def work():
            try:
                self.q.put(('gen', kind, QjiClient(info).request('POST', '/cmd', payload, timeout=timeout)))
            except Exception as e:
                self.q.put(('gen_err', kind, str(e)))
        threading.Thread(target=work, daemon=True).start()

    def on_profile_save(self):
        self.set_status('保存する内容を確認しています…')
        self.post_cmd('profile_preview', {'action': 'profile_preview'})

    def on_field_memory(self, op):
        if op.startswith('forget'):
            what = 'この曲' if op == 'forget_track' else 'このアルバム全体'
            if not messagebox.askokcancel(APP_TITLE, f'{what}のDSP音場調整の記憶を消します。\n'
                                                      '(次回からは自動ルール/既定に戻ります)\nよろしいですか?'):
                return
        self.post_cmd('field_memory', {'action': 'field_memory', 'op': op})

    def _on_gen(self, kind, r):
        res = r.get('result')
        err = r.get('error')
        errs = {'not_local_playback': 'ローカル再生中の曲があるときだけ使えます。',
                'no_file_path': '曲のファイルが特定できません。', 'invalid_unit': '保存単位が正しくありません。',
                'not_found': 'DB(music_mood_db.json)に該当する曲が見つかりません。',
                'failed': '保存に失敗しました。Qji のターミナルの表示を確認してください。',
                'field_memory_unavailable': 'qji_field_ctl.py が古いか見つかりません。新しい版に差し替えてください。',
                'invalid_op': '操作が正しくありません。'}
        if kind == 'dac_list':
            self.dac_fetching = False
            self._on_dac_list(r)          # 先に候補を入れて取得済みにする(refresh_buttons が取り直しを始めないように)
            self.refresh_buttons()
            return
        if kind == 'profile_preview':
            if res != 'ok':
                self.set_status(errs.get(err, f'エラー: {err}'))
                return
            sug = r.get('suggested')
            text = ('音源プロファイルを保存します\n\n'
                    f"曲:  {r.get('title', '')}\nアルバム:  {r.get('album') or '---'}\n\n"
                    + '\n'.join('  ' + plain(x) for x in r.get('lines', []))
                    + '\n\n保存単位を選んでください(★ = 曲名・ジャンルからの推奨)')
            unit = choose_dialog(self.root, APP_TITLE, text,
                                 [('この曲のみ' + (' ★' if sug == 'track' else ''), 'track', sug == 'track'),
                                  ('アルバム全体' + (' ★' if sug == 'album' else ''), 'album', sug == 'album'),
                                  ('キャンセル', None, False)])
            if unit is None:
                self.set_status('保存をやめました。')
                return
            self.post_cmd('profile_save', {'action': 'profile_save', 'unit': unit}, timeout=30)
        elif kind == 'profile_save':
            if res == 'ok':
                if r.get('unit') == 'album':
                    self.set_status(f"アルバム「{plain(r.get('target', ''))}」の{r.get('saved')}曲にプロファイルを保存しました。"
                                    '次回の再生時から自動的に適用されます。')
                else:
                    self.set_status(f"「{plain(r.get('target', ''))}」にプロファイルを保存しました。次回の再生時から自動的に適用されます。")
            else:
                self.set_status(errs.get(err, f'保存に失敗しました: {err}'))
        elif kind == 'airplay_preset':
            if r.get('airplay') and self.state is not None:
                self.state['airplay'] = r['airplay']
                self._apply_airplay(r['airplay'])
            if res == 'exists':   # 同名あり: 上書きの確認
                nm = r.get('name', '')
                if messagebox.askokcancel(APP_TITLE, f'「{nm}」はすでに保存されています。上書きしますか?'):
                    self.post_cmd('airplay_preset', {'action': 'airplay_preset', 'op': 'save', 'name': nm,
                                                     'overwrite': True})
                else:
                    self.set_status('保存をやめました。')
            elif res == 'ok':
                nm, sm = r.get('name', ''), plain(r.get('summary', ''))
                self.set_status({'save': f'「{nm}」に保存しました: {sm}', 'delete': f'「{nm}」を削除しました。',
                                 'recall': f'「{nm}」を呼び出しました: {sm}  AirPlay を維持して再起動します。'}.get(r.get('op'), 'OK'))
            elif res == 'busy':
                self.set_status('音場の切替中です。少し待ってから、もう一度操作してください。')
            else:
                self.set_status({'not_airplay': 'AirPlay 受信中だけ使えます。', 'not_found': 'その名前の設定が見つかりません。',
                                 'invalid_name': '名前が正しくありません。', 'save_failed': '保存に失敗しました。',
                                 'invalid_op': '操作が正しくありません。'}.get(err, f'エラー: {err}'))
        elif kind in ('radio_list', 'radio_add', 'radio_remove'):
            self._on_radio(kind, r)
        elif kind == 'field_memory':
            if r.get('field') and self.state is not None:
                self.state['field'] = r['field']
                self._apply_save(self.state)
            if res in ('ok', 'noop'):
                self.set_status(plain(r.get('message', '')) or 'すでにその状態です。')
            else:
                self.set_status(errs.get(err, f'記憶に失敗しました: {err}'))

    # ---------- 操作 ----------
    def on_venue(self, n):
        self.send_cmd('dsp_venue', value=str(n))

    def on_bypass(self):
        self.send_cmd('dsp_bypass')

    def _dac_fetch(self):
        """出力カードの候補を取り直す(「更新」・つながったとき・再設定のあと)"""
        if self.dac_fetching or not self.connected:
            return
        # 取り直したあとも、いま選んでいるカードを保てるように、先に覚えておく(「読み込み中…」に差し替えると選択が消えるため)
        self.dac_prev_key = None
        if self.dac_opts and 0 <= self.dac_sel.current() < len(self.dac_opts):
            self.dac_prev_key = self.dac_opts[self.dac_sel.current()].get('key')
        self.dac_fetching = True
        self.dac_sel.config(values=['読み込み中…'], state='disabled')
        self.dac_sel.set('読み込み中…')
        self.refresh_buttons()
        self.post_cmd('dac_list', {'action': 'dac_list'}, timeout=20)

    def _on_dac_list(self, r):
        self.dac_loaded = True       # 失敗しても自動では取り直さない(「更新」で取り直す)
        res, err = r.get('result'), r.get('error')
        prev = self.dac_prev_key
        opts = [o for o in (r.get('options') or []) if isinstance(o, dict) and o.get('key')] if res == 'ok' else []
        self.dac_opts = opts
        if res != 'ok':
            self.dac_sel.config(values=[])
            self.dac_sel.set('')
            self.set_status({'dsp_not_active': 'DSPモードで起動していないため、出力カードは変更できません。',
                             'scan_failed': '出力カードの候補を調べられませんでした。Qji のターミナルの表示を確認してください。'
                             }.get(err, f'出力カードの候補を取得できませんでした: {err or res}'))
            return
        vals = [f"{o.get('device', '')}   {plain(str(o.get('name', '')))}" + ('   ◀ 現在' if o.get('current') else '') for o in opts]
        self.dac_sel.config(values=vals)
        if not opts:
            self.dac_sel.set('')
            self.set_status('出力先の候補が見つかりません。DACの接続を確認して、「更新」を押してください。')
            return
        keys = [o['key'] for o in opts]
        idx = keys.index(prev) if prev in keys else next((i for i, o in enumerate(opts) if o.get('current')), 0)
        self.dac_sel.current(idx)

    def on_dac(self):
        """出力カードの再設定(端末の [X] 相当): ドロップダウンで選んだカードでDSPを再起動する"""
        if self.cmd_busy or self.dac_fetching:
            return
        i = self.dac_sel.current()
        if not (0 <= i < len(self.dac_opts)):
            self.set_status('出力カードを選んでください(候補がないときは「更新」)。')
            return
        self.send_cmd('dac_set', key=self.dac_opts[i]['key'])

    def _refresh_dac(self, st, free):
        """各種操作タブの「出力カード」: 現在の出力先・候補・ボタンの有効/無効"""
        sup = 'output' in st                 # 古い qji.py(state に output が無い)では使えない
        dsp = bool(st.get('dsp_active'))
        out = st.get('output')
        usable = self.connected and sup and dsp
        if not self.connected:
            self.dac_loaded = False
            self.dac_opts = []
            if not self.dac_fetching:
                self.dac_sel.config(values=[])
                self.dac_sel.set('')
        if out and usable:
            txt = f"現在: {plain(str(out.get('name') or ''))}  ({out.get('device', '')})"
        elif usable:
            txt = '現在: (不明)'
        else:
            txt = '—'
        self.dac_lbl.config(text=txt)
        can = usable and free and not self.dac_fetching
        self.dac_list_btn.config(state='normal' if can else 'disabled')
        self.dac_sel.config(state='readonly' if (can and self.dac_opts) else 'disabled')
        self.dac_btn.config(state='normal' if (can and self.dac_opts) else 'disabled')
        if self.connected and not sup:
            self.dac_note.config(text='この Qji は、出力カードの再設定にまだ対応していません。qji.py を更新してください。', fg=AMBER)
        elif self.connected and not dsp:
            self.dac_note.config(text='DSPモードで起動していないため、出力カードは変更できません。', fg=SUB)
        else:
            self.dac_note.config(text='DACを後からつなぎ直したときは、「更新」で一覧を取り直し、カードを選んでボタンを押すと掴み直します(端末の [X] と同じ働き)。', fg=SUB)
        if can and not self.dac_loaded:
            self._dac_fetch()

    def _on_vol_move(self, v):
        self.vol_lbl.config(text=f'{float(v):.1f} dB')

    def _on_vol_release(self, _e):
        self.dragging = False
        self.send_cmd('set_volume', value=float(self.vol_var.get()))

    def send_cmd(self, action, **kw):
        if self.cmd_busy:
            return
        info = read_info()
        if not info:
            self.set_status('Qji に接続できません。')
            return
        self.cmd_busy = True
        self.refresh_buttons()
        if action in ('dsp_venue', 'dsp_bypass'):
            self.set_status('音場を切り替えています…(数秒かかります)')
        elif action == 'dac_set':
            self.set_status('出力カードを再設定しています…(CamillaDSPを再起動します。数秒かかります)')
        elif action == 'source':
            self.set_status('音源を始めています…')
        elif action == 'to_menu':
            self.set_status('再生を止めてメニューに戻っています…')

        def work():
            try:
                r = QjiClient(info).request('POST', '/cmd', dict(action=action, **kw), timeout=45)
                self.q.put(('cmd_done', action, kw, r))
            except Exception as e:
                self.q.put(('cmd_err', action, str(e)))
        threading.Thread(target=work, daemon=True).start()

    def _cmd_message(self, action, kw, r):
        res = r.get('result')
        if action == 'gapless':
            on = bool(r.get('gapless'))
            if res == 'ok' and r.get('qobuz'):
                return f"Qobuzのギャップレス再生を{'オン' if on else 'オフ'}にしました。次の曲の切れ目から効きます。"
            if res == 'ok':
                return (f"ギャップレス再生を{'オン' if on else 'オフ'}にしました。次に始めるアルバムの再生から効きます"
                        + ('(いま鳴っている再生は変わりません)。' if r.get('next_album_only') else '。'))
            if res == 'noop':
                return f"ギャップレス再生は、すでに{'オン' if on else 'オフ'}です。"
            return f"エラー: {r.get('error') or res}"
        if action == 'dac_set':
            out = r.get('output') or {}
            if res == 'ok':
                return (f"出力カードを「{plain(str(out.get('name') or ''))}」({out.get('device', '')})に再設定し、DSPを再起動しました。")
            if res == 'busy':
                return '別の切替が進行中です。少し待ってから、もう一度お試しください。'
            if res == 'failed':
                return {'write_failed': '出力先の設定を書き換えられませんでした。DSPはそのまま動いています。',
                        'restored': 'そのカードではDSPを起動できなかったため、元の出力先に戻しました。カードの接続を確認してください。',
                        'dsp_down': 'DSPを起動できず、停止しています。出力カードの接続を確認して、もう一度お試しください(直らないときは Qji を再起動してください)。'
                        }.get(r.get('error'), '出力カードの再設定に失敗しました。Qji のターミナルの表示を確認してください。')
            return {'dsp_not_active': 'DSPモードで起動していないため、出力カードは変更できません。',
                    'not_found': 'そのカードが見つかりません。接続を確認して、「更新」で一覧を取り直してから、選び直してください。',
                    'invalid_value': 'カードの指定が正しくありません。'}.get(r.get('error'), f"エラー: {r.get('error') or res}")
        if action in ('dsp_venue', 'dsp_bypass'):
            name = plain(r.get('venue_label', ''))
            if res == 'ok':
                return f'音場を「{name}」にしました。' if not r.get('bypass') else 'DSPバイパス(素通し)にしました。'
            if res == 'noop':
                return 'すでにその状態です。'
            if res == 'busy':
                return '別の切替が進行中です。少し待ってから、もう一度押してください。'
            if res == 'failed':
                return '切替に失敗しました。Qji のターミナルの表示を確認してください。'
            if res == 'error':
                return {'dsp_not_active': 'DSPモードで起動していないため、音場は切り替えられません。'}.get(
                    r.get('error'), f"エラー: {r.get('error')}")
        if action == 'source' and kw.get('kind') == 'radio' and res in ('ok', 'noop'):
            _lb = f"ラジオ「{plain(str(r.get('value_label') or ''))}」"
            if res == 'noop':
                return f'{_lb}は、すでに再生中です。'
            if r.get('switched'):
                return f'{_lb}に切り替えます(接続に十数秒かかります)。'
            return (f'再生を止めて、{_lb}を始めます(接続に十数秒かかります)。' if r.get('was_playing')
                    else f'{_lb}を始めます(接続に十数秒かかります)。')
        if action == 'source' and kw.get('kind') == 'qobuz' and res in ('ok', 'noop'):
            if res == 'noop':
                return 'すでにQobuz画面です。ブラウザー画面は、各種操作タブの「ブラウザー画面を開く」で開き直せます。'
            return ('再生を止めて、Qobuzを始めます。' if r.get('was_playing') else 'Qobuzを始めます。') + \
                   'ブラウザーが開きます(初回やトークン期限切れのときは、Qji のターミナルで案内に従ってください)。'
        if action == 'source' and kw.get('kind') in ('airplay', 'dlna') and res in ('ok', 'noop'):
            _nm = 'AirPlay' if kw.get('kind') == 'airplay' else 'DLNA/UPnP'
            if res == 'noop':
                return f'すでに{_nm}の受信中です。止めるときは「再生を止めてメニューに戻る」を押してください。'
            _how = ('iPhone / Mac の AirPlay の出力先で「Qji」を選んで再生してください。' if kw.get('kind') == 'airplay' else
                    'BubbleUPnP などのアプリで、再生先に「Qji」を選んで再生してください。')
            return (f'いまの再生を止めて、{_nm}の受信を始めます。' if r.get('was_playing') else f'{_nm}の受信を始めます。') + \
                   f'数秒で待機になります。{_how}(受信名は、名前を変えていなければ「Qji」です)'
        if action == 'quit':
            if res in ('ok', 'noop'):
                return 'Qji を終了しています…(DSPを止めてから閉じます)'
            self.quit_requested = False
            return {'busy': 'Qji はいま別の画面を操作中のため、終了できません。ターミナルでその画面を終えてから、もう一度お試しください。',
                    'timeout': '再生は止めましたが、メイン画面に戻らないため終了できません。ターミナルで操作してください。'}.get(res, f"終了できませんでした: {r.get('error') or res}")
        if action == 'jacket_show':
            return ('ジャケット画像を表示しました。消すときは Esc か q(画像の上で)。' if res == 'ok' else
                    {'no_cover': ('まだカバーアートが届いていません。曲の再生が始まると届きます(送る側の機器に画像がない曲では出ません)。'
                                  if (self.state or {}).get('menu', {}).get('receiver') else
                                  '表示できるジャケット画像がありません(曲の再生中だけ使えます)。'),
                     'no_feh': 'feh が見つからないため、画像を表示できません。'}.get(r.get('error'), f"ジャケットを表示できませんでした: {r.get('error') or res}"))
        if action == 'prev':
            return '前の曲へ戻しました。' if res == 'ok' else ('再生中ではありません。' if res == 'noop' else f"前の曲へ: {r.get('error') or res}")
        if action == 'qobuz_browser':
            return 'Qobuzのブラウザー画面を開き直しました。' if res == 'ok' else \
                   {'not_qobuz': 'Qobuz画面ではありません。', 'no_browser': 'ブラウザー画面(qji_qobuz_browser.py)が使えません。'}.get(r.get('error'), 'ブラウザーを開けませんでした。')
        if action == 'next' and res == 'noop':
            return 'ラジオに「次の曲」はありません。'
        if action in ('source', 'to_menu'):
            if res == 'ok':
                if action == 'to_menu':
                    return 'メニューに戻りました。'
                lb = {x.get('kind'): plain(x.get('label') or '') for x in ((r.get('menu') or {}).get('sources') or [])}.get(kw.get('kind'), '音源')
                if kw.get('kind') == 'album':
                    _lb = f"アルバム「{plain(str(r.get('value_label') or ''))}」({r.get('count', '?')}曲)"
                    return f'再生を止めて、{_lb}を始めます。' if r.get('was_playing') else f'{_lb}を始めます。'
                if r.get('value_label'):     # 条件つきの音源: 「作曲家「ベートーヴェン」(83曲)」のように示す
                    lb = f"{COND_NAMES.get(kw.get('kind'), lb)}「{plain(str(r['value_label']))}」({r.get('count', '?')}曲)"
                    return f'再生を止めて、{lb}を始めます。' if r.get('was_playing') else f'{lb}を始めます。'
                return f'再生を止めて、「{lb}」を始めます。' if r.get('was_playing') else f'「{lb}」を始めます。'
            if res == 'noop':
                return 'すでにメニューです。'
            if res == 'busy':
                return ('Qji はいまメニュー以外の画面です(設定メニューなど)。'
                        'ターミナルで操作を終えて、メイン画面に戻ってからお試しください。')
            if res == 'timeout':
                return '再生は止めましたが、メニューに戻りませんでした。Qji のターミナルの表示を確認してください。'
            if r.get('error') == 'no_tracks':
                if kw.get('kind') in ('favorites', 'favorite_track'):
                    return '再生できるお気に入りがありません(ファイルが見つからないものは除きます。いまの再生には影響していません)。'
                return '条件に合う曲が見つかりませんでした(いまの再生には影響していません)。'
            if r.get('error') == 'invalid_value':
                if kw.get('kind') == 'album':
                    return 'そのアルバムは再生できません(音楽データベースにないフォルダー、または開始曲が範囲外です)。'
                if kw.get('kind') == 'radio':
                    return 'その局は一覧にありません。ラジオタブの「更新」で一覧を読み直してください。'
                return '条件の値が正しくありません。'
            if r.get('error') == 'search_failed':
                return '検索に失敗しました。Qji のターミナルの表示を確認してください。'
            return f"エラー: {r.get('error') or res}"
        if action == 'folder_mode':
            if res == 'ok':
                return f"フォルダー「{plain(str(r.get('folder') or ''))}」({r.get('count', '?')}曲)を再生します。終わったら、元の再生の中断した曲から続きます。"
            if res == 'noop':
                return 'すでにフォルダーを再生中です(終わったら、元の再生に戻ります)。'
            if r.get('error') == 'not_playing' or res == 'busy':
                return '再生中ではありません。'
            return {'no_track': 'いま再生中の曲が分かりません。', 'no_tracks': 'そのフォルダーに再生できる曲がありません。'}.get(r.get('error'), f"エラー: {r.get('error') or res}")
        if action in ('queue_add', 'queue_remove', 'queue_move', 'queue_clear', 'queue_play_now'):
            if res == 'ok':
                if action == 'queue_add':
                    n = r.get('added', 0)
                    if r.get('started'):      # 古い Qji(メニュー待ちで追加するとすぐ再生した版)用
                        return 'アルバムを始めました。' + (f'残り {n - 1} 件を予約しました。' if n > 1 else '')
                    if r.get('waiting'):
                        return f'{n} 件を予約に追加しました。「▶ 予約を再生」で、先頭から始めます。'
                    if r.get('manual'):
                        return f'{n} 件を予約に追加しました。いまの再生は終わらないので、「予約を再生」で始めてください。'
                    return f'{n} 件を予約に追加しました。いまのアルバムが終わると、順に再生します。'
                if action == 'queue_play_now':
                    return '予約を始めました。'
                return '予約を更新しました。'
            return {'queue_unavailable': '端末のジャケット選択([J]/[N])の画面では予約できません。「再生を止めてメニューに戻る」を押すか、GUIから始めたアルバムで予約してください。',
                    'queue_full': '予約がいっぱいです(100件まで)。', 'empty_queue': '予約が空です。',
                    'invalid_value': 'その予約は追加・変更できません(アルバムが見つからない、または開始曲が範囲外です)。',
                    'no_tracks': 'そのアルバムに再生できる曲がありません。',
                    'not_at_menu': 'いまはQjiが別の画面です。ターミナルで操作を終えて、メイン画面に戻ってからお試しください。'}.get(
                r.get('error'), f"エラー: {r.get('error') or res}")
        if action == 'next':
            return '次の曲へ進めました。' if res == 'ok' else f'次の曲へ: {res}'
        if action == 'stop':
            return '停止しました。' if res == 'ok' else f'停止: {res}'
        if action == 'set_volume':
            return f"応急の減衰量を {r.get('gain_db', 0):.1f} dB にしました。" if res == 'ok' else f'音量: {res}'
        return str(res)

    # ---------- 状態の反映 ----------
    def set_status(self, text):
        self.status_lbl.config(text=text)

    def _make_gapless(self, parent, tag):
        """ギャップレス再生のチェックボックスと説明。各種操作タブとジャケット選曲タブで同じ変数(gapless_var)を共有する"""
        if not hasattr(self, 'gapless_var'):
            self.gapless_var = tk.BooleanVar(value=False)
            self.gapless_widgets = []
        chk = tk.Checkbutton(parent, text='🔗  ギャップレス再生(アルバム再生で、曲間を切らずにつなぐ)', variable=self.gapless_var,
                             command=self.on_gapless, bg=PANEL, fg=FG, selectcolor=BTN, activebackground=PANEL,
                             activeforeground=FG, disabledforeground=SUB, highlightthickness=0, anchor='w', justify='left')
        chk.pack(fill='x', pady=(10, 0))
        note = self._label(parent, '', fg=SUB, size=9, anchor='w', justify='left', wraplength=520)
        note.pack(fill='x')
        self.gapless_widgets.append((chk, note))

    def on_gapless(self):
        self.send_cmd('gapless', value=bool(self.gapless_var.get()))

    def _gapless_refresh(self):
        if not hasattr(self, 'gapless_var'):
            return
        st = self.state or {}
        sup = 'gapless' in st            # 古い qji.py には、この項目が無い
        ok = self.connected and sup and not self.cmd_busy
        if sup and not self.cmd_busy:
            self.gapless_var.set(bool(st.get('gapless')))
        if self.connected and not sup:
            txt = 'この Qji は、ギャップレスの切り替えにまだ対応していません。qji.py を更新してください。'
        elif (st.get('qobuz') or {}).get('active'):
            txt = 'Qobuz再生中は、Qobuz側の設定です。次の曲の切れ目から切り替わります。'
        else:
            txt = ('ジャケット選曲・予約など、アルバム(フォルダー)の再生で効きます。次に始めるアルバムから切り替わります'
                   '(ランダム再生などは、もともと1曲ずつです)。')
        for chk, note in self.gapless_widgets:
            chk.config(state='normal' if ok else 'disabled')
            note.config(text=txt, fg=AMBER if (self.connected and not sup) else SUB)

    def refresh_buttons(self):
        st = self.state or {}
        dsp = bool(st.get('dsp_active'))
        free = self.connected and not self.cmd_busy and not st.get('switching')
        cur = st.get('venue')
        for n, b in self.venue_btns.items():
            on = str(n) == cur
            b.config(state='normal' if (free and dsp) else 'disabled',
                     bg=ACCENT if on else BTN, activebackground=ACCENT if on else BTN_ACTIVE)
        self._refresh_dac(st, free)
        byp = bool(st.get('bypass'))
        self.bypass_btn.config(state='normal' if (free and dsp) else 'disabled',
                               bg=AMBER if byp else BTN, activebackground=AMBER if byp else BTN_ACTIVE,
                               text='DSPバイパス: オン(素通し) — 押すと元の音場に戻ります' if byp
                               else 'DSPバイパス(素通し)')
        ok = self.connected and not self.cmd_busy
        qb = st.get('qobuz') or {}
        _recv_on = bool((st.get('menu') or {}).get('receiver'))     # 'airplay' / 'dlna': 受信中は、送る側の機器で操作する
        self.next_btn.config(state='normal' if (ok and not _recv_on and not (st.get('radio') or {}).get('active')
                                                and (not qb.get('active') or qb.get('playing'))) else 'disabled')   # ラジオに「次の曲」は無い
        self.stop_btn.config(state='normal' if (ok and not _recv_on) else 'disabled')
        _show_note = bool(self.connected and _recv_on)
        if _show_note != self._recv_note_shown:
            self._recv_note_shown = _show_note
            if _show_note:
                self.recv_note.pack(fill='x', pady=(4, 0), before=self.cover_btn)
            else:
                self.recv_note.pack_forget()
        if self.connected and not self.quit_btn.winfo_manager():
            self.quit_btn.pack(side='right', padx=(0, 12))
        elif not self.connected and self.quit_btn.winfo_manager():
            self.quit_btn.pack_forget()
        self.quit_btn.config(state='normal' if (self.connected and not self.quit_requested) else 'disabled')
        _tr = st.get('track') or {}
        _recv = (st.get('menu') or {}).get('receiver')        # AirPlay / DLNA 受信中は曲情報(title)が空だが、カバーアートはある
        _has_cover = bool(qb.get('playing')) if qb.get('active') else (
            bool(_recv) or (bool(_tr.get('title')) and not (st.get('radio') or {}).get('active')))
        self.cover_btn.config(state='normal' if (ok and _has_cover) else 'disabled')    # 画像のない場面(ラジオ・停止中)では押せない
        self._refresh_qobuz(ok, qb)
        self._refresh_sources()
        self._refresh_radio()
        self._gapless_refresh()

    def _refresh_qobuz(self, ok, qb):
        """Qobuz画面のときだけ、各種操作タブに「前の曲へ」「ブラウザー画面を開く」「Qobuzを終了してメニューへ」を出す"""
        on = bool(self.connected and qb.get('active'))
        if on != self._qobuz_shown:
            self._qobuz_shown = on
            if on:
                self.prev_btn.pack(side='left', fill='x', expand=True, padx=(0, 4), before=self.next_btn)
                self.qobuz_row.pack(fill='x', pady=(6, 0), before=self.folder_btn)
                self.qobuz_note.pack(fill='x', pady=(2, 0), before=self.folder_btn)
            else:
                self.prev_btn.pack_forget()
                self.qobuz_row.pack_forget()
                self.qobuz_note.pack_forget()
        if not on:
            return
        self.prev_btn.config(state='normal' if (ok and qb.get('playing')) else 'disabled')
        self.qobuz_browser_btn.config(state='normal' if (ok and qb.get('browser')) else 'disabled')
        self.qobuz_leave_btn.config(state='normal' if (ok and not qb.get('leaving')) else 'disabled')
        self.qobuz_note.config(text=(
            '曲はブラウザー画面(ジャケット)で選びます。再生中に別のアルバムへ変えるときは、先に「停止」を押してください。\n'
            'ブラウザーを閉じてしまったときは「ブラウザー画面を開く」。' if qb.get('browser') else
            'ブラウザー画面(qji_qobuz_browser.py)が使えません。曲の選択は Qji のターミナルで([u]URL・[f]お気に入り)。'))

    def apply_state(self, st, err=None):
        self.state = st
        was = self.connected
        self.connected = st is not None
        if self.connected:
            self.launching_until = 0.0
            self.conn_lbl.config(text='● 接続中' if st.get('dsp_active') else '● 接続中(DSPなし)', fg=ACCENT)
            tr = st.get('track', {})
            rd = st.get('radio') or {}
            qb = st.get('qobuz') or {}
            if qb.get('active'):
                _qt = plain(qb.get('title', ''))
                self.title_lbl.config(text=_qt if (qb.get('playing') and _qt) else '🎵 Qobuz(ブラウザーで曲を選んでください)')
            else:
                self.title_lbl.config(text=(('📻 ' + plain(rd.get('name', ''))) if rd.get('active') else (tr.get('title') or '(再生していません)')))
            # 画像の「版」(更新時刻つき)が変わったときに取り直す。曲名の変化より画像の更新が遅れても追従できる。
            # 古い qji.py(jacket_ver が無い)の場合は、従来どおり曲の変化で取り直し、少し後にもう一度確認する。
            _legacy = 'jacket_ver' not in st
            _jk = (tr.get('title'), tr.get('album'), tr.get('track_num')) if _legacy else st.get('jacket_ver')
            if _jk != self.jacket_key:
                self.jacket_key = _jk
                if _jk and (tr.get('title') or not _legacy):
                    _inf = read_info()
                    if _inf:
                        self._load_jacket_async(_inf, recheck=_legacy)
                else:
                    self._show_jacket(None)
            _v = st.get('venue')
            _vn = ('バイパス' if _v == '0' else f'V{_v}') if _v else ''
            self.root.title(f'{WINDOW_TITLE} — {_vn}' if _vn else WINDOW_TITLE)
            people = [x for x in (tr.get('composer'), tr.get('performer'), tr.get('conductor')) if x]
            n, t = tr.get('track_num', 0), tr.get('total_tracks', 0)
            alb = tr.get('album', '')
            if qb.get('active'):     # Qobuz: アーティスト / アルバムと音質
                self.sub_lbl.config(text=plain(qb.get('artist', '')) if qb.get('playing') else '')
                self.album_lbl.config(text=(plain(qb.get('album', '')) + (f"    [{plain(qb.get('fmt', ''))}]" if qb.get('fmt') else '')).strip()
                                      if qb.get('playing') else '')
            elif rd.get('active'):     # ラジオ再生中: 局の説明を出す(曲情報は無い)
                self.sub_lbl.config(text=plain(rd.get('description', '')))
                self.album_lbl.config(text='インターネットラジオ')
            else:
                self.sub_lbl.config(text='  /  '.join(people))
                self.album_lbl.config(text=(alb + (f'    [{n}/{t}]' if n and t else '')).strip())
            gain_on = bool(st.get('live_gain_enabled'))
            if not self.dragging:
                self.vol_var.set(st.get('gain_db', 0.0))
                self._on_vol_move(st.get('gain_db', 0.0))
            self.vol_scale.config(state='normal' if gain_on else 'disabled')
            self._apply_field(st.get('field'))
            self._apply_filter(st.get('filter'))
            self._apply_save(st)
            self._apply_airplay(st.get('airplay'))
            self.vol_note.config(text='' if gain_on else
                                 '※ この調整は Qji の [v] キーで有効にしたときだけ音に効きます(今は無効)。')
        else:
            launching = time.time() < self.launching_until
            self.conn_lbl.config(text='◌ 起動中…' if launching else '○ 未接続', fg=AMBER if launching else SUB)
            if was and time.time() - self.quit_ts < 90:       # 「Qjiを終了」のあと: 待機状態になったことを知らせる
                self.set_status('Qji を終了しました。このアプリは開いたままです。もう一度使うときは「▶ Qji を起動」を押してください。')
            self.quit_requested = False
            self.title_lbl.config(text='—')
            self.sub_lbl.config(text='')
            self.album_lbl.config(text='')
            self.jacket_key = None
            self.radio_loaded = False       # 次に接続したとき、局の一覧を取り直す
            self._show_jacket(None)
            self.root.title(WINDOW_TITLE)
            self._apply_filter(None)
            self.vol_scale.config(state='disabled')
            self.vol_note.config(text='')
        self.refresh_buttons()
        self._update_desc()
        if was != self.connected:
            self.refresh_launch_options()
            # 接続中は「① 起動」の欄をたたみ、操作パネルだけのコンパクトな画面にする
            if self.connected:
                self.launch_frame.pack_forget()
                self.nb.pack(fill='x', before=self.status_lbl)
                _m = (st or {}).get('menu') or {}
                self.nb.select(0 if (_m.get('at_menu') or not _m.get('local_session')) else 3)
            else:
                self.launch_frame.pack(fill='x', padx=12, pady=(0, 10), before=self.status_lbl)
                self.nb.pack_forget()

    # ---------- ラジオ ----------
    def _build_radio(self, page):
        self.radio_frame = self._frame('ラジオ', page)
        rf = self.radio_frame
        self.radio_stations = []        # Qji から取った局の一覧(辞書)
        self.radio_loaded = False       # 一覧を取れたか
        self.radio_fetching = False
        self.radio_rows = []            # 表示中の行 → 局のURL
        self.radio_status = self._label(rf, '', size=11, bold=True, anchor='w', justify='left', wraplength=520)
        self.radio_status.pack(fill='x')
        lbf = tk.Frame(rf, bg=PANEL)
        lbf.pack(fill='x', pady=(8, 4))
        self.radio_list = tk.Listbox(lbf, height=12, bg=BTN, fg=FG, selectbackground=ACCENT, selectforeground=FG,
                                     activestyle='none', highlightthickness=0, bd=0, exportselection=False,
                                     font=('TkDefaultFont', 10))
        sb = tk.Scrollbar(lbf, command=self.radio_list.yview, bg=BTN, troughcolor=PANEL, bd=0, highlightthickness=0)
        self.radio_list.config(yscrollcommand=sb.set)
        self.radio_list.pack(side='left', fill='x', expand=True)
        sb.pack(side='right', fill='y')
        self.radio_list.bind('<<ListboxSelect>>', lambda e: self._refresh_radio())
        self.radio_list.bind('<Double-Button-1>', lambda e: self.root.after(50, self.on_radio_play))
        self.radio_info = self._label(rf, '', fg=SUB, size=9, anchor='w', justify='left', wraplength=520)
        self.radio_info.pack(fill='x', pady=(0, 6))
        self.radio_play_btn = self._button(rf, '▶  選んだ局を再生', self.on_radio_play, bg=ACCENT)
        self.radio_play_btn.pack(fill='x', padx=3, pady=(0, 4))
        self.radio_stop_btn = self._button(rf, '■  ラジオを止めてメニューに戻る', self.on_to_menu)
        self.radio_stop_btn.pack(fill='x', padx=3, pady=(0, 6))
        arow = tk.Frame(rf, bg=PANEL)
        arow.pack(fill='x')
        self.radio_add_btn = self._button(arow, '局を追加…', self.on_radio_add, pady=6)
        self.radio_add_btn.pack(side='left', expand=True, fill='x', padx=3)
        self.radio_del_btn = self._button(arow, '選んだ局を削除', self.on_radio_remove, pady=6)
        self.radio_del_btn.pack(side='left', expand=True, fill='x', padx=3)
        self.radio_refresh_btn = self._button(arow, '更新', self._radio_fetch, pady=6)
        self.radio_refresh_btn.pack(side='left', expand=True, fill='x', padx=3)
        self.radio_note = self._label(rf, '', fg=SUB, size=9, anchor='w', justify='left', wraplength=520)
        self.radio_note.pack(fill='x', pady=(6, 0))
        self.nb.bind('<<NotebookTabChanged>>', self._on_tab_changed)

    def _on_tab_changed(self, _e=None):
        try:
            if self.nb.tab(self.nb.select(), 'text') == 'ラジオ' and self.connected:
                self._radio_fetch()
        except tk.TclError:
            pass

    def _radio_supported(self):
        st = self.state or {}
        return 'radio' in st and any(x.get('kind') == 'radio' for x in ((st.get('menu') or {}).get('sources') or []))

    def _radio_fetch(self):
        if not self.connected or not self._radio_supported() or self.radio_fetching:
            return
        self.radio_fetching = True
        self.post_cmd('radio_list', {'action': 'radio_stations'})

    def _radio_selected(self):
        sel = self.radio_list.curselection()
        if not sel or sel[0] >= len(self.radio_rows):
            return None
        url = self.radio_rows[sel[0]]
        for s in self.radio_stations:
            if s.get('url') == url:
                return s
        return None

    def _radio_fill(self, keep_url=None):
        """一覧を作り直す(再生中の局は ▶、保存した音場設定のある局は ★、自分で追加した局は ＋)"""
        now = ((self.state or {}).get('radio') or {}).get('url') if (self.state or {}).get('radio', {}).get('active') else None
        keep = keep_url or (self._radio_selected() or {}).get('url')
        self.radio_list.delete(0, 'end')
        self.radio_rows = []
        for s in self.radio_stations:
            mark = ('▶ ' if s.get('url') == now else '   ') + ('★ ' if s.get('has_preset') else '') + ('＋ ' if s.get('user') else '')
            text = f"{mark}{plain(s.get('name', ''))}   —   {plain(s.get('description', ''))}"
            self.radio_list.insert('end', text)
            self.radio_rows.append(s.get('url'))
        if keep in self.radio_rows:
            i = self.radio_rows.index(keep)
            self.radio_list.selection_set(i)
            self.radio_list.see(i)
        self.radio_fill_now = now

    def _on_radio(self, kind, r):
        res, err = r.get('result'), r.get('error')
        if kind == 'radio_list':
            self.radio_fetching = False
            if res == 'ok':
                self.radio_stations = r.get('stations') or []
                self.radio_user_max = r.get('user_max', 50)
                self.radio_loaded = True
                self._radio_fill()
            else:
                self.set_status(f'ラジオ局の一覧を取得できませんでした: {err or res}')
        elif kind == 'radio_add':
            if res == 'ok':
                self.radio_stations = r.get('stations') or self.radio_stations
                self._radio_fill(keep_url=r.get('url'))
                self.set_status(f"ラジオ局「{plain(r.get('name', ''))}」を追加しました。" + ('' if r.get('saved', True) else
                                '(ファイルに保存できなかったため、この起動中だけ有効です)'))
            elif res == 'exists':
                self.set_status('同じURLの局がすでにあります(' + plain(r.get('name', '')) + ')。' if r.get('field') == 'url'
                                else f"同じ名前の局がすでにあります({plain(r.get('name', ''))})。別の名前にしてください。")
            else:
                self.set_status({'limit': '自分で追加できる局は50件までです。不要な局を削除してください。',
                                 'invalid_value': {'name': '局の名前が正しくありません。', 'url': 'URLが正しくありません(http:// か https:// で始まるもの)。',
                                                   'description': '説明が正しくありません(120文字まで)。'}.get(r.get('field'), '入力が正しくありません。')}.get(err, f'追加できませんでした: {err or res}'))
        elif kind == 'radio_remove':
            if res == 'ok':
                self.radio_stations = r.get('stations') or self.radio_stations
                self._radio_fill()
                self.set_status(f"ラジオ局「{plain(r.get('name', ''))}」を削除しました。")
            else:
                self.set_status({'builtin': '標準の局は削除できません。', 'not_found': 'その局は見つかりません。'}.get(err, f'削除できませんでした: {err or res}'))
        self._refresh_radio()

    def on_radio_play(self):
        s = self._radio_selected()
        if not s:
            self.set_status('再生する局を選んでください。')
            return
        self.send_cmd('source', kind='radio', value=s['url'])

    def on_radio_add(self):
        d = ask_station_dialog(self.root)
        if not d:
            return
        self.post_cmd('radio_add', dict(action='radio_add', **d))

    def on_radio_remove(self):
        s = self._radio_selected()
        if not s or not s.get('user'):
            return
        if not messagebox.askokcancel(APP_TITLE, f"ラジオ局「{plain(s.get('name', ''))}」を一覧から削除します。よろしいですか?\n(標準の局は削除できません)"):
            return
        self.post_cmd('radio_remove', {'action': 'radio_remove', 'url': s['url']})

    def _refresh_radio(self):
        st = self.state or {}
        m = st.get('menu') or {}
        rd = st.get('radio') or {}
        if not self.connected:
            self.radio_status.config(text='Qji に接続していません。', fg=SUB)
            self.radio_note.config(text='')
            for b in (self.radio_play_btn, self.radio_stop_btn, self.radio_add_btn, self.radio_del_btn, self.radio_refresh_btn):
                b.config(state='disabled')
            return
        if not self._radio_supported():
            self.radio_status.config(text='この Qji はラジオの操作に未対応です。', fg=AMBER)
            self.radio_note.config(text='qji.py を新しい版に更新してください。')
            for b in (self.radio_play_btn, self.radio_stop_btn, self.radio_add_btn, self.radio_del_btn, self.radio_refresh_btn):
                b.config(state='disabled')
            return
        if not self.radio_loaded and not self.radio_fetching and time.time() >= getattr(self, 'radio_retry_at', 0):
            self._radio_fetch()
        at_menu, playing = bool(m.get('at_menu')), bool(m.get('local_session')) or bool(m.get('jacket_loop')) or bool(rd.get('active'))
        if m.get('pending') == 'radio':
            self.radio_status.config(text=f"ラジオ「{plain(m.get('pending_value') or '')}」を始めています…", fg=ACCENT)
        elif rd.get('active'):
            self.radio_status.config(text=f"📻 再生中: {plain(rd.get('name', ''))}", fg=ACCENT)
        elif at_menu:
            self.radio_status.config(text='メイン画面で待っています。局を選んでください。', fg=ACCENT)
        elif playing:
            self.radio_status.config(text='ローカル音源を再生中です。局を選ぶと、止めてからラジオを始めます。', fg=ACCENT)
        else:
            self.radio_status.config(text='Qji はいま別の画面です。', fg=AMBER)
        if (rd.get('url') if rd.get('active') else None) != getattr(self, 'radio_fill_now', None) and self.radio_loaded:
            self._radio_fill()      # ▶ の位置を更新
        s = self._radio_selected()
        if s:
            self.radio_info.config(text=plain(s.get('description', '')) + '\n' + s.get('url', '')
                                   + ('\n★ この局には保存した音場設定があります(端末の [s] で保存したもの。再生時に自動で使われます)' if s.get('has_preset') else ''))
        else:
            self.radio_info.config(text='')
        ok = self.connected and not self.cmd_busy and (at_menu or playing)
        self.radio_play_btn.config(state='normal' if (ok and s) else 'disabled')
        self.radio_stop_btn.config(state='normal' if (self.connected and not self.cmd_busy and playing) else 'disabled')
        self.radio_add_btn.config(state='normal')
        self.radio_del_btn.config(state='normal' if (s and s.get('user')) else 'disabled')
        self.radio_refresh_btn.config(state='normal' if not self.radio_fetching else 'disabled')
        self.radio_note.config(text='ダブルクリックでも再生します。ラジオの再生中に別の局を選ぶと、その場で切り替わります(接続に十数秒かかります)。\n'
                                    '音場の切替は「各種操作」タブでできます。ラジオ用の音場の保存([s])やフィルター([c])は、従来どおり端末のキー操作です。')

    # ---------- 音源の選択 ----------
    def _build_sources(self, page):
        self.src_frame = self._frame('音源', page)
        sf = self.src_frame
        self.src_status = self._label(sf, '', size=11, bold=True, anchor='w', justify='left', wraplength=520)
        self.src_status.pack(fill='x')
        self._label(sf, 'すぐ始める(全曲ランダム・Qobuz・DLNA・AirPlay)', fg=SUB, size=10).pack(anchor='w', pady=(10, 0))
        self.src_box = tk.Frame(sf, bg=PANEL)
        self.src_box.pack(fill='x', pady=(2, 6))
        self.src_btns = {}
        self.src_kinds = None
        self._build_conditions(sf)
        self._build_search(sf)
        self.menu_btn = self._button(sf, '■  再生を止めてメニューに戻る', self.on_to_menu)
        self.menu_btn.pack(fill='x', padx=3, pady=(4, 6))
        self.src_note = self._label(sf, '', fg=SUB, size=9, anchor='w', justify='left', wraplength=520)
        self.src_note.pack(fill='x')

    # ---------- 条件で選ぶ(テンポ・作曲家・演奏者・指揮者・ジャンル・ムード) ----------
    def _build_conditions(self, sf):
        self._label(sf, '条件で選ぶ', fg=SUB, size=10).pack(anchor='w', pady=(8, 0))
        self.cond_kind = ''
        self.cond_all = []          # 現在のカテゴリーの候補(絞り込み前)
        self.cond_shown = []        # 絞り込み後にリストへ出している候補
        self.cond_loaded = False
        self.tempo_hist = []
        self.tempo_matches = None
        self.tempo_after = None
        self.cond_var = tk.StringVar(value='')
        crow = tk.Frame(sf, bg=PANEL)
        crow.pack(fill='x', pady=(2, 4))
        self.cond_btns = {}
        for i, (k, nm) in enumerate(COND_KINDS):
            rb = tk.Radiobutton(crow, text=nm, variable=self.cond_var, value=k, indicatoron=0,
                                command=self.on_cond_kind, bg=BTN, fg=FG, selectcolor=ACCENT,
                                activebackground=BTN_ACTIVE, activeforeground=FG, disabledforeground=SUB,
                                relief='flat', bd=0, highlightthickness=0, padx=6, pady=6, cursor='hand2')
            rb.grid(row=0, column=i, sticky='nsew', padx=2)
            crow.columnconfigure(i, weight=1, uniform='cond')
            self.cond_btns[k] = rb
        self.cond_body = tk.Frame(sf, bg=PANEL)
        self.cond_body.pack(fill='x')
        # (a) 候補リスト(作曲家・演奏者・指揮者・ジャンル・ムード)
        self.cond_list_box = tk.Frame(self.cond_body, bg=PANEL)
        erow = tk.Frame(self.cond_list_box, bg=PANEL)
        erow.pack(fill='x')
        self._label(erow, '絞り込み', fg=SUB, size=10).pack(side='left')
        self.cond_filter_var = tk.StringVar()
        self.cond_filter_var.trace_add('write', lambda *a: self._cond_apply_filter())
        self.cond_entry = tk.Entry(erow, textvariable=self.cond_filter_var, bg=BTN, fg=FG, insertbackground=FG,
                                   relief='flat', highlightthickness=1, highlightbackground=BTN_ACTIVE,
                                   highlightcolor=ACCENT)
        self.cond_entry.pack(side='left', fill='x', expand=True, padx=(8, 0), ipady=3)
        lrow = tk.Frame(self.cond_list_box, bg=PANEL)
        lrow.pack(fill='x', pady=(4, 0))
        self.cond_lb = tk.Listbox(lrow, height=8, bg=BTN, fg=FG, selectbackground=ACCENT, selectforeground=FG,
                                  activestyle='none', highlightthickness=0, relief='flat', bd=0,
                                  exportselection=False)
        sb = tk.Scrollbar(lrow, orient='vertical', command=self.cond_lb.yview, bg=BTN_ACTIVE, troughcolor=BTN,
                          activebackground=SUB, highlightthickness=0, bd=0, relief='flat', width=14)
        self.cond_lb.config(yscrollcommand=sb.set)
        self.cond_lb.pack(side='left', fill='x', expand=True)
        sb.pack(side='right', fill='y')
        self.cond_lb.bind('<<ListboxSelect>>', lambda e: self._refresh_cond_play())
        self.cond_lb.bind('<Double-Button-1>', lambda e: self.on_cond_play())
        self.cond_lb.bind('<Return>', lambda e: self.on_cond_play())
        self.cond_entry.bind('<Down>', self._cond_focus_list)
        # (b) テンポ(スライダー + DBの分布)
        self.cond_tempo_box = tk.Frame(self.cond_body, bg=PANEL)
        trow = tk.Frame(self.cond_tempo_box, bg=PANEL)
        trow.pack(fill='x')
        self.tempo_var = tk.DoubleVar(value=120)
        self.tempo_val_lbl = self._label(trow, '120 BPM', size=12, bold=True, width=9, anchor='w')
        self.tempo_val_lbl.pack(side='left')
        self.tempo_scale = ttk.Scale(trow, from_=50, to=200, orient='horizontal', variable=self.tempo_var,
                                     command=self._on_tempo_move, style='Qji.Horizontal.TScale')
        self.tempo_scale.pack(side='left', fill='x', expand=True)
        self.tempo_canvas = tk.Canvas(self.cond_tempo_box, height=66, bg=PANEL, highlightthickness=0)
        self.tempo_canvas.pack(fill='x', pady=(4, 0))
        self.tempo_canvas.bind('<Configure>', lambda e: self._draw_tempo_hist())
        self.cond_info = self._label(sf, '上のボタンから、選びたい条件の種類を選んでください。', fg=SUB, size=9,
                                     anchor='w', justify='left', wraplength=520)
        self.cond_info.pack(fill='x', pady=(4, 0))
        self.cond_play_btn = self._button(sf, '▶  条件を選んでください', self.on_cond_play, bg=ACCENT)
        self.cond_play_btn.pack(fill='x', padx=3, pady=(4, 6))

    # ---------- 検索・お気に入り(キーワード[7]・複数条件[8]・お気に入り[K]) ----------
    def _build_search(self, sf):
        self._label(sf, '検索・お気に入り', fg=SUB, size=10).pack(anchor='w', pady=(8, 0))
        self.srch_kind = ''
        self.srch_var = tk.StringVar(value='')
        self.prev_seq = 0               # プレビューの問い合わせの通し番号(古い応答は捨てる)
        self.prev_after = None
        self.prev_res = None            # 直近のプレビュー結果(いまの入力に対するもの)
        self.favs = None                # favorites_list の結果
        self.fav_shown = []             # お気に入りのリストに出している曲(絞り込み後)
        self.multi_opts_loaded = set()
        srow = tk.Frame(sf, bg=PANEL)
        srow.pack(fill='x', pady=(2, 4))
        self.srch_btns = {}
        for i, (k, nm) in enumerate(SRCH_KINDS):
            rb = tk.Radiobutton(srow, text=nm, variable=self.srch_var, value=k, indicatoron=0,
                                command=self.on_srch_kind, bg=BTN, fg=FG, selectcolor=ACCENT,
                                activebackground=BTN_ACTIVE, activeforeground=FG, disabledforeground=SUB,
                                relief='flat', bd=0, highlightthickness=0, padx=6, pady=6, cursor='hand2')
            rb.grid(row=0, column=i, sticky='nsew', padx=2)
            srow.columnconfigure(i, weight=1, uniform='srch')
            self.srch_btns[k] = rb
        self.srch_body = tk.Frame(sf, bg=PANEL)
        self.srch_body.pack(fill='x')
        entry_kw = dict(bg=BTN, fg=FG, insertbackground=FG, relief='flat', highlightthickness=1,
                        highlightbackground=BTN_ACTIVE, highlightcolor=ACCENT)
        # (a) キーワード
        self.kw_box = tk.Frame(self.srch_body, bg=PANEL)
        krow = tk.Frame(self.kw_box, bg=PANEL)
        krow.pack(fill='x')
        self._label(krow, '検索語', fg=SUB, size=10).pack(side='left')
        self.kw_var = tk.StringVar()
        self.kw_var.trace_add('write', lambda *a: self._schedule_preview())
        self.kw_entry = tk.Entry(krow, textvariable=self.kw_var, **entry_kw)
        self.kw_entry.pack(side='left', fill='x', expand=True, padx=(8, 0), ipady=3)
        self.kw_entry.bind('<Return>', lambda e: self.on_srch_play())
        self._label(self.kw_box, 'タイトル・アーティスト・作曲者・演奏者・指揮者・ジャンル・ムード・ファイル名・フォルダを探します。',
                    fg=SUB, size=9, anchor='w', justify='left', wraplength=520).pack(fill='x', pady=(2, 0))
        # (b) 複数条件
        self.multi_box = tk.Frame(self.srch_body, bg=PANEL)
        self.multi_on, self.multi_vars, self.multi_cbs = {}, {}, {}
        for r, (k, nm) in enumerate(MULTI_ROWS):
            on = tk.BooleanVar(value=False)
            self.multi_on[k] = on
            tk.Checkbutton(self.multi_box, text=nm, variable=on, command=self._schedule_preview, bg=PANEL, fg=FG,
                           selectcolor=BTN, activebackground=PANEL, activeforeground=FG, highlightthickness=0,
                           width=8, anchor='w').grid(row=r, column=0, sticky='w', pady=1)
            if k == 'tempo':
                self.multi_tempo = tk.StringVar(value='120')
                self.multi_tol = tk.StringVar(value='10')
                tf = tk.Frame(self.multi_box, bg=PANEL)
                tf.grid(row=r, column=1, sticky='w', pady=1)
                for var, lo, hi, w, tk_name in ((self.multi_tempo, 50, 200, 5, 'tempo'), (self.multi_tol, 1, 60, 4, 'tol')):
                    if var is self.multi_tol:
                        self._label(tf, '±', size=10).pack(side='left', padx=(6, 2))
                    sp = tk.Spinbox(tf, from_=lo, to=hi, width=w, textvariable=var, command=lambda n=tk_name: self._multi_touch(n),
                                    bg=BTN, fg=FG, insertbackground=FG, buttonbackground=BTN_ACTIVE, relief='flat',
                                    highlightthickness=1, highlightbackground=BTN_ACTIVE, highlightcolor=ACCENT)
                    sp.pack(side='left')
                    var.trace_add('write', lambda *a, n=tk_name: self._multi_touch(n))      # 許容範囲(tol)を変えても、チェックは自動では入れない
                self._label(tf, 'BPM', fg=SUB, size=9).pack(side='left', padx=(4, 0))
            elif k == 'keyword':
                v = tk.StringVar()
                self.multi_vars[k] = v
                e = tk.Entry(self.multi_box, textvariable=v, **entry_kw)
                e.grid(row=r, column=1, sticky='ew', pady=1, ipady=2)
                v.trace_add('write', lambda *a, k=k: self._multi_touch(k))
            else:
                v = tk.StringVar()
                self.multi_vars[k] = v
                cb = ttk.Combobox(self.multi_box, textvariable=v, height=12)
                cb.grid(row=r, column=1, sticky='ew', pady=1)
                cb.bind('<<ComboboxSelected>>', lambda e, k=k: self._multi_touch(k))
                v.trace_add('write', lambda *a, k=k: self._multi_touch(k))
                self.multi_cbs[k] = cb
        self.multi_box.columnconfigure(1, weight=1)
        # (c) お気に入り
        self.fav_box = tk.Frame(self.srch_body, bg=PANEL)
        frow = tk.Frame(self.fav_box, bg=PANEL)
        frow.pack(fill='x')
        self._label(frow, 'タグ', fg=SUB, size=10).pack(side='left')
        self.fav_tag_cb = ttk.Combobox(frow, state='readonly', height=12)
        self.fav_tag_cb.pack(side='left', fill='x', expand=True, padx=(8, 6))
        self.fav_tag_cb.bind('<<ComboboxSelected>>', lambda e: self._fav_apply_tag())
        self._button(frow, '再読み込み', self._fav_fetch, pady=2).pack(side='left')
        lrow = tk.Frame(self.fav_box, bg=PANEL)
        lrow.pack(fill='x', pady=(4, 0))
        self.fav_lb = tk.Listbox(lrow, height=8, bg=BTN, fg=FG, selectbackground=ACCENT, selectforeground=FG,
                                 activestyle='none', highlightthickness=0, relief='flat', bd=0, exportselection=False)
        fsb = tk.Scrollbar(lrow, orient='vertical', command=self.fav_lb.yview, bg=BTN_ACTIVE, troughcolor=BTN,
                           activebackground=SUB, highlightthickness=0, bd=0, relief='flat', width=14)
        self.fav_lb.config(yscrollcommand=fsb.set)
        self.fav_lb.pack(side='left', fill='x', expand=True)
        fsb.pack(side='right', fill='y')
        self.fav_lb.bind('<<ListboxSelect>>', lambda e: self._refresh_search_play())
        self.fav_lb.bind('<Double-Button-1>', lambda e: self.on_fav_one())
        self.fav_lb.bind('<Return>', lambda e: self.on_fav_one())
        # 共通: 結果の表示・見本・ボタン
        self.srch_info = self._label(sf, '上のボタンから、探し方を選んでください。', fg=SUB, size=9, anchor='w',
                                     justify='left', wraplength=520)
        self.srch_info.pack(fill='x', pady=(4, 0))
        self.srch_lb = tk.Listbox(sf, height=5, bg=BTN, fg=SUB, selectbackground=BTN, selectforeground=SUB,
                                  activestyle='none', highlightthickness=0, relief='flat', bd=0, exportselection=False)
        self.srch_play_btn = self._button(sf, '▶  探し方を選んでください', self.on_srch_play, bg=ACCENT)
        self.srch_play_btn.pack(fill='x', padx=3, pady=(4, 2))
        self.fav_one_btn = self._button(sf, '▶  選んだ1曲だけを再生', self.on_fav_one)

    def _srch_supported(self, kind):
        m = (self.state or {}).get('menu') or {}
        return any(x.get('kind') == kind and x.get('param') for x in (m.get('sources') or []))

    def on_srch_kind(self):
        k = self.srch_var.get()
        self.srch_kind, self.prev_res = k, None
        for b in (self.kw_box, self.multi_box, self.fav_box):
            b.pack_forget()
        self.srch_lb.pack_forget()
        self.fav_one_btn.pack_forget()
        self.srch_lb.delete(0, 'end')
        if k == 'keyword':
            self.kw_box.pack(fill='x')
            self.srch_lb.pack(fill='x', pady=(4, 0), before=self.srch_play_btn)
            self.kw_entry.focus_set()
        elif k == 'multi':
            self.multi_box.pack(fill='x')
            self.srch_lb.pack(fill='x', pady=(4, 0), before=self.srch_play_btn)
            self._multi_load_options()
        elif k == 'favorites':
            self.fav_box.pack(fill='x')
            self.fav_one_btn.pack(fill='x', padx=3, pady=(0, 6))
            self._fav_fetch()
        self.srch_info.config(text='', fg=SUB)
        if k in ('keyword', 'multi'):
            self._schedule_preview(now=True)
        self._refresh_search_play()

    # --- プレビュー(キーワード・複数条件): 入力が止まって0.4秒後に、曲数を問い合わせる ---
    def _multi_touch(self, k):
        if k in self.multi_on and not self.multi_on[k].get():
            # 値を入れたら、その条件を有効にする(チェックを入れ忘れないように)
            txt = (self.multi_tempo.get() if k == 'tempo' else self.multi_vars[k].get()).strip()
            if txt:
                self.multi_on[k].set(True)
        self._schedule_preview()

    def _multi_value(self):
        """チェックされた条件を value の辞書にする。不正(テンポが数値でない等)なら None、条件なしなら {}。"""
        out = {}
        for k, _nm in MULTI_ROWS:
            if not self.multi_on[k].get():
                continue
            if k == 'tempo':
                try:
                    v, t = int(float(self.multi_tempo.get())), int(float(self.multi_tol.get()))
                except ValueError:
                    return None
                if not (50 <= v <= 200 and 1 <= t <= 60):
                    return None
                out['tempo'] = {'value': v, 'tolerance': t}
            else:
                txt = self.multi_vars[k].get().strip()
                if txt:
                    out[k] = txt
        return out

    def _srch_value(self):
        """いまの入力 → (kind, value)。まだ問い合わせできない(空・不正)なら (kind, None)"""
        k = self.srch_kind
        if k == 'keyword':
            t = self.kw_var.get().strip()
            return k, (t or None)
        if k == 'multi':
            v = self._multi_value()
            return k, (v or None)
        return k, None

    def _schedule_preview(self, now=False):
        if self.srch_kind not in ('keyword', 'multi'):
            return
        self.prev_res = None
        if self.prev_after:
            self.root.after_cancel(self.prev_after)
            self.prev_after = None
        kind, value = self._srch_value()
        if value is None:
            self.prev_seq += 1
            self.srch_lb.delete(0, 'end')
            if kind == 'multi' and self._multi_value() is None:
                self.srch_info.config(text='テンポの値は 50〜200、許容範囲は 1〜60 の数字で入力してください。', fg=AMBER)
            else:
                self.srch_info.config(text='検索語を入れてください。' if kind == 'keyword' else '使う条件にチェックを入れて、値を入れてください。', fg=SUB)
            self._refresh_search_play()
            return
        self.srch_info.config(text='探しています…', fg=SUB)
        self._refresh_search_play()
        self.prev_after = self.root.after(0 if now else 400, lambda: self._preview_fetch(kind, value))

    def _preview_fetch(self, kind, value):
        self.prev_after = None
        info = read_info()
        if not info:
            return
        self.prev_seq += 1
        seq = self.prev_seq

        def work():
            try:
                r = QjiClient(info).request('POST', '/cmd', dict(action='source_preview', kind=kind, value=value), timeout=30)
                self.q.put(('prev', seq, kind, r))
            except Exception as e:
                self.q.put(('prev_err', seq, kind, str(e)))
        threading.Thread(target=work, daemon=True).start()

    def _on_prev(self, seq, kind, r):
        if seq != self.prev_seq or kind != self.srch_kind:
            return                      # 古い応答(入力が先へ進んだ/別の探し方に切り替えた)は捨てる
        if r.get('result') != 'ok':
            err = r.get('error')
            self.prev_res = None
            self.srch_info.config(fg=AMBER, text={
                'no_database': '音楽データベースが見つかりません。先に音楽ライブラリーを構築してください。',
                'invalid_kind': 'この Qji は、この探し方にまだ対応していません。qji.py を更新してください。',
                'invalid_value': '入力の値が正しくありません。',
            }.get(err, f'調べられませんでした: {err}'))
            self._refresh_search_play()
            return
        self.prev_res = r
        n, pl = r.get('count', 0), r.get('playable', 0)
        if not n:
            self.srch_info.config(text='該当する曲がありません。', fg=AMBER)
        else:
            txt = f'{n}曲が該当します。' + (f'(再生するのは、ランダムに選んだ{pl}曲です)' if pl < n else '')
            if r.get('reasons'):
                txt += '\nマッチした場所: ' + ' / '.join(f'{REASON_NAMES.get(k, k)} {v}'
                                                         for k, v in sorted(r['reasons'].items(), key=lambda x: -x[1]))
            self.srch_info.config(text=txt, fg=SUB)
        self.srch_lb.delete(0, 'end')
        for sm in (r.get('samples') or []):
            rs = ''
            if sm.get('reasons'):
                rs = '  [' + ','.join(REASON_NAMES.get(x, x) for x in sm['reasons']) + ']'
            self.srch_lb.insert('end', '  ' + plain(f"{sm.get('title', '?')}  — {sm.get('artist', '')}") + rs)
        if n > len(r.get('samples') or []):
            self.srch_lb.insert('end', f'  … ほか {n - len(r.get("samples") or [])}曲')
        self._refresh_search_play()

    # --- 複数条件の候補(コンボボックスの選択肢) ---
    def _multi_load_options(self):
        info = read_info()
        if not info:
            return
        for k in self.multi_cbs:
            if k in self.multi_opts_loaded:
                continue
            self.multi_opts_loaded.add(k)

            def work(k=k):
                try:
                    r = QjiClient(info).request('POST', '/cmd', dict(action='source_options', kind=k), timeout=20)
                    self.q.put(('mopts', k, r))
                except Exception:
                    self.q.put(('mopts', k, None))
            threading.Thread(target=work, daemon=True).start()

    def _on_mopts(self, k, r):
        if not r or r.get('result') != 'ok':
            self.multi_opts_loaded.discard(k)       # 次に開いたときにもう一度取りに行く
            return
        self.multi_cbs[k].config(values=[str(o['value']) for o in (r.get('options') or [])])

    # --- お気に入り ---
    def _fav_fetch(self):
        info = read_info()
        if not info:
            return
        self.srch_info.config(text='お気に入りを読み込んでいます…', fg=SUB)

        def work():
            try:
                r = QjiClient(info).request('POST', '/cmd', dict(action='favorites_list'), timeout=20)
                self.q.put(('favs', r))
            except Exception as e:
                self.q.put(('favs_err', str(e)))
        threading.Thread(target=work, daemon=True).start()

    def _on_favs(self, r):
        if r.get('result') != 'ok':
            self.favs = None
            if self.srch_kind == 'favorites':
                self.srch_info.config(text=f"お気に入りを取得できませんでした: {r.get('error')}", fg=AMBER)
            return
        self.favs = r
        if self.srch_kind != 'favorites':
            return
        cur = self._fav_tag()
        vals = [f'（すべて）  {r["count"]}曲'] + [f'{plain(t["value"])}  {t["count"]}曲' for t in r['tags']]
        self.fav_tag_cb.config(values=vals)
        idx = 0
        if cur:
            for i, t in enumerate(r['tags'], 1):
                if t['value'] == cur:
                    idx = i
        self.fav_tag_cb.current(idx)
        self._fav_apply_tag()

    def _fav_tag(self):
        """選んでいるタグ名(「すべて」なら '')"""
        i = self.fav_tag_cb.current()
        tags = (self.favs or {}).get('tags') or []
        return tags[i - 1]['value'] if 1 <= i <= len(tags) else ''

    def _fav_apply_tag(self):
        r = self.favs or {}
        tag = self._fav_tag()
        low = tag.lower()
        self.fav_shown = [it for it in (r.get('items') or []) if not tag or any(t.lower() == low for t in it.get('tags', []))]
        self.fav_lb.delete(0, 'end')
        for it in self.fav_shown:
            tg = f"  [{plain(', '.join(it['tags']))}]" if it.get('tags') else ''
            miss = '' if it.get('exists') else '  ⚠ファイルが見つかりません'
            self.fav_lb.insert('end', '  ' + plain(f"{it['title']}  — {it.get('artist', '')}") + tg + miss)
        n_play = sum(1 for it in self.fav_shown if it.get('exists'))
        if not r.get('count'):
            self.srch_info.config(text='お気に入りは登録されていません。(登録は Qji のターミナルから)', fg=AMBER)
        elif not n_play:
            self.srch_info.config(text='再生できるお気に入りがありません(ファイルが見つかりません)。', fg=AMBER)
        else:
            self.srch_info.config(text=f'{len(self.fav_shown)}曲のうち、再生できるのは{n_play}曲です。曲をダブルクリックすると、その1曲を再生します。', fg=SUB)
        self._refresh_search_play()

    def _fav_selected(self):
        sel = self.fav_lb.curselection()
        if sel and 0 <= sel[0] < len(self.fav_shown):
            return self.fav_shown[sel[0]]
        return None

    # --- ボタン ---
    def _refresh_search_play(self):
        st = self.state or {}
        m = st.get('menu')
        at_menu, playing = bool((m or {}).get('at_menu')), bool((m or {}).get('local_session')) or bool((m or {}).get('jacket_loop'))
        ok = self.connected and not self.cmd_busy and (at_menu or playing)
        for k, rb in self.srch_btns.items():
            rb.config(state='normal' if (self.connected and self._srch_supported(k if k != 'favorites' else 'favorites')) else 'disabled')
        k = self.srch_kind
        label, can = '▶  探し方を選んでください', False
        if k in ('keyword', 'multi'):
            r = self.prev_res
            if r and r.get('playable'):
                label, can = f"▶  {r['playable']}曲を再生" + (f"(全{r['count']}曲からランダム)" if r['playable'] < r['count'] else ''), True
            elif r:
                label = '▶  該当する曲がありません'
            else:
                label = '▶  入力してください' if self._srch_value()[1] is None else '▶  曲数を確認しています…'
        elif k == 'favorites':
            n_play = sum(1 for it in self.fav_shown if it.get('exists'))
            tag = self._fav_tag()
            if n_play:
                label, can = (f'▶  タグ「{plain(tag)}」を再生({n_play}曲)' if tag else f'▶  お気に入りを再生({n_play}曲)'), True
            else:
                label = '▶  再生できるお気に入りがありません'
        _en = bool(ok and can and self._srch_supported(k))
        self.srch_play_btn.config(text=label, state='normal' if _en else 'disabled',
                                  bg=ACCENT if _en else BTN, activebackground=ACCENT if _en else BTN_ACTIVE)
        it = self._fav_selected() if k == 'favorites' else None
        _one = bool(ok and it and it.get('exists') and self._srch_supported('favorite_track'))
        self.fav_one_btn.config(state='normal' if _one else 'disabled',
                                text=f"▶  「{plain(it['title'])}」だけを再生" if it else '▶  選んだ1曲だけを再生')

    def on_srch_play(self):
        if str(self.srch_play_btn.cget('state')) == 'disabled':
            return
        k = self.srch_kind
        if k in ('keyword', 'multi'):
            kind, value = self._srch_value()
            if value is not None:
                self.send_cmd('source', kind=kind, value=value)
        elif k == 'favorites':
            self.send_cmd('source', kind='favorites', value=self._fav_tag())

    def on_fav_one(self):
        if str(self.fav_one_btn.cget('state')) == 'disabled':
            return
        it = self._fav_selected()
        if it:
            self.send_cmd('source', kind='favorite_track', value=it['path'])

    def _cond_supported(self, kind):
        m = (self.state or {}).get('menu') or {}
        return any(x.get('kind') == kind and x.get('param') for x in (m.get('sources') or []))

    def on_cond_kind(self):
        k = self.cond_var.get()
        self.cond_kind = k
        self.cond_all, self.cond_loaded = [], False
        self.cond_filter_var.set('')
        self._cond_apply_filter()
        self.cond_list_box.pack_forget()
        self.cond_tempo_box.pack_forget()
        if k == 'tempo':
            self.cond_tempo_box.pack(fill='x')
            self.tempo_matches = None
            self._on_tempo_move(self.tempo_var.get(), query=False)
            self._cond_fetch('tempo', self._tempo_val())
        elif k:
            self.cond_list_box.pack(fill='x')
            self._cond_fetch(k)
        self._refresh_cond_play()

    def _cond_fetch(self, kind, value=None):
        info = read_info()
        if not info:
            return
        self.cond_info.config(text='候補を読み込んでいます…', fg=SUB)
        kw = {} if value is None else {'value': value}

        def work():
            try:
                r = QjiClient(info).request('POST', '/cmd', dict(action='source_options', kind=kind, **kw), timeout=20)
                self.q.put(('opts', kind, value, r))
            except Exception as e:
                self.q.put(('opts_err', kind, str(e)))
        threading.Thread(target=work, daemon=True).start()

    def _on_opts(self, kind, value, r):
        if kind != self.cond_kind:
            return                      # 読み込み中に別の種類へ切り替えられた(古い応答は捨てる)
        if r.get('result') != 'ok':
            err = r.get('error')
            self.cond_info.config(fg=AMBER, text={
                'no_database': '音楽データベースが見つかりません。先に音楽ライブラリーを構築してください。',
                'invalid_kind': 'この Qji は、この条件にまだ対応していません。qji.py を更新してください。',
                'invalid_value': 'テンポの値が正しくありません。',
            }.get(err, f'候補を取得できませんでした: {err}'))
            return
        if kind == 'tempo':
            self.tempo_hist = r.get('histogram') or self.tempo_hist
            self._draw_tempo_hist()
            if value is not None and value == self._tempo_val():
                self.tempo_matches = r.get('matches')
                n = self.tempo_matches
                self.cond_info.config(fg=SUB if n else AMBER,
                                      text=f'{value} BPM の前後 ±{r.get("tolerance", 10)} BPM: {n}曲'
                                      + ('' if n else '(該当する曲がありません)'))
        else:
            items = []
            for g in (r.get('groups') or []):
                lab = plain(g.get('label') or g.get('value'))
                items.append({'kind': 'mood_group', 'value': g['value'], 'count': g['count'], 'name': lab,
                              'display': f'◆ {lab}   ({g["count"]}曲)', 'search': (lab + ' ' + g['value']).lower()})
            for o in (r.get('options') or []):
                nm = plain(str(o.get('value')))
                items.append({'kind': kind, 'value': o['value'], 'count': o['count'], 'name': nm,
                              'display': f'{nm}   ({o["count"]}曲)', 'search': (nm + ' ' + str(o['value'])).lower()})
            self.cond_all, self.cond_loaded = items, True
            self._cond_apply_filter()
        self._refresh_cond_play()

    def _cond_apply_filter(self):
        f = self.cond_filter_var.get().strip().lower()
        self.cond_shown = [it for it in self.cond_all if not f or f in it['search']]
        self.cond_lb.delete(0, 'end')
        for it in self.cond_shown:
            self.cond_lb.insert('end', '  ' + it['display'])
        if self.cond_kind and self.cond_kind != 'tempo' and self.cond_loaded:
            nm = COND_NAMES.get(self.cond_kind, '')
            if not self.cond_all:
                self.cond_info.config(text=f'{nm}のデータがありません。', fg=AMBER)
            elif f:
                self.cond_info.config(text=f'{nm}: {len(self.cond_shown)}件が該当(全{len(self.cond_all)}件)', fg=SUB)
            else:
                self.cond_info.config(text=f'{nm}: {len(self.cond_all)}件。選んで「再生」を押すか、ダブルクリックしてください。', fg=SUB)
        self._refresh_cond_play()

    def _cond_focus_list(self, event=None):
        if self.cond_shown:
            self.cond_lb.focus_set()
            self.cond_lb.selection_clear(0, 'end')
            self.cond_lb.selection_set(0)
            self.cond_lb.activate(0)
            self._refresh_cond_play()
        return 'break'

    def _cond_selected(self):
        sel = self.cond_lb.curselection()
        if sel and 0 <= sel[0] < len(self.cond_shown):
            return self.cond_shown[sel[0]]
        return None

    def _tempo_val(self):
        return int(round(float(self.tempo_var.get())))

    def _on_tempo_move(self, v, query=True):
        v = int(round(float(v)))
        self.tempo_val_lbl.config(text=f'{v} BPM')
        self._draw_tempo_hist()
        if not query:
            return
        self.tempo_matches = None
        self.cond_info.config(text='', fg=SUB)
        if self.tempo_after:
            self.root.after_cancel(self.tempo_after)
        # スライダーを動かしている最中は問い合わせず、止まってから曲数を確認する
        self.tempo_after = self.root.after(300, lambda: self._cond_fetch('tempo', self._tempo_val()))
        self._refresh_cond_play()

    def _draw_tempo_hist(self):
        c = self.tempo_canvas
        c.delete('all')
        hist = self.tempo_hist
        if not hist:
            return
        w = max(c.winfo_width(), 200)
        mx = max([x['count'] for x in hist] + [1])
        bw = w / len(hist)
        v = self._tempo_val()
        lo, hi = v - 10, v + 10
        for i, x in enumerate(hist):
            x0, x1 = i * bw + 2, (i + 1) * bw - 2
            bh = 34 * x['count'] / mx
            base = 48
            hit = x['to'] > lo and x['from'] <= hi
            c.create_rectangle(x0, base - bh, x1, base, fill=ACCENT if hit else BTN_ACTIVE, outline='')
            if x['count']:
                c.create_text((x0 + x1) / 2, base - bh - 7, text=str(x['count']), fill=SUB, font=('TkDefaultFont', 7))
            if i % 2 == 0:
                c.create_text((x0 + x1) / 2, 58, text=str(x['from']), fill=SUB, font=('TkDefaultFont', 8))

    def _refresh_cond_play(self):
        """「条件で選ぶ」のボタンの文言と有効/無効"""
        st = self.state or {}
        m = st.get('menu')
        at_menu, playing = bool((m or {}).get('at_menu')), bool((m or {}).get('local_session')) or bool((m or {}).get('jacket_loop'))
        ok = self.connected and not self.cmd_busy and (at_menu or playing)
        supported = {k: self._cond_supported(k) for k, _ in COND_KINDS}
        for k, rb in self.cond_btns.items():
            rb.config(state='normal' if (self.connected and supported[k]) else 'disabled')
        label, can = '▶  条件を選んでください', False
        k = self.cond_kind
        if k == 'tempo':
            v = self._tempo_val()
            if self.tempo_matches:
                label, can = f'▶  {v} BPM 前後の曲を再生({self.tempo_matches}曲)', True
            elif self.tempo_matches == 0:
                label = f'▶  {v} BPM 前後に該当する曲がありません'
            else:
                label = '▶  曲数を確認しています…'
        elif k:
            it = self._cond_selected()
            if it:
                label, can = f'▶  「{it["name"]}」を再生({it["count"]}曲)', True
        _en = bool(ok and can and supported.get(k, False))
        self.cond_play_btn.config(text=label, state='normal' if _en else 'disabled',
                                  bg=ACCENT if _en else BTN, activebackground=ACCENT if _en else BTN_ACTIVE)
        self._refresh_search_play()

    def on_cond_play(self):
        k = self.cond_kind
        if str(self.cond_play_btn.cget('state')) == 'disabled':
            return                      # ダブルクリック等で、ボタンが押せない状態のときは何もしない
        if k == 'tempo':
            self.send_cmd('source', kind='tempo', value=self._tempo_val())
            return
        it = self._cond_selected()
        if it:
            self.send_cmd('source', kind=it['kind'], value=it['value'])

    def _rebuild_source_buttons(self, sources):
        sources = [x for x in sources if not x.get('param')]   # 条件つきの音源は「条件で選ぶ」から
        kinds = tuple(x.get('kind') for x in sources)
        if kinds == self.src_kinds:
            return
        self.src_kinds = kinds
        for b in self.src_btns.values():
            b.destroy()
        self.src_btns = {}
        for x in sources:
            k = x.get('kind')
            b = self._button(self.src_box, '▶  ' + plain(x.get('label') or k), lambda k=k: self.on_source(k))
            b.pack(fill='x', padx=3, pady=3)
            self.src_btns[k] = b
            if k == 'random_all':
                # 全曲ランダムは、押すたびに「全曲から新しく選んだ500曲」で始まる。再生中でも、止めてからやり直す
                b2 = self._button(self.src_box, '🔀  シャッフルし直す(全曲から選び直して、最初から再生)', lambda: self.on_source('random_all'))
                b2.pack(fill='x', padx=3, pady=(0, 3))
                self.src_btns['random_all_reshuffle'] = b2
        self._bind_page_wheel(self._pg[0])

    def _refresh_sources(self):
        st = self.state or {}
        m = st.get('menu')
        if m is None:
            if self.connected:
                self.src_status.config(text='この Qji は音源の選択に未対応です。', fg=AMBER)
                self.src_note.config(text='qji.py を新しい版に更新してください。')
            else:
                self.src_status.config(text='Qji に接続していません。', fg=SUB)
                self.src_note.config(text='')
            for b in self.src_btns.values():
                b.config(state='disabled')
            self.menu_btn.config(state='disabled')
            self._refresh_cond_play()
            return
        self._rebuild_source_buttons(m.get('sources') or [])
        at_menu, pend = bool(m.get('at_menu')), m.get('pending')
        jl = bool(m.get('jacket_loop'))              # ターミナルの [J]/[N] のジャケット選曲の画面
        radio_on = bool(m.get('radio_active'))
        qobuz_on = bool(m.get('qobuz_active'))
        recv = m.get('receiver')                     # 'airplay' / 'dlna': AirPlay・DLNA の受信画面
        recv_name = plain(str(m.get('receiver_name') or ''))
        recv_err = m.get('receiver_error')           # 直前に受信を始められなかった理由(一定時間だけ)
        playing = bool(m.get('local_session')) or jl or radio_on or qobuz_on or bool(recv)
        labels = {x.get('kind'): plain(x.get('label') or x.get('kind')) for x in (m.get('sources') or [])}
        if pend:
            _pv = plain(m.get('pending_value') or '')
            self.src_status.config(text=(f'{COND_NAMES.get(pend, pend)}「{_pv}」を始めています…' if _pv
                                         else f'「{labels.get(pend, pend)}」を始めています…'), fg=ACCENT)
        elif at_menu and recv_err:
            self.src_status.config(text=f'受信を始められませんでした: {plain(str(recv_err))}', fg=AMBER)
        elif at_menu:
            self.src_status.config(text='メイン画面で待っています。音源を選んでください。', fg=ACCENT)
        elif jl and not m.get('local_session'):
            self.src_status.config(text='ターミナルのジャケット選曲の画面です。ここから音源を選ぶか、メニューに戻れます。', fg=ACCENT)
        elif recv == 'airplay':
            self.src_status.config(text=f'AirPlay の受信中です。iPhone / Mac の AirPlay の出力先で「{recv_name or "Qji"}」を選んで、再生してください。', fg=ACCENT)
        elif recv == 'dlna':
            self.src_status.config(text=f'DLNA/UPnP の受信中です。BubbleUPnP などのアプリで、再生先に「{recv_name or "Qji"}」を選んで、再生してください。', fg=ACCENT)
        elif qobuz_on:
            self.src_status.config(text='Qobuz画面です。曲はブラウザー画面で選びます(再生・音場は、ここや各種操作タブから)。', fg=ACCENT)
        elif radio_on:
            self.src_status.config(text='ラジオを再生中です。', fg=ACCENT)
        elif playing:
            self.src_status.config(text='ローカル音源を再生中です。', fg=ACCENT)
        else:
            self.src_status.config(text='Qji はいま別の画面です。', fg=AMBER)
        if at_menu or playing:
            self.src_note.config(text=('AirPlay・DLNA の受信中に別の音源を選ぶと、受信を止めてから始めます(音は、送る側の機器で再生・停止します)。' if recv else
                                       'Qobuz画面から別の音源を選ぶと、Qobuzを終了(ブラウザーも閉じる)してから始めます。' if qobuz_on else
                                       '再生中に音源を選ぶと、いまの再生を止めてから選んだ音源を始めます。') if playing else
                                  'AirPlay・DLNA は、始めると受信待機になります。再生は iPhone / Mac / BubbleUPnP などの側で行います。')
        else:
            self.src_note.config(text='設定メニューなどの画面にいるときは、ターミナルで操作を終えて\n'
                                      'メイン画面に戻ると、ここから音源を選べるようになります。')
        ok = self.connected and not self.cmd_busy and (at_menu or playing)
        for b in self.src_btns.values():
            b.config(state='normal' if ok else 'disabled')
        self.menu_btn.config(state='normal' if (self.connected and not self.cmd_busy and playing) else 'disabled')
        self._refresh_cond_play()
        self._jk_refresh()

    # ---------- ジャケットから選ぶ(ターミナルの [J] / [N] と同じアルバム一覧を、GUIで表示) ----------
    JK_THUMB = 96
    JK_CELL_W, JK_CELL_H = 112, 138
    JK_SCOPES = [('all', '全アルバム'), ('recent', '最近追加'), ('composer', '作曲家'), ('performer', '演奏者'),
                 ('conductor', '指揮者'), ('genre', 'ジャンル'), ('mood', 'ムード'), ('keyword', 'キーワード')]
    JK_SORTS = [('count', '曲数が多い順'), ('name', '名前順'), ('added', '追加が新しい順')]

    def _build_jacket(self, page):
        self.jk_albums, self.jk_view, self.jk_sel, self.jk_picked = [], [], None, []
        self.jk_seq, self.jk_imgs, self.jk_asked, self.jk_cell_of = 0, {}, set(), {}
        self.jk_cols, self.jk_opts_map, self.jk_scope_loaded = 1, {}, None
        self.jk_lay_after = None
        self.jk_tq = queue.Queue()
        self.jk_frame = self._frame('ジャケットから選ぶ', page)
        f = self.jk_frame
        self.jk_status = self._label(f, 'ジャケット画像のあるアルバムを一覧にします。「表示」を押してください。', fg=SUB, size=10,
                                     anchor='w', justify='left', wraplength=540)
        self.jk_status.pack(fill='x')
        row = tk.Frame(f, bg=PANEL)
        row.pack(fill='x', pady=(6, 2))
        self.jk_scope_var = tk.StringVar(value=self.JK_SCOPES[0][1])
        self.jk_scope_cb = ttk.Combobox(row, textvariable=self.jk_scope_var, values=[n for _, n in self.JK_SCOPES],
                                        state='readonly', width=10)
        self.jk_scope_cb.pack(side='left')
        self.jk_scope_cb.bind('<<ComboboxSelected>>', lambda e: self._jk_scope_changed())
        self.jk_val_var = tk.StringVar()
        self.jk_val_cb = ttk.Combobox(row, textvariable=self.jk_val_var, width=26)
        self.jk_n_var = tk.StringVar(value='10')
        self.jk_n_sp = tk.Spinbox(row, from_=1, to=100, width=4, textvariable=self.jk_n_var, bg=BTN, fg=FG,
                                  buttonbackground=BTN, relief='flat', insertbackground=FG)
        self.jk_n_lbl = self._label(row, 'セット', fg=SUB, size=10)
        self.jk_show_btn = self._button(row, '表示', self._jk_show, bg=ACCENT, pady=3)
        self.jk_show_btn.pack(side='right')
        row2 = tk.Frame(f, bg=PANEL)
        row2.pack(fill='x', pady=(2, 4))
        self._label(row2, '並び順', fg=SUB, size=10).pack(side='left')
        self.jk_sort_var = tk.StringVar(value=self.JK_SORTS[0][1])
        self.jk_sort_cb = ttk.Combobox(row2, textvariable=self.jk_sort_var, values=[n for _, n in self.JK_SORTS],
                                       state='readonly', width=14)
        self.jk_sort_cb.pack(side='left', padx=(6, 0))
        self.jk_sort_cb.bind('<<ComboboxSelected>>', lambda e: self._jk_resort())
        self._jk_scope_changed(load=False)
        gf = tk.Frame(f, bg=PANEL)
        gf.pack(fill='both', expand=True)
        self.jk_canvas = tk.Canvas(gf, bg=BG, height=300, highlightthickness=0, yscrollincrement=40)
        sb = tk.Scrollbar(gf, orient='vertical', command=self.jk_canvas.yview, bg=BTN, troughcolor=BG, relief='flat')
        self.jk_canvas.configure(yscrollcommand=lambda a, b: (sb.set(a, b), self._jk_load_visible()))
        sb.pack(side='right', fill='y')
        self.jk_canvas.pack(side='left', fill='both', expand=True)
        self.jk_canvas.bind('<Configure>', lambda e: self._jk_layout_later())
        self.jk_canvas.bind('<Button-1>', self._jk_on_click)
        self.jk_canvas.bind('<MouseWheel>', lambda e: self.jk_canvas.yview_scroll(-1 if e.delta > 0 else 1, 'units'))
        self.jk_canvas.bind('<Button-4>', lambda e: self.jk_canvas.yview_scroll(-1, 'units'))
        self.jk_canvas.bind('<Button-5>', lambda e: self.jk_canvas.yview_scroll(1, 'units'))
        self.jk_det = self._label(f, '(アルバムをクリックして選び、下の「このアルバムを再生」か「予約に追加」を押します。Ctrl+クリックで複数を選べます)', fg=SUB, size=10,
                                  anchor='w', justify='left', wraplength=540)
        self.jk_det.pack(fill='x', pady=(8, 4))
        bf = tk.Frame(f, bg=PANEL)
        bf.pack(fill='x')
        self.jk_play_btn = self._button(bf, '▶  このアルバムを再生', self._jk_play, bg=ACCENT)
        self.jk_play_btn.pack(side='left', fill='x', expand=True, padx=(0, 4))
        self.jk_pick_btn = self._button(bf, '開始曲を選んで再生…', self._jk_pick_start)
        self.jk_pick_btn.pack(side='left', fill='x', expand=True, padx=(4, 0))
        bf2 = tk.Frame(f, bg=PANEL)
        bf2.pack(fill='x', pady=(6, 0))
        self.jk_queue_btn = self._button(bf2, '＋  予約に追加', self._jk_queue_add)
        self.jk_queue_btn.pack(side='left', fill='x', expand=True, padx=(0, 4))
        self.jk_menu_btn = self._button(bf2, '■  再生を止める', self.on_to_menu)
        self.jk_menu_btn.pack(side='left', fill='x', expand=True, padx=(4, 0))
        self.jk_qhead = self._label(f, '予約', fg=SUB, size=10, anchor='w', justify='left', wraplength=540)
        self.jk_qhead.pack(fill='x', pady=(10, 2))
        qf = tk.Frame(f, bg=PANEL)
        qf.pack(fill='x')
        qsb = tk.Scrollbar(qf, orient='vertical', bg=BTN, troughcolor=BG, relief='flat')
        self.jk_qlist = tk.Listbox(qf, bg=BG, fg=FG, selectbackground=ACCENT, selectforeground=FG, highlightthickness=0,
                                   relief='flat', height=4, activestyle='none', exportselection=False, yscrollcommand=qsb.set)
        qsb.config(command=self.jk_qlist.yview)
        qsb.pack(side='right', fill='y')
        self.jk_qlist.pack(side='left', fill='x', expand=True)
        self.jk_qcache = None
        self.jk_qlist.bind('<<ListboxSelect>>', lambda e: self._jk_refresh())
        qb = tk.Frame(f, bg=PANEL)
        qb.pack(fill='x', pady=(4, 0))
        self.jk_q_up = self._button(qb, '↑', lambda: self._jk_q_move(-1), pady=4)
        self.jk_q_dn = self._button(qb, '↓', lambda: self._jk_q_move(1), pady=4)
        self.jk_q_del = self._button(qb, '削除', self._jk_q_remove, pady=4)
        self.jk_q_clr = self._button(qb, '全部消す', lambda: self.send_cmd('queue_clear'), pady=4)
        self.jk_q_now = self._button(qb, '▶ 予約を再生', lambda: self.send_cmd('queue_play_now'), bg=ACCENT, pady=4)
        for w in (self.jk_q_up, self.jk_q_dn, self.jk_q_del, self.jk_q_clr):
            w.pack(side='left', padx=(0, 4))
        self.jk_q_now.pack(side='right')
        self._make_gapless(f, 'jk')
        self.jk_folder_btn = self._button(f, '📁  いまの曲のフォルダーを再生(終わったら元の再生に戻る)', self.on_folder_mode)
        self.jk_folder_btn.pack(fill='x', pady=(10, 0))
        threading.Thread(target=self._jk_thumb_worker, daemon=True).start()
        self._jk_refresh()

    # --- 絞り込み ---
    def _jk_scope(self):
        name = self.jk_scope_var.get()
        return next((k for k, n in self.JK_SCOPES if n == name), 'all')

    def _jk_scope_changed(self, load=True):
        sc = self._jk_scope()
        for w in (self.jk_val_cb, self.jk_n_sp, self.jk_n_lbl):
            w.pack_forget()
        if sc in ('composer', 'performer', 'conductor', 'genre', 'mood', 'keyword'):
            self.jk_val_var.set('')
            self.jk_val_cb.config(values=[], state='normal' if sc == 'keyword' else 'readonly')
            self.jk_val_cb.pack(side='left', padx=(8, 0))
            if sc != 'keyword' and load:
                self._jk_fetch_opts(sc)
        elif sc == 'recent':
            self.jk_n_sp.pack(side='left', padx=(8, 2))
            self.jk_n_lbl.pack(side='left')

    def _jk_fetch_opts(self, kind):
        info = read_info()
        if not info:
            return

        def work():
            try:
                r = QjiClient(info).request('POST', '/cmd', dict(action='source_options', kind=kind), timeout=20)
                self.q.put(('jk_opts', kind, r))
            except Exception as e:
                self.q.put(('jk_opts', kind, {'result': 'error', 'error': str(e)}))
        threading.Thread(target=work, daemon=True).start()

    # --- 一覧の取得(集計に時間がかかるときは、くり返し問い合わせる) ---
    def _jk_request(self):
        sc = self._jk_scope()
        if sc == 'all':
            return dict(action='jacket_albums', scope='all')
        if sc == 'recent':
            try:
                n = int(self.jk_n_var.get())
            except ValueError:
                return None
            return dict(action='jacket_albums', scope='recent', n=max(1, min(100, n)))
        raw = self.jk_val_var.get().strip()
        if not raw:
            return None
        val = self.jk_opts_map.get(raw, raw)
        return dict(action='jacket_albums', scope='filter', filters={sc: val})

    def _jk_show(self, refresh=False):
        req = self._jk_request()
        if req is None:
            self.jk_status.config(text='条件の値を選んでください(キーワードは入力してください)。', fg=AMBER)
            return
        if refresh:
            req['refresh'] = True
        info = read_info()
        if not info:
            self.jk_status.config(text='Qji に接続できません。', fg=AMBER)
            return
        self.jk_seq += 1
        seq = self.jk_seq
        self.jk_status.config(text='ジャケットを集めています…', fg=SUB)
        self.jk_show_btn.config(state='disabled')

        def work():
            try:
                t0 = time.time()
                while time.time() - t0 < 900 and not self.stop_ev.is_set() and self.jk_seq == seq:
                    r = QjiClient(info).request('POST', '/cmd', req, timeout=30)
                    if r.get('result') == 'pending':
                        self.q.put(('jk_prog', seq, r.get('elapsed', 0)))
                        time.sleep(0.8)
                        continue
                    self.q.put(('jk_done', seq, r))
                    return
            except Exception as e:
                self.q.put(('jk_err', seq, str(e)))
        threading.Thread(target=work, daemon=True).start()

    def _jk_message(self, m):
        kind = m[0]
        if kind == 'jk_prog':
            if m[1] == self.jk_seq:
                self.jk_status.config(text=f'ジャケットを集めています… {int(m[2])}秒'
                                           '(大きなライブラリーでは、初回に時間がかかります)', fg=SUB)
        elif kind == 'jk_done':
            if m[1] != self.jk_seq:
                return
            self.jk_show_btn.config(state='normal')
            r = m[2]
            if r.get('result') != 'ok':
                err = r.get('error')
                self.jk_status.config(fg=AMBER, text={
                    'no_database': '音楽データベースが見つかりません。先に音楽ライブラリーを構築してください。',
                    'invalid_kind': 'この Qji は、ジャケット選曲にまだ対応していません。qji.py を更新してください。',
                    'invalid_value': '条件の値が正しくありません。',
                }.get(err, f"一覧を作れませんでした: {err} {r.get('detail', '')}"))
                return
            self.jk_albums = r.get('albums') or []
            self.jk_sel, self.jk_picked = None, []
            self.jk_imgs_scope = r.get('scope')
            note = '(上限 %d 件まで表示)' % len(self.jk_albums) if r.get('truncated') else ''
            self.jk_status.config(fg=SUB, text=(f"{len(self.jk_albums)} アルバム {note}  ※ジャケット画像のあるアルバムだけです"
                                                if self.jk_albums else 'ジャケット画像のあるアルバムが見つかりませんでした。'))
            if r.get('scope') == 'recent':
                self.jk_sort_var.set(dict(self.JK_SORTS)['added'])
            elif self.jk_sort_var.get() == dict(self.JK_SORTS)['added'] and r.get('scope') != 'recent':
                pass
            self._jk_resort()
            self.jk_det.config(text='(アルバムをクリックして選び、下の「このアルバムを再生」か「予約に追加」を押します。Ctrl+クリックで複数を選べます)')
            self._jk_refresh()
        elif kind == 'jk_err':
            if m[1] == self.jk_seq:
                self.jk_show_btn.config(state='normal')
                self.jk_status.config(text=f'通信エラー: {m[2]}', fg=AMBER)
        elif kind == 'jk_thumb':
            self._jk_thumb_ready(m[1], m[2])
        elif kind == 'jk_opts':
            if m[1] != self._jk_scope():
                return
            r = m[2]
            if r.get('result') != 'ok':
                self.jk_status.config(text=f"候補を取得できませんでした: {r.get('error')}", fg=AMBER)
                return
            self.jk_opts_map = {}
            vals = []
            for o in (r.get('options') or []):
                nm = plain(str(o.get('value')))
                disp = f"{nm}   ({o.get('count')}曲)"
                self.jk_opts_map[disp] = o.get('value')
                vals.append(disp)
            self.jk_val_cb.config(values=vals)
        elif kind == 'jk_tracks':
            self._jk_tracks_dialog(m[1], m[2])
        elif kind == 'jk_tracks_err':
            self.set_status(f'曲の一覧を取得できませんでした: {m[1]}')

    # --- 並べ替えと、格子の描画(必要な分のジャケットだけ読み込む) ---
    def _jk_resort(self):
        key = next((k for k, n in self.JK_SORTS if n == self.jk_sort_var.get()), 'count')
        a = list(self.jk_albums)
        if key == 'name':
            a.sort(key=lambda x: (x.get('name') or '').lower())
        elif key == 'added':
            a.sort(key=lambda x: -(x.get('added') or 0))
        else:
            a.sort(key=lambda x: (-x.get('count', 0), x.get('name') or ''))
        keep = [x['folder'] for x in self.jk_picked]
        self.jk_view = a
        self.jk_picked = [x for f_ in keep for x in a if x['folder'] == f_]
        self.jk_sel = self.jk_picked[-1] if self.jk_picked else None
        self._jk_layout()
        self.jk_canvas.yview_moveto(0)
        self._jk_load_visible()

    def _jk_layout_later(self):
        if self.jk_lay_after:
            self.root.after_cancel(self.jk_lay_after)
        self.jk_lay_after = self.root.after(120, self._jk_layout)

    def _jk_layout(self):
        self.jk_lay_after = None
        c = self.jk_canvas
        w = max(c.winfo_width(), self.JK_CELL_W)
        cols = max(1, w // self.JK_CELL_W)
        self.jk_cols = cols
        c.delete('all')
        self.jk_cell_of = {}
        T = self.JK_THUMB
        for i, a in enumerate(self.jk_view):
            x, y = (i % cols) * self.JK_CELL_W, (i // cols) * self.JK_CELL_H
            c.create_rectangle(x + 8, y + 4, x + 8 + T, y + 4 + T, fill=BTN, outline='', tags=(f'ph{i}',))
            nm = plain(a.get('name') or '')
            c.create_text(x + self.JK_CELL_W // 2, y + T + 8, text=(nm[:34] + '…') if len(nm) > 34 else nm, fill=FG,
                          width=self.JK_CELL_W - 10, anchor='n', font=('TkDefaultFont', 8), justify='center')
            self.jk_cell_of.setdefault(a.get('cover'), []).append(i)
        rows = (len(self.jk_view) + cols - 1) // cols
        c.configure(scrollregion=(0, 0, cols * self.JK_CELL_W, max(rows * self.JK_CELL_H, 1)))
        for path, im in self.jk_imgs.items():
            self._jk_put_image(path)
        self._jk_draw_sel()
        self._jk_load_visible()

    def _jk_put_image(self, path):
        im = self.jk_imgs.get(path)
        if im is None:
            return
        T = self.JK_THUMB
        for i in self.jk_cell_of.get(path, []):
            x, y = (i % self.jk_cols) * self.JK_CELL_W, (i // self.jk_cols) * self.JK_CELL_H
            self.jk_canvas.delete(f'ph{i}')
            self.jk_canvas.create_image(x + 8 + T // 2, y + 4 + T // 2, image=im, tags=(f'im{i}',))
        self.jk_canvas.tag_lower('sel')

    def _jk_draw_sel(self):
        c = self.jk_canvas
        c.delete('sel')
        for n, a in enumerate(self.jk_picked):
            try:
                i = self.jk_view.index(a)
            except ValueError:
                continue
            x, y = (i % self.jk_cols) * self.JK_CELL_W, (i // self.jk_cols) * self.JK_CELL_H
            c.create_rectangle(x + 2, y + 1, x + self.JK_CELL_W - 2, y + self.JK_CELL_H - 2, outline=ACCENT, width=3, tags=('sel',))
            if len(self.jk_picked) > 1:     # 予約する順番
                c.create_text(x + 16, y + 14, text=str(n + 1), fill=FG, font=('TkDefaultFont', 10, 'bold'), tags=('sel',))

    def _jk_load_visible(self):
        c = self.jk_canvas
        if not self.jk_view:
            return
        top = c.canvasy(0)
        h = max(c.winfo_height(), 1)
        r0 = max(0, int(top // self.JK_CELL_H) - 1)
        r1 = int((top + h) // self.JK_CELL_H) + 1
        for r in range(r0, r1 + 1):
            for col in range(self.jk_cols):
                i = r * self.jk_cols + col
                if 0 <= i < len(self.jk_view):
                    p = self.jk_view[i].get('cover')
                    if p and p not in self.jk_asked:
                        self.jk_asked.add(p)
                        self.jk_tq.put(p)

    def _jk_thumb_worker(self):
        while not self.stop_ev.is_set():
            try:
                p = self.jk_tq.get(timeout=0.5)
            except queue.Empty:
                continue
            png = None
            try:
                if os.path.getsize(p) <= 30 * 1024 * 1024:
                    with open(p, 'rb') as fh:
                        png = make_jacket_png(fh.read(), self.JK_THUMB)
                    if png is not None and len(png) > 300000:     # Pillow が無く、縮小できなかった大きな画像は出さない
                        png = None
            except Exception:
                png = None
            self.q.put(('jk_thumb', p, png))

    def _jk_thumb_ready(self, path, png):
        if png is None:
            return
        import base64
        try:
            self.jk_imgs[path] = tk.PhotoImage(data=base64.b64encode(png))
        except tk.TclError:
            return
        self._jk_put_image(path)

    # --- 選択・再生 ---
    def _jk_index_at(self, e):
        c = self.jk_canvas
        col = int(c.canvasx(e.x) // self.JK_CELL_W)
        row = int(c.canvasy(e.y) // self.JK_CELL_H)
        i = row * self.jk_cols + col
        return i if (0 <= col < self.jk_cols and 0 <= i < len(self.jk_view)) else None

    def _jk_on_click(self, e):
        i = self._jk_index_at(e)
        if i is not None:
            self._jk_select(i, add=bool(getattr(e, 'state', 0) & 0x4))   # Ctrl+クリック=複数選択

    def _jk_select(self, i, add=False):
        if not (0 <= i < len(self.jk_view)):
            return
        a = self.jk_view[i]
        if add:
            if a in self.jk_picked:
                self.jk_picked.remove(a)
            else:
                self.jk_picked.append(a)
        else:
            self.jk_picked = [a]
        self.jk_sel = self.jk_picked[-1] if self.jk_picked else None
        if len(self.jk_picked) > 1:
            names = '、'.join(plain(x.get('name') or '') for x in self.jk_picked[:4]) + (' …' if len(self.jk_picked) > 4 else '')
            self.jk_det.config(text=f"{len(self.jk_picked)} アルバムを選択中: {names}\n(「＋ 予約に追加」で、選んだ順に予約します)", fg=FG)
        elif self.jk_sel:
            a = self.jk_sel
            sub = plain(a.get('sub') or '')
            self.jk_det.config(text=f"{plain(a.get('name') or '')}\n" + (f'{sub}  ・  ' if sub else '') +
                                    f"{a.get('count', '?')}曲  ・  {os.path.basename(str(a.get('folder')).rstrip('/'))}", fg=FG)
        else:
            self.jk_det.config(text='(アルバムをクリックして選び、下の「このアルバムを再生」か「予約に追加」を押します。Ctrl+クリックで複数を選べます)', fg=SUB)
        self._jk_draw_sel()
        self._jk_refresh()

    def _jk_can_start(self):
        st = self.state or {}
        m = st.get('menu') or {}
        return (self.connected and not self.cmd_busy and
                bool(m.get('at_menu') or m.get('local_session') or m.get('jacket_loop')))

    def _jk_supported(self):
        m = (self.state or {}).get('menu') or {}
        return any(x.get('kind') == 'album' for x in (m.get('sources') or []))

    def _jk_refresh(self):
        if not hasattr(self, 'jk_play_btn'):
            return
        st = self.state or {}
        m = st.get('menu') or {}
        sup = self._jk_supported()
        ok = self._jk_can_start() and sup and self.jk_sel is not None
        self.jk_play_btn.config(state='normal' if ok else 'disabled')
        self.jk_pick_btn.config(state='normal' if ok else 'disabled')
        self.jk_show_btn.config(state='normal' if (self.connected and sup) else 'disabled')
        busy = bool(m.get('local_session') or m.get('jacket_loop'))
        self.jk_menu_btn.config(state='normal' if (self.connected and not self.cmd_busy and busy) else 'disabled')
        free = self.connected and not self.cmd_busy
        qok = free and sup and bool(self.jk_picked) and bool(m.get('at_menu') or m.get('local_session')) and not m.get('jacket_loop')
        self.jk_queue_btn.config(state='normal' if qok else 'disabled',
                                 text=f'＋  予約に追加({len(self.jk_picked)}件)' if len(self.jk_picked) > 1
                                 else '＋  予約に追加')
        self._folder_refresh()
        self._jk_refresh_queue(m, free)
        if self.connected and not sup and st.get('menu') is not None:
            self.jk_status.config(text='この Qji は、ジャケット選曲にまだ対応していません。qji.py を更新してください。', fg=AMBER)
        elif sup and '対応していません' in self.jk_status.cget('text'):
            self.jk_status.config(text='ジャケット画像のあるアルバムを一覧にします。「表示」を押してください。', fg=SUB)


    # --- 予約 / フォルダー再生 ---
    def _folder_refresh(self):
        m = (self.state or {}).get('menu') or {}
        ok = (self.connected and not self.cmd_busy and bool(m.get('local_session')) and not m.get('folder_mode'))
        for b in (getattr(self, 'folder_btn', None), getattr(self, 'jk_folder_btn', None)):
            if b is not None:
                b.config(state='normal' if ok else 'disabled')

    def on_folder_mode(self):
        self.send_cmd('folder_mode')

    def _jk_refresh_queue(self, m, free):
        q = m.get('queue') or []
        key = (tuple((x.get('name'), x.get('count'), x.get('start')) for x in q), bool(m.get('queue_run')))
        if key != self.jk_qcache:
            self.jk_qcache = key
            sel = self.jk_qlist.curselection()
            self.jk_qlist.delete(0, 'end')
            for n, x in enumerate(q, 1):
                st = f"({x['start']}曲目から)" if x.get('start') else ''
                self.jk_qlist.insert('end', f"{n}.  {plain(x.get('name') or '')}  {st}  {x.get('count', '?')}曲")
            if sel and sel[0] < len(q):
                self.jk_qlist.selection_set(sel[0])
        if not q:
            note = '予約はありません。アルバムを選んで「予約に追加」してください。'
        elif m.get('queue_run'):
            note = f'予約 {len(q)} 件 — いまのアルバムが終わると、自動で次へ進みます。'
        elif m.get('local_session'):
            note = f'予約 {len(q)} 件 — いまの再生は終わらないので、「予約を再生」で始めます(いまの再生は止まります)。'
        else:
            note = f'予約 {len(q)} 件 — 「▶ 予約を再生」で、先頭から順に始めます。'
        self.jk_qhead.config(text=note)
        sel = self.jk_qlist.curselection()
        have = bool(q)
        self.jk_q_clr.config(state='normal' if (free and have) else 'disabled')
        self.jk_q_del.config(state='normal' if (free and sel) else 'disabled')
        self.jk_q_up.config(state='normal' if (free and sel and sel[0] > 0) else 'disabled')
        self.jk_q_dn.config(state='normal' if (free and sel and sel[0] < len(q) - 1) else 'disabled')
        self.jk_q_now.config(state='normal' if (free and have and (m.get('at_menu') or m.get('local_session')) and not m.get('queue_run')
                                                 and not m.get('jacket_loop')) else 'disabled')

    def _jk_queue_add(self):
        if not self.jk_picked:
            return
        self.send_cmd('queue_add', items=[{'folder': a['folder'], 'name': a.get('name') or ''} for a in self.jk_picked])

    def _jk_q_move(self, d):
        sel = self.jk_qlist.curselection()
        if sel:
            self.send_cmd('queue_move', index=sel[0], to=sel[0] + d)
            self.jk_qlist.selection_clear(0, 'end')
            self.jk_qlist.selection_set(max(0, sel[0] + d))

    def _jk_q_remove(self):
        sel = self.jk_qlist.curselection()
        if sel:
            self.send_cmd('queue_remove', index=sel[0])

    def _jk_play(self, start=None):
        a = self.jk_sel
        if not a or not self._jk_can_start():
            return
        kw = {'kind': 'album', 'value': a['folder']}
        if start:
            kw['start'] = int(start)
        self.send_cmd('source', **kw)

    def _jk_pick_start(self):
        a = self.jk_sel
        info = read_info()
        if not a or not info or not self._jk_can_start():
            return
        self.set_status('曲の一覧を取得しています…')

        def work():
            try:
                r = QjiClient(info).request('POST', '/cmd', dict(action='jacket_tracks', folder=a['folder']), timeout=30)
                if r.get('result') == 'ok':
                    self.q.put(('jk_tracks', a, r))
                else:
                    self.q.put(('jk_tracks_err', str(r.get('error'))))
            except Exception as e:
                self.q.put(('jk_tracks_err', str(e)))
        threading.Thread(target=work, daemon=True).start()

    def _jk_tracks_dialog(self, a, r):
        self.set_status('')
        top = tk.Toplevel(self.root)
        _match_topmost(top, self.root)
        self.jk_dialog = top
        top.title('開始曲を選ぶ')
        top.configure(bg=PANEL)
        top.transient(self.root)
        self._label(top, plain(a.get('name') or ''), bold=True, anchor='w', wraplength=420, justify='left').pack(fill='x', padx=12, pady=(10, 4))
        lf = tk.Frame(top, bg=PANEL)
        lf.pack(fill='both', expand=True, padx=12)
        sb = tk.Scrollbar(lf, orient='vertical')
        lb = tk.Listbox(lf, bg=BG, fg=FG, selectbackground=ACCENT, selectforeground=FG, highlightthickness=0,
                        relief='flat', width=52, height=14, activestyle='none', yscrollcommand=sb.set, exportselection=False)
        sb.config(command=lb.yview)
        sb.pack(side='right', fill='y')
        lb.pack(side='left', fill='both', expand=True)
        for t in r.get('tracks') or []:
            lb.insert('end', f"{t['n']:>2}.  {plain(t.get('title') or '')}" + (f"  —  {plain(t['artist'])}" if t.get('artist') else ''))
        lb.selection_set(0)
        self.jk_dialog_lb = lb

        def go(e=None):
            sel = lb.curselection()
            n = (sel[0] + 1) if sel else 1
            top.destroy()
            self._jk_play(start=n)
        lb.bind('<Double-Button-1>', go)
        bf = tk.Frame(top, bg=PANEL)
        bf.pack(fill='x', padx=12, pady=10)
        self._button(bf, '▶  この曲から再生', go, bg=ACCENT).pack(side='left', fill='x', expand=True, padx=(0, 4))
        self._button(bf, 'やめる', top.destroy).pack(side='left', fill='x', expand=True, padx=(4, 0))
        self.jk_dialog_go = go

    def on_source(self, kind):
        self.send_cmd('source', kind=kind)

    def on_to_menu(self):
        self.send_cmd('to_menu')

    # ---------- スレッド連携 ----------
    def _poll_loop(self):
        while not self.stop_ev.is_set():
            info = read_info()
            st, err = None, None
            if info:
                try:
                    st = QjiClient(info).request('GET', '/api/state', timeout=4)
                except urllib.error.HTTPError as e:
                    err = f'HTTP {e.code}'
                except Exception as e:
                    err = str(e)
            self.q.put(('state', st, err))
            self.stop_ev.wait(1.0)

    def _pump(self):
        try:
            while True:
                m = self.q.get_nowait()
                if m[0] == 'state':
                    if m[1] is None and self.connected and self.misses < 4:
                        # 一時的な途切れ(音場切替中など)では、画面を消さずに様子を見る
                        self.misses += 1
                        self.conn_lbl.config(text='◌ 再接続中…', fg=AMBER)
                    else:
                        self.misses = 0
                        self.apply_state(m[1], m[2])
                elif m[0] == 'dacs':
                    self._fill_dacs(m[1])
                elif m[0] == 'jacket':
                    self._show_jacket(m[1])
                elif m[0] == 'field_done':
                    self.set_status(self._field_message(m[1]))
                    if m[1].get('field'):
                        self._apply_field(m[1]['field'])
                elif m[0] == 'field_err':
                    self.set_status(f'通信エラー: {m[1]}')
                elif m[0] == 'filter_done':
                    self.set_status(self._filter_message(m[1]))
                    self._apply_filter(m[1].get('filter'))
                elif m[0] == 'filter_err':
                    self.set_status(f'通信エラー: {m[1]}')
                elif m[0] == 'opts':
                    self._on_opts(m[1], m[2], m[3])
                elif m[0] == 'opts_err':
                    if m[1] == self.cond_kind:
                        self.cond_info.config(text=f'候補を取得できませんでした: {m[2]}', fg=AMBER)
                elif m[0] == 'prev':
                    self._on_prev(m[1], m[2], m[3])
                elif m[0] == 'prev_err':
                    if m[1] == self.prev_seq and m[2] == self.srch_kind:
                        self.prev_res = None
                        self.srch_info.config(text=f'調べられませんでした: {m[3]}', fg=AMBER)
                        self._refresh_search_play()
                elif m[0] == 'mopts':
                    self._on_mopts(m[1], m[2])
                elif m[0] == 'favs':
                    self._on_favs(m[1])
                elif m[0] == 'favs_err':
                    if self.srch_kind == 'favorites':
                        self.srch_info.config(text=f'お気に入りを取得できませんでした: {m[1]}', fg=AMBER)
                elif m[0] in ('jk_prog', 'jk_done', 'jk_err', 'jk_thumb', 'jk_opts', 'jk_tracks', 'jk_tracks_err'):
                    self._jk_message(m)
                elif m[0] == 'gen':
                    self._on_gen(m[1], m[2])
                elif m[0] == 'gen_err':
                    if m[1] == 'dac_list':
                        self.dac_fetching = False
                        self.dac_loaded = True
                        self.dac_sel.config(values=[])
                        self.dac_sel.set('')
                        self.refresh_buttons()
                    if m[1] == 'radio_list':
                        self.radio_fetching = False
                        self.radio_retry_at = time.time() + 10.0     # 失敗したら少し間をあけて読み直す
                    self.set_status(f'通信エラー: {m[2]}')
                elif m[0] == 'cmd_done':
                    self.cmd_busy = False
                    if m[1] == 'gapless' and isinstance(m[3], dict) and 'gapless' in m[3] and isinstance(self.state, dict):
                        self.state['gapless'] = bool(m[3]['gapless'])
                    if m[1] == 'dac_set':
                        self.dac_loaded = False      # 候補の「◀ 現在」の印を取り直す
                        if isinstance(m[3], dict) and 'output' in m[3] and isinstance(self.state, dict):
                            self.state['output'] = m[3]['output']
                    self.set_status(self._cmd_message(m[1], m[2], m[3]))
                    self.refresh_buttons()
                elif m[0] == 'cmd_err':
                    self.cmd_busy = False
                    if m[1] == 'quit':        # 終了の最中に接続が切れた(終了できたかは、接続の状態で分かる)
                        self.quit_requested = False
                    self.set_status(f'通信エラー: {m[2]}')
                    self.refresh_buttons()
        except queue.Empty:
            pass
        if not self.stop_ev.is_set():
            self.root.after(100, self._pump)

    def on_close(self):
        self.stop_ev.set()
        self.root.destroy()


def main():
    if '--version' in sys.argv:
        print(f'QjiDSP コントロール {GUI_VERSION}')
        return
    if '--install-launcher' in sys.argv:
        print('メニューに登録しました:', install_launcher())
        print('アプリケーションメニューの「サウンドとビデオ」などに「QjiDSP コントロール」が現れます。')
        return
    if '--uninstall-launcher' in sys.argv:
        print('登録を解除しました。' if uninstall_launcher() else '登録は見つかりませんでした。')
        return
    root = tk.Tk()
    App(root)
    root.mainloop()


if __name__ == '__main__':
    main()
