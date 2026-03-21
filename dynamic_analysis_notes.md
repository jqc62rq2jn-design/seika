# Dynamic Analysis Notes

## 2026-03-14

### 起動観測

- 追加ツール: [launch_diva_probe.py](/Users/tamakuwa/project_diva_mac/tools/launch_diva_probe.py)
- 検証コマンド:

```bash
python3 /Users/tamakuwa/project_diva_mac/tools/launch_diva_probe.py --duration 8 --interval 0.5
```

- 観測結果:
  - `DivaMegaMix.exe` は少なくとも約 `7.727s` 生存
  - 同時に `steam.exe`, `steamwebhelper.exe`, `crashpad_handler.exe` を観測
  - したがって「即死して attach 不可能」ではなく、短時間だが十分に観測可能

### Frida

- 追加ツール:
  - [frida_diva_agent.js](/Users/tamakuwa/project_diva_mac/tools/frida_diva_agent.js)
  - [frida_diva_attach.py](/Users/tamakuwa/project_diva_mac/tools/frida_diva_attach.py)
- `frida-ps` による process enumeration は成功
- ただし `device.attach(pid)` と `device.spawn(...); attach(spawned_pid)` はどちらも `frida.PermissionDeniedError` で失敗
- 現環境では Frida は process 列挙まで可能だが attach 権限が不足している

### WineDbg

- `winedbg.exe` は以下に存在:
  - `/Users/tamakuwa/project_diva_mac/dist/Project DIVA Mega Mix Plus.app/Contents/Resources/CrossOverRuntime/lib/wine/x86_64-windows/winedbg.exe`
- 起動方法:

```bash
'/Users/tamakuwa/project_diva_mac/dist/Project DIVA Mega Mix Plus.app/Contents/Resources/CrossOverRuntime/CrossOver-Hosted Application/wine' \
  --bottle "$HOME/Library/Application Support/Project DIVA Mega Mix Plus/Bottle" \
  --scope private \
  'Z:\Users\tamakuwa\project_diva_mac\dist\Project DIVA Mega Mix Plus.app\Contents\Resources\CrossOverRuntime\lib\wine\x86_64-windows\winedbg.exe' \
  'Z:\Users\tamakuwa\project_diva_mac\dist\Project DIVA Mega Mix Plus.app\Contents\Resources\game\Hatsune Miku Project DIVA Mega Mix Plus\DivaMegaMix.exe'
```

- `strings winedbg.exe` から hidden option を確認:
  - `--auto`
  - `--command`
  - `--file`
  - `--exec`
- 非対話実行の当たりを付けるため、`cmd.exe /c exit` 相当へ

```bash
'/Users/tamakuwa/project_diva_mac/dist/Project DIVA Mega Mix Plus.app/Contents/Resources/CrossOverRuntime/CrossOver-Hosted Application/wine' \
  --bottle "$HOME/Library/Application Support/Project DIVA Mega Mix Plus/Bottle" \
  --scope private \
  'Z:\Users\tamakuwa\project_diva_mac\dist\Project DIVA Mega Mix Plus.app\Contents\Resources\CrossOverRuntime\lib\wine\x86_64-windows\winedbg.exe' \
  --auto --command help --command quit \
  'Z:\windows\system32\cmd.exe' /c exit
```

  を試したが、標準出力には即座の help / quit 応答が出ず、単純な `--command` 直打ちだけでは挙動が読みづらい。
  次は `--file` で command script を渡すか、TTY 前提で短い scripted session を作る方がよい。

### 取得できた breakpoint 情報

- `kernel32!CreateFileW` 相当: `0x006fffffecd000`
- `kernel32!ReadFile` 相当: `0x006fffffecfd48`
- `advapi32!CryptDecrypt` 相当: `0x006fffffbcf040`
- `advapi32!CryptImportKey` 相当: `0x006fffffbd0e40`

`CryptDecrypt` / `CryptImportKey` は今回の実行では未ヒットだった。

### Game 側の file read wrapper

大きい `ReadFile` (`R8 = 0x25188`) で以下の backtrace を取得:

- `divamegamix+0x7ac4b6`
- `divamegamix+0x7a5a84`
- `divamegamix+0x7abe7b`
- `divamegamix+0x7ab617`
- `divamegamix+0x7a4a99`
- `divamegamix+0x7aaa2b`
- `divamegamix+0x9c5496`
- `divamegamix+0x79f08d`
- `divamegamix+0x997018`

静的逆アセンブル結果:

- [pe_disassemble.py](/Users/tamakuwa/project_diva_mac/tools/pe_disassemble.py) で `divamegamix+0x7ac450` を読むと、
  - seek helper `divamegamix+0x7ac818` を呼ぶ
  - 続いて `ReadFile` を呼ぶ
  - 失敗時は `GetLastError` 相当の API を経由してエラーログ関数 `divamegamix+0x79d634` に流す

要するに `0x1407ac450-0x1407ac4f8` は「ファイルハンドルから offset 調整後に read する wrapper」で、
`0x1407ac818-0x1407ac86e` はその前段の「file pointer 調整 helper」と見てよい。

### CreateFileW の直接呼び出し

`CreateFileW` を `divamegamix` caller のみに絞って止めたところ、少なくとも 1 件は
`crashreport\\db\\...` を開いていた。

- backtrace 先頭:
  - `divamegamix+0x23299bf7`
  - `divamegamix+0x749b55`
  - `divamegamix+0x23148adb`
  - `divamegamix+0x230e8a8a`

このヒット自体は CPK ではなく crash report 系だったため、次は `CreateFileW` を `Z:` 開始に絞ったまま継続観測するのがよい。

### 次に追うべき点

- `ReadFile` caller chain `0x7ac4b6 -> 0x7a5a84 -> 0x7abe7b ...` の静的追跡
- `CreateFileW` の `Z:` 開始ヒットで、実際に `diva_main.cpk` / `diva_dlc00.cpk` を開く箇所を確定
- `CryptDecrypt` が未ヒットなので、実 asset 復号が
  - CryptoAPI ではない
  - まだそのコードパスに到達していない
  - もしくは独自復号
  のどれかを切り分ける
