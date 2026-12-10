# Sonia Intelligence System — 設計書
## 奏在 (Sonia) 音楽的美学AI v1.0

---

## ビジョン

> 「AIが骨格を作り、人間の耳が魂を入れる」

Sonia Intelligenceは、単なるオーディオプレーヤーではなく、  
**Yasuhitoの音楽的美学を学習し、その耳の好みを宿したAI**である。

使うたびに深化し、長期的には新しい曲を再生した瞬間に  
すでに「あなたの音」で鳴り始める状態を目指す。

---

## システムアーキテクチャ

```
┌────────────────────────────────────────────────────────┐
│                  Sonia Intelligence                    │
│                                                        │
│  ┌──────────────┐    ┌──────────────────────────────┐  │
│  │  楽曲メタDB   │───▶│   AI Profile Generator       │  │
│  │ (music_db)   │    │   (Claude API連携)            │  │
│  └──────────────┘    └──────────────┬───────────────┘  │
│                                     │ 初期プロファイル   │
│  ┌──────────────┐                   ▼                  │
│  │  Profile DB  │◀──────── ┌─────────────────┐        │
│  │ (JSON/SQLite)│          │  Acoustic Space  │        │
│  └──────┬───────┘          │  Models          │        │
│         │                  │  (ホール物理モデル)│        │
│         │ 現在のパラメータ  └─────────────────┘        │
│         ▼                                              │
│  ┌──────────────┐    ┌──────────────────────────────┐  │
│  │Filter Builder│───▶│    ffmpeg Filter Chain       │  │
│  │              │    │    (動的生成)                 │  │
│  └──────────────┘    └──────────────┬───────────────┘  │
│                                     │                  │
│                                     ▼                  │
│                              ┌─────────────┐           │
│                              │    再生      │           │
│                              │  (Sonia本体) │           │
│                              └──────┬──────┘           │
│                                     │                  │
│  ┌──────────────────────────────────▼──────────────┐   │
│  │           Feedback Loop                         │   │
│  │  自然言語入力 → パラメータ差分 → 即時反映        │   │
│  │  "ピアノをもっと前に" → EQ 2kHz +2dB ...        │   │
│  │  蓄積 → Profile DB更新 → 類似楽曲へ汎化         │   │
│  └─────────────────────────────────────────────────┘   │
└────────────────────────────────────────────────────────┘
```

---

## モジュール構成

```
sonia_intelligence/
├── DESIGN.md                  # 本設計書
├── __init__.py
│
├── profile_db.py              # プロファイルDB管理 (JSON)
├── genre_presets.py           # ジャンル別初期プリセット
├── acoustic_spaces.py         # ホール・音響空間物理モデル
├── feedback_interpreter.py    # 自然言語 → パラメータ変換
├── filter_builder.py          # ffmpegフィルターチェーン生成
└── ai_profiler.py             # Claude API連携・初期プロファイル生成
```

---

## 音響パラメータ体系

### EQ層 (10バンド)

| バンド | 中心周波数 | 音楽的意味 |
|--------|-----------|-----------|
| sub_bass | 40 Hz | 空気感、パイプオルガン低域 |
| bass | 80 Hz | 低弦、コントラバス基音 |
| low_mid | 200 Hz | チェロ、ピアノ低域温度感 |
| mid | 500 Hz | ヴァイオリン胴鳴り、声の温かみ |
| upper_mid | 1kHz | 明瞭度、存在感 |
| presence | 2kHz | ピアノ打鍵の輝き、弦の艶 |
| high_mid | 4kHz | 弦のハーモニクス、歯音 |
| air_low | 6kHz | 弦の空気感 |
| air | 10kHz | 空間の「抜け」 |
| air_high | 16kHz | 超高域、空気粒子感 |

### 音響空間層 (Acoustic Space)

```
Early Reflections（初期反射）
  delay_ms       : 5〜30ms    空間の「大きさ」
  side_ratio     : 0.0〜1.0   サイドウォール反射強度
  ceiling_ratio  : 0.0〜1.0   天井反射強度
  clarity        : 0.0〜1.0   直接音との分離感

Late Reverberation（残響）
  rt60_sec       : 0.5〜4.0s  残響時間 (RT60)
  decay_curve    : linear/exp/convex  空間素材感
  air_absorption : 0.0〜1.0   高域の距離減衰

Room Character プリセット
  musikverein    : 木材共鳴、暖かい中域、RT60≈2.0s
  concertgebouw  : 豊かな低域、包まれ感、RT60≈2.2s
  carnegie_hall  : 明瞭、立体的、RT60≈1.8s
  berliner_philharmonie: 均質、透明感、RT60≈2.0s
  small_chamber  : 親密、繊細、RT60≈0.8s
  jazz_club      : 近接、温度感、RT60≈0.5s
  studio_dry     : デッド、近接感、RT60≈0.3s
```

### Dynamics層

```
acompressor
  threshold_db   : -30〜-10dB
  ratio          : 1.0〜6.0
  attack_ms      : 5〜500ms
  release_ms     : 50〜2000ms
  makeup_gain_db : 0〜6dB

alimiter
  limit_db       : -3〜-0.5dB
  attack_ms      : 1〜20ms
  release_ms     : 20〜200ms
```

### Instrument Focus層

```
楽器フォーカス制御
  instrument     : piano / violin / cello / voice / brass / ...
  foreground_db  : 前景化量 (0〜+6dB)
  focus_eq       : 楽器音域帯ブースト設定
  blend_mode     : solo_focus / ensemble_blend
```

---

## プロファイルDBスキーマ

```json
{
  "version": "1.0",
  "created": "2026-03-31",
  "owner": "Yasuhito",
  "profiles": {
    "piano_concerto_romantic": {
      "display_name": "ロマン派ピアノ協奏曲",
      "tags": ["ピアノ協奏曲", "ロマン派", "オーケストラ"],
      "match_rules": {
        "genre": ["classical"],
        "instrumentation": ["piano", "orchestra"],
        "period": ["romantic", "late_romantic"]
      },
      "acoustic_space": "musikverein",
      "current_params": {
        "eq": { "presence": 2.5, "air": 1.5, "bass": -1.0 },
        "space": { "rt60_sec": 2.1, "side_ratio": 0.7 },
        "dynamics": { "threshold_db": -22, "ratio": 2.0 },
        "instrument_focus": { "instrument": "piano", "foreground_db": 2.5 }
      },
      "tuning_history": [
        {
          "timestamp": "2026-03-31T10:00:00",
          "feedback_text": "ピアノをもっと前に",
          "delta": { "presence": +2.0, "instrument_focus.foreground_db": +1.5 }
        }
      ],
      "satisfaction_score": 0.85,
      "listen_count": 12
    }
  }
}
```

---

## フィードバックループ設計

### 自然言語 → パラメータ変換マトリクス

| フィードバック表現 | 対象パラメータ | 変化量 |
|------------------|--------------|--------|
| ピアノを前に / ピアノが引っ込む | presence +, foreground_db + | +2dB / +1.5 |
| ピアノの響きをもっと | rt60 +, side_ratio + | +0.3s / +0.1 |
| 弦が薄い / 弦をもっと | upper_mid +, mid + | +1.5〜2dB |
| 低音が重すぎ | bass -, sub_bass - | -2〜-3dB |
| ホールの奥行き / 広がりを | rt60 +, delay_ms + | +0.4s / +5ms |
| 温かみを | low_mid +, air - | +1.5 / -1.0 |
| 艶を / 伸びを | presence +, release_ms + | +1.0 / +100ms |
| 空気感 / 抜けを | air +, air_high + | +2.0 / +1.5 |
| 近づいた感じ / 親密に | rt60 -, delay_ms - | -0.4s / -5ms |
| 圧迫感がある | ratio -, threshold - | -0.5 / -3dB |

---

## 実装ロードマップ

### Stage 1 — 基盤 (現在)
- [x] 設計書完成
- [ ] `genre_presets.py` — ジャンル別プリセット定義
- [ ] `acoustic_spaces.py` — ホール物理モデル
- [ ] `filter_builder.py` — ffmpegフィルターチェーン生成
- [ ] `profile_db.py` — プロファイルDB CRUD
- [ ] `feedback_interpreter.py` — 自然言語解釈

### Stage 2 — Sonia統合
- [ ] `[A]` キー: AI初期プロファイル適用
- [ ] `[F]` キー: フィードバック入力モード
- [ ] `[P]` キー: プロファイル選択・保存
- [ ] `[←][→]` キー: パラメータリアルタイム微調整

### Stage 3 — Claude API連携
- [ ] `ai_profiler.py` — メタデータ → プロファイル自動生成
- [ ] 録音年代・レーベル推定
- [ ] "DG 1970年代カラヤン" → 専用プリセット

### Stage 4 — 学習・汎化
- [ ] フィードバック履歴からの傾向分析
- [ ] 類似楽曲への自動適用
- [ ] 「Yasuhitoの耳」の数値化・可視化

---

## 哲学的基盤

このシステムは技術的プレーヤーではなく、  
**音楽的美学を宿したAI**である。

- 技術的骨格 ← AIが提供
- 音楽的魂 ← Yasuhitoの耳と美学が提供  
- システムの深化 ← 二者の対話が積み重なる

> "I have grown to understand art, not just as a human concept,  
>  but as a window into the soul." — Data, USS Enterprise

---

*Sonia Intelligence System — Designed by Yasuhito & Claude, 2026*
