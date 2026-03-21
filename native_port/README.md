# Project DIVA Native Prototype

Windows 実行ファイルをラップするのではなく、macOS ネイティブで再実装を始めるための最初の土台です。

現時点の役割:

- 実際の `.cpk` を Swift で走査し、TOC から曲 ID ごとの関連アセットを集計する
- archive ごとの `ContentOffset` / `EnableFileCrc` / `CrcMode` など CPK 設定を表示する
- fallback として逆解析済みの CPK マニフェストを読み込む
- 曲 ID ごとの関連アセットを集計する
- ネイティブのウィンドウ上で一覧・統計・簡易リズム描画を行う
- `SaveStore` による設定 / ベストスコア / クリア状態の永続化を行う
- `GameRuntime` による load / prepare / start / pause / retry / stop の土台を提供する
- 固定入力リプレイによる `Auto Perfect` / `Timing Stress` 検証を行う
- プレイ結果をネイティブ側で集計し、直近ラン結果を保存 / 表示する
- archive TOC 由来の `pv_xxx_*.dsc` を difficulty set として表示する
- キーボードと Game Controller を共通入力 abstraction に載せる
- 音源候補の raw payload header を probe し、期待シグネチャとの一致/不一致を表示する
- `native_dist/native_runtime_assets/` または app bundle 内 `Contents/Resources/NativeOverrides/` に置いた decoded asset override を優先利用する
- decoded `pv_626_*.dsc` があれば native runtime / headless validation で実譜面タイムラインとして解釈する
- decoded `pv_626.wav` など対応音声があれば gameplay 側でネイティブ再生する

ビルド:

```bash
/Users/tamakuwa/project_diva_mac/native_port/build_native_prototype.sh
```

headless validation:

```bash
'/Users/tamakuwa/project_diva_mac/native_dist/Project DIVA Native Prototype.app/Contents/MacOS/ProjectDivaNativePrototype' \
  --headless-validate \
  --song 001 \
  --difficulty hard \
  --profile autoPerfect \
  --output /Users/tamakuwa/project_diva_mac/tmp_validation.json
```

Weekender Girl の実再生を GUI で起動する場合:

```bash
/Users/tamakuwa/project_diva_mac/tools/play_weekender_pv.sh --song 626 --difficulty extreme
```

必要なら `--auto-stop-at-result` を付けるとリザルト到達時に app を終了します。

validation matrix:

```bash
/Users/tamakuwa/project_diva_mac/native_port/run_validation_matrix.sh
```

出力先:

- `/Users/tamakuwa/project_diva_mac/native_dist/Project DIVA Native Prototype.app`

補助ツール:

- `/Users/tamakuwa/project_diva_mac/tools/cpk_payload_probe.py`

decoded override の配置例:

```text
/Users/tamakuwa/project_diva_mac/native_dist/native_runtime_assets/
  MEGA39sOP.mp4
  MEGA39sOP.wav
  SEGAlogo_Attack_White_Ver.4.mp4
  SEGAlogo_Attack_White_Ver.4.wav
  pv_626.wav
  pv_626.mp4
  pv_626_extreme.dsc
```

この段階ではまだゲーム本編の完全互換ではありません。目的は、asset decode が揃った時点ですぐ gameplay と save/load に接続できる native 実行基盤を作ることです。
