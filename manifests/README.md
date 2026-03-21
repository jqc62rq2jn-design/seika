# CPK Manifest Summary

## 何ができたか

`DivaMegaMix.exe` から参照される CPK アーカイブ 4 本について、TOC を復号して **素材ファイルの一覧** を CSV で出力しました。

- [diva_main_manifest.csv](/Users/tamakuwa/project_diva_mac/manifests/diva_main_manifest.csv)
- [diva_main_region_manifest.csv](/Users/tamakuwa/project_diva_mac/manifests/diva_main_region_manifest.csv)
- [diva_dlc00_manifest.csv](/Users/tamakuwa/project_diva_mac/manifests/diva_dlc00_manifest.csv)
- [diva_dlc00_region_manifest.csv](/Users/tamakuwa/project_diva_mac/manifests/diva_dlc00_region_manifest.csv)

各 CSV には次の列があります。

- `FullPath`
- `DirName`
- `FileName`
- `FileSize`
- `ExtractSize`
- `FileOffset`
- `RawFileOffset`
- `ResolvedFileOffset`
- `OffsetMode`
- `ID`
- `UserString`

補足:

- `FileOffset` と `RawFileOffset` は TOC 生値です。
- `ResolvedFileOffset` は実際に payload を読むための解決後オフセットです。
- `OffsetMode` は `absolute` / `content-relative` などの解決方法を表します。

## 件数

| CPK | ファイル数 | CSV 行数 |
| --- | ---: | ---: |
| `diva_main.cpk` | 14,546 | 14,547 |
| `diva_main_region.cpk` | 222 | 223 |
| `diva_dlc00.cpk` | 2,970 | 2,971 |
| `diva_dlc00_region.cpk` | 12 | 13 |

## 大まかな内訳

### `diva_main.cpk`

- 主な拡張子:
  - `.farc` 7,659
  - `.txt` 2,664
  - `.bin` 986
  - `.dsc` 786
  - `.tga` 765
  - `.cso` 760
  - `.ibl` 423
  - `.ogg` 220
  - `.usm` 35
- 代表ディレクトリ:
  - `rom_ps4/rom/objset`
  - `rom_switch/rom/2d`
  - `rom/light_param`
  - `shader/cso`
  - `rom/rob`
  - `rom/auth_3d`
  - `rom_steam/rom/sound/song`

### `diva_main_region.cpk`

- 主な拡張子:
  - `.farc` 89
  - `.txt` 74
  - `.dsc` 17
  - `.ibl` 13
  - `.tga` 12
- 代表ディレクトリ:
  - `rom_steam_region/rom/objset`
  - `rom_steam_region/rom/light_param`
  - `rom_steam_region/rom/script`
  - `rom_steam_region/rom/rob`

### `diva_dlc00.cpk`

- 主な拡張子:
  - `.farc` 1,501
  - `.txt` 657
  - `.dsc` 290
  - `.ibl` 218
  - `.bin` 147
  - `.ogg` 75
  - `.adp` 73
  - `.usm` 7
- 代表ディレクトリ:
  - `rom_steam_dlc/rom/osage_play_data`
  - `rom_steam_dlc/rom/light_param`
  - `rom_steam_dlc/rom/script`
  - `rom_steam_dlc/rom/objset`
  - `rom_steam_dlc/rom/2d`
  - `rom_steam_dlc/rom/movie`

### `diva_dlc00_region.cpk`

- 主な拡張子:
  - `.dsc` 4
  - `.farc` 3
  - `.adp` 1
  - `.txt` 1
  - `.usm` 1
  - `.tga` 1
  - `.ogg` 1

## 代表的に確認できた素材パス

- `rom_steam/rom/game_db.txt`
- `rom_steam/rom/movie/MEGA39sOP.usm`
- `rom_steam/rom/sound/bgm/MEGA39sOP.ogg`
- `rom_steam/rom/movie/diva_adv_FHD.usm`
- `rom_steam_dlc/rom/movie/...`
- `rom/light_param/...`
- `rom/auth_3d/...`
- `shader/cso/...`

## まだ未解決の点

- **一覧化** はできていますが、**各ファイル本体の完全抽出** はまだ未確定です。
- TOC から `FileOffset` は取れており、先頭 1 件のように `ContentOffset` 基準で解釈すべきケースも `ResolvedFileOffset` に反映済みです。
- それでも実データ領域は平文の `OggS` / `CRID` / `CRILAYLA` にならず、追加の復号またはデコードが必要です。
- つまり現状は:
  - 「何の素材が使われているか」はかなり高い精度で分かる
  - 「素材ファイル本体を全部そのまま展開する」は追加解析が必要

## コードについて

コードは `DivaMegaMix.exe` という **ネイティブ Windows 実行ファイル** です。したがって、次は次の順でしか展開できません。

1. `imports / strings / RTTI / PDB 痕跡` の整理
2. Ghidra / IDA で関数単位の逆解析
3. 擬似 C への復元

元の C++ ソース、コメント、完全な変数名、ビルドスクリプトがそのまま戻るわけではありません。

## 再実行用

一覧の再生成には [cri_cpk_tool.py](/Users/tamakuwa/project_diva_mac/tools/cri_cpk_tool.py) を使えます。

```bash
python3 /Users/tamakuwa/project_diva_mac/tools/cri_cpk_tool.py \
  "/Users/tamakuwa/project_diva_mac/Hatsune Miku Project DIVA Mega Mix Plus/diva_main.cpk" \
  --format stats
```

```bash
python3 /Users/tamakuwa/project_diva_mac/tools/cri_cpk_tool.py \
  "/Users/tamakuwa/project_diva_mac/Hatsune Miku Project DIVA Mega Mix Plus/diva_main.cpk" \
  --format csv \
  --output /Users/tamakuwa/project_diva_mac/manifests/diva_main_manifest.csv
```
