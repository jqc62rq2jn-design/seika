# Static Analysis Notes

## 2026-03-14

### セクション構造の注意点

- `DivaMegaMix.exe` は通常の `.code` 固定前提だと取りこぼす。
- 実際には先頭巨大セクション `.bss` が `CNT_CODE | MEM_EXECUTE | MEM_READ` を持ち、今回追っている主要関数群
  - `0x1407a...`
  - `0x14079...`
  - `0x1409c...`
  はここに入っている。
- そのため `pe_quick_xrefs.py` / `pe_code_xrefs.py` / `pe_string_xrefs.py` は
  - 実行可能セクション全体を走査
  - 必要に応じて `--section .bss` で限定
  するように修正した。

### 追加した解析ツール

- [pe_function_summary.py](/Users/tamakuwa/project_diva_mac/tools/pe_function_summary.py)
  - runtime function 単位で逆アセンブルし、direct call / RIP-relative data / import を注釈付きで表示
- [pe_member_access_scan.py](/Users/tamakuwa/project_diva_mac/tools/pe_member_access_scan.py)
  - 特定 displacement へのメンバアクセスを実行可能セクションから走査

### file read / decrypt / crc / decompress state machine

- 入口:
  - `0x1407ab5d4`
- 状態 2 の read 処理:
  - `0x1407abd58`
  - 実データ read は `0x1407a5a34 -> [rbx+0x30]`
- 失敗文字列:
  - `0x140b53f00`: `E2015042403:Decryption failure.`
  - `0x140b53f20`: `W2009040601:CRC check failure.`
  - `0x140b53f40`: `E2008090501:Failed to get compressed data size.`
  - `0x140b53f70`: `E2008082710:Buffer size is insufficient to decompress data.`
  - `0x140b53fb0`: `E2008090502:Decoded size is incorrect.`

#### 主要観測

- `0x1407ab5d4`
  - state `1 -> 2 -> 3 -> 4/5/6/7` を回すハンドラ
- `0x1407abd58`
  - 非同期 read 完了待ちとサイズ管理
  - `0x1407a5a34` を通して offset 指定 read を実行
- `0x1407aba30`
  - read 後の分岐
  - `+0xa8` コールバックがあれば state `4` へ
  - `+0x8c` が立っていれば state `5` へ
  - `+0x8d` が立っていれば state `6` へ
  - それ以外は state `7`
- `0x1407ab5d4` の state `4`
  - `call qword ptr [rbx + 0xa8]`
  - 失敗時に `Decryption failure`
- `0x1407ab5d4` の state `5`
  - バッファ全体に対してハッシュ様ループ
  - 期待値 `+0x28` と比較し、失敗時に `CRC check failure`
- `0x1407abb38`
  - 圧縮データの size 取得と実 decode
  - `Decoded size is incorrect` などの文字列から、ここが decompress 本体
- `0x1407a5744`
  - `qword [rcx+0x20]` があれば `rdx` を引数に呼ぶ小さい dispatcher
  - post-read cleanup / completion hook とみられる

### CRILAYLA 判定

- `0x1409c6844`
  - 長さ `>= 8` を確認
  - 文字列 `CRILAYLA` と比較
  - 一致時に `0` / 不一致時に `1` 相当を返す helper
- xref:
  - `0x1407ae45e` から jump
- `0x1407ae448`
  - 引数を詰め替えて `0x1409c6814` へ飛ぶ wrapper
- `0x1407ae45e`
  - 引数を詰め替えて `0x1409c6844` へ飛ぶ wrapper

### CPK header / config parser

- 入口:
  - `0x1407a6284`
- 呼び出し元:
  - `0x1407a86c6`
  - その上位 state machine は `0x1407a85d8`

#### `0x1407a6284` の役割

- 先頭 4 byte が `CPK ` か確認
- ヘッダ長を読み、必要なら `0x655f` / `0x4115` 系の XOR でヘッダ領域を復号
- `@UTF` 系のテーブル reader を通して各種キーを取得
  - `ContentOffset`
  - `ContentSize`
  - `TocOffset`
  - `TocSize`
  - `EtocOffset`
  - `EtocSize`
  - `ItocOffset`
  - `ItocSize`
  - `GtocOffset`
  - `GtocSize`
  - `TocCrc`
  - `ItocCrc`
  - `GtocCrc`
  - `Codec`
  - `EnableTocCrc`
  - `EnableFileCrc`
  - `CrcMode`
  - `CrcTable`
  - `Files`
  - `Version`
  - `Revision`
  - `Align`
  - `Sorted`
  - `Comment`
  - `CpkMode`
  - `DpkItoc`

#### `0x1407a85d8` の役割

- `CPK Analyzer` の state machine
- `0x1407a86c6` で `0x1407a6284` を呼び、解析失敗時は以下の文字列を出す
  - `E2011022805:CPK Analyzer::Cannot possibly analyze the CPK File. Not a CPK format.`
  - `E2011022806:CPK Analyzer::Cannot possibly analyze the CPK File. This CPK is broken.`
  - `E2007070502:CPK Analyzer::The work size is too poor...`

### mount / analyzer 呼び出しフロー

- `0x1407a9400`
  - mount object を初期化
  - `+0x48`, `+0x58`, `+0x108`, `+0x120`, `+0x1a8`, `+0x170` の sub-structure initializer を呼ぶ
  - 末尾 `0x1407a9536` で `0x1407a85d8` を直接呼ぶ
- `0x14079f830`
  - work buffer を確保し、`0x1407a9400` で mount object を組み立てる
  - `0x14079f9ca` で `CPK Analyzer` を回し続ける
- `0x1407a1cf0`
  - 既存 mount エントリ配列の更新ループ
  - `0x1407a1dce` で `rsi + 0x30` を `CPK Analyzer` に渡す

### loader callback 配線

- `0x1407a3980`
  - loader object の `+0x168/+0x170` を設定する setter
  - 内部 lock は `rcx + 0x134`
  - ここで入れた値が後で payload state の `+0xa8/+0xb0` へ渡る
- `0x1407a3a10`
  - loader object の `+0x148/+0x150` を設定する別 setter
  - load 完了通知用 callback / context とみてよい
- `0x1407a3c30`
  - loader create
  - `+0x168/+0x170/+0x178/+0x180` をゼロ初期化
  - `0x1407ab9a0` 経由で event/progress callback として
    - callback: `0x1407a4194`
    - context: loader self
    を登録
- `0x1407a3dd8`
  - request dispatch 前のコピー関数
  - `+0x168/+0x170 -> +0x178/+0x180`
  - `+0x148/+0x150 -> +0x158/+0x160`
  - その後 `0x1407a4274` を呼ぶ
- `0x1407a3d98`
  - request size / offset の上限チェック wrapper
  - `size <= 0x7fffffff` と `offset <= 0x7fffffff` を確認
  - 超過時は `E2009051110:Can not load over 2GB size at a time.`
  - 成功時は `0x1407a3dd8` へ tail-call
- `0x1407a3f24`
  - `loader + 0x134` の lock/state を `0x14079f0a4(..., 1)` で取得
  - そのまま `0x1407a45e8` を呼んで binder/mount/path まわりの setup を行う
  - 最後に `0x14079f0a4(..., 0)` で lock/state を解放する
- `0x1407a37ec`
  - decode device entry 由来の interface/context と request size/offset を受ける open wrapper
  - `rcx != 0`, `r8 != 0`, `r9 >= 0` を確認し、失敗時は `E2008071728`
  - まず `0x1407a3f24` を呼んで前段 setup を行い、成功時に `0x1407a3d98` へ request を流す
- `0x1407a36e8`
  - `loader + 0x1c` の state getter
  - `0x140171c44` 近傍では `0x1407a37ec` 実行後の状態監視に使われる
- `0x1407a4274`
  - payload state object `qword [rbx+0x108]` に対して
    - `0x1407ab990` で `+0x178/+0x180 -> state +0xa8/+0xb0`
    - `0x1407ab784` で read/decrypt/crc/decompress request を設定
  - よって callback 配線は
    - `loader +0x168/+0x170`
    - `loader +0x178/+0x180`
    - `state +0xa8/+0xb0`
    の順で流れる
  - 圧縮系フラグが立っているときは `0x1407ab324(dword [loader+0x1dc], 1)` を呼び、
    戻り値を `rsp+0xc0` 経由で `0x1407ab784` へ渡す
  - この戻り値は `0x1407ab784` 内で `qword [state+0x10]` に保存されるため、
    state 6 の virtual dispatch object は request ごとに解決された decoder/transform
    object と見るのが自然
  - `byte [loader+0x13d]`, `byte [loader+0x13e]`, `byte [loader+0x13f]`,
    `byte [loader+0x140]`, `qword [loader+0x1a8 ... +0x1dc]` を使って
    request の read size / buffer size / buffer ptr / source offset / decode flag を
    組み立てている

#### app 側で見つかった実登録元

- `0x1401717c0`
  - `0x128` byte の `criloader` object を確保する creator
  - 末尾 `0x140171a75` で `qword [rdi+0x120]` に対して `0x1407a3980` を呼ぶ
  - 渡している候補 callback は `0x140143ca0`
- `0x140143ca0`
  - 実体は `xor eax, eax; ret`
  - つまり「成功を返すだけの no-op callback」
- このため、少なくとも `0x1401717c0` から生成される loader 系では
  - `state +0xa8` の hook 自体は使う
  - ただし中身は実復号ではなく no-op
  という構造になっている

#### 完了 callback 側

- `0x1409d2d84`
  - `0x1407a3a10` に
    - callback: `0x1409d2e20`
    - context: wrapper self
    を渡してから load を開始
- `0x1409d2e20`
  - `qword [rcx+0x18]` と `qword [rcx+0x20]` を見て user callback を forward
- `0x1407a1cf0`
  - analyzer 更新完了時に `0x1407a3a10(rcx, 0, 0)` で完了 callback を外す

### mode / special path 処理

- `0x1407a5ac4`
  - `CRIFSMEM:` を特別扱いする path parser
  - `(path, out_mode, out_interface)` を受け取り、mode と I/O interface を決める
  - `qword [rip+0x140e1eba0]` の外部 hook があればそちらを優先
  - fallback では `0x14079eac8` / `0x1407aac28` で path から mode/interface を取得
- `0x1407a48aa`
  - `0x1407a5ac4` を呼んで `loader +0x120/+0x128` を埋める
  - `mode == 7` かつ追加条件成立時だけ `0x1407a5a04` を呼んで補助ポインタを取る
- `0x1407a5a04`
  - `qword [rcx+0x18]` を経由する小さい interface call wrapper
  - `CRIFSMEM:` 系の mode 7 だけで使われる特別処理
- `0x1407aaf08`
  - mode `0..7` を runtime table で lookup し、entry `+0x50` を返す
  - on-disk table は未初期化に近く、実体は初期化後に登録される前提に見える
- `0x1407ab37c`
  - mode index で別の runtime table を引く companion accessor
  - `0x1407a490f` で `0x1407aaf08` と対で使われる

### runtime table 初期化

- `0x1407aaf54`
  - decode / I/O device の全体初期化
  - `0x140e1edf0` / `0x140e1edf4` を init flag / mode count のように扱う
  - `0x140e1ee00` と `0x140e1ee40` を含む大きな領域をゼロクリア
  - mode `0..7` を順に走査して `0x1407ab104` を呼ぶ
- `0x1407ab104`
  - `0x1407aab10` 経由で I/O device を attach
  - attach table は `0x140e1ee00 + device_id*8`
  - 二重 attach を `E2012041906:I/O device (Device ID %d) is already attached.` で弾く
- `0x1407a51d4`
  - mode ごとの 0x20 byte 設定ブロックを `0x140d981b0 + mode*0x20` へコピー
  - attach 成功時の mode config snapshot と見てよい
- `0x1407aab10`
  - attach 用の I/O device object builder
  - 入力 config から
    - `dword [cfg]`
    - `qword [cfg+8]` の 0x20 byte
    - `qword [cfg+0x18]`
    - `qword [cfg+0x20]`
    を取り込み、0x60 byte ヘッダ + 0x40f0 byte object を組む
  - `0x1407aad10` で実デバイスを生成し、戻り値を `object + 0x50` に保持
  - `cfg+0x18` 側に `+0x90` callback があれば、生成後 `object + 0x3ffc` を渡して hook する
- `0x1407aad10`
  - read device の factory
  - `device_id < 8` を確認し、既存 device は `0x1407ab0c8` で検出
  - mode 7 の名称は `CRI FS Memory File System`
  - その他 mode の名称は `CRI FS File Access %d`
  - `0x1407aa630` で read device object を生成
  - 生成後 `0x1407aaa6c` で mode/state を finalize
- `0x1407aa630`
  - read device object builder
  - `0x4008` byte 本体と `0x48` byte sub-structure を確保
  - config (`object + 0x80`) を丸ごとコピーした後、`0x1407aa77c` を呼ぶ
- `0x1407aa77c`
  - `object + 0xb0` にもう一つ `0x48` byte sub-structure を確保
  - `0x1407aaa8c` / `0x1407aaa94` / `0x1407aaa9c` を含む別テンプレート群を使って
    `0x1409c52b0` で `object + 0xf8` を構築
- `0x1407aaa6c`
  - `dword [obj+0x80] == 1` のときだけ `qword [obj+0xf8]` に対して `0x1409c542c` を呼ぶ
  - mode/state finalize helper
- `0x1407aaaa4`
  - config struct の validator
  - `mode <= 7`
  - `cfg+8 != 0`
  - `cfg+0x18 != 0`
  - `cfg+0x20 != 0`
  を確認し、成功時に `0x4160` を返す
- `0x1407ab38c`
  - `0x1407a53e1` から呼ばれる decode device 作成ルーチン
  - `CRI FS Data Decompression %s%d` という名前を組み立てて device を作る
  - `0x4008` byte の work area と `0x138` / `0x10` 系の table を確保
  - 生成物を 3 本の runtime table へ登録する
  - `0x1407ab4ab` で `0x140e3f978 + index*8` へ `0x1407aa470` の戻り値を書き込む
  - ループ終端は `cmp ebp, 1` / `jl` なので、少なくともこの経路では index `0`
    だけを初期化している
- `0x1407aa470`
  - decode device object の実生成
  - `0x4008` byte 本体を初期化し、`0x48` byte sub-structure を 2 つ確保
  - `0x1409c52b0` で最終 object を構築

#### loader と backend handle manager

- `0x1407a490f`
  - mount object が read I/O を選び終えたあとに
    - `0x1407aaf08(mode)` の戻り値を `loader + 0x110`
    - `0x1407ab37c(0)` の戻り値を `loader + 0x118`
    へ保存する
  - `loader + 0x110` は mode ごとの read device backend
  - `loader + 0x118` は mode 非依存の companion table entry
- `0x1407aaf08`
  - attach table `0x140e1ee00 + mode*8` を引き、その entry の `+0x50` を返す
  - したがって payload state の `+0x10` に入る object は attach entry 本体ではなく、
    read device backend 本体
- `0x1407ab37c`
  - mode/index を受けて、global table `0x140e3f978 + index*8` から `qword`
    を 1 本返すだけの stub
  - `0x1407a490f` では `ecx = 0` 固定で呼ばれており、`loader + 0x118` は常に
    decode device table の index `0` entry を指す
- `0x1407ad2f4`
  - `0x1409c52b0 -> 0x1409c542c -> 0x1409c5078/0x1409c50a4` をまとめて呼ぶ
    backend wrapper builder
  - `dword [cfg+8] == 0` のときだけ `0x1409c65bc` で `0x48` byte の追加 object を作り、
    `0x1409c52b0` で `qword [wrapper+0x10]` を構築する
  - 直後に `0x1409c542c(wrapper+0x10, 1)` を呼ぶため、ここで backend handle を
    start/arm している可能性が高い
  - 後段では `0x1409c5078` でサイズを算出し、`0x1409c50a4` / `0x1409c50bc`
    系の handle manager を伴う object を `qword [wrapper+8]` として保持する
- `0x1409c5078`
  - `(slot_size, slot_count)` から `slot_count * aligned_slot_size + aligned_count_area + 0x78`
    を返すサイズ計算 helper
- `0x1409c5220`
  - handle manager の初期化本体
  - entry table と occupancy bitmap をまとめて確保し、
    - `qword [mgr+0x10]`: entry array
    - `qword [mgr+0x18]`: used bitmap
    - `qword [mgr+0x20]`: optional lock/guard
    を初期化する
- `0x1409c50a4`
  - `dword [rsp+0x20] = 1` を渡して `0x1409c5220` を呼ぶだけの thin wrapper
- `0x1409c50bc`
  - handle manager の destructor
  - bitmap に未解放 handle が残っていると
    `E2008071801:Handle manager is destroyed though some handles are still used.`
    を出す
- `0x1409c52b0`
  - `0x88` byte の backend descriptor / runner object を確保して初期化する
  - descriptor には callback 群と補助データをコピーし、`0x14079edcc` の戻り値を
    `qword [obj+0x68]` に保存する
  - ここで作る `+0x68` handle が `0x1409c542c` / `0x14079efdc` の対象になる
- `0x1409c5414`
  - `qword [rcx+0x20]` を `qword [rcx+0x28]` で呼ぶだけの callback forwarder
- `0x1409c542c`
  - `qword [rcx+0x68]` を取り出して `0x14079efdc` へ tail-call する thin wrapper
  - `0x1407aaa6c` と `0x1407ad2f4` の両方から呼ばれるため、backend handle の
    activate/start に使われている可能性が高い
- `0x1409c5438`
  - backend runner の start loop
  - `qword [obj+0x80] = 0x14079ef4c(...)` を取得して `dword [obj+0x70] = 1`
    にしたあと、
    - `qword [obj+0x38]` / `qword [obj+0x40]`
    - `qword [obj+0x10]` / `qword [obj+0x18]`
    - `qword [obj]` / `qword [obj+8]`
    の callback 群を順に回す
  - 終端では `qword [obj+0x48]` / `qword [obj+0x50]` を呼んで
    `dword [obj+0x74] = 1` を立てる
  - 非同期 worker / kickoff routine と見るのが自然
- `0x14079edcc`
  - backend runner / worker thread の creator
  - object を初期化したあと `0x1409970f4` で thread を作る
  - 失敗時は `E2008073001:Failed to create thread.`
  - optional config があれば
    - `0x14079efdc` で `dword [obj+0x20]`
    - `0x14079ef60` で `qword [obj+0x30]`
    を設定してから worker 完了待ちに入る
- `0x14079efdc`
  - backend runner の `dword [obj+0x20]` を設定する helper
  - `qword [obj+0x18]` に対する helper call が成功したときだけ state/mode を更新する
- `0x14079ef60`
  - backend runner の `qword [obj+0x30]` を設定する helper
  - 既存値と異なるときだけ runtime helper を通して検証し、成功時に新しい値を保存する
- `0x1407ab324`
  - `criFsDecodeDevice_GetDecoder` 相当の resolver
  - `ecx = index`, `edx = codec_id` を受けて 3 本の decoder table を引き分ける
    - `codec_id == 0x80` -> `0x140e43a68 + index*8`
    - `codec_id == 0x81` -> `0x140e43a70 + index*8`
    - その他 -> `0x140e43988 + index*8`
  - NULL 時は `E2011121404:criFsDecodeDevice_GetDecoder return NULL.`
  - `0x1407a4274` では `dword [loader+0x1dc]` を渡しているため、
    `loader +0x1dc` は codec / compression kind を表す可能性が高い
- `0x1407ae4d8` / `0x1407ae4f0` / `0x1407ae500`
  - 3 本とも decoder table 初期化時に使われる thunk
  - `0x1407ae4d8` は `qword [0x140e43ce8]` を call-through し、
    setter `0x1407ae4e8` で差し替え可能
  - `0x1407ae4f0` は `qword [0x140e43cf0]`
  - `0x1407ae500` は `qword [0x140e43cf8]`
    をそれぞれ call-through する
- `0x1407ae470`
  - `lea rcx, [rip+5]` のあと `0x1407ae4e8` へ跳ぶ registration stub
  - これにより `0x1407ae4d8` の既定先として `0x1407ae47c` を登録する
- `0x1407ae47c`
  - `0x138` byte 以上の object を確保し、`0x1408adb68` で sub-object を組む
  - したがって `codec_id != 0x80 && codec_id != 0x81` の decoder table は
    少なくとも 1 本、ゲーム内既定実装を持つ
- `0x1408adb68`
  - `mov rax, rcx; ret` の trivial method
  - decode 本体ではなく、既定 decoder オブジェクトの小さい accessor / identity helper
- `0x1408adbbc`
  - `qword [rdx + index*8]` で最大 8 本の child をたどる再帰処理
  - `byte [obj+0x274]` / `byte [obj+0x275]` を使って visited / rank を管理し、
    もっとも深い child の depth + 1 を返す
  - したがって `0x1407ae47c` が作る既定オブジェクトは、単純な decoder 単体ではなく
    child object 群を束ねる graph / pipeline manager の可能性がある
- `0x1408adba4` / `0x1408adbb0`
  - `add rcx, 0x18` してそれぞれ `0x1408ae34c` / `0x1408ae39c` へ跳ぶ vtable stub
  - `0x1408ae34c` は `0x1408adcb2` からも call される
  - `0x1408ae39c` は別経路 `0x1408b41ac` からも jump される
  - 既定 decoder オブジェクトの method table が `+0x18` 基点で組まれていることと整合する
- `0x1408ae34c`
  - object 初期化 / reset
  - `dword [obj+0x250]` と `dword [obj+0x254]` を `1.0f (0x3f800000)` に設定
  - `obj+0x50` と `obj+0x150` の 0x100 byte 領域を既定パターンで埋める
- `0x1408ae39c`
  - `or qword ptr [rcx], -1 ; ret`
  - 小さい sentinel/reset helper
- `0x1408ae42c`
  - 8 スロット配列への entry 追加/更新
  - `byte [obj+0x00 ... +0x07]` に key/id
  - `byte [obj+0x48 ... +0x4f]` に flag
  - `float [obj+0x08 ...]` / `float [obj+0x28 ...]` に weight / score らしき値
    を保存する
  - 更新時は `byte [obj+0x258] = 1` を立てる
- `0x1408ae4a8`
  - key/id を引いて `float [obj+0x28 + index*4]` を更新する setter
  - 更新時は `byte [obj+0x258] = 1`
- `0x1408ae4dc`
  - `float [obj+0x254]` を更新する setter
  - 値が変わったときだけ `byte [obj+0x258] = 1`
- `0x1408ae4f8`
  - commit / finalize
  - `dword [obj+0x250] = dword [obj+0x254]`
  - `float [obj+0x28 ...]` を `float [obj+0x08 ...]` へコピー
  - `byte [obj+0x258] = 0`
  - 条件次第で `obj+0x50` へ 0x100 byte のシリアライズ結果を生成し、
    `byte [obj+0x259]` へ成功フラグらしき値を書く
- `0x1408ae5c8`
  - `qword [obj+8]` を基点に `0x1409ca78c(..., 0x10, ...)` を呼び、
    `(ptr,size)` を返す accessor
  - 16 byte record table / chunk table から要素を引いているように見える
- `0x1409ca84c`
  - record table header validator
  - `size >= 0x10` を確認したうえで、先頭 4 byte が
    - `AFS2`
    - または `0x00000000`
    であることを受理する
- `0x1409ca52c`
  - header `byte [table+6]` に応じて 2 byte / 4 byte の key を読む accessor
- `0x1409ca648`
  - `0x1409ca52c` を使う binary search
  - `target key -> record index` を引く helper
  - `byte [table+8 ... +0xb]` の 32 bit 値を record count - 1 として扱っている
- `0x1409ca57c`
  - record index から data offset を求める helper
  - `byte [table+5]` と `byte [table+6]` を stride / element size として使い、
    `table + 0x10` 以降の index area を参照する
- `0x1409ca78c`
  - `AFS2` table に対する `(key -> {value,size,offset})` 解決ラッパ
  - `0x1409ca84c -> 0x1409ca648 -> 0x1409ca8a8` の順に呼ぶ
- `0x1409ca8a8`
  - resolved index から 16 byte record を組み立てる
  - out struct には
    - `dword [out+0]`: key/value (`0x1409ca52c`)
    - `dword [out+4]`: size
    - `qword [out+8]`: aligned offset
    を書く
- `0x1408ae618`
  - `0x1409ca7d4(..., 0x10, ...)` を使って index 参照し、
    `dword [out+0]` を返す accessor
- `0x1407acc00`
  - decoder 用ワークエリア / handle manager の初期化経路
  - `0x1409c5078` / `0x1409c50a4` を使って
    - `slot_size = 0x388`
    - `slot_size = 0x18`
    の 2 種類の manager を組み、global へ保存する
- `0x1407acd80`
  - `0x140e43ca0` の 3 要素テーブルを使う quota / allocator 更新関数
  - `index <= 1` の範囲で
    - current
    - limit
    - remaining
    らしき 3 つ組を更新する
  - `0x1407acc00` が作る manager 群と対になっている可能性が高い
- `0x14017197f` 近傍
  - creator 側で
    - `qword [loader+0x110] = r14`
    - `qword [loader+0x118] = qword [rbx+0x10]`
    を設定する
  - `+0x110` は read backend、`+0x118` は decode device entry を持つという
    先の仮説と一致する
- `0x140171c02` 近傍
  - `rdx = qword [loader+0x118]`
  - `rdx = qword [rdx+0x28]`
  - `rcx = qword [loader+0x120]`
    として `0x1407a37ec` を呼ぶ
  - したがって decode device table entry は単に保持されるだけでなく、
    その `+0x28` interface / context を通じて mount/open 系の処理に実際に渡される

#### mode 7 の分岐

- `0x1407ae3c8`
  - 定数ポインタ `0x1407ab23c` を返すだけの stub
- `0x1407ac664`
  - 定数ポインタ `0x1407ab230` を返すだけの stub
- `0x1407aaf54`
  - `mode == 7` だけ `0x1407ae3c8`
  - それ以外は `0x1407ac664`
  を選ぶ
- したがって mode 7 は `CRIFSMEM:` 特別経路だけでなく、初期化テンプレート自体も別物
  と見てよい
- `0x1407ab230` / `0x1407ab23c`
  - どちらもコード領域に置かれた短いテンプレート本体
  - `0x1407aaf54` では
    - `mode == 7`: `0x1407ab23c`
    - その他: `0x1407ab230`
    を config struct に埋めて `0x1407ab104` へ渡す
  - この config は最終的に read device object の `+0x80` 領域へコピーされる

### 小さい initializer / reset 関数

- `0x1407a72b0`
  - `[rcx+0x18 ... +0x50]` をゼロ初期化
- `0x1407a6f18`
  - `[rcx+0x08 ... +0x48]` をゼロ初期化
- `0x1407a7864`
  - `[rcx+0x00 ... +0x30]` をゼロ初期化
- `0x1407a7dc8`
  - `[rcx]` と `[rcx+0x08]` をゼロ初期化

`+0xa8` 系 callback の静的代入元までは追えたが、そこで見つかった app 側 callback は no-op だった。したがって mount object 初期化から state machine 起動までの静的ルートはつながった一方で、「実データを平文化する本命」はまだ別レイヤにいる可能性が高い。

### 現時点の解釈

- CPK 自体のヘッダ解析はかなりゲーム内に素直に実装されている。
- payload 側は
  - decrypt callback
  - CRC
  - CRILAYLA 判定付き decompress
  の 3 段構え。
- state 6 の object dispatch は
  - `virtual +0x18`: decoded size 取得
  - `virtual +0x10`: decode 実行
  という並びで、codec / transform interface と見て矛盾しない。
- `0x1407ab324` の戻り値が request ごとに `qword [state+0x10]` へ入るため、
  state 6 object は単なる read backend ではなく、decode device table から解決された
  decoder object と考えるのが最も自然。
- さらに `codec_id != 0x80 && codec_id != 0x81` 側には `0x1407ae47c` という
  ローカル既定実装が登録されるため、少なくとも一部 decoder はゲーム本体内に
  実装されている。
- ただし `0x1408adbbc` の再帰構造から、既定実装は単純な 1 関数 decoder ではなく、
  child object / pipeline を束ねる manager 層である可能性が高い。
- さらに `0x1408ae34c/42c/4a8/4dc/4f8/5c8` の挙動は
  - 8 スロットの key/flag/weight 管理
  - dirty flag と commit
  - 16 byte record table 参照
  に寄っており、少なくともこの層は byte-stream decompressor そのものには見えない。
- しかも 16 byte record 側は `AFS2` ヘッダを検証しているため、
  この manager 層は CRI の `AFS2` audio/archive table を扱う補助オブジェクトである
  可能性が高い。
- runtime 初期化は mode `0..7` を一括で走るが、mode 7 だけテンプレートが別で、
  `CRIFSMEM:` 特別処理とも整合する。
- attach 時には mode ごとの 0x20 byte config snapshot も別 table へ保存されるため、
  実 decode ルートは
  - attach table
  - mode config table
  - decode device table
  の少なくとも 3 層で管理されている。
- loader にはさらに
  - `+0x110`: mode ごとの read device backend
  - `+0x118`: decode device table index 0 entry
  が並んで保持されており、payload state 側は前者を直接使っている。
- さらに creator / mount 側では `qword [loader+0x118]->+0x28` が `0x1407a37ec`
  に渡されているため、decode device table entry は open / setup 経路でも実運用されている。
- read device factory でも mode 7 だけ
  - 名称
  - state finalize
  - config template
  が分岐しており、単なる path 別名ではなく別クラス寄りの扱いに見える。
- `0x1409c52b0` / `0x1409c542c` / `0x1409c5438` の並びから見ると、
  state 6 object の裏側には handle manager と非同期 runner を含む
  backend 実行基盤がぶら下がっている。
- ただし今回見つかった app 側 decrypt callback 登録経路は no-op だった。
- そのため、現時点の最有力仮説は
  - 実データは app 独自 callback ではなく CriFs 内部で別処理されている
  - もしくは header / offset / payload mode / `CRIFSMEM:` 経路の別解釈がまだ残っている
  のどちらか。
- したがって Swift 側の native reader は
  1. CPK header / TOC parser
  2. payload read wrapper
  3. optional decrypt / internal transform
  4. optional CRC
  5. optional CRILAYLA decode
  の順で移植するのが自然。

### `0x1408ae5c8` 周辺は AWB / AFS2 adapter の可能性が高い

- `0x1408ae5c8`
  - `qword [rcx+8]` を base に `0x1409ca78c(..., 0x10, key, out_record)` を呼び、
    `qword [out+8] + base` と `dword [out+4]` を返す
  - つまり前段で見えていた `AFS2` の 16-byte record table から
    `ptr,size` を引く accessor そのもの
- `0x1408ae618`
  - `0x1409ca7d4(..., 0x10, index, out_record)` を呼び、
    `dword [out+0]` を返す
  - 16-byte record の key/value を index で引く accessor
- `0x1408ae594`
  - `0x1409ca814(..., 0x10)` を呼んで件数らしき値を取得する
  - `> 0xffff` なら
    `E2011121201:Num contents is over specified.(%d in)`
    を出して失敗
- `0x1408ae654`
  - `0x1409ca75c(..., 0x10)` を呼ぶだけの short accessor
- `0x140d9b328` / `0x140d9b330`
  - `0x1408ae5c8` / `0x1408ae618` のポインタは
    `.didata` 上の 1 箇所にだけ現れ、周囲にも
    `0x1408ae594`, `0x1408ae654`, `0x1408ae6e0`, `0x1408ae7a0`
    など同系統メソッドが並ぶ
  - したがってここは AFS2 reader object の vtable 断片と見るのが自然
- `0x1408ae6e0`
  - `dword [obj+0x30]` の状態を見て分岐する status adapter
  - state 1 のときは `qword [obj+0x28]` を `0x1407a36e8` へ渡し、
    結果 `2/3` に応じて返り値を調整する
  - state 2 のときは `qword [obj]` を AWB handle として扱い、
    null なら
    `E2009102002:Invalid AWB handle.`
    を出す
  - それ以外は `0x140d9b3a8` の table を引く。
    table 先頭 7 要素は `[0, 1, 2, 3, 3, 3, 3]`
- `0x1408ae7a0`
  - `qword [obj]` と `qword [obj+0x28]` を解放したあと、
    `0x1408ae9dc(obj, dword [wrapper+0x28])` を呼ぶ cleanup / close
- `0x1408ae9dc`
  - `edx != 0` のとき
    - `qword [obj+0x38]`
    - `qword [obj+0x20]`
    を `0x14086039c` で解放してゼロ化する
- `0x1408aeae8`
  - `qword [obj+0x18]` と `qword [obj+0x38]` を材料に `0x140899198` を呼び、
    成功時は
    - `word [obj+0x40]` を更新
    - `0x1408607f4` で新ハンドルを確保
    - `0x14079fa74` / `0x1407a06b4` / `0x1407a0ce4` を経て
      `dword [obj+0x30] = 2`
      へ遷移する
  - 失敗時は
    `E2011042101:Illegal AWB file.(path:%s)`
    を出す

以上から、`0x1407ae47c` 経由で登録される built-in decoder object は、
少なくともこの vtable 群に関しては byte-stream decompressor そのものではなく、
`AFS2/AWB` の record lookup・open・status・cleanup を提供する adapter / reader 層
と見るのが妥当。

### `loader + 0x1dc` の設定元

- `0x1407a45e8`
  - binder/path 解決と loader 準備の本体
  - 成功時に少なくとも以下を埋める
    - `qword [loader+0x1b0]`
    - `qword [loader+0x1b8]`
    - `qword [loader+0x1c0]`
    - `qword [loader+0x1a8]`
    - `dword [loader+0x1d8]`
    - `dword [loader+0x190]`
  - その後 `0x1407a5ac4` で read I/O mode を選び、
    `mode <= 7` なら
    - `0x1407aaf08(mode)` を `qword [loader+0x110]`
    - `0x1407ab37c(0)` を `qword [loader+0x118]`
    に入れる
- `0x1407a4856`
  - `test dword [loader+0x190], dword [loader+0x190]`
    が非ゼロのときだけ `0x1407a04f0()` を呼び、
    その戻り値を `dword [loader+0x1dc]` へ格納する
  - したがって `+0x1dc` は固定設定ではなく、
    binder/path 解決後のメタデータから計算される codec kind
    と見るのが自然
- `0x1407a04f0`
  - `0x1407a29f4` で現在オブジェクトを取得
  - `dword [obj+0x28] == 4` のときだけ有効
  - `ecx` 引数には `loader+0x190` が渡っている
  - `rcx = qword [obj+0x60] + 0x88` を作って
    `0x1407a7238` へ渡す
- `0x1407a7238`
  - `movzx eax, byte ptr [rcx+0x8c]; ret`
  - よって `loader+0x1dc` は最終的に
    「type 4 object の `qword [obj+0x60]` が指す subobject の `+0x114` にある 1 byte field」
    を読んだ値
- `0x1407a29f4`
  - global registry `0x140e1e938` を lock/unlock しながら
    `0x1407a227c` で current object を探し、
    見つかれば `qword [obj+8]` を返す

この流れから、`0x80 / 0x81 / other` の分岐は
app 側から任意に設定されるのではなく、
binder で解決した file entry / handle metadata に由来する可能性が高い。
少なくとも `loader+0x1dc` は CPK read request ごとに決まる値で、
state 6 object の選択に直接使われる。

### decoder table 初期化の具体像

- `0x1407ab38c`
  - decode device init 本体
  - `0x1407aa470` で decode device object を生成し、
    `0x140e3f978[index]` へ保存する
  - 続けて同じ index について
    - `0x1407ae4d8` の戻り値を `0x140e43988[index]`
    - `0x1407ae4f0` の戻り値を `0x140e43a68[index]`
    - `0x1407ae500` の戻り値を `0x140e43a70[index]`
    に保存する
  - したがって `other / 0x80 / 0x81` の 3 本は
    この時点で並列に生成・登録される
- `0x1407ab294`
  - これら 3 本の decoder table と `0x140e3f978` の decode device table を順に解放し、
    ゼロクリアする cleanup

ここまでで、
- `0x1407a45e8` が request metadata から `loader+0x1dc` を決める
- `0x1407ab324` がその値を見て 3 本の decoder table から 1 本選ぶ
- 既定の `other` 側には少なくとも `AFS2/AWB` adapter がぶら下がっている
という線はかなり固まった。

### type 4 object のまわり

- `0x1407a227c`
  - global object table を key で binary search する helper
  - 見つかれば table entry を返す
- `0x1407a29f4`
  - registry lock の上で `0x1407a227c` を呼び、見つかった entry の `qword [entry+8]` を返す
- `0x1407a1e28`
  - object type ごとに分岐する検索本体
  - `dword [obj+0x28]` が
    - `3`
    - `4`
    - `5`
    の少なくとも 3 種を扱う
  - type `4` 経路では `qword [obj+0x60]` を使って探索を続ける
  - type `5` 経路では `qword [obj+0x60]` 先頭の count と
    0x50 stride の entry array をたどる
- `0x1407a112c`
  - `ID=` で始まる文字列から 10 桁以下の 10 進 ID を取り出す parser
  - `0x1407a2664` はこれを使って child ID を解決し、
    条件に応じて `0x1407a22c8` / `0x1407a23cc` へ流す

したがって、`loader+0x190` は単なるフラグではなく、
type 4 object を引くための ID に近い値である可能性が高い。
その ID から current object を解決し、さらに `qword [obj+0x60]` 配下の
subobject metadata から codec kind を読んで `loader+0x1dc` に入れている。

### `criloader` 側の `+0x114` flags

- `0x1401717c0`
  - size `0x128` の object を確保し、
    先頭に `'criloader'` を埋める constructor
  - `qword [obj+0x110] = 0`
  - `qword [obj+0x118] = qword [binder_entry+0x10]`
  - `qword [obj+0x120]` を初期化
  - `dword [obj+0x114]` は
    - 条件により `3`
    - optional に `| 2`
    - optional に `| 4`
    - 最後に必ず `| 0x12`
    される
  - よってこの constructor を通る限り、低位 byte の初期値は
    - `0x12`
    - `0x13`
    - `0x16`
    - `0x17`
    のいずれか
- `0x140171e0b`
  - `dword [obj+0x114]` を見ながら read/extract を進める本体
  - `test cl, 2`
    で extract buffer 経路を分ける
  - `and cl, 0x30; cmp cl, 0x10`
    のときだけ、固定の 64 hex 文字列
    `CF53BF9C3767AFB035544EB996AA2439265D40897ED01C3A6BA65DD5FD6C19A3`
    を使う処理へ入る
  - 成功後は `or dword [obj+0x114], 0x20`
- `0x140171d1f`
  - close / finalize 側でも `or dword [obj+0x114], 0x20`
  - `test cl, 4` が立っていれば `qword [obj+0x108]` の終端に `0` を書く

ここからの推定:

- `0x1407a04f0` が本当にこの `criloader` の `+0x114` を読んでいるなら、
  `loader+0x1dc` の低位 byte は少なくともこの経路では
  - 初期段階: `0x12/0x13/0x16/0x17`
  - 後段: `0x32/0x33/0x36/0x37`
  になり、`0x80 / 0x81` にはならない
- その場合、`0x1407ab324` はこの経路では常に `other` decoder table
  (`0x140e43988`) を選び、`0x80 / 0x81` の special path は別経路
  だと解釈できる
- ただし、`type 4 object` の `qword [obj+0x60]` がこの `criloader` そのものだという点は
  まだ未確定。ここは次に object graph をもう少し詰めて確証を取る必要がある

### type 4 / 5 object の管理側

- `0x1407a1b40`
  - `dword [obj+0x28]` で type を分ける helper
  - type `4` では `qword [obj+0x60] + 0x30` を
    `0x1407a8fe4 / 0x1407a8564`
    に渡す
  - type `5` では `qword [obj+0x60]` の
    - `dword [base+0]`
    - `qword [base+8]`
    - `dword [base+0x18]`
    を使って 0x50 stride の entry array を回す
- `0x1407a30a4`
  - binder/object 管理の再構築・再カウントに近い関数
  - registry lock の上で object list を走査し、
    `qword [global+0x60]` 配下も触る
  - `0x1407a2d24` と組み合わせて、child 状態の集計や再評価をしている

したがって、type `4/5` object は
- registry/list node
- `qword [obj+0x60]` が指す subobject
- その subobject の `+0x30` から辿る検索テーブル
の 3 層くらいで組まれている可能性が高い。

### type 4 workspace の構築と `+0x114` の位置づけ

- `0x1407a0e50`
  - type `4` object を実際に構築する前段
  - `0x1407a14b4(..., type=4, kind=2, work_ptr, work_size)` を呼んで object を確保する
  - 返ってきた object について `qword [obj+0x60]` を 0x20 byte align した領域を取り、
    そこへ mount/workspace 本体を組み立てる
  - その workspace には少なくとも
    - `+0x2a8`
    - `+0x2b0`
    - `+0x2b8`
    - `+0x2bc`
    の管理 field がある
  - `0x1407a83e0([workspace+0x30], qword [workspace+0x2b0], dword [workspace+0x2b8])`
    で中核 state を初期化し、
    続いて `0x1407a9400([workspace+0x30], qword [workspace+0x2a8], workspace)`
    で mount/start へ流す
- `0x1407a83e0`
  - `[workspace+0x30]` の大きめ subobject initializer
  - `+0x1c0/+0x1d0/+0x1d8/+0x1e0/+0x1f0/+0x1f8/+0x200/+0x208/+0x210/+0x218/+0x240/+0x248...`
    をまとめて初期化する
  - したがって type `4` の `qword [obj+0x60]` は単なる `criloader` 参照ではなく、
    mount/workspace 全体を指す専用 work area と見るほうが自然
- `0x1407a9400`
  - `Previous mount process is still working.` を持つ mount/start wrapper
  - workspace base に対して
    - `0x1407a67e0([base+0x48])`
    - `0x1407a72b0([base+0x58])`
    - `0x1407a7dc8([base+0x108])`
    - `0x1407a6f18([base+0x120])`
    - `0x1407a6f3c([base+0x1a8])`
    - `0x1407a7864([base+0x170])`
    を呼ぶ
  - `0x1407a04f0 -> 0x1407a7238` が読んでいる effective offset は
    `qword [obj+0x60] + 0x88 + 0x8c = base+0x114`
  - ただし、これは **`[base+0x108]` subobject の field と断定はまだできない**
  - 現時点で言えるのは、workspace 中の `base+0x114` 近傍に
    `0x1407a7dc8([base+0x108])` で初期化される小さい領域があり、
    その周辺を別 helper 群が触っている、というところまで
- `0x1407a7dc8`
  - `[base+0x108]` 付近の小さい領域用 initializer
  - 実際に触るのは
    - `qword [rcx+0] = 0`
    - `dword [rcx+8] = 0`
    だけ
  - したがって workspace 基準 `base+0x114` の値は、
    少なくともこの initializer では固定されず、
    **後段 setter で書かれる field** の可能性が高い

ここで重要なのは、以前の

- 「`type 4 object` の `qword [obj+0x60]` は `criloader` 本体かもしれない」
- 「`loader+0x1dc` はその `criloader + 0x114` flags をそのまま読んでいるかもしれない」

という見方が、かなり弱くなったこと。少なくとも静的に見えている構造では、
`qword [obj+0x60]` は type `4` 専用 workspace であり、`+0x114` はその内部 subobject field
とみるほうが整合的。

### `0x1407a6ba0 / 0x1407a6eb0 / 0x1407a7f1c` は AWB 側

- `0x1407a6eb0`
  - `qword [rcx+8]` を引いて `0x1409c618c / 0x1409c614c` を使い、
    `ptr / size / dword(+0xc)` を返す小さい accessor
- `0x1407a6ba0`
  - `qword [rcx+0x10]` 側を見て 16-byte record を展開する accessor
  - `dword [out+0xc]` まで埋める
- `0x1407a7f1c`
  - 上の 2 本を呼びながら path を `/` 区切りで走査し、
    最後に `rbx+0x60 .. +0xac` へ結果を詰めて `dword [rbx] = 1`
  - 既存の `AFS2/AWB` 仮説と素直に噛み合う

したがって、`0x1407a6ba0 / 0x1407a6eb0` が触る `+0xc` は
`[base+0x108]` subobject の field とは限らず、現時点では **AWB/AFS2 record 側の struct**
として扱うのが安全。

### `0x1407a67fc` は GTOC parser 側

- `0x1407a7240`
  - 引数を並べ替えて `0x1407a67fc` へ jump する wrapper
- `0x1407a67fc`
  - `rdx+0x10` 以降の buffer を扱う parser
  - `byte [rdx+4] == 0` のときは、先頭 `0x10` byte を飛ばした領域に対して
    `0x655f / 0x4115` を使う XOR 変換をかける
  - さらに global flag と `dword [ctx+0x60]` が立っていれば
    `0xbeef00 * 0x301 + byte` 風の hash/CRC を計算し、`dword [ctx+0x60]` と照合する
  - その後 `0x1409c5b74` / `0x1407a7dd4` を使って
    - `Gdata`
    - `Fdata`
    - `AttrData`
    - `GinfData`
    を引き、出力 struct の
    - `+0x08`
    - `+0x10`
    - `+0x18`
    - `+0x20/+0x24/+0x28`
    - optional `+0x40/+0x48`
    を埋める

このため、`0x1407a7240 / 0x1407a67fc` 系は `loader+0x1dc` の codec kind 取得よりも、
**CPK の GTOC table 展開** に近い処理とみるのが自然。

### `0x1407a72xx` helper 群の切り分け

- `0x1407a72b0`
  - `[rcx+0x18 .. +0x50] = 0` の initializer
- `0x1407a72d4`
  - `movzx eax, word ptr [rcx+0x84]`
- `0x1407a72dc`
  - `movzx eax, word ptr [rcx+0x82]`
- `0x1407a72e4`
  - `dword [rcx+0x50] + 0x9d8`
- `0x1407a72f4`
  - `ecx + 0xa08`
- `0x1407a72fc`
  - `dword [rcx+0x40] + 0x588`
- `0x1407a730c`
  - `dword [rcx+0x20] + 0x288`
- `0x1407a7214 / 0x1407a721c / 0x1407a7230`
  - それぞれ定数 `6 / 2 / 4` を返す tiny helper

- caller
  - `0x1407a8390` は `0x1407a721c` を使って size/layout を計算
  - `0x1407a8f1c` は `0x1407a7284` と `0x1407a7230` を使って size/layout を計算
  - `0x1407a993c` は `0x1407a8390`, `0x1407a8f1c`, `0x1407a721c`, `0x1407a7214`,
    `0x1407a72e4`, `0x1407a730c` を使って複数領域の offset を求める

したがって、この `0x72xx` helper 群のかなりの部分は
`base+0x58` 周辺の table/layout 計算と結びついており、
`0x1407a7238` の codec kind getter だけを同列に扱うのは危険。
少なくとも現段階では、
- `0x1407a7238` は `loader+0x1dc` の読み元候補
- それ以外の `0x72xx` 多くは table/layout helper
として切り分けるのが安全。

### `[workspace+0x48]` は CPK header/config parser object

- `0x1407a85d8`
  - `CPK Analyzer` state machine
  - state 4 相当で
    - `rcx = [workspace+0x48]`
    - `rdx = [workspace+0x58]`
    - `r8  = [workspace+0x20]`
    - `r9  = [workspace+0x200]`
    という形で `0x1407a6284` を呼ぶ
- `0x1407a6284`
  - `CPK ` / `@UTF` header parser
  - ここで少なくとも以下の key を読む
    - `EnableFileName`
    - `TocCrc`
    - `ItocCrc`
    - `GtocCrc`
    - `DpkItoc`
    - `EnableTocCrc`
  - 書き込み先は **`[workspace+0x48]` object**
    の
    - `+0x58`
    - `+0x5c`
    - `+0x60`
    - `+0x64`
    - `+0x86`
    - `+0x88`
    - `+0x8c`
    - `+0x90`
  - したがって、この `+0x88/+0x8c` は `loader+0x1dc` の読み元とは別で、
    `raw+0x114` とも一致しない

### `[workspace+0x58]` は CPK TOC/GTOC metadata / getter 群
- `0x1407a91cc`
  - `cpkCore_ReqLoadToc(status:%d)` を持つ TOC allocator
  - status `0x10 / 0x14 / 0x16` に応じて
    - `ALLOC_TOC`
    - `ALLOC_ITOC`
    - `ALLOC_GTOC`
    を選ぶ
  - `0x1407a72a8 / 0x1407a72a0 / 0x1407a7284 / 0x1407a727c / 0x1407a7260 / 0x1407a7254`
    はこの object からサイズ/offset を返す getter 群
- `0x1407a7970`
  - `TocInfo::rtv is null.`
  - `Specified num is more than the number of files(TocInfo::files).`
  - TOC row 1 件を `{ptr, ptr, dword, dword, data_offset, optional_crc, optional_original_crc}`
    風に展開する `TocInfo` reader
- `0x1407a9054`
  - `state == 0x1a` かつ `[workspace+0x58]` の getter が非ゼロなら true
- `0x1407a902c`
  - 同上だが別 getter を使う
- `0x1407a907c`
  - `GET_TOC / GET_ITOC / GET_GTOC` を持つ reader
  - state に応じて
    - `0x1407a728c([workspace+0x58], [workspace+0x108], [workspace+0x200])`
    - `0x1407a7268([workspace+0x58], [workspace+0x170], [workspace+0x200])`
    - `0x1407a7240([workspace+0x58], [workspace+0x120], [workspace+0x200], [workspace+0x108])`
    を使い分ける
  - ここからも `[workspace+0x58]` が TOC/GTOC getter 側の object であることが分かる

このまとまりから、`[workspace+0x58]` は
**TOC/ITOC/GTOC のサイズ・CRC・配置を持つ CPK metadata object** と見てよい。

### `[workspace+0x108]` は TOC index/search object

- `0x1407a8954`
  - `0x1407a72dc([workspace+0x58])` の結果を見て
    - `0x1407a7ad0`
    - `0x1407a7b98`
    を使い分ける
  - 成功時は `{count, size, base+offset}` を返す
- `0x1407a8bbc`
  - 同じく `0x1407a72dc([workspace+0x58])` で分岐し、
    より大きい record を返す
- `0x1407aa020`
  - `0x1407a72d4([workspace+0x58]) == 1` なら別 fast path、
    そうでなければ `0x1407a7688([workspace+0x170], ...)`
  - その後 `0x1407a9b88` などへ流す
- `0x1407a7ad0`
  - `0x1407a7da4` で件数を取り、二分探索で hit を探す
  - `0x1409c618c` で row の 2 key を読み、`0x1407a614c` で比較
  - 成功時は hit pair を out へ返し、`0x1407a7970` へ流す
- `0x1407a7b98`
  - 線形走査版の近い helper
  - 同様に `0x1407a7970` へ流す
- `0x1407a7970`
  - `TocInfo::rtv is null.`
  - `Specified num is more than the number of files(TocInfo::files).`
  - TOC row を `{ptr, ptr, a, b, data_offset, crc, original_crc}` 風に展開する

したがって `[workspace+0x108]` は、
少なくとも今見えている使われ方では **TOC index/search object**。
この object の主要 field は
- `qword [obj+0]`
- `qword [obj+8]`
- `dword [obj+0x10]`
- `dword [obj+0x14]`
- `word [obj+0x18]`
- `dword [obj+0x20]`
付近で、`0x1407a7238` が読んでいる `raw+0x114` とは自然には繋がらない。

ここは重要で、`raw+0x114` を `[workspace+0x108]` object の field とみなす根拠は
今のところ弱い。`0x1407a7238` は引き続き **別の小さい metadata field**
を見ている可能性が高い。

### `raw+0x114` は `base+0x88` subobject の field とみるのが自然

- `0x1407a14b4`
  - generic object creator
  - call site `0x1407a0f1e` では
    - `type = 4`
    - `kind = 2`
    - `work_ptr = r9`
    - `obj->60 = align(work_ptr, 0x20)`
    を設定する
- `0x1407a0e50`
  - 上の type 4 / kind 2 object を作ったあと、
    `qword [obj+0x60]` を大きい workspace として使う
  - 実際に
    - `+0x2a8`
    - `+0x2b0`
    - `+0x2b8`
    - `+0x2bc`
    を書き、
    `base+0x30` を mount/start object として初期化する
- `0x1407a197c`
  - generic object destructor
  - type `4` のときは `qword [obj+0x60] + 0x30` に対して
    `0x1407a857c` / `0x1407a8544` を呼ぶ
  - したがって type 4 workspace 内に少なくとも `base+0x30` subobject がある
- `0x1407a04f0`
  - `0x1407a29f4(id)` で object を取り、
    `dword [obj+0x28] == 4` なら
    `rcx = qword [obj+0x60] + 0x88`
    を作って `0x1407a7238` に渡す
- `0x1407a7238`
  - `movzx eax, byte ptr [rcx+0x8c]`
  - つまり実際に読んでいるのは
    **`byte [workspace_base + 0x88 + 0x8c] == byte [workspace_base + 0x114]`**

この形から、`raw+0x114` を workspace 直下の単独 field とみるより、
**`base+0x88` を先頭とする埋め込み subobject の field**
とみるほうが自然になった。

### `base+0x88` は loader-like subobject の可能性が高い

- `0x1401717c0`
  - loader-like object creator
  - `0x128` byte を確保して初期化する
  - field
    - `+0x100`
    - `+0x108`
    - `+0x110`
    - `+0x114`
    - `+0x118`
    - `+0x120`
    を使う
  - `+0x114` には
    - 初期値 `3`
    - optional `| 2`
    - optional `| 4`
    - 最後に `| 0x12`
    - 条件次第で `| 0x20`
    が入る
- `0x140171d70`
  - `movl 0x114(%rbx), %ecx`
  - `flags & 0x30 == 0x10` のときだけ
    fixed-key / hash 風の処理へ進む

したがって `0x1407a04f0 -> 0x1407a7238` が読んでいる byte は、
**type 4 workspace の `base+0x88` に埋め込まれた loader-like subobject の flags low byte**
である可能性がかなり高い。

さらに、この仮説には offset 配置の整合もある。

- workspace base を `B` とすると
  - `B + 0x88 + 0x100 = B + 0x188`
  - `B + 0x88 + 0x108 = B + 0x190`
  - `B + 0x88 + 0x110 = B + 0x198`
  - `B + 0x88 + 0x114 = B + 0x19c`
  - `B + 0x88 + 0x118 = B + 0x1a0`
  - `B + 0x88 + 0x120 = B + 0x1a8`
- 既存の解析で
  - `0x1407a45e8` が `+0x190` を条件付きで見て
    `+0x19c` 由来の codec kind を `+0x1dc` へ流す
  - `0x1407a45e8` / `0x1407a4274` / `0x1407a04f0` が
    `+0x188/+0x190/+0x198/+0x1a0/+0x1a8/+0x1dc`
    をまとまった field 群として扱う
  ことが分かっている

つまりこの object の `+0x190/+0x198/+0x19c/+0x1a0/+0x1a8` は、
**`base+0x88` embedded loader-like subobject の `+0x108/+0x110/+0x114/+0x118/+0x120`**
として綺麗に読める。

この offset 一致は、単なる「似ている」より一段強い根拠になる。

現時点の未確定点:

- `0x1407a0000 .. 0x1407aa000` 範囲では
  `0x1401717c0 / 0x140171b60 / 0x140171d70 / 0x140171950`
  への direct call は見つかっていない
- したがって `base+0x88` subobject の初期化は
  - 別領域の helper
  - memset / field copy
  - あるいは別 constructor family
  の可能性が残る

今後は `base+0x88` を直接取る helper / caller を探して、
この subobject が本当に `criloader` family と同型かを詰める。

### request object 側の field 役割も少し見えた

- `0x1407a3fbc`
  - request/reset helper
  - 少なくとも以下を初期化する
    - `+0x188 = 0`
    - `+0x190 = 0`
    - `+0x198 = 0`
    - `+0x1a0 = -1`
    - `+0x1a8 = -1`
    - `+0x1b0/+0x1b8/+0x1c0/+0x1c8/+0x1d0/+0x1d8/+0x1e0/+0x1e8/+0x1f0`
- `0x1407a45e8`
  - request/setup helper
  - `0x1407a0018` の解決結果を request に展開する
  - 具体的には
    - `+0x188 <- raw path / source path pointer`
    - `+0x198 <- 0x1407a5d3c(...)` で作った normalized path pointer
    - `+0x1a0 <- caller supplied int`
    - `+0x1a8 <- resolved size/limit`
    - `+0x190 <- resolved object id`
    - `+0x1dc <- 0x1407a04f0(+0x190)` で求めた codec kind
- `0x1407a4274`
  - `mov edx, [request+0x1dc]`
  - `call 0x1407ab324`
  - したがって `+0x1dc` が decoder table selector であることはほぼ確定
- `0x1407a42d4 .. 0x1407a437d`
  - `+0x1a8` は size/limit check に使う
  - `+0x190 != 0` のときだけ `0x1407a04f0` を呼ぶ

このまとまりから、
- `+0x190` は type graph / binder で解決した object id
- `+0x1dc` はその id 由来の codec kind
- `+0x1a8` は payload size / bound
とみるのが自然。

補足:

- `0x1407a3c30`
  - request-like object constructor
  - `+0x10` に internal path buffer
  - `+0x18` にその capacity / size
  - `+0x108` に `0x1407ab564(...)` で作った backend handle
  - `+0x168/+0x170`, `+0x148/+0x150` は callback slot
  - `+0x13f = 0x101` を既定値として入れる
- `0x1407a5d3c`
  - path copy helper
  - `'/'` を `'\\'` に正規化しつつ destination buffer にコピー
  - 成功時は destination pointer を返す

### request -> payload state の写像もだいぶ見えた

- `0x1407a4274`
  - request object を見て `decoder object` を optional に取得
  - その後 `0x1407ab784` に request 情報を流し込む
- `0x1407ab784`
  - payload state setup helper
  - 少なくとも以下の対応が見える
    - `state + 0x10 <- caller stack +0x40`
      - `0x1407a4274` から見ると optional decoder object
    - `state + 0x30 <- request + 0x1b0`
    - `state + 0x40 <- request + 0x1a8`
    - `state + 0x50 <- request + 0x1b8 + request + 0x1d0`
    - `state + 0x58 <- read size`
    - `state + 0x70 <- buffer size`
    - `state + 0x89 <- request + 0x13e`
    - `state + 0x8a <- request + 0x13f`
    - `state + 0x8c <- request + 0x1d8` の low byte
    - `state + 0x8d <- decoder 取得有無に近い 1 byte flag`
  - さらに
    - `state + 0x78/+0x80`
    - `state + 0x28`
    - `state + 0x8e`
    なども caller stack から初期化される

この写像から、
- `request + 0x1a8` は state 側の length/limit
- `request + 0x1b0/+0x1b8/+0x1d0` は read span の基底/offset
- `request + 0x1d8` は payload mode / small flag
に近い可能性が高い。

なお `state + 0x10` が optional decoder object であることは、
後段の `state 6` が `qword [state+0x10]` に virtual call を掛ける既存解析とも整合する。

### `0x1407a0018` / `0x1407a2664` / locator 解決の具体像

`0x1407a0018` の返り値 `0x48` byte struct は、単なる flat record ではなく
**primary locator 候補 / alternate locator 候補 / 共通 metadata を束ねた中間結果**
として読むのが自然になった。

`0x1407a45e8` の実際の展開コードまで追うと、返り値 base を `R` としたとき
request field への写像は次のようになる。

- 常に共通
  - `request + 0x1a8 <- R + 0x18`
  - `request + 0x190 <- dword(R + 0x28)`
  - `request + 0x1c0 <- R + 0x10`
  - `request + 0x1d8 <- dword(R + 0x2c)`
- primary path (`R + 0x38 == 0`)
  - `request + 0x1b0 <- R + 0x20`
  - `request + 0x1c8 <- R + 0x00`
  - `request + 0x1b8 <- R + 0x08`
  - `request + 0x1e0 <- 0`
  - `request + 0x1e8 <- 0`
  - `request + 0x1f0 <- -1`
- alternate path (`R + 0x38 != 0`)
  - `request + 0x1b0 <- R + 0x38`
  - `request + 0x1c8 <- R + 0x30`
  - `request + 0x1b8 <- R + 0x40`
  - `request + 0x1e0 <- R + 0x20`
  - `request + 0x1e8 <- R + 0x00`
  - `request + 0x1f0 <- R + 0x08`

このため、`R + 0x20` / `R + 0x38` は単なる normalized path pointer というより、
**resolver が選んだ primary / alternate path token**
として読むほうが整合しやすい。

#### `0x1407a0018`

- 入口で local `0x30` byte をゼロクリアし、`0x1407a2664` に渡す
- `0x1407a2664` 成功後、まず `rbx` に対して以下を埋める
  - `+0x00 <- primary/selected pointer`
  - `+0x08 <- primary qword A`
  - `+0x10 <- primary qword B`
  - `+0x18 <- primary qword C`
  - `+0x20 <- normalized path pointer`
  - `+0x28 <- resolved object id`
  - `+0x2c <- alt resolver kind`
  - `+0x30/+0x38/+0x40 <- alternate locator 側の 3 field`
- `+0x190` や `+0x1dc` に流れる値はこの struct の
  - `+0x28` object id
  - `+0x2c` alt resolver kind
  と整合する

未確定なのは `+0x00/+0x08/+0x10/+0x18` の厳密な名前だが、
少なくとも `0x1407a11c0` の selector と合わせると
**「locator 候補 2 系統 + common trailer」** という形はかなり強い。

#### `0x1407a11c0`

- local `0x48` byte を用意して `0x1407a0018` を呼ぶ
- `esi != 0` かつ `result + 0x10 != 0` のときは alternate locator を選ぶ
  - 選択元:
    - `result + 0x10`
    - `result + 0x18`
    - `result + 0x30`
  - `*out_selected = 1`
- それ以外は primary locator を選ぶ
  - 選択元:
    - `result + 0x00`
    - `result + 0x08`
    - `result + 0x20`
  - `*out_selected = 0`
- どちらを選んでも
  - `result + 0x38`
  - `result + 0x40`
  - `result + 0x28`
  は共通 trailer として後段へ渡る

つまり `0x1407a11c0` は
- primary
- alternate
の 2 候補から 1 つを選びつつ、
**共通 metadata はそのまま維持する selector**
と見てよい。

#### `0x1407a2664`

- まず `0x1407a112c(path)` を呼び、`ID=...` 形式を優先解釈する
- `ID=` が取れて `mode != 1` のときは fast path:
  - `0x1407a22c8(object, parsed_id, ...)`
- それ以外は generic path:
  - `0x1407a23cc(object, temp_request, 0, out_found)`
- generic path 成功時、必要なら secondary output に local `0x20` byte をコピーする

ここから、
- `0x1407a2664` は高レベルの name/id resolver
- `0x1407a23cc` は path から type graph をたどる resolver
という整理がかなり自然になった。

#### `0x1407a22c8`

- `ID=` fast path 用の thin wrapper
- caller stack 上に large temporary request block を作り
  - `+0x20 <- primary output buffer`
  - `+0x30 <- parsed id`
  - 周辺の補助 field をゼロ初期化
 したうえで `0x1407a23cc` を呼ぶ
- 成功時は
  - primary output が欲しければ `0x38..0x57` の `0x20` byte をそのまま返す
  - secondary output しか要らなければ
    - `+0x00 <- path/sentinel`
    - `+0x08 <- qword`
    - `+0x10 <- qword`
    - `+0x28 <- dword`
    を拾って返す

したがって `0x1407a22c8` 自体に特別な locator 生成ロジックはなく、
**`ID=` を large temporary request へ詰めて `0x1407a23cc` に流す adapter**
として読むのが安全。

### locator row builder (`0x1407a7970`) の shape

`0x1407a75d4` / `0x1407a7688` / `0x1407a7808` を追うと、
最終的な `0x38` byte locator row は `0x1407a7970` が組み立てると見てよい。

#### `0x1407a7970`

- 入力:
  - `rcx = row table wrapper`
  - `rdx = out_row`
  - `r8d = row index`
- row table 実体は `qword [wrapper]`
- 成功時は少なくとも以下を埋める
  - `+0x00 <- qword field #1`
  - `+0x08 <- qword field #2`
  - `+0x10 <- dword field #3`
  - `+0x14 <- dword field #4`
  - `+0x18 <- qword field #5 + 0x800`
  - `+0x20 <- dword field #6`
  - `+0x28 <- qword field #7`
  - `+0x30 <- optional dword field`
  - `+0x34 <- optional named field`
  - `+0x38 <- optional named-field valid flag`
- 末尾で
  - `+0x10 == 0` または global flag `0x140e1edb8 != 1`
    のとき `+0x30 = 0`
  - `+0x14 == 0 && +0x10 != 0`
    のとき `+0x14 <- +0x10`

この形は、前に `0x1407a8a70 / 0x1407a8d20 / 0x1407aa110 / 0x1407a9ff8`
から観測した row layout と一致する。

#### `0x1407a7688`

- `0x1407a731c` で 2 本の sorted table から index を解く
- 見つかった index から out struct を作る
  - `+0x00 <- requested id`
  - `+0x04 <- table value A`
  - `+0x08 <- table value B`
  - `+0x10 <- relative offset / span`
  - `+0x18 <- optional extra value`
- これを `0x1407a9ff8` が受けて
  - small out:
    - `+0x00 <- value A`
    - `+0x04 <- value B`
    - `+0x08 <- file base + relative offset`
  - large locator row:
    - `+0x10 <- value A`
    - `+0x14 <- value B`
    - `+0x18 <- file base + relative offset`
    - `+0x20 <- requested id`
    - `+0x30 <- optional extra value`
    を組み立てる

#### `0x1407a5e18` / `0x1407a5ee8`

- `0x1407a7688` が `out + 0x10` に入れる `relative offset / span` は
  ここで計算される
- どちらも
  - `qword [obj]`
  - `qword [obj+8]`
  - `qword [obj+0x28]`
  - `qword [obj+0x30]`
  - `dword [obj+0x1c]`
  - `dword [obj+0x20]`
  を使い、index 範囲ごとの chunk 長を累積する
- `word` ベースの group size から mask を作り、
  各 entry length を align しながら合算しているので、
  ここで返るのは単なる row index ではなく
  **grouped block table を畳み込んだ相対 byte offset**
  と見るのが自然

このため `0x1407a7970` / `0x1407a9ff8` / `0x1407aa110` が row に入れる
`+0x18` は、かなり高い確度で
**`file base + relative byte offset`**
である。

#### `0x1407a7808`

- 16-bit local serial を受けて
  - table A/B のどちらに属するかを判定
  - global id を引き直して
  - `0x1407a7688` を再利用する thin wrapper

#### `0x1407a9ff8` / `0x1407aa110` / `0x1407a9b88`

- `0x1407a9ff8`
  - `word [obj+0x58+0x84]` を count 的に見て
  - `count == 1` のとき `0x1407a9b88`
  - それ以外は `0x1407a7688`
- `0x1407aa110`
  - `0x1407a7808` を使う 16-bit local serial variant
- `0x1407a9b88`
  - `0x1407a75d4 -> 0x1407a7970` を使う single-group variant

要するに locator 解決は
- single-group path
- dual-table path
- 16-bit local serial path
の 3 系統があり、最終的には **同じ locator row shape** に揃えられる。

### `0x1407a23cc` の役割の補足

- `0x1407a23cc` は `temp_request` を受けて
  - `0x1407a1e28`
  - fallback で `0x1407a260c`
  を通して object graph をたどる
- type 3 object 群を走査して path 結合を試し、
  条件が合えば
  - sentinel path `0x140e1ea84`
  - base path `qword [obj+0x60] + 8`
  - relative locator
  を `temp_request` 側へ埋め戻す
- type 2 object かつ `bit 1` が立っている場合は
  `qword [obj+0x60]` 由来の別 path/base を優先させる

ここはまだ field 名を断定しないほうが安全だが、
少なくとも `0x1407a23cc` は
**binder/object graph から locator 候補を構築し、必要に応じて base path を差し替える resolver**
と読める。

### `0x1407a45e8` の request 展開

`0x1407a45e8` は `0x1407a0018` の返り値を request object へ実際に展開する本体。
今回ここを追ったことで、locator 解決結果と request field の対応がかなり直接に結び付いた。

- `request + 0x188 <- raw input path`
- `request + 0x198 <- normalized path` (`0x1407a5d3c` の戻り値)
- `request + 0x1a0 <- caller supplied int`
- `request + 0x190 <- dword(R + 0x28)` resolved object id
- `request + 0x1dc <- 0x1407a04f0(request + 0x190)` codec kind
- `request + 0x1d8 <- dword(R + 0x2c)` alt resolver kind / payload mode に近い値
- `request + 0x1a8 <- R + 0x18` length / bound
- `request + 0x1c0 <- R + 0x10`
- `request + 0x1d0 <- caller supplied read offset` (`0x1407a4274` の `r14`)

さらに:

- `request + 0x1c8` が非ゼロなら `byte [request + 0x13c] = 1`
- `request + 0x1b0` がゼロだと `0x1407a5ac4` まで進めずエラー
- `request + 0x120/+0x128` は後段で `0x1407a5ac4` が mode/interface を埋める
- `request + 0x110/+0x118` は `0x1407aaf08/0x1407ab37c` による runtime table lookup 結果
- `0x1407a361c` は
  - `request + 0x1a8 > 0` ならそれを優先
  - そうでなければ `request + 0x128` と `request + 0x1c8` を `0x1407a5800` に渡して
    length を再計算
  する

したがって `request + 0x1c8` は単なる補助ポインタではなく、
**fallback size/bound 解決にも使われる locator-side handle**
である可能性が高い。

`0x1407a4274` の `0x1407ab784` 呼び出し直前も追うと、

- `request + 0x1d0` は `0x1407a4274` に渡された read offset そのもの
- `payload state + 0x50 <- request + 0x1b8 + request + 0x1d0`
- `payload state + 0x40 <- request + 0x1a8`
- `payload state + 0x78 <- request + 0x1c8`
- `payload state + 0x48 <- request + 0x1b0`
- `payload state + 0x10 <- optional decoder object`

という対応になる。

したがって current best reading は:

- `request + 0x1b8`: read base
- `request + 0x1d0`: caller supplied delta
- `payload state + 0x50`: effective read offset
- `request + 0x1a8`: bound / limit

である。

この結果、少なくとも request object のうち
- `+0x188`
- `+0x190`
- `+0x198`
- `+0x1a8`
- `+0x1b0`
- `+0x1b8`
- `+0x1c0`
- `+0x1c8`
- `+0x1d8`
- `+0x1dc`
- `+0x1e0`
- `+0x1e8`
- `+0x1f0`
は、ほぼそのまま locator 解決結果の展開先として説明できる。

補足:

- `0x14079f7c0(obj, out_pair)` は
  - `out_pair[0] <- dword [obj+0x28]` object type
  - `out_pair[1] <- qword [obj+0x10]` から辿る sibling/child chain count
  を返す helper
- `0x1407a45e8` は `0x1407a0018` 後にこれを呼び、
  少なくとも
  - `type == 2`
  - `child_count == 0`
  の組を special case として扱う

このことから、locator 展開の primary / alternate 分岐には
単なる path の有無だけでなく、
**resolved object の type / child topology**
も効いている可能性が高い。

### 動的トレースの足場

- [frida_diva_agent.js](/Users/tamakuwa/project_diva_mac/tools/frida_diva_agent.js)
  に内部 hook を追加した
  - `0x1407a0018` (`ResolveRequest`)
  - `0x1407a45e8` (`RequestSetup`)
  - `0x1407a361c` (`RequestBound`)
  - `0x1407ab324` (`DecoderResolve`)
  - `0x1407ab784` (`PayloadSetup`)
- [frida_diva_attach.py](/Users/tamakuwa/project_diva_mac/tools/frida_diva_attach.py)
  には
  - `.venv_re` site-packages fallback
  - JSONL 出力 (`--out`)
  - type filter (`--only-type`)
  - `PermissionDeniedError` の構造化出力
  を追加した

現環境での観測結果:

- attach
  - `process-found: DivaMegaMix.exe`
  - その後 `frida.PermissionDeniedError`
- spawn
  - Wine 経由で直接 spawn しても `frida.PermissionDeniedError`

したがって現時点では、
**Frida による Wine 配下 `DivaMegaMix.exe` への attach / spawn instrumentation は
ユーザー権限ではブロックされている**
と扱うのが妥当。

この blocker が解けるまでは、
- 静的解析
- Wine/Steam 側ログ観測
- native 側の decode pipeline 受け皿実装
を主経路にする。

### `request + 0x128` interface object と `request + 0x1c8` の読み直し

`0x1407a361c` の fallback bound 解決と、その周辺で使われる小さい wrapper 群を追うと、
`request + 0x128` は単一関数ポインタではなく
**複数 callback を持つ backend interface object**
と読むのが自然になった。

#### `0x1407a361c`

- `request + 0x1a8 > 0` ならその値を bound として即返す
- そうでなければ
  - `rcx <- request + 0x128`
  - `rdx <- request + 0x1c8`
  - `r8 <- &out_qword`
  で `0x1407a5800` を呼ぶ
- したがって fallback bound 解決は
  **interface object + backend context**
  の組で行われる

`0x1407a5800` 自体は runtime function として切れておらず、
まだ正体未確定の entry/thunk が混じっている可能性がある。
ただし近傍と caller 群を追うと、
同系統の wrapper 群がかなり明瞭に見える。

#### 同系統 wrapper

- `0x1407a5828`
  - `qword [iface + 0x48]` があれば
    - `rcx <- backend context`
    - `rdx <- out_qword`
    で call
  - caller:
    - `0x1407abec1`
- `0x1407a5850`
  - `qword [iface + 0x68]` があれば
    - `rcx <- backend context`
    - `rdx <- out_qword`
    で call
  - caller:
    - `0x1407af1aa`
- `0x1407a59c4`
  - `dword [out_flag] = 1`
  - `qword [iface + 0x38]` を
    - `rcx <- backend context`
    - `rdx <- out_flag`
    で call
  - caller:
    - `0x1407abe9f`
- `0x1407a59e4`
  - `dword [out_flag] = 1`
  - `qword [iface + 0x58]` を
    - `rcx <- backend context`
    - `rdx <- out_flag`
    で call
  - caller:
    - `0x1407af18e`
- `0x1407a5a34`
  - `qword [iface + 0x30]` を main callback として使う
  - `0x1407acd80(..., 1, ...)` の戻り値を補助引数にして forward
  - caller:
    - `0x1407abe76`
- `0x1407a5bc8`
  - `qword [iface + 0x88]` があれば forward
  - caller:
    - `0x1407abe41`
- `0x1407a5bec`
  - `qword [iface + 0x50]` があれば forward
  - caller:
    - `0x1407af15f`

#### state machine caller

- `0x1407abd58`
  - `payload state` の read / progress 管理本体
  - `0x1407a5bc8`
  - `0x1407a5a34`
  - `0x1407a59c4`
  - `0x1407a5828`
  を順に使う
- `0x1407af0f8`
  - 別系統の cursor / stream 進行 state machine
  - `0x1407a5bec`
  - `0x1407a59e4`
  - `0x1407a5850`
  を使う

この並びから少なくとも、
`request + 0x128` は
- open/read issue
- flag/status poll
- qword-size progress / bound query
- notify / pre-read callback
のような役割を分けた
**stream/backend interface vtable-like object**
と見るのが自然。

#### field 名の読み替え

この結果、
前段で「locator-side handle」と読んでいた
`request + 0x1c8`
は、より正確には
**locator 解決で選ばれた backend context / stream handle**
と置くほうが整合する。

さらに `0x1407a45e8` の実コードを素直に読むと、

- primary branch
  - `request + 0x1b0 <- qword [rbp + 0x0f]`
  - `request + 0x1c8 <- qword [rbp - 0x11]`
  - `request + 0x1b8 <- qword [rbp - 0x09]`
- alternate branch
  - `request + 0x1b0 <- qword [rbp + 0x27]`
  - `request + 0x1c8 <- qword [rbp + 0x1f]`
  - `request + 0x1b8 <- qword [rbp + 0x2f]`

となっており、少なくとも
`request + 0x1b0`
は fallback の `0x1407a5ac4` に渡せる path-like value でなければ整合しにくい。

補助的に、

- `0x1407a5054`
  - `dword [0x140d98178]` を返すだけの global mode getter
- `0x1407a0520`
  - `qword 0x140e1ea84` を返すだけの global sentinel getter

も見えている。
`0x1407a45e8` では
- `0x1407a5054() == 1`
- かつ `request + 0x1c8 == 0`
の組をエラー扱いし、
さらに
- `request + 0x1c8 == 0x140e1ea84`
なら `request + 0x1c8 = 0`
へ正規化する。

したがって `request + 0x1c8` は
単なる optional pointer ではなく、
**backend context のうち null / sentinel / real handle を区別して扱う値**
と見るのが自然。

### global mode `== 2` の専用経路

`0x1407a5054` の xref を追うと、
これは単なる飾りではなく、少なくとも一部の
backend open / handle 解決フローを切り替える
**global mode switch**
として使われている。

#### `0x1407a0aac`

- `obj == null` なら false
- `qword [obj] != 0` なら true
- そうでない場合だけ `0x1407a5054()`
- `mode == 2` なら `dword [resolved_object + 0x28]`
  が type `4/5` のとき true

つまり mode `2` では、
通常の pointer presence 判定に加えて
resolved object type `4/5`
を special case で通す。

#### `0x1407a88d4`

- `mode == 2` なら
  - `qword [obj+8]`
  - `0x1407a351c`
  を使って handle を回収しようとする
- それ以外は
  - `qword [obj+0x1c8]`
  を優先し
  - 空なら `0x1407a351c` で埋める

ここから、
`request + 0x1c8`
の lazy fill と
global mode `2`
が連動していることが分かる。

#### `0x1407a1738`

この関数は `0x1407a36e8` で何らかの state/type を得たあと、
`dword [local] == 2` の場合に
`0x1407a5054()` を見る。

- `mode == 2`
  - `0x1407a5ac4(path, &deviceId, &iface)`
  - `0x1407a5a04(iface, path, 3, 0, out_handle)`
  - `0x1407a5800(iface, out_handle, &out_size)`
  - `0x1407a5744(iface, out_handle)`
- それ以外
  - `0x1407a351c(obj, out_handle)`
  - `0x1407a5ac4(path, &deviceId, &iface)`
  - `0x1407a5800(iface, out_handle, &out_size)`

という分岐になる。

したがって mode `2` では、
通常の object -> handle 解決を一部迂回して
**path parser / interface wrapper / size query / close**
の専用経路へ入る。

この観点でも
- `request + 0x1b0`: selected path token
- `request + 0x1c8`: backend context / real handle
- `request + 0x128`: backend interface object
という整理が整合する。

さらに `0x1407a3dd8` の失敗経路では、

- `0x1407a3ede`
  - `r8 <- request + 0x1b0`
  - `rdx <- "W2018102998:Failed to load '%s'."`
  で logging している

ので、`request + 0x1b0` は少なくとも
**log 上は文字列 path として扱える token**
であることがほぼ確実になった。

### `qword [obj+0x108]` 由来 handle と work object 経路

`0x1407ab76c` はごく小さい accessor で、

- `rcx <- qword [obj + 0x108]`
- 戻り値 `rax <- qword [rcx + 8]`

を返すだけだった。

caller を見ると、この値は request / load フローの中で
`request + 0x1c8`
へ直接流し込まれる。

- `0x1407a454e`
  - `call 0x1407ab76c`
  - `request + 0x1c8 <- rax`
- `0x1407a4b26`
  - 同様に `request + 0x1c8 <- rax`

したがって `qword [obj+0x108]`
は backend-handle object 本体、
その `+8`
が request 側へ渡される **real handle / context**
と見るのが自然。

#### `0x1407a3dd8`

`request` 実行 wrapper では、

- `0x1407a4274` 後に `esi = dword [request + 0x1c]`
- `esi == 1` なら
  - `rcx <- request + 0x110`
  - `rdx <- request + 0x20`
  - `call 0x1407aad08`
- `esi == 3` なら
  - `request + 0x1b0` を `%s` にして
    `"W2018102998:Failed to load '%s'."`
    を出す

という分岐になる。

ここでも
- `request + 0x110`: primary decode device / runtime entry
- `request + 0x20`: work object storage
- `request + 0x1b0`: path token
という読みが噛み合う。

#### `0x1407aa3a0`

これは small work object constructor に見える。

- `size 0x30` を確保/初期化
- `dword [obj + 0x18] <- mode`
- `qword [obj + 0x00] <- arg_r8`
- `qword [obj + 0x08] <- arg_r9`
- `qword [obj + 0x20] <- self`

#### `0x1407aad08 -> 0x1407aa3f0`

`0x1407aad08` は thunk で、本体は `0x1407aa3f0`。

- `rdx += 0x10`
- `rcx <- qword [work + 0x70]`
- `call 0x1407ae0a0`
- `dword [work + 0x80] == 1` なら
  - `rcx <- qword [work + 0xa8]`
  - `call 0x1409c6644`

`0x1407ae0a0` 側は

- `qword [backend + 0x00]` に対して `0x14079ec28`
- `qword [backend + 0x60]` に対して `0x1407aecc4`
- 最後に `qword [backend + 0x00]` へ `0x14079ec80`

という形なので、
`0x1407aad08`
は decode device entry そのものというより
**backend/work object を begin/end つきで初期化する adapter**
と見るのが自然。

したがって `0x1407a0018` の result struct についても
- primary path
  - `R + 0x00`: primary backend context
  - `R + 0x08`: primary read base / offset
  - `R + 0x20`: primary selected path token
- alternate path
  - `R + 0x30`: alternate backend context
  - `R + 0x40`: alternate read base / offset
  - `R + 0x38`: alternate selected path token
と読む仮説が以前より強くなった。

一方で
- `request + 0x1e0/+0x1e8/+0x1f0`
の厳密な fallback 意味づけはまだ未確定で、
alternate locator の補助 field / serial / secondary offset のどれか
までは絞れているが、断定はまだ早い。

### 解析ツールの `.venv_re` 自動参照

今後の静的解析を既存シェルから止めずに流せるよう、
PE 系ツールに共通 bootstrap を追加した。

- 新規:
  - [bootstrap_local_venv.py](/Users/tamakuwa/project_diva_mac/tools/bootstrap_local_venv.py)
- 更新:
  - [pe_function_summary.py](/Users/tamakuwa/project_diva_mac/tools/pe_function_summary.py)
  - [pe_quick_xrefs.py](/Users/tamakuwa/project_diva_mac/tools/pe_quick_xrefs.py)
  - [pe_disassemble.py](/Users/tamakuwa/project_diva_mac/tools/pe_disassemble.py)
  - [pe_member_access_scan.py](/Users/tamakuwa/project_diva_mac/tools/pe_member_access_scan.py)
  - [pe_rtti_scan.py](/Users/tamakuwa/project_diva_mac/tools/pe_rtti_scan.py)
  - [pe_runtime_functions.py](/Users/tamakuwa/project_diva_mac/tools/pe_runtime_functions.py)
  - [pe_string_xrefs.py](/Users/tamakuwa/project_diva_mac/tools/pe_string_xrefs.py)
  - [pe_code_xrefs.py](/Users/tamakuwa/project_diva_mac/tools/pe_code_xrefs.py)

これで `python3` 直実行でも `.venv_re/lib/python*/site-packages` を自動で拾う。
