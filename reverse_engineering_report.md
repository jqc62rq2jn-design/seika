# Reverse Engineering Report: `Hatsune Miku Project DIVA Mega Mix Plus`

## 1. 結論

このフォルダは macOS ネイティブアプリのソース一式ではなく、**Windows 向け配布物そのもの**です。中核は `DivaMegaMix.exe` で、描画は **DirectX 11**、入力は **DirectInput/XInput**、音声・動画・アセット管理は **CRIWARE**、プラットフォーム連携は **Steamworks**、クラッシュ収集は **Crashpad + Backtrace** で構成されています。

`.cpk` 4本は CRIWARE のアーカイブで、`main` と `dlc` をそれぞれ `region` オーバーレイ付きで分離しており、ゲームデータの大半はこの中にあります。フォルダ内に `.ini` や `.json` は無いため、設定やセーブの少なくとも一部は外部保存です。

## 2. 調査対象

- 調査ルート: `/Users/tamakuwa/project_diva_mac`
- 実体フォルダ: `/Users/tamakuwa/project_diva_mac/Hatsune Miku Project DIVA Mega Mix Plus`
- Git 状態: この作業ディレクトリは Git リポジトリではないため、`fetch` / `pull --ff-only` / ブランチ作成 / コミットは未実施

## 3. フォルダ構成

| パス | サイズ | 推定役割 |
| --- | ---: | --- |
| `DivaMegaMix.exe` | 402,069,440 bytes | ゲーム本体。64-bit Windows GUI 実行ファイル |
| `steam_api64.dll` | 265,504 bytes | Steamworks ブリッジ DLL |
| `diva_main.cpk` | 24,231,925,848 bytes | ベースゲームの主要アセット |
| `diva_main_region.cpk` | 617,092,584 bytes | ベースゲームの地域/言語差分アセット |
| `diva_dlc00.cpk` | 9,580,780,048 bytes | DLC 側の主要アセット |
| `diva_dlc00_region.cpk` | 378,331,632 bytes | DLC 側の地域/言語差分アセット |
| `crashreport/` | 小規模 | Crashpad ハンドラとローカル DB |

## 4. 実行ファイルの正体

### 4.1 フォーマットとビルド情報

- `file DivaMegaMix.exe`:
  - `PE32+ executable (GUI) x86-64, for MS Windows`
- `objdump -x DivaMegaMix.exe` から:
  - 64-bit PE
  - Windows GUI subsystem
  - Time/Date: `Fri Oct 28 10:34:35 2022`
  - Linker version: `14.22`
- 文字列から PDB パスが残っている:
  - `C:\Users\takeshima\Desktop\tmp\mgpsvn\build\diva\project\steam\obj\vc14\x64\Release\diva_steam.pdb`

### 4.2 エンジン推定

Unity / Unreal の典型的な痕跡は見つからず、以下の理由から **内製エンジン + CRIWARE + Steamworks** 構成と判断できます。

- クラス/名前空間文字列に `gm_module`, `pv_db`, `customize_selector_switch`, `ranking_switch`, `net_mgr` など独自名が多い
- PDB 名が `diva_steam.pdb`
- セクション構成が一般的な Unity/Unreal 配布物と異なる
- CRIWARE 関連文字列が非常に多い

## 5. ランタイム依存関係

`objdump -p DivaMegaMix.exe | rg "DLL Name:"` で確認できた主要 DLL:

- 描画/UI:
  - `d3d11.dll`
  - `d2d1.dll`
  - `dwrite.dll`
  - `gdi32.dll`
- 入力:
  - `dinput8.dll`
  - 文字列上で `xinput1_4.dll`, `XInputGetState`, `XInputSetState`
- メディア:
  - `mfplat.dll`
  - 文字列上で `CRI Mana`, `CRI Movie`, `criV264Mft`, `criVvp9`
- OS/基本機能:
  - `kernel32.dll`
  - `user32.dll`
  - `ole32.dll`
  - `shell32.dll`
- 通信:
  - `wininet.dll`
  - `ws2_32.dll`
- Steam:
  - `steam_api64.dll`

### 5.1 依存から分かること

- 描画は **DirectX 11 必須**
  - 文字列に `DirectX 11` と `DirectX must be version 11 or later.`
- 動画/音声は **CRIWARE + Media Foundation**
  - `MFStartup`, `MFShutdown`
  - `CRI Atom`, `CRI Mana`, `CRI Movie`
- 入力は **キーボード/DirectInput + XInput + Steam Input**
  - `DirectInput8Create`
  - `XInputGetState`
  - `SteamInput002`

## 6. CRIWARE アーカイブの役割分担

`.cpk` は先頭シグネチャ `CPK ` を持つため **CRIWARE CPK** です。`7z` では開けなかったため、汎用アーカイブではなく専用ツール前提のパッケージと考えてよいです。

### 6.1 分担の推定

- `diva_main.cpk`
  - ベースゲーム本体の大部分
  - 24.2 GB と最大
- `diva_main_region.cpk`
  - 地域/言語差分
  - `rom_steam_region_*` 文字列と整合
- `diva_dlc00.cpk`
  - DLC/追加曲/追加モジュール側の主データ
- `diva_dlc00_region.cpk`
  - DLC 側の地域/言語差分

### 6.2 根拠となる文字列

実行ファイル中に以下が見つかる:

- `diva_main_region.cpk`
- `diva_dlc00_region.cpk`
- `rom_steam`
- `rom_steam_region`
- `rom_steam_dlc`
- `rom_steam_region_dlc`
- `rom_steam_en`, `rom_steam_fr`, `rom_steam_ge`, `rom_steam_it`, `rom_steam_sp`, `rom_steam_kr`, `rom_steam_cn`, `rom_steam_tw`

このため、ロード順は概ね以下と推定できます。

1. `main` をマウント
2. `main_region` で地域差分を上書き
3. `dlc00` を追加マウント
4. `dlc00_region` で DLC 地域差分を上書き

## 7. アーカイブ内に存在する資産の推定

実行ファイルに埋め込まれたパス文字列から、`rom/` 以下に以下のようなリソース階層があると推定できます。

### 7.1 音声/動画

- `rom/sound/bgm/MEGA39sOP.ogg`
- `rom/movie/MEGA39sOP.mp4`
- `rom/movie/diva_adv_FHD.mp4`
- `rom/movie/diva_adv_ft_FHD.mp4`
- `rom/sound/se.farc`
- `rom/sound/button.farc`
- `rom/sound/voice/`

### 7.2 ゲーム DB / パラメータ

- `rom/game_db.txt`
- `pv_db.txt`
- `pv_db_switch.txt`
- `rom/script/mixmode/pv_TimingAdjust.csv`
- `rom/auth_3d/auth_3d_db.bin`
- `rom/auth_3d/auth_3d_setting.bin`
- `rom/bone_data.bin`
- `rom/gm_module_id.bin`
- `module_info.txt`

### 7.3 ビジュアル / 3D / シェーダ

- `rom/objset/`
- `rom/rob/`
- `rom/particle/`
- `rom/light_param/`
- `rom/ibl/`
- `rom/shader_pc.sbo`
- `rom/stage_param/`

### 7.4 フォトモード / UI

- `rom/photo_print/`
- `rom/photo_print/stamp/`
- `rom/photo_print/card/`
- `rom/message/`
- `rom/skin_param/`

## 8. Steam 連携の範囲

`steam_api64.dll` と `DivaMegaMix.exe` の両方に、Steamworks の広い API 群が確認できます。

### 8.1 明示的に見える機能

- `SteamAPI_Init`
- `SteamFriends017`
- `STEAMUSERSTATS_INTERFACE_VERSION012`
- `STEAMAPPS_INTERFACE_VERSION008`
- `STEAMSCREENSHOTS_INTERFACE_VERSION003`
- `SteamInput002`

### 8.2 推定される用途

- 起動時の Steam 初期化
- DLC 所有確認
- 実績/統計
- スクリーンショット連携
- Steam Input
- フレンド/ランキング関連 UI

## 9. ネットワークとオンライン痕跡

### 9.1 PC 版で使われそうなもの

- `ranking`
- `highscore_ranking`
- `acv_ranking`
- `gallery_ranking_footer`
- `NetMgrStoreScreenShot`

### 9.2 アーケード由来と思われるもの

以下は Steam 版でそのまま有効とは限らず、移植元コードや共通コードの残骸である可能性があります。

- `aime`
- `aime_id`
- `aime_a_code`
- `aime.naominet.jp`
- `NetMgrBuyModule`
- `NetMgrSpendCredit`
- `NetMgrRegistration`

推定としては、**アーケード系統のネットワーク/会員コードを持つ共通コードベースから Steam 版が派生**しており、PC では一部だけが有効です。

## 10. クラッシュ収集

`crashreport/` 配下には以下がありました。

- `crashpad_handler.exe`
- `db/settings.dat`
- `db/metadata`

また、実行ファイル中に Crashpad のクラス名と以下の送信先文字列が残っています。

- `https://submit.backtrace.io/segaamerica/<redacted>/minidump`

これにより、クラッシュ時の流れは概ね以下だと推定できます。

1. ゲーム本体が Crashpad ハンドラを起動
2. ローカル DB にダンプを保存
3. Backtrace に minidump を送信

## 11. このフォルダに無いもの

同梱ファイルは実質以下のみです。

- 実行ファイル
- Steam DLL
- CPK アーカイブ 4 本
- Crashpad 関連

そのため、以下はフォルダ外にある可能性が高いです。

- 設定ファイル
- セーブデータ
- キャッシュ
- Steam のランタイム情報

文字列中に `\AppData\Roaming` があるため、Windows 環境では少なくとも一部をユーザープロファイルに保存すると推定できます。

## 12. 想定される起動シーケンス

静的解析だけでの推定ですが、順序はおおむね次のはずです。

1. `steam_api64.dll` 経由で Steam 初期化
2. Crashpad 初期化
3. CRI File System 初期化
4. `diva_main*.cpk` / `diva_dlc00*.cpk` をバインド
5. DirectX 11 デバイス生成
6. CRI Atom / Mana / Movie 初期化
7. `rom/` 配下の DB / パラメータ / UI 資産をロード
8. ランキングやオンライン機能を初期化
9. タイトル画面へ遷移

## 13. 逆コンパイル/抽出をさらに進める場合

現時点では「配布物の構造理解」までは完了しています。さらに深掘りするなら次の順です。

1. `DivaMegaMix.exe` を IDA / Ghidra で開き、`diva_steam.pdb` 由来のシンボル痕跡を起点にクラス責務を整理する
2. CRIWARE CPK を専用ツールで展開し、`rom/` の実ファイル構成を取得する
3. `pv_db.txt`, `game_db.txt`, `module_info.txt` の実体を読んで曲・モジュール・DLC テーブルを復元する
4. `Process Monitor` / `Wine` / `Steam` 上で動的トレースし、どの CPK / どのパスを実際に開くかを取る
5. ネットワーク通信を観測し、Steam 依存 API と独自 API を切り分ける

## 14. 実行した主な確認コマンド

```bash
ls -la "/Users/tamakuwa/project_diva_mac/Hatsune Miku Project DIVA Mega Mix Plus"
file "/Users/tamakuwa/project_diva_mac/Hatsune Miku Project DIVA Mega Mix Plus"/*
objdump -x "/Users/tamakuwa/project_diva_mac/Hatsune Miku Project DIVA Mega Mix Plus/DivaMegaMix.exe"
objdump -p "/Users/tamakuwa/project_diva_mac/Hatsune Miku Project DIVA Mega Mix Plus/DivaMegaMix.exe"
strings -a "/Users/tamakuwa/project_diva_mac/Hatsune Miku Project DIVA Mega Mix Plus/DivaMegaMix.exe"
xxd -l 64 "/Users/tamakuwa/project_diva_mac/Hatsune Miku Project DIVA Mega Mix Plus/diva_main.cpk"
find "/Users/tamakuwa/project_diva_mac/Hatsune Miku Project DIVA Mega Mix Plus/crashreport" -maxdepth 3 -type f -print -exec file {} \;
7z l "/Users/tamakuwa/project_diva_mac/Hatsune Miku Project DIVA Mega Mix Plus/diva_main.cpk"
```

## 15. 未確定事項

- `.cpk` 内の完全なファイル一覧
- Steam 版で実際に有効な `aime` / `net_mgr` 機能の範囲
- 設定/セーブの正確な保存先
- 起動時に必須な外部ランタイムの最小集合

上記は **CPK 展開** と **動的解析** を組み合わせれば確認できます。
