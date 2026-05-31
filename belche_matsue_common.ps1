Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

function Get-BelcheMatsueProfilePath {
    return (Join-Path $PSScriptRoot 'belche_matsue_profile.json')
}

function Get-BelcheMatsueProfile {
    $profilePath = Get-BelcheMatsueProfilePath
    if (-not (Test-Path -LiteralPath $profilePath)) {
        throw "Profile file not found: $profilePath"
    }

    return (Get-Content -LiteralPath $profilePath -Raw -Encoding UTF8 | ConvertFrom-Json)
}

function Normalize-Text {
    param([string]$Text)

    if ($null -eq $Text) {
        return $null
    }

    return $Text.Normalize([System.Text.NormalizationForm]::FormKC)
}

function Resolve-BelcheMatsueLogPath {
    param(
        [string]$SearchRoot = $PSScriptRoot
    )

    if (-not (Test-Path -LiteralPath $SearchRoot)) {
        throw "Search root not found: $SearchRoot"
    }

    $profile = Get-BelcheMatsueProfile
    $keywords = @($profile.logNameKeywords | ForEach-Object { Normalize-Text $_ })
    $candidates = New-Object System.Collections.Generic.List[object]

    foreach ($file in Get-ChildItem -LiteralPath $SearchRoot -File -Filter *.txt -ErrorAction Stop) {
        $normalizedName = Normalize-Text $file.BaseName
        $matched = $true

        foreach ($keyword in $keywords) {
            if ($normalizedName -notlike ('*{0}*' -f $keyword)) {
                $matched = $false
                break
            }
        }

        if ($matched) {
            $candidates.Add($file)
        }
    }

    if ($candidates.Count -eq 0) {
        throw "Matsue log file not found under: $SearchRoot"
    }

    return (
        $candidates |
        Sort-Object -Property @(
            @{ Expression = 'LastWriteTime'; Descending = $true }
            @{ Expression = 'Name'; Descending = $false }
        ) |
        Select-Object -First 1
    ).FullName
}

function New-Failure {
    param(
        [string]$HostName,
        [string]$Command,
        [string]$Reason
    )

    [PSCustomObject]@{
        Host    = $HostName
        Command = $Command
        Reason  = $Reason
    }
}

function Get-PromptInfo {
    param([string]$Line)

    if ($Line -match '^\[(?<user>[^@\]]+)@(?<host>[^\s\]]+)[^\]]*\]\$\s+(?<command>.+)$') {
        return [PSCustomObject]@{
            Host    = $Matches.host
            Command = $Matches.command.Trim()
            Kind    = 'bracket'
        }
    }

    if ($Line -match '^\((?<host>[^)]+)\)-\((?<role>[^)]+)\)=#\s+(?<command>.+)$') {
        return [PSCustomObject]@{
            Host    = '{0} ({1})' -f $Matches.host, $Matches.role
            Command = $Matches.command.Trim()
            Kind    = 'cms'
        }
    }

    if ($Line -match '^(?<user>[^@\s]+)@(?<host>[^\s>]+)>\s+(?<command>.+)$') {
        return [PSCustomObject]@{
            Host    = $Matches.host
            Command = $Matches.command.Trim()
            Kind    = 'angle'
        }
    }

    if ($Line -match '^\$\s+(?<command>.+)$') {
        return [PSCustomObject]@{
            Host    = 'local-shell'
            Command = $Matches.command.Trim()
            Kind    = 'shell'
        }
    }

    return $null
}

function Get-CommandBlocks {
    param([string[]]$Lines)

    $blocks = New-Object System.Collections.Generic.List[object]
    $current = $null

    for ($i = 0; $i -lt $Lines.Count; $i++) {
        $line = $Lines[$i]
        $prompt = Get-PromptInfo -Line $line

        if ($null -ne $prompt) {
            if ($null -ne $current) {
                $blocks.Add([PSCustomObject]@{
                    PromptLine  = $current.PromptLine
                    Host        = $current.Host
                    Command     = $current.Command
                    Kind        = $current.Kind
                    OutputLines = $current.OutputLines.ToArray()
                    StartLine   = $current.StartLine
                })
            }

            $current = [ordered]@{
                PromptLine  = $line
                Host        = $prompt.Host
                Command     = $prompt.Command
                Kind        = $prompt.Kind
                OutputLines = New-Object System.Collections.Generic.List[string]
                StartLine   = $i + 1
            }

            continue
        }

        if ($null -ne $current) {
            $current.OutputLines.Add($line)
        }
    }

    if ($null -ne $current) {
        $blocks.Add([PSCustomObject]@{
            PromptLine  = $current.PromptLine
            Host        = $current.Host
            Command     = $current.Command
            Kind        = $current.Kind
            OutputLines = $current.OutputLines.ToArray()
            StartLine   = $current.StartLine
        })
    }

    return $blocks.ToArray()
}

function Get-FirstNonEmptyLine {
    param([string[]]$Lines)

    foreach ($line in $Lines) {
        if (-not [string]::IsNullOrWhiteSpace($line)) {
            return $line.Trim()
        }
    }

    return $null
}

function Convert-UptimeToDays {
    param([string]$Line)

    $dayMatch = [regex]::Match($Line, '\bup\s+(?<days>\d+)\s+days?')
    if ($dayMatch.Success) {
        $days = [double]$dayMatch.Groups['days'].Value

        $clockMatch = [regex]::Match($Line, '\bup\s+\d+\s+days?,\s+(?<hours>\d+):(?<minutes>\d+)')
        if ($clockMatch.Success) {
            $days += ([double]$clockMatch.Groups['hours'].Value / 24.0)
            $days += ([double]$clockMatch.Groups['minutes'].Value / 1440.0)
            return $days
        }

        $minuteMatch = [regex]::Match($Line, '\bup\s+\d+\s+days?,\s+(?<minutes>\d+)\s+min')
        if ($minuteMatch.Success) {
            $days += ([double]$minuteMatch.Groups['minutes'].Value / 1440.0)
        }

        return $days
    }

    $shortClockMatch = [regex]::Match($Line, '\bup\s+(?<hours>\d+):(?<minutes>\d+)')
    if ($shortClockMatch.Success) {
        return ([double]$shortClockMatch.Groups['hours'].Value / 24.0) +
            ([double]$shortClockMatch.Groups['minutes'].Value / 1440.0)
    }

    $shortMinuteMatch = [regex]::Match($Line, '\bup\s+(?<minutes>\d+)\s+min')
    if ($shortMinuteMatch.Success) {
        return [double]$shortMinuteMatch.Groups['minutes'].Value / 1440.0
    }

    return $null
}

function Convert-ElapsedTimeToDays {
    param([string]$Text)

    $match = [regex]::Match($Text, '^(?<days>\d+)d(?:\s+(?:(?<hours>\d+):(?<minutes>\d+):(?<seconds>\d+)|(?<mins>\d+)\s+min))?$')
    if (-not $match.Success) {
        return $null
    }

    $days = [double]$match.Groups['days'].Value

    if ($match.Groups['hours'].Success) {
        $days += ([double]$match.Groups['hours'].Value / 24.0)
        $days += ([double]$match.Groups['minutes'].Value / 1440.0)
        $days += ([double]$match.Groups['seconds'].Value / 86400.0)
    }
    elseif ($match.Groups['mins'].Success) {
        $days += ([double]$match.Groups['mins'].Value / 1440.0)
    }

    return $days
}

function Test-UptimeBlock {
    param([object]$Block)

    $failures = New-Object System.Collections.Generic.List[object]
    $line = Get-FirstNonEmptyLine -Lines $Block.OutputLines

    if ($null -eq $line) {
        $failures.Add((New-Failure -HostName $Block.Host -Command $Block.Command -Reason '出力が空のため、稼働時間を確認できません。'))
        return $failures
    }

    $days = Convert-UptimeToDays -Line $line
    if ($null -eq $days) {
        $failures.Add((New-Failure -HostName $Block.Host -Command $Block.Command -Reason ("稼働時間を解析できません。出力: {0}" -f $line)))
        return $failures
    }

    if ($days -lt 7.0) {
        $failures.Add((New-Failure -HostName $Block.Host -Command $Block.Command -Reason ("稼働時間が 7日未満です。出力: {0}" -f $line)))
    }

    return $failures
}

function Test-NtpqBlock {
    param([object]$Block)

    $failures = New-Object System.Collections.Generic.List[object]
    $peerLines = @($Block.OutputLines | Where-Object { $_ -match '^\s*[\*\+\-ox#]' })

    if ($peerLines.Count -eq 0) {
        $failures.Add((New-Failure -HostName $Block.Host -Command $Block.Command -Reason 'peer行を検出できないため、NTP同期状態を確認できません。'))
        return $failures
    }

    $selectedPeer = $peerLines | Where-Object { $_ -match '^\s*\*' } | Select-Object -First 1
    if ($null -eq $selectedPeer) {
        $failures.Add((New-Failure -HostName $Block.Host -Command $Block.Command -Reason 'remote欄で * が付いた同期先が1件もありません。'))
    }

    return $failures
}

function Test-DfBlock {
    param([object]$Block)

    $failures = New-Object System.Collections.Generic.List[object]
    $foundUsePercent = $false
    $offenders = New-Object System.Collections.Generic.List[string]

    foreach ($line in $Block.OutputLines) {
        $match = [regex]::Match($line, '(?<percent>\d+)%\s+(?<mount>\S+)\s*$')
        if (-not $match.Success) {
            continue
        }

        $foundUsePercent = $true
        $percent = [int]$match.Groups['percent'].Value
        $mount = $match.Groups['mount'].Value

        if ($percent -ge 85) {
            $offenders.Add(('{0}={1}%' -f $mount, $percent))
        }
    }

    if (-not $foundUsePercent) {
        $failures.Add((New-Failure -HostName $Block.Host -Command $Block.Command -Reason 'Use% を含む行を検出できないため、ディスク使用率を確認できません。'))
        return $failures
    }

    if ($offenders.Count -gt 0) {
        $failures.Add((New-Failure -HostName $Block.Host -Command $Block.Command -Reason ("Use% が 85%以上の項目があります: {0}" -f ($offenders -join ', '))))
    }

    return $failures
}

function Test-ServerBlock {
    param([object]$Block)

    $failures = New-Object System.Collections.Generic.List[object]
    $outputText = $Block.OutputLines -join "`n"

    $refreshedMatch = [regex]::Match($outputText, 'Standby Refreshed\?\s+(?<value>\S+)', 'IgnoreCase')
    $shadowingMatch = [regex]::Match($outputText, 'Standby Shadowing:\s+(?<value>\S+)', 'IgnoreCase')
    $linkMatch = [regex]::Match($outputText, 'Duplication Link:\s+(?<value>\S+)', 'IgnoreCase')

    $badStateReasons = New-Object System.Collections.Generic.List[string]

    if (-not $refreshedMatch.Success) {
        $badStateReasons.Add('Standby Refreshed? を検出できません。')
    }
    elseif ($refreshedMatch.Groups['value'].Value -ine 'yes') {
        $badStateReasons.Add(("Standby Refreshed? が {0} です (期待値: yes)" -f $refreshedMatch.Groups['value'].Value))
    }

    if (-not $shadowingMatch.Success) {
        $badStateReasons.Add('Standby Shadowing を検出できません。')
    }
    elseif ($shadowingMatch.Groups['value'].Value -ine 'on') {
        $badStateReasons.Add(("Standby Shadowing が {0} です (期待値: on)" -f $shadowingMatch.Groups['value'].Value))
    }

    if (-not $linkMatch.Success) {
        $badStateReasons.Add('Duplication Link を検出できません。')
    }
    elseif ($linkMatch.Groups['value'].Value -ine 'up') {
        $badStateReasons.Add(("Duplication Link が {0} です (期待値: up)" -f $linkMatch.Groups['value'].Value))
    }

    if ($badStateReasons.Count -gt 0) {
        $failures.Add((New-Failure -HostName $Block.Host -Command $Block.Command -Reason ($badStateReasons -join ' ')))
    }

    $elapsedOptions = [System.Text.RegularExpressions.RegexOptions]::IgnoreCase -bor [System.Text.RegularExpressions.RegexOptions]::Multiline
    $elapsedMatch = [regex]::Match($outputText, 'Elapsed Time since Init/Interchange:\s*(?<value>.+)$', $elapsedOptions)
    if (-not $elapsedMatch.Success) {
        $failures.Add((New-Failure -HostName $Block.Host -Command $Block.Command -Reason 'Elapsed Time since Init/Interchange を検出できません。'))
        return $failures
    }

    $elapsedText = $elapsedMatch.Groups['value'].Value.Trim()
    $days = Convert-ElapsedTimeToDays -Text $elapsedText
    if ($null -eq $days) {
        $failures.Add((New-Failure -HostName $Block.Host -Command $Block.Command -Reason ("Elapsed Time since Init/Interchange を解析できません。出力: {0}" -f $elapsedText)))
        return $failures
    }

    if ($days -lt 7.0) {
        $failures.Add((New-Failure -HostName $Block.Host -Command $Block.Command -Reason ("Elapsed Time since Init/Interchange が 7日未満です。出力: {0}" -f $elapsedText)))
    }

    return $failures
}

function Test-StatappBlock {
    param([object]$Block)

    $failures = New-Object System.Collections.Generic.List[object]
    $rows = New-Object System.Collections.Generic.List[object]

    foreach ($line in $Block.OutputLines) {
        $match = [regex]::Match($line, '^(?<name>\S+)\s+(?<current>\d+)\s*/\s*(?<total>\d+)\s+(?<state>\S+)')
        if (-not $match.Success) {
            continue
        }

        $rows.Add([PSCustomObject]@{
            Name    = $match.Groups['name'].Value
            Current = [int]$match.Groups['current'].Value
            Total   = [int]$match.Groups['total'].Value
            State   = $match.Groups['state'].Value
        })
    }

    if ($rows.Count -eq 0) {
        $failures.Add((New-Failure -HostName $Block.Host -Command $Block.Command -Reason 'プロセス行を検出できないため、statapp を確認できません。'))
        return $failures
    }

    foreach ($row in $rows) {
        if ($row.Current -ne $row.Total) {
            $failures.Add((New-Failure -HostName $Block.Host -Command $Block.Command -Reason ("{0} の起動数が {1}/{2} で、x=y ではありません。" -f $row.Name, $row.Current, $row.Total)))
        }

        if ($row.State -ine 'UP') {
            $failures.Add((New-Failure -HostName $Block.Host -Command $Block.Command -Reason ("{0} の状態が {1} で、UP ではありません。" -f $row.Name, $row.State)))
        }
    }

    return $failures
}

function Test-Block {
    param([object]$Block)

    switch -Regex ($Block.Command) {
        '^uptime$' { return Test-UptimeBlock -Block $Block }
        '^(?:/usr/sbin/)?ntpq -p$' { return Test-NtpqBlock -Block $Block }
        '^df -[hk]$' { return Test-DfBlock -Block $Block }
        '^server$' { return Test-ServerBlock -Block $Block }
        '^statapp$' { return Test-StatappBlock -Block $Block }
        default { return @() }
    }
}

function Invoke-BelcheMatsueCheck {
    param([string]$Path)

    if (-not (Test-Path -LiteralPath $Path)) {
        throw "ファイルが見つかりません: $Path"
    }

    $lines = Get-Content -LiteralPath $Path -Encoding UTF8
    $blocks = Get-CommandBlocks -Lines $lines

    $targetBlocks = @($blocks | Where-Object {
        $_.Command -match '^uptime$' -or
        $_.Command -match '^(?:/usr/sbin/)?ntpq -p$' -or
        $_.Command -match '^df -[hk]$' -or
        $_.Command -match '^server$' -or
        $_.Command -match '^statapp$'
    })

    if ($targetBlocks.Count -eq 0) {
        throw 'チェック対象のコマンドが見つかりませんでした。'
    }

    $failures = New-Object System.Collections.Generic.List[object]
    foreach ($block in $targetBlocks) {
        foreach ($failure in (Test-Block -Block $block)) {
            $failures.Add($failure)
        }
    }

    return [PSCustomObject]@{
        Failures        = $failures.ToArray()
        TargetBlockCount = $targetBlocks.Count
    }
}

function Trim-TrailingBlankLines {
    param([string[]]$Lines)

    $list = New-Object System.Collections.Generic.List[string]
    foreach ($line in $Lines) {
        $list.Add($line)
    }

    while ($list.Count -gt 0 -and [string]::IsNullOrWhiteSpace($list[$list.Count - 1])) {
        $list.RemoveAt($list.Count - 1)
    }

    return $list.ToArray()
}

function Trim-LeadingBlankLines {
    param([string[]]$Lines)

    $list = New-Object System.Collections.Generic.List[string]
    foreach ($line in $Lines) {
        $list.Add($line)
    }

    while ($list.Count -gt 0 -and [string]::IsNullOrWhiteSpace($list[0])) {
        $list.RemoveAt(0)
    }

    return $list.ToArray()
}

function Try-GetTextFileInRoot {
    param([string]$DirectoryPath)

    if (-not (Test-Path -LiteralPath $DirectoryPath)) {
        return $null
    }

    return (Get-ChildItem -LiteralPath $DirectoryPath -File -Filter *.txt -ErrorAction SilentlyContinue | Sort-Object Name | Select-Object -First 1)
}

function Get-TextFileInRoot {
    param([string]$DirectoryPath)

    $file = Try-GetTextFileInRoot -DirectoryPath $DirectoryPath
    if ($null -eq $file) {
        throw "txt file not found in: $DirectoryPath"
    }

    return $file.FullName
}

function Get-LatestSaturdayTemplateRoot {
    param([string]$BaseDirectory)

    if (-not (Test-Path -LiteralPath $BaseDirectory)) {
        throw "Results root not found: $BaseDirectory"
    }

    $today = (Get-Date).Date
    $candidates = New-Object System.Collections.Generic.List[object]

    foreach ($item in Get-ChildItem -LiteralPath $BaseDirectory -Directory -Force -ErrorAction SilentlyContinue) {
        if ($item.Name -notmatch '^(?<date>\d{8})$') {
            continue
        }

        try {
            $parsed = [datetime]::ParseExact(
                $Matches.date,
                'yyyyMMdd',
                [System.Globalization.CultureInfo]::InvariantCulture
            )
        }
        catch {
            continue
        }

        if ($parsed.Date -gt $today) {
            continue
        }

        if ($parsed.DayOfWeek -ne [System.DayOfWeek]::Saturday) {
            continue
        }

        $candidates.Add([PSCustomObject]@{
            Date = $parsed.Date
            Path = $item.FullName
        })
    }

    if ($candidates.Count -eq 0) {
        throw "No Saturday folder found under: $BaseDirectory"
    }

    return ($candidates | Sort-Object Date -Descending | Select-Object -First 1).Path
}

function Test-TemplateRootMatchesMatsueProfile {
    param(
        [string]$TemplateRoot,
        [object]$Profile
    )

    foreach ($requiredDirectory in @($Profile.requiredSubdirectories)) {
        if (-not (Test-Path -LiteralPath (Join-Path $TemplateRoot $requiredDirectory))) {
            return $false
        }
    }

    $checks = @(
        @{ Directory = 'AES'; Regex = $Profile.aesHostRegex }
        @{ Directory = 'CM';  Regex = $Profile.cmHostRegex }
        @{ Directory = 'CMS'; Regex = $Profile.cmsHostRegex }
    )

    foreach ($check in $checks) {
        $file = Try-GetTextFileInRoot -DirectoryPath (Join-Path $TemplateRoot $check.Directory)
        if ($null -eq $file) {
            return $false
        }

        $content = Get-Content -LiteralPath $file.FullName -Raw -Encoding UTF8
        if ($content -notmatch $check.Regex) {
            return $false
        }
    }

    return $true
}

function Find-BelcheResultsRootForMatsue {
    $profile = Get-BelcheMatsueProfile
    $mtsRoot = $profile.windowsResultsRoot

    if (-not (Test-Path -LiteralPath $mtsRoot)) {
        throw "MTS root not found: $mtsRoot"
    }

    $candidates = New-Object System.Collections.Generic.List[string]

    foreach ($dir in Get-ChildItem -LiteralPath $mtsRoot -Directory -Force -ErrorAction Stop) {
        try {
            $templateRoot = Get-LatestSaturdayTemplateRoot -BaseDirectory $dir.FullName
        }
        catch {
            continue
        }

        if (Test-TemplateRootMatchesMatsueProfile -TemplateRoot $templateRoot -Profile $profile) {
            $candidates.Add($dir.FullName)
        }
    }

    if ($candidates.Count -eq 0) {
        throw "Matsue belche results root not found under: $mtsRoot"
    }

    return ($candidates | Sort-Object | Select-Object -First 1)
}

function New-UniqueDirectoryPath {
    param([string]$BasePath)

    if (-not (Test-Path -LiteralPath $BasePath)) {
        return $BasePath
    }

    $parent = Split-Path -Parent $BasePath
    $leaf = Split-Path -Leaf $BasePath
    $index = 1

    while ($true) {
        $candidate = Join-Path $parent ("{0}_{1}" -f $leaf, $index)
        if (-not (Test-Path -LiteralPath $candidate)) {
            return $candidate
        }

        $index++
    }
}

function Copy-DirectoryContents {
    param(
        [string]$Source,
        [string]$Destination
    )

    New-Item -ItemType Directory -Path $Destination -Force | Out-Null

    foreach ($item in Get-ChildItem -LiteralPath $Source -Force) {
        $target = Join-Path $Destination $item.Name
        Copy-Item -LiteralPath $item.FullName -Destination $target -Recurse -Force
    }
}

function Get-AesBlocksByIp {
    param([string[]]$Lines)

    $blocks = [ordered]@{}

    for ($i = 0; $i -lt $Lines.Count; $i++) {
        if ($Lines[$i] -notmatch 'ssh cust@(?<ip>\d{1,3}(?:\.\d{1,3}){3})') {
            continue
        }

        $ip = $Matches.ip
        $end = -1
        for ($j = $i + 1; $j -lt $Lines.Count; $j++) {
            if ($Lines[$j] -match ('^Connection to {0} closed\.$' -f [regex]::Escape($ip))) {
                $end = $j
                break
            }
        }

        if ($end -lt 0 -or $end -le ($i + 1)) {
            continue
        }

        $sessionLines = @($Lines[($i + 1)..($end - 1)])
        $start = -1
        for ($j = 0; $j -lt $sessionLines.Count; $j++) {
            if ($sessionLines[$j] -match '^\[cust@[^\]]+\]\$\s+uptime$') {
                $start = $j
                break
            }
        }

        if ($start -lt 0) {
            continue
        }

        $stop = $sessionLines.Count
        for ($j = $start; $j -lt $sessionLines.Count; $j++) {
            if ($sessionLines[$j] -match '^\[cust@[^\]]+\]\$\s+exit$' -or $sessionLines[$j] -match '^logout$') {
                $stop = $j
                break
            }
        }

        if ($stop -le $start) {
            continue
        }

        $blockLines = Trim-TrailingBlankLines -Lines @($sessionLines[$start..($stop - 1)])
        $blocks[$ip] = $blockLines
        $i = $end
    }

    return $blocks
}

function Get-DadminBlocksByIp {
    param([string[]]$Lines)

    $blocks = [ordered]@{}

    for ($i = 0; $i -lt $Lines.Count; $i++) {
        if ($Lines[$i] -notmatch 'ssh dadmin@(?<ip>\d{1,3}(?:\.\d{1,3}){3})') {
            continue
        }

        $ip = $Matches.ip
        $end = -1
        for ($j = $i + 1; $j -lt $Lines.Count; $j++) {
            if ($Lines[$j] -match ('^Connection to {0} closed\.$' -f [regex]::Escape($ip))) {
                $end = $j
                break
            }
        }

        if ($end -lt 0 -or $end -le ($i + 1)) {
            continue
        }

        $sessionLines = @($Lines[($i + 1)..($end - 1)])
        $start = -1
        for ($j = 0; $j -lt $sessionLines.Count; $j++) {
            if ($sessionLines[$j] -match '^\[dadmin@[^\]]+\]\$\s+server$' -or $sessionLines[$j] -match '^dadmin@[^\s>]+>\s+server$') {
                $start = $j
                break
            }
        }

        if ($start -lt 0) {
            continue
        }

        $stop = $sessionLines.Count
        for ($j = $start; $j -lt $sessionLines.Count; $j++) {
            if (
                $sessionLines[$j] -match '^\[dadmin@[^\]]+\]\$\s+exit$' -or
                $sessionLines[$j] -match '^dadmin@[^\s>]+>\s+exit$' -or
                $sessionLines[$j] -match '^\[dadmin@[^\]]+\]\$\s+ssh\s+cms@' -or
                $sessionLines[$j] -match '^dadmin@[^\s>]+>\s+ssh\s+cms@' -or
                $sessionLines[$j] -match '^logout$'
            ) {
                $stop = $j
                break
            }
        }

        if ($stop -le $start) {
            continue
        }

        $rawBlock = @($sessionLines[$start..($stop - 1)])
        $trimmed = New-Object System.Collections.Generic.List[string]
        foreach ($line in $rawBlock) {
            if ($line -match '^\s*display alarms\b' -or $line -match '^\s*ALARM REPORT\b') {
                break
            }

            $trimmed.Add($line)
        }

        $blocks[$ip] = Trim-TrailingBlankLines -Lines $trimmed.ToArray()
        $i = $end
    }

    return $blocks
}

function Get-CmsBlocksInOrder {
    param([string[]]$Lines)

    $groups = New-Object System.Collections.Specialized.OrderedDictionary
    $blocks = Get-CommandBlocks -Lines $Lines

    foreach ($block in $blocks) {
        if ($block.Command -notmatch '^(ntpq -p|uptime|date|df -k)$') {
            continue
        }

        if ($block.Host -notmatch 'CMS|cms|BDL') {
            continue
        }

        if (-not $groups.Contains($block.Host)) {
            $groups.Add($block.Host, [ordered]@{
                Lines        = (New-Object System.Collections.Generic.List[string])
                CommandCount = 0
            })
        }

        $entry = $groups[$block.Host]
        if ($entry.CommandCount -ge 4) {
            continue
        }

        $groupLines = [System.Collections.Generic.List[string]]$entry.Lines
        $groupLines.Add($block.PromptLine)
        foreach ($line in $block.OutputLines) {
            $groupLines.Add($line)
        }
        $entry.CommandCount++
    }

    $result = New-Object System.Collections.Generic.List[object]
    foreach ($key in $groups.Keys) {
        $entry = $groups[$key]
        $groupLines = [System.Collections.Generic.List[string]]$entry.Lines
        $result.Add([PSCustomObject]@{
            Host  = $key
            Lines = (Trim-TrailingBlankLines -Lines $groupLines.ToArray())
        })
    }

    return $result.ToArray()
}

function Get-SectionHostLine {
    param([string[]]$SectionLines)

    for ($i = 1; $i -lt $SectionLines.Count; $i++) {
        if (-not [string]::IsNullOrWhiteSpace($SectionLines[$i])) {
            return $SectionLines[$i]
        }
    }

    return $null
}

function Inject-BlockIntoSection {
    param(
        [string[]]$SectionLines,
        [string[]]$InsertedLines,
        [string[]]$TailMarkers
    )

    $sshIndex = -1
    for ($i = 0; $i -lt $SectionLines.Count; $i++) {
        if ($SectionLines[$i] -match '^ssh\s+') {
            $sshIndex = $i
            break
        }
    }

    if ($sshIndex -lt 0) {
        return $SectionLines
    }

    $tailStart = $SectionLines.Count
    if ($null -ne $TailMarkers -and $TailMarkers.Count -gt 0) {
        for ($i = $sshIndex + 1; $i -lt $SectionLines.Count; $i++) {
            $matched = $false
            foreach ($marker in $TailMarkers) {
                if ($SectionLines[$i] -match $marker) {
                    $matched = $true
                    break
                }
            }

            if ($matched) {
                $tailStart = $i
                break
            }
        }
    }

    $prefix = @($SectionLines[0..$sshIndex])
    $tail = @()
    if ($tailStart -lt $SectionLines.Count) {
        $tail = Trim-LeadingBlankLines -Lines @($SectionLines[$tailStart..($SectionLines.Count - 1)])
    }

    $rendered = New-Object System.Collections.Generic.List[string]
    foreach ($line in $prefix) {
        $rendered.Add($line)
    }

    $rendered.Add('')
    foreach ($line in (Trim-TrailingBlankLines -Lines $InsertedLines)) {
        $rendered.Add($line)
    }

    if ($tail.Count -gt 0) {
        $rendered.Add('')
        foreach ($line in $tail) {
            $rendered.Add($line)
        }
    }

    return $rendered.ToArray()
}

function Get-SectionRanges {
    param(
        [string[]]$Lines,
        [int]$StartIndex,
        [int]$EndExclusive
    )

    $ranges = New-Object System.Collections.Generic.List[object]
    for ($i = $StartIndex; $i -lt $EndExclusive; $i++) {
        if ($Lines[$i] -ne '-----------------------') {
            continue
        }

        $sectionEnd = $EndExclusive
        for ($j = $i + 1; $j -lt $EndExclusive; $j++) {
            if ($Lines[$j] -eq '-----------------------') {
                $sectionEnd = $j
                break
            }
        }

        $ranges.Add([PSCustomObject]@{
            Start = $i
            End   = $sectionEnd
        })

        $i = $sectionEnd - 1
    }

    return $ranges.ToArray()
}

function Update-TemplateByIp {
    param(
        [string]$FilePath,
        [hashtable]$BlocksByIp,
        [string]$TargetHostRegex,
        [string]$SshRegex,
        [string[]]$TailMarkers
    )

    $lines = Get-Content -LiteralPath $FilePath -Encoding UTF8
    $sections = Get-SectionRanges -Lines $lines -StartIndex 0 -EndExclusive $lines.Count
    $rendered = New-Object System.Collections.Generic.List[string]
    $cursor = 0

    foreach ($section in $sections) {
        if ($cursor -lt $section.Start) {
            foreach ($line in $lines[$cursor..($section.Start - 1)]) {
                $rendered.Add($line)
            }
        }

        $sectionLines = @($lines[$section.Start..($section.End - 1)])
        $hostLine = Get-SectionHostLine -SectionLines $sectionLines
        $updated = $sectionLines

        if ($null -ne $hostLine -and $hostLine -match $TargetHostRegex) {
            $sshLine = $sectionLines | Where-Object { $_ -match $SshRegex } | Select-Object -First 1
            if ($null -ne $sshLine -and $sshLine -match '@(?<ip>\d{1,3}(?:\.\d{1,3}){3})') {
                $ip = $Matches.ip
                if ($BlocksByIp.Contains($ip)) {
                    $updated = Inject-BlockIntoSection -SectionLines $sectionLines -InsertedLines $BlocksByIp[$ip] -TailMarkers $TailMarkers
                }
            }
        }

        foreach ($line in $updated) {
            $rendered.Add($line)
        }

        $cursor = $section.End
    }

    if ($cursor -lt $lines.Count) {
        foreach ($line in $lines[$cursor..($lines.Count - 1)]) {
            $rendered.Add($line)
        }
    }

    Set-Content -LiteralPath $FilePath -Encoding UTF8 -Value $rendered
}

function Update-CmsTemplate {
    param(
        [string]$FilePath,
        [object[]]$CmsBlocks,
        [string]$TargetHostRegex,
        [string[]]$TailMarkers
    )

    $lines = Get-Content -LiteralPath $FilePath -Encoding UTF8
    $messageMarker = $lines.Count
    for ($i = 0; $i -lt $lines.Count; $i++) {
        if ($lines[$i] -eq '------------') {
            $messageMarker = $i
            break
        }
    }

    $sections = Get-SectionRanges -Lines $lines -StartIndex 0 -EndExclusive $messageMarker
    $rendered = New-Object System.Collections.Generic.List[string]
    $cursor = 0
    $cmsIndex = 0

    foreach ($section in $sections) {
        if ($cursor -lt $section.Start) {
            foreach ($line in $lines[$cursor..($section.Start - 1)]) {
                $rendered.Add($line)
            }
        }

        $sectionLines = @($lines[$section.Start..($section.End - 1)])
        $hostLine = Get-SectionHostLine -SectionLines $sectionLines
        $updated = $sectionLines

        if ($null -ne $hostLine -and $hostLine -match $TargetHostRegex) {
            if ($cmsIndex -lt $CmsBlocks.Count) {
                $updated = Inject-BlockIntoSection -SectionLines $sectionLines -InsertedLines $CmsBlocks[$cmsIndex].Lines -TailMarkers $TailMarkers
                $cmsIndex++
            }
        }

        foreach ($line in $updated) {
            $rendered.Add($line)
        }

        $cursor = $section.End
    }

    if ($cursor -lt $lines.Count) {
        foreach ($line in $lines[$cursor..($lines.Count - 1)]) {
            $rendered.Add($line)
        }
    }

    Set-Content -LiteralPath $FilePath -Encoding UTF8 -Value $rendered
}

function Invoke-BelcheMatsueTemplateFill {
    param(
        [string]$LogPath,
        [string]$TemplateRoot,
        [string]$BelcheResultsRoot,
        [string]$OutputRoot,
        [switch]$InPlace
    )

    if (-not (Test-Path -LiteralPath $LogPath)) {
        throw "Log file not found: $LogPath"
    }

    $profile = Get-BelcheMatsueProfile

    if ([string]::IsNullOrWhiteSpace($BelcheResultsRoot)) {
        $BelcheResultsRoot = Find-BelcheResultsRootForMatsue
    }

    if ([string]::IsNullOrWhiteSpace($TemplateRoot)) {
        $TemplateRoot = Get-LatestSaturdayTemplateRoot -BaseDirectory $BelcheResultsRoot
    }

    if (-not (Test-Path -LiteralPath $TemplateRoot)) {
        throw "Template root not found: $TemplateRoot"
    }

    if (-not (Test-TemplateRootMatchesMatsueProfile -TemplateRoot $TemplateRoot -Profile $profile)) {
        throw "Template root does not look like Matsue: $TemplateRoot"
    }

    $resolvedTemplateRoot = (Resolve-Path -LiteralPath $TemplateRoot).Path
    $resolvedLogPath = (Resolve-Path -LiteralPath $LogPath).Path
    $useInPlace = $InPlace.IsPresent -or -not $PSBoundParameters.ContainsKey('OutputRoot') -or [string]::IsNullOrWhiteSpace($OutputRoot)

    if ($useInPlace) {
        $resolvedOutputRoot = $resolvedTemplateRoot
    }
    else {
        $resolvedOutputRoot = New-UniqueDirectoryPath -BasePath $OutputRoot
        Copy-DirectoryContents -Source $resolvedTemplateRoot -Destination $resolvedOutputRoot
    }

    $logLines = Get-Content -LiteralPath $resolvedLogPath -Encoding UTF8
    $aesBlocks = Get-AesBlocksByIp -Lines $logLines
    $cmBlocks = Get-DadminBlocksByIp -Lines $logLines
    $cmsBlocks = Get-CmsBlocksInOrder -Lines $logLines

    if ($cmsBlocks.Count -lt [int]$profile.requiredCmsBlockCount) {
        throw ("CMS blocks were fewer than expected in Matsue log. expected={0} actual={1}" -f $profile.requiredCmsBlockCount, $cmsBlocks.Count)
    }

    $aesFile = Get-TextFileInRoot -DirectoryPath (Join-Path $resolvedOutputRoot 'AES')
    $cmFile = Get-TextFileInRoot -DirectoryPath (Join-Path $resolvedOutputRoot 'CM')
    $cmsFile = Get-TextFileInRoot -DirectoryPath (Join-Path $resolvedOutputRoot 'CMS')

    Update-TemplateByIp -FilePath $aesFile -BlocksByIp $aesBlocks -TargetHostRegex $profile.aesHostRegex -SshRegex '^ssh\s+cust@' -TailMarkers @($profile.aesTailMarkers)
    Update-TemplateByIp -FilePath $cmFile -BlocksByIp $cmBlocks -TargetHostRegex $profile.cmHostRegex -SshRegex '^ssh\s+dadmin@' -TailMarkers @($profile.cmTailMarkers)
    Update-CmsTemplate -FilePath $cmsFile -CmsBlocks @($cmsBlocks[0..([int]$profile.requiredCmsBlockCount - 1)]) -TargetHostRegex $profile.cmsHostRegex -TailMarkers @($profile.cmsTailMarkers)

    if ($useInPlace) {
        Write-Output ("Updated Matsue files in place: {0}" -f $resolvedOutputRoot)
    }
    else {
        Write-Output ("Generated Matsue files: {0}" -f $resolvedOutputRoot)
    }

    Write-Output ("AES: {0}" -f $aesFile)
    Write-Output ("CM : {0}" -f $cmFile)
    Write-Output ("CMS: {0}" -f $cmsFile)
}
