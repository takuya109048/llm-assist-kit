<#
.SYNOPSIS
llm-assist-kit の初期設定: Python と VS Code を用意して PATH を通し、PowerShell のプロファイルに関数 (ctx など) を登録する

.DESCRIPTION
キットを好きな場所に展開し、エクスプローラーでそのフォルダを右クリックして「ターミナルで開く」を選び、
次を入力する (ダウンロードした zip から展開したスクリプトも動くよう、実行ポリシーはこの実行だけ Bypass にする):

    powershell -ExecutionPolicy Bypass -File .\install.ps1

1. Python 3.11 以上を探す (py ランチャー、PATH の python / python3、
   %LOCALAPPDATA%\Programs\Python、%ProgramFiles% の順)。
2. 見つからなければ (Windows のみ) python.org の公式インストーラー (署名を確かめる) を
   現在のユーザーだけに入れる。管理者の権限は要らない。
3. その Python のフォルダと Scripts フォルダを、ユーザーの環境変数 PATH の先頭に足す
   (既に通っていれば何もしない)。今のウィンドウの PATH にも足す。
4. VS Code が無ければ (Windows のみ) 公式のインストーラー (署名を確かめる) を現在のユーザーだけに入れる。
   エクスプローラーの右クリックに「Code で開く」(ファイル・フォルダ)、ファイルの関連付け、PATH への追加
   (ターミナルで code . と打てる)、デスクトップのショートカットも有効にする。タスクバーへのピン留めも試す
   (Windows にプログラムから留める正式な方法が無いので、できなければ手で留める方法を表示する)。既に入っていれば、右クリックの「Code で開く」が無いときだけ足す。
   入っているかは「アプリと機能」への登録で判断する (アンインストール後に残ったフォルダは数えない)。
5. プロファイル (Windows PowerShell 5.1 と PowerShell 7 の両方) の中の
   `# >>> llm-assist-kit >>>` 〜 `# <<< llm-assist-kit <<<` の範囲だけを書き換えて関数を登録する
   (何度実行しても同じ。キットを移したら再実行)。同じフォルダの別のプロファイル
   (Microsoft.PowerShell_profile.ps1 など) に同じ名前の関数やエイリアスが残っていると、
   そちらが優先されて登録した関数が使えないので警告する。

関数を追加するときは、下の $Functions に 1 行足して、もう一度実行する。
関数の中身のスクリプトは commands/ に置く (標準ライブラリだけの Python)。

このファイルはドットソース (. .\install.ps1) すると関数を定義するだけで、何も実行しない (テスト用)。

.PARAMETER Uninstall
登録した関数を外す (Python・VS Code と PATH はそのまま)。

.PARAMETER Print
プロファイルに書き込む内容を表示するだけ (何も変えない)。

.PARAMETER SetExecutionPolicy
実行ポリシーが Restricted などでプロファイルが読み込まれないとき、現在のユーザーだけ RemoteSigned にする。

.PARAMETER Python
関数から使う python.exe のパス (省くと探し、無ければ入れる)。

.PARAMETER PythonVersion
Python が無いときに入れる版。3.13 のように書くとその系列の最新、3.13.1 のように書くとその版 (既定 3.13)。

.PARAMETER NoInstallPython
Python が見つからなくても入れずに終わる。

.PARAMETER NoPathChange
ユーザーの環境変数 PATH を変えない。

.PARAMETER NoVSCode
VS Code を入れず、右クリックの「Code で開く」も足さない。

.PARAMETER ProfilePath
書き込むプロファイル (複数可。既定: 見つかった PowerShell すべての $PROFILE.CurrentUserAllHosts)。
#>
[CmdletBinding()]
param(
    [switch]$Uninstall,
    [switch]$Print,
    [switch]$SetExecutionPolicy,
    [string]$Python,
    [string]$PythonVersion = '3.13',
    [switch]$NoInstallPython,
    [switch]$NoPathChange,
    [switch]$NoVSCode,
    [string[]]$ProfilePath
)

$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'  # Windows PowerShell 5.1 はダウンロードの進み具合の表示で遅くなる

# 出力をファイルやパイプへ渡すときは UTF-8 にする (画面に出すときは変えない)
try {
    if ([Console]::IsOutputRedirected) { [Console]::OutputEncoding = New-Object System.Text.UTF8Encoding $false }
} catch {
}

$Kit = $PSScriptRoot
$MinVersion = [version]'3.11'
$OnWindows = ($PSVersionTable.PSEdition -eq 'Desktop') -or ($IsWindows -eq $true)

# ---------------------------------------------------------------------------
# 登録する関数 (追加するときはここに足す)
# ---------------------------------------------------------------------------

function New-PSFunction {
    param(
        [string]$Name,  # PowerShell で打つ名前
        [string]$Script,  # キットのフォルダからの相対パス (Python スクリプト)
        [string]$Description,
        [string[]]$Arguments = @()  # スクリプトに先に渡す引数 (1 つのスクリプトで複数の関数を作るとき)
    )
    [pscustomobject]@{ Name = $Name; Script = $Script; Description = $Description; Arguments = @($Arguments) }
}

$Functions = @(
    New-PSFunction 'ctx' 'ctx.py' 'プロジェクトのコンテキストをクリップボードへ (ctx run -- ... も)'
    New-PSFunction 'addcommit' 'commands/addcommit.py' 'git add -A と git commit -m をまとめて行う (addcommit [メッセージ])'
    New-PSFunction 'reset' 'commands/reset.py' 'git reset --hard HEAD と git clean -fd をまとめて行う (確認あり。reset -y で確認なし)'
    New-PSFunction 'init' 'commands/init.py' '新しいプロジェクトに AGENTS.md・.ctxignore・.gitignore を作り git init する'
    New-PSFunction 'slideinit' 'commands/slides.py' 'スライドのフォルダ (既定 slides/) に既定の画像・テーマ・VS Code の設定をそろえる' @('init')
    New-PSFunction 'slidepdf' 'commands/slides.py' 'スライド (既定 slides/ の *.md) を PDF にする' @('pdf')
    New-PSFunction 'slidepptx' 'commands/slides.py' 'スライド (既定 slides/ の *.md) を文字を編集できる PowerPoint にする' @('pptx')
)

$BeginMark = '# >>> llm-assist-kit >>>'
$EndMark = '# <<< llm-assist-kit <<<'
$PowerShells = @('powershell', 'pwsh')  # Windows PowerShell 5.1 / PowerShell 7
# プロファイルを読み込まない実行ポリシー (スクリプトの実行が許可されていない)
$BlockingPolicies = @('Restricted', 'AllSigned')

# ---------------------------------------------------------------------------
# Python を探す
# ---------------------------------------------------------------------------

$script:TooOld = @()

function Test-Python([string]$Exe, [string[]]$Prefix = @()) {
    # 版と、実際の python.exe のパスを聞く (日本語のパスでも化けないよう JSON の \u で受け取る。
    # Windows PowerShell 5.1 は引数の中の " をうまく渡せないので、コードに " と空白を使わない)
    $code = 'import sys,json;print(json.dumps(dict(v=list(sys.version_info[:3]),exe=sys.executable)))'
    $saved = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        $out = & $Exe @Prefix -c $code 2>$null
        $code_ = $LASTEXITCODE
    } catch {
        return $null
    } finally {
        $ErrorActionPreference = $saved
    }
    if ($code_ -ne 0 -or -not $out) { return $null }
    try {
        $info = @($out)[-1] | ConvertFrom-Json
        $version = [version](($info.v | ForEach-Object { [string]$_ }) -join '.')
    } catch {
        return $null
    }
    if (-not $info.exe) { return $null }
    if ($version -lt $MinVersion) {
        $script:TooOld += "$version ($($info.exe))"
        return $null
    }
    [pscustomobject]@{ Exe = [string]$info.exe; Version = $version }
}

function Find-Python {
    $candidates = New-Object System.Collections.Generic.List[object]
    if ($OnWindows -and (Get-Command py -CommandType Application -ErrorAction SilentlyContinue)) {
        $candidates.Add(@('py', @('-3')))
    }
    foreach ($name in @('python', 'python3')) {
        foreach ($cmd in @(Get-Command $name -CommandType Application -All -ErrorAction SilentlyContinue)) {
            # Microsoft Store を開くだけの python.exe (WindowsApps) は Test-Python で外れる
            $candidates.Add(@($cmd.Path, @()))
        }
    }
    if ($OnWindows) {
        $patterns = @()
        if ($env:LOCALAPPDATA) { $patterns += Join-Path $env:LOCALAPPDATA 'Programs\Python\Python3*\python.exe' }
        if ($env:ProgramFiles) { $patterns += Join-Path $env:ProgramFiles 'Python3*\python.exe' }
        foreach ($pattern in $patterns) {
            $found = @(Get-ChildItem -Path $pattern -ErrorAction SilentlyContinue |
                    Sort-Object { [int]($_.Directory.Name -replace '\D', '') } -Descending)
            foreach ($f in $found) { $candidates.Add(@($f.FullName, @())) }
        }
    }
    foreach ($c in $candidates) {
        $result = Test-Python $c[0] $c[1]
        if ($result) { return $result }
    }
    return $null
}

# ---------------------------------------------------------------------------
# Python を入れる (Windows、現在のユーザーだけ)
# ---------------------------------------------------------------------------

function Get-InstallerArch {
    $arch = $env:PROCESSOR_ARCHITEW6432  # 32 ビットの PowerShell から見た本来の種類
    if (-not $arch) { $arch = $env:PROCESSOR_ARCHITECTURE }
    switch ($arch) {
        'ARM64' { return '-arm64' }
        'AMD64' { return '-amd64' }
        default { return '' }  # 32 ビット版
    }
}

function Test-Url([string]$Url) {
    try {
        $null = Invoke-WebRequest -Uri $Url -Method Head -UseBasicParsing
        return $true
    } catch {
        return $false
    }
}

function Get-PythonInstallerUrl([string]$Want) {
    $base = 'https://www.python.org/ftp/python/'
    $suffix = (Get-InstallerArch) + '.exe'
    if ($Want -match '^\d+\.\d+\.\d+$') {
        $versions = @($Want)
    } elseif ($Want -match '^\d+\.\d+$') {
        # 一覧からその系列の版を新しい順に並べ、インストーラーがあるもの (正式版) を使う
        $index = (Invoke-WebRequest -Uri $base -UseBasicParsing).Content
        $pattern = 'href="(' + [regex]::Escape($Want) + '\.\d+)/"'
        $versions = @([regex]::Matches($index, $pattern) | ForEach-Object { $_.Groups[1].Value } |
                Select-Object -Unique | Sort-Object { [version]$_ } -Descending)
    } else {
        throw "-PythonVersion は 3.13 か 3.13.1 の形で指定してください: $Want"
    }
    foreach ($v in ($versions | Select-Object -First 8)) {
        $url = "$base$v/python-$v$suffix"
        if (Test-Url $url) { return $url }
    }
    throw "python.org に Python $Want のインストーラーが見つかりません"
}

function Install-Python([string]$Want) {
    # Windows PowerShell 5.1 は古い TLS を使うことがあるので TLS 1.2 を有効にする
    [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
    $url = Get-PythonInstallerUrl $Want
    $file = Join-Path ([IO.Path]::GetTempPath()) ($url.Split('/')[-1])
    Write-Host "Python をダウンロードしています: $url"
    Invoke-WebRequest -Uri $url -OutFile $file -UseBasicParsing
    try {
        $sig = Get-AuthenticodeSignature -FilePath $file
        if ($sig.Status -ne 'Valid' -or $sig.SignerCertificate.Subject -notmatch 'Python Software Foundation') {
            throw "ダウンロードしたインストーラーの署名を確かめられません ($($sig.Status)): $file"
        }
        Write-Host 'Python を入れています (現在のユーザーだけ。数分かかります)...'
        $installArgs = @(
            '/quiet', 'InstallAllUsers=0', 'PrependPath=1', 'Include_launcher=1',
            'InstallLauncherAllUsers=0', 'Include_test=0', 'Shortcuts=0'
        )
        $p = Start-Process -FilePath $file -ArgumentList $installArgs -Wait -PassThru
        if ($p.ExitCode -ne 0 -and $p.ExitCode -ne 3010) {
            throw "Python のインストーラーが失敗しました (終了コード $($p.ExitCode))"
        }
    } finally {
        Remove-Item -LiteralPath $file -Force -ErrorAction SilentlyContinue
    }
}

# ---------------------------------------------------------------------------
# PATH を通す (ユーザーの環境変数。%USERPROFILE% などの書き方を保つため直接レジストリを読み書きする)
# ---------------------------------------------------------------------------

function Get-UserPathRaw {
    $key = [Microsoft.Win32.Registry]::CurrentUser.OpenSubKey('Environment')
    if (-not $key) { return '' }
    try {
        return [string]$key.GetValue('Path', '', [Microsoft.Win32.RegistryValueOptions]::DoNotExpandEnvironmentNames)
    } finally {
        $key.Close()
    }
}

function Set-UserPathRaw([string]$Value) {
    $key = [Microsoft.Win32.Registry]::CurrentUser.CreateSubKey('Environment')
    try {
        $key.SetValue('Path', $Value, [Microsoft.Win32.RegistryValueKind]::ExpandString)
    } finally {
        $key.Close()
    }
    # 開いているエクスプローラーなどに環境変数が変わったことを知らせる (新しく開くウィンドウで使える)
    try {
        if (-not ('LlmAssistKit.NativeMethods' -as [type])) {
            Add-Type -Namespace LlmAssistKit -Name NativeMethods -MemberDefinition @'
[DllImport("user32.dll", SetLastError = true, CharSet = CharSet.Unicode)]
public static extern IntPtr SendMessageTimeout(IntPtr hWnd, uint Msg, UIntPtr wParam, string lParam, uint fuFlags, uint uTimeout, out UIntPtr lpdwResult);
'@
        }
        $result = [UIntPtr]::Zero
        [void][LlmAssistKit.NativeMethods]::SendMessageTimeout([IntPtr]0xffff, 0x1A, [UIntPtr]::Zero, 'Environment', 2, 5000, [ref]$result)
    } catch {
    }
}

function ConvertTo-PathKey([string]$Entry) {
    return [Environment]::ExpandEnvironmentVariables($Entry.Trim()).TrimEnd('\').ToLowerInvariant()
}

function Split-PathList([string]$Value) {
    return @($Value -split ';' | Where-Object { $_.Trim() })
}

function Add-PythonToPath([string]$Exe) {
    $dir = Split-Path -Parent $Exe
    if ($dir -match '\\WindowsApps(\\|$)') { return }  # Microsoft Store 版はもう通っている
    $dirs = @($dir, (Join-Path $dir 'Scripts'))

    $userRaw = Get-UserPathRaw
    $machine = [Environment]::GetEnvironmentVariable('Path', 'Machine')
    $known = @{}
    foreach ($e in @(Split-PathList $userRaw) + @(Split-PathList $machine)) { $known[(ConvertTo-PathKey $e)] = $true }
    $missing = @($dirs | Where-Object { -not $known.ContainsKey((ConvertTo-PathKey $_)) })
    if ($missing.Count -gt 0) {
        Set-UserPathRaw ((@($missing) + @(Split-PathList $userRaw)) -join ';')
        Write-Host "ユーザーの環境変数 PATH に足しました: $($missing -join ', ')"
    } else {
        Write-Host "PATH: $dir は通っています"
    }

    # 今のウィンドウでもすぐ python を使えるようにする
    $session = @(Split-PathList $env:Path)
    $sessionKeys = @($session | ForEach-Object { ConvertTo-PathKey $_ })
    $add = @($dirs | Where-Object { $sessionKeys -notcontains (ConvertTo-PathKey $_) })
    if ($add.Count -gt 0) { $env:Path = (@($add) + $session) -join ';' }

    # システムの PATH (ユーザーの PATH より先に探される) に別の python.exe があると、そちらが使われる
    $mine = ConvertTo-PathKey $dir
    foreach ($e in @(Split-PathList $machine)) {
        $expanded = [Environment]::ExpandEnvironmentVariables($e.Trim())
        if ((ConvertTo-PathKey $e) -ne $mine -and (Test-Path -LiteralPath (Join-Path $expanded 'python.exe'))) {
            Write-Host "注意: システムの PATH の $expanded にも python.exe があり、python と打つとそちらが先に使われます。"
            break
        }
    }
}


# ---------------------------------------------------------------------------
# プロファイルに書く内容
# ---------------------------------------------------------------------------

function ConvertTo-PSQuote([string]$Text) {
    # PowerShell の単一引用符の文字列にする (' は '' にする)
    return "'" + $Text.Replace("'", "''") + "'"
}

function Join-KitPath([string]$KitDir, [string]$Relative) {
    $sep = [string][IO.Path]::DirectorySeparatorChar
    return $KitDir.TrimEnd('\', '/') + $sep + ($Relative -replace '[\\/]', $sep)
}

function Format-Block($Funcs, [string]$PythonExe, [string]$KitDir) {
    $lines = New-Object System.Collections.Generic.List[string]
    $lines.Add("$BeginMark (install.ps1 が管理。この範囲は手で編集しないでください)")
    foreach ($f in $Funcs) {
        $script = Join-KitPath $KitDir $f.Script
        $fixed = (@($f.Arguments) | ForEach-Object { ' ' + (ConvertTo-PSQuote $_) }) -join ''
        $lines.Add("# $($f.Name): $($f.Description)")
        $lines.Add("function $($f.Name) { & $(ConvertTo-PSQuote $PythonExe) $(ConvertTo-PSQuote $script)$fixed @args }")
    }
    $lines.Add($EndMark)
    return ($lines -join "`n") + "`n"
}

function Split-LinesKeepEnds([string]$Text) {
    # 行に分ける (各行の末尾の改行は残す)
    $result = New-Object System.Collections.Generic.List[string]
    $start = 0
    while ($start -lt $Text.Length) {
        $i = $Text.IndexOf("`n", $start)
        if ($i -lt 0) {
            $result.Add($Text.Substring($start))
            break
        }
        $result.Add($Text.Substring($start, $i - $start + 1))
        $start = $i + 1
    }
    return , $result.ToArray()
}

function Update-Block([string]$Text, $Block) {
    # プロファイルの本文 (改行は LF) の管理範囲を $Block に置き換える ($null なら取り除く)
    $lines = Split-LinesKeepEnds $Text
    $ordinal = [StringComparison]::Ordinal
    $start = -1
    $end = -1
    for ($i = 0; $i -lt $lines.Count; $i++) {
        if ($lines[$i].StartsWith($BeginMark, $ordinal)) { $start = $i; break }
    }
    if ($start -ge 0) {
        for ($i = $start + 1; $i -lt $lines.Count; $i++) {
            if ($lines[$i].StartsWith($EndMark, $ordinal)) { $end = $i; break }
        }
    }
    $head = New-Object System.Text.StringBuilder
    $tail = New-Object System.Text.StringBuilder
    for ($i = 0; $i -lt $lines.Count; $i++) {
        if ($start -ge 0 -and $end -ge 0) {
            if ($i -lt $start) { [void]$head.Append($lines[$i]) }
            elseif ($i -gt $end) { [void]$tail.Append($lines[$i]) }
        } else {
            [void]$head.Append($lines[$i])
        }
    }
    $headText = $head.ToString()
    $tailText = $tail.ToString()
    $lf = [char]10
    if ($null -eq $Block) {
        # 管理範囲の前後に入れた空行も片付ける
        $sep = ''
        if ($headText.Trim()) { $sep = "`n" }
        return $headText.TrimEnd($lf) + $sep + $tailText.TrimStart($lf)
    }
    if ($headText -and -not $headText.EndsWith("`n")) { $headText += "`n" }
    if ($headText.Trim() -and -not $headText.EndsWith("`n`n")) { $headText += "`n" }
    return $headText + $Block + $tailText
}

# ---------------------------------------------------------------------------
# プロファイルの読み書き (文字コードを保つ)
# ---------------------------------------------------------------------------

function Get-OsNewline {
    if ($OnWindows) { return "`r`n" }
    return "`n"
}

function Get-Cp932([switch]$Strict) {
    # BOM なしの ANSI (日本語 Windows)。PowerShell 7 では無いことがあるので、そのときは $null
    try {
        if ($Strict) {
            return [Text.Encoding]::GetEncoding(932, [Text.EncoderFallback]::ExceptionFallback, [Text.DecoderFallback]::ExceptionFallback)
        }
        return [Text.Encoding]::GetEncoding(932)
    } catch {
        return $null
    }
}

function Test-StartsWithBytes([byte[]]$Data, [byte[]]$Prefix) {
    if ($Data.Length -lt $Prefix.Length) { return $false }
    for ($i = 0; $i -lt $Prefix.Length; $i++) {
        if ($Data[$i] -ne $Prefix[$i]) { return $false }
    }
    return $true
}

function Join-Bytes([byte[]]$A, [byte[]]$B) {
    $r = New-Object byte[] ($A.Length + $B.Length)
    [Array]::Copy($A, 0, $r, 0, $A.Length)
    [Array]::Copy($B, 0, $r, $A.Length, $B.Length)
    return , $r
}

function Read-ProfileText([string]$Path) {
    # 本文 (改行は LF)・文字コード・改行を返す。無ければ UTF-8 (BOM 付き) の新規扱い
    if (-not (Test-Path -LiteralPath $Path -PathType Leaf)) {
        return [pscustomobject]@{ Text = ''; Encoding = 'utf-8-sig'; Newline = (Get-OsNewline) }
    }
    $data = [IO.File]::ReadAllBytes($Path)
    if (Test-StartsWithBytes $data @(0xEF, 0xBB, 0xBF)) {
        $encoding = 'utf-8-sig'
        $text = [Text.Encoding]::UTF8.GetString($data, 3, $data.Length - 3)
    } elseif (Test-StartsWithBytes $data @(0xFF, 0xFE)) {
        $encoding = 'utf-16le'
        $text = [Text.Encoding]::Unicode.GetString($data, 2, $data.Length - 2)
    } elseif (Test-StartsWithBytes $data @(0xFE, 0xFF)) {
        $encoding = 'utf-16be'
        $text = [Text.Encoding]::BigEndianUnicode.GetString($data, 2, $data.Length - 2)
    } else {
        try {
            $text = (New-Object System.Text.UTF8Encoding $false, $true).GetString($data)
            $encoding = 'utf-8'
        } catch {
            $cp932 = Get-Cp932
            if ($cp932) {
                $text = $cp932.GetString($data)
                $encoding = 'cp932'
            } else {
                $text = [Text.Encoding]::UTF8.GetString($data)
                $encoding = 'utf-8'
            }
        }
    }
    if ($text.Contains("`r`n")) { $newline = "`r`n" }
    elseif ($text.Contains("`n")) { $newline = "`n" }
    else { $newline = Get-OsNewline }
    return [pscustomobject]@{ Text = $text.Replace("`r`n", "`n"); Encoding = $encoding; Newline = $newline }
}

function Write-ProfileText([string]$Path, [string]$Text, [string]$Encoding, [string]$Newline) {
    # Windows PowerShell 5.1 は BOM の無いファイルを ANSI (cp932) として読むので、
    # UTF-8 は BOM 付きで書く (日本語のパスやコメントが化けないように)。
    # 元の文字コード (cp932 など) で書けない文字があれば UTF-8 (BOM 付き) にする。
    $data = $Text.Replace("`n", $Newline)
    $bytes = $null
    if ($Encoding -eq 'utf-16le') {
        $bytes = Join-Bytes ([byte[]](0xFF, 0xFE)) ([Text.Encoding]::Unicode.GetBytes($data))
    } elseif ($Encoding -eq 'utf-16be') {
        $bytes = Join-Bytes ([byte[]](0xFE, 0xFF)) ([Text.Encoding]::BigEndianUnicode.GetBytes($data))
    } elseif ($Encoding -eq 'cp932') {
        $cp932 = Get-Cp932 -Strict
        if ($cp932) {
            try { $bytes = $cp932.GetBytes($data) } catch { $bytes = $null }
        }
    }
    if ($null -eq $bytes) {
        $bytes = Join-Bytes ([byte[]](0xEF, 0xBB, 0xBF)) ((New-Object System.Text.UTF8Encoding $false).GetBytes($data))
    }
    $folder = Split-Path -Parent $Path
    if ($folder -and -not (Test-Path -LiteralPath $folder -PathType Container)) {
        $null = New-Item -ItemType Directory -Path $folder -Force
    }
    [IO.File]::WriteAllBytes($Path, $bytes)
}

# ---------------------------------------------------------------------------
# 同じ名前の古い定義 (別のプロファイルなど) を探す
# ---------------------------------------------------------------------------

function Get-ProfileFiles([string]$ProfileFile) {
    # $ProfileFile と同じフォルダにある、PowerShell が読み込むプロファイル
    # (profile.ps1 (全ホスト) のあとに Microsoft.PowerShell_profile.ps1 (コンソール) や
    #  Microsoft.VSCode_profile.ps1 (VS Code) が読み込まれる)
    $files = New-Object System.Collections.Generic.List[string]
    $files.Add($ProfileFile)
    $folder = Split-Path -Parent $ProfileFile
    if ($folder -and (Test-Path -LiteralPath $folder -PathType Container)) {
        $siblings = @(Get-ChildItem -LiteralPath $folder -File | Sort-Object { $_.Name } -CaseSensitive)
        foreach ($f in $siblings) {
            if ($f.Name.ToLowerInvariant().EndsWith('profile.ps1') -and $f.FullName -ne $ProfileFile) {
                $files.Add($f.FullName)
            }
        }
    }
    return $files.ToArray()
}

function Find-Conflicts([string]$ProfileFile, [string[]]$Names) {
    # 管理範囲の外にある、同じ名前の function / filter / エイリアス
    $alt = (@($Names) | ForEach-Object { [regex]::Escape($_) }) -join '|'
    $pattern = '^\s*(?:' +
    '(?<func>function|filter)\s+(?:global:|script:)?(?<fname>' + $alt + ')' +
    '|(?<alias>set-alias|new-alias)\s+(?:-name\s+)?[''"]?(?<aname>' + $alt + ')[''"]?' +
    ')(?=[\s{(''"]|$)'
    $re = New-Object System.Text.RegularExpressions.Regex $pattern, 'IgnoreCase'
    $found = New-Object System.Collections.Generic.List[object]
    foreach ($path in (Get-ProfileFiles $ProfileFile)) {
        try {
            $text = (Read-ProfileText $path).Text
        } catch {
            continue
        }
        $inside = $false
        $lineno = 0
        foreach ($line in ($text -split "`n")) {
            $lineno++
            if ($line.StartsWith($BeginMark, [StringComparison]::Ordinal)) { $inside = $true; continue }
            if ($line.StartsWith($EndMark, [StringComparison]::Ordinal)) { $inside = $false; continue }
            if ($inside) { continue }
            $m = $re.Match($line)
            if (-not $m.Success) { continue }
            $alias = $m.Groups['alias'].Success
            if ($alias) { $name = $m.Groups['aname'].Value } else { $name = $m.Groups['fname'].Value }
            $canonical = @($Names | Where-Object { $_ -eq $name })[0]
            $found.Add([pscustomobject]@{
                    Path = $path; LineNo = $lineno; Name = $canonical; Line = $line.Trim(); Alias = $alias
                })
        }
    }
    return $found.ToArray()
}

function Write-Conflicts($Conflicts) {
    if (@($Conflicts).Count -eq 0) { return }
    Write-Host ''
    Write-Host '注意: 同じ名前の古い定義が残っています。こちらが優先されるため、登録した関数が使えないことがあります:'
    foreach ($c in $Conflicts) {
        if ($c.Alias) { $kind = 'エイリアス' } else { $kind = '関数' }
        Write-Host "  $($c.Path):$($c.LineNo): $($c.Name) ($kind)  $($c.Line)"
    }
    Write-Host '  不要なら、その行 (関数なら { } の中身ごと) を削除してから PowerShell を開き直してください。'
    Write-Host '  (profile.ps1 のあとに Microsoft.*_profile.ps1 が読み込まれ、後の定義が勝ちます。'
    Write-Host '   エイリアスは関数より優先されます)'
}

# ---------------------------------------------------------------------------
# PowerShell への問い合わせ (Windows PowerShell 5.1 と PowerShell 7 のそれぞれに聞く)
# ---------------------------------------------------------------------------

function Test-ShellAvailable([string]$Exe) {
    return [bool](Get-Command $Exe -CommandType Application -ErrorAction SilentlyContinue)
}

function Invoke-PowerShellQuery([string]$Exe, [string]$Command) {
    # 日本語のユーザー名でも化けないよう、答えは Base64 (ASCII) で受け取る。
    # 引数の引用符の扱いの違いを避けるため、コマンドは -EncodedCommand で渡す
    $wrapped = '[Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes([string]$(' + $Command + ')))'
    $encoded = [Convert]::ToBase64String([Text.Encoding]::Unicode.GetBytes($wrapped))
    $saved = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        $out = & $Exe -NoProfile -NonInteractive -EncodedCommand $encoded 2>$null
        $rc = $LASTEXITCODE
    } catch {
        return $null
    } finally {
        $ErrorActionPreference = $saved
    }
    if ($rc -ne 0 -or -not $out) { return $null }
    try {
        $text = [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String(([string]@($out)[-1]).Trim()))
    } catch {
        return $null
    }
    if (-not $text.Trim()) { return $null }
    return $text.Trim()
}

function Find-Profiles {
    # インストールされている PowerShell ごとの (名前, プロファイルのパス)
    $found = New-Object System.Collections.Generic.List[object]
    foreach ($exe in $PowerShells) {
        if (-not (Test-ShellAvailable $exe)) { continue }
        $out = Invoke-PowerShellQuery $exe '$PROFILE.CurrentUserAllHosts'
        if (-not $out) { continue }
        $path = @($out -split "`n")[-1].Trim()
        # powershell と pwsh が同じ PowerShell 7 を指す環境 (macOS など) では
        # 同じプロファイルになるので、1 回だけ書く
        if (@($found | Where-Object { $_.Path -eq $path }).Count -eq 0) {
            $found.Add([pscustomobject]@{ Shell = $exe; Path = $path })
        }
    }
    return $found.ToArray()
}

# ---------------------------------------------------------------------------
# VS Code (Windows、現在のユーザーだけ)。エクスプローラーの右クリックに「Code で開く」を付ける
# ---------------------------------------------------------------------------

function Get-VSCodeUninstallEntries {
    # 「アプリと機能」に登録されたアプリ (アンインストール情報) のうち、名前が VS Code らしいもの。
    # 現在のユーザーとコンピューター全体の両方、64 ビットと 32 ビットの両方を見る
    $found = New-Object System.Collections.Generic.List[object]
    if (-not $OnWindows) { return $found.ToArray() }
    $path = 'Software\Microsoft\Windows\CurrentVersion\Uninstall'
    foreach ($hive in @([Microsoft.Win32.RegistryHive]::CurrentUser, [Microsoft.Win32.RegistryHive]::LocalMachine)) {
        foreach ($view in @([Microsoft.Win32.RegistryView]::Registry64, [Microsoft.Win32.RegistryView]::Registry32)) {
            try {
                $base = [Microsoft.Win32.RegistryKey]::OpenBaseKey($hive, $view)
                $uninstall = $base.OpenSubKey($path)
            } catch {
                continue
            }
            if (-not $uninstall) { continue }
            try {
                foreach ($name in $uninstall.GetSubKeyNames()) {
                    $app = $uninstall.OpenSubKey($name)
                    if (-not $app) { continue }
                    try {
                        $displayName = [string]$app.GetValue('DisplayName')
                        if ($displayName -like '*Visual Studio Code*') {
                            $found.Add([pscustomobject]@{
                                    DisplayName     = $displayName
                                    InstallLocation = [string]$app.GetValue('InstallLocation')
                                    DisplayIcon     = [string]$app.GetValue('DisplayIcon')
                                })
                        }
                    } finally {
                        $app.Close()
                    }
                }
            } finally {
                $uninstall.Close()
            }
        }
    }
    return $found.ToArray()
}

function Get-CommandExe([string]$Command) {
    # 右クリックの項目のコマンド ("C:\...\Code.exe" "%1") や DisplayIcon ("C:\...\Code.exe",0) から実行ファイルを取り出す
    if (-not $Command) { return $null }
    $m = [regex]::Match($Command, '^\s*"([^"]+)"')
    if ($m.Success) { return $m.Groups[1].Value }
    return (($Command.Trim() -split '\s+')[0] -replace ',\d+$', '')
}

function Find-VSCode {
    # 入っている VS Code の Code.exe のパス。無ければ $null。
    # アンインストールしてもフォルダ (Code.exe を含む) が残ることがあるので、フォルダだけでは判断せず、
    # 「アプリと機能」に登録されていて、そこに書かれた Code.exe があるものだけを入っているとみなす
    foreach ($e in @(Get-VSCodeUninstallEntries)) {
        # 安定版だけ (Insiders は別のアプリ)。現在のユーザー用は名前の後に (User) が付く
        if ($e.DisplayName -notmatch '^Microsoft Visual Studio Code( \(User\))?$') { continue }
        $candidates = @()
        if ($e.InstallLocation) { $candidates += [IO.Path]::Combine($e.InstallLocation, 'Code.exe') }
        $icon = Get-CommandExe $e.DisplayIcon
        if ($icon) { $candidates += $icon }
        foreach ($c in $candidates) {
            if (Test-Path -LiteralPath $c -PathType Leaf) { return $c }
        }
    }
    return $null
}

function Get-ContextMenuCommand([string]$Key) {
    # 右クリックの項目 (HKEY_CLASSES_ROOT の下) のコマンド。無ければ $null
    if (-not $OnWindows) { return $null }
    $k = [Microsoft.Win32.Registry]::ClassesRoot.OpenSubKey("$Key\command")
    if (-not $k) { return $null }
    try {
        return [string]$k.GetValue('')
    } finally {
        $k.Close()
    }
}

function Get-VSCodeInstallerUrl {
    $arch = $env:PROCESSOR_ARCHITEW6432
    if (-not $arch) { $arch = $env:PROCESSOR_ARCHITECTURE }
    switch ($arch) {
        'ARM64' { return 'https://update.code.visualstudio.com/latest/win32-arm64-user/stable' }
        'AMD64' { return 'https://update.code.visualstudio.com/latest/win32-x64-user/stable' }
        default { throw "この Windows ($arch) で使える VS Code はありません" }
    }
}

function Install-VSCode {
    # 現在のユーザー用のインストーラーを、デスクトップのショートカット・右クリックの「Code で開く」(ファイル・フォルダ)・
    # ファイルの関連付け・PATH への追加を有効にして、画面を出さずに実行する
    [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
    $url = Get-VSCodeInstallerUrl
    $file = Join-Path ([IO.Path]::GetTempPath()) 'VSCodeUserSetup.exe'
    Write-Host "VS Code をダウンロードしています: $url"
    Invoke-WebRequest -Uri $url -OutFile $file -UseBasicParsing
    try {
        $sig = Get-AuthenticodeSignature -FilePath $file
        if ($sig.Status -ne 'Valid' -or $sig.SignerCertificate.Subject -notmatch 'O=Microsoft Corporation') {
            throw "ダウンロードしたインストーラーの署名を確かめられません ($($sig.Status)): $file"
        }
        Write-Host 'VS Code を入れています (現在のユーザーだけ。数分かかります)...'
        $installArgs = @(
            '/VERYSILENT', '/NORESTART', '/SUPPRESSMSGBOXES',
            '/MERGETASKS=!runcode,desktopicon,addcontextmenufiles,addcontextmenufolders,associatewithfiles,addtopath'
        )
        $p = Start-Process -FilePath $file -ArgumentList $installArgs -Wait -PassThru
        if ($p.ExitCode -ne 0) {
            throw "VS Code のインストーラーが失敗しました (終了コード $($p.ExitCode))"
        }
    } finally {
        Remove-Item -LiteralPath $file -Force -ErrorAction SilentlyContinue
    }
}

function Add-VSCodeContextMenu {
    # エクスプローラーの右クリックに「Code で開く」を足す (VS Code のインストーラーと同じ場所・同じ名前)。
    # 既にあって、その Code.exe があるもの (インストーラーが足したもの) は変えない。
    # アンインストールのあとに残った、無い Code.exe を指す項目は書き直す。足したものの説明を返す
    param(
        [string]$CodeExe,
        [string]$ClassesKey = 'Software\Classes',  # HKEY_CURRENT_USER の下
        [switch]$Force  # 既にあっても書く (テスト用)
    )
    $entries = @(
        @{ Key = '*\shell\VSCode'; Arg = '%1'; Label = 'ファイル' },
        @{ Key = 'Directory\shell\VSCode'; Arg = '%V'; Label = 'フォルダ' },
        @{ Key = 'Directory\Background\shell\VSCode'; Arg = '%V'; Label = 'フォルダの中の空いている所' }
    )
    $added = New-Object System.Collections.Generic.List[string]
    foreach ($e in $entries) {
        if (-not $Force) {
            $exe = Get-CommandExe (Get-ContextMenuCommand $e.Key)
            if ($exe -and (Test-Path -LiteralPath $exe -PathType Leaf)) { continue }
        }
        $key = [Microsoft.Win32.Registry]::CurrentUser.CreateSubKey("$ClassesKey\$($e.Key)")
        try {
            $key.SetValue('', 'Code で開く')
            $key.SetValue('Icon', "`"$CodeExe`"")
            $command = $key.CreateSubKey('command')
            try {
                $command.SetValue('', "`"$CodeExe`" `"$($e.Arg)`"")
            } finally {
                $command.Close()
            }
        } finally {
            $key.Close()
        }
        $added.Add($e.Label)
    }
    return $added.ToArray()
}

function Get-TaskbarPinFolder {
    # タスクバーにピン留めしたアプリのショートカットが置かれるフォルダ
    if (-not $env:APPDATA) { return $null }
    return [IO.Path]::Combine($env:APPDATA, 'Microsoft\Internet Explorer\Quick Launch\User Pinned\TaskBar')
}

function Test-TaskbarPinned([string]$Exe, [string]$Folder = (Get-TaskbarPinFolder)) {
    # $Exe を指すショートカットがタスクバーにピン留めされているか
    if (-not $Folder -or -not (Test-Path -LiteralPath $Folder -PathType Container)) { return $false }
    try {
        $wsh = New-Object -ComObject WScript.Shell
    } catch {
        return $false
    }
    foreach ($lnk in @(Get-ChildItem -LiteralPath $Folder -Filter '*.lnk' -File -ErrorAction SilentlyContinue)) {
        try {
            $target = $wsh.CreateShortcut($lnk.FullName).TargetPath
        } catch {
            continue
        }
        if ($target -and ($target -eq $Exe)) { return $true }
    }
    return $false
}

function Invoke-TaskbarPin([string]$Exe) {
    # タスクバーにピン留めする。Windows 10 (1809 以降) / 11 はプログラムからのピン留めの正式な方法が無いので、
    # エクスプローラーの「タスクバーにピン留めする」の処理 (Windows.taskbarpin) を一時的な右クリックの項目に
    # つないで呼ぶ (非公開の仕組み。Windows の版や更新によっては何も起きない)
    $command = 'SOFTWARE\Microsoft\Windows\CurrentVersion\Explorer\CommandStore\shell\Windows.taskbarpin'
    $store = [Microsoft.Win32.Registry]::LocalMachine.OpenSubKey($command)
    if (-not $store) { return }
    try {
        $handler = [string]$store.GetValue('ExplorerCommandHandler')
    } finally {
        $store.Close()
    }
    if (-not $handler) { return }
    $verb = 'Software\Classes\*\shell\{:}'
    $key = [Microsoft.Win32.Registry]::CurrentUser.CreateSubKey($verb)
    try {
        $key.SetValue('ExplorerCommandHandler', $handler)
        $key.Close()
        $shell = New-Object -ComObject Shell.Application
        $folder = $shell.Namespace([IO.Path]::GetDirectoryName($Exe))
        $item = $folder.ParseName([IO.Path]::GetFileName($Exe))
        $item.InvokeVerb('{:}')
        Start-Sleep -Milliseconds 500
    } finally {
        [Microsoft.Win32.Registry]::CurrentUser.DeleteSubKeyTree($verb, $false)
    }
}

function Add-VSCodeTaskbarPin([string]$CodeExe) {
    # VS Code をタスクバーにピン留めする。'pinned' (済んでいた)・'added' (留めた)・'failed' (できなかった) を返す
    if (Test-TaskbarPinned $CodeExe) { return 'pinned' }
    try {
        Invoke-TaskbarPin $CodeExe
    } catch {
        return 'failed'
    }
    if (Test-TaskbarPinned $CodeExe) { return 'added' }
    return 'failed'
}

function Initialize-VSCode {
    # VS Code が無ければ入れ、右クリックの「Code で開く」とタスクバーのピン留めがそろっているようにする。失敗しても続ける
    try {
        $code = Find-VSCode
        if (-not $code) {
            Install-VSCode
            $code = Find-VSCode
            if (-not $code) { throw 'VS Code を入れましたが見つかりません' }
            # 今のウィンドウでも code コマンドを使えるようにする (インストーラーはユーザーの PATH に足している)
            $bin = [IO.Path]::Combine([IO.Path]::GetDirectoryName($code), 'bin')
            if (@(Split-PathList $env:Path | ForEach-Object { ConvertTo-PathKey $_ }) -notcontains (ConvertTo-PathKey $bin)) {
                $env:Path = $bin + ';' + $env:Path
            }
            Write-Host "VS Code を入れました: $code"
        } else {
            Write-Host "VS Code: $code"
        }
        $added = @(Add-VSCodeContextMenu $code)
        if ($added.Count -gt 0) {
            Write-Host "エクスプローラーの右クリックに「Code で開く」を足しました ($($added -join '・'))"
        }
        Write-Host '  Windows 11 では右クリックの「その他のオプションを確認」の中に出ます。'
        $pin = Add-VSCodeTaskbarPin $code
        if ($pin -eq 'added') {
            Write-Host 'VS Code をタスクバーにピン留めしました'
        } elseif ($pin -eq 'failed') {
            Write-Host '注意: VS Code をタスクバーにピン留めできませんでした (この Windows ではプログラムから留められません)。'
            Write-Host '  スタートメニューで Visual Studio Code を右クリックし、「タスクバーにピン留めする」を選んでください。'
        }
    } catch {
        Write-Host "注意: VS Code を用意できませんでした: $($_.Exception.Message)"
        Write-Host '  関数の登録は続けます。-NoVSCode を付けると VS Code の用意を省きます。'
    }
}

# ---------------------------------------------------------------------------
# main
# ---------------------------------------------------------------------------

function Get-UsablePython([string]$Given, [string]$Version, [switch]$NoInstall, [switch]$NoChange) {
    # 関数から使う Python。見つからなければ (Windows で、入れてよいときは) 入れる。無ければ $null
    if ($Given) {
        $py = Test-Python $Given
        if (-not $py) { Write-Host "エラー: $Given は Python $MinVersion 以上として実行できません。" }
        return $py
    }
    $py = Find-Python
    if ($py) { return $py }
    foreach ($old in $script:TooOld) { Write-Host "古い Python は使いません: $old" }
    if ($NoChange -or $NoInstall -or -not $OnWindows) {
        Write-Host "エラー: Python $MinVersion 以上が見つかりません。入れてから、もう一度実行してください。"
        return $null
    }
    Install-Python $Version
    $py = Find-Python
    if (-not $py) {
        Write-Host 'エラー: Python を入れましたが見つかりません。PowerShell を開き直して、もう一度実行してください。'
    }
    return $py
}

function Invoke-Install {
    param(
        [switch]$Uninstall,
        [switch]$Print,
        [switch]$SetExecutionPolicy,
        [string]$Python,
        [string]$PythonVersion = '3.13',
        [switch]$NoInstallPython,
        [switch]$NoPathChange,
        [switch]$NoVSCode,
        [string[]]$ProfilePath
    )
    $block = $null
    if (-not $Uninstall) {
        $py = Get-UsablePython $Python $PythonVersion -NoInstall:$NoInstallPython -NoChange:$Print
        if (-not $py) { return 1 }
        $block = Format-Block $Functions $py.Exe $Kit
        if ($Print) {
            Write-Host -NoNewline $block
            return 0
        }
        Write-Host "Python: $($py.Version) ($($py.Exe))"
        if ($OnWindows -and -not $NoPathChange) { Add-PythonToPath $py.Exe }
        if ($OnWindows -and -not $NoVSCode) { Initialize-VSCode }
        Write-Host ''
    }

    if ($ProfilePath) {
        $targets = @($ProfilePath | ForEach-Object {
                [pscustomobject]@{
                    Shell = '(指定)'
                    Path  = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($_)
                }
            })
    } else {
        $targets = @(Find-Profiles)
        if ($targets.Count -eq 0) {
            Write-Host 'エラー: PowerShell (powershell / pwsh) が見つかりません。-ProfilePath でプロファイルのパスを指定してください。'
            return 1
        }
    }

    foreach ($t in $targets) {
        $info = Read-ProfileText $t.Path
        $newText = Update-Block $info.Text $block
        if ($newText -ceq $info.Text) {
            $state = '変更なし'
        } else {
            Write-ProfileText $t.Path $newText $info.Encoding $info.Newline
            if ($Uninstall) { $state = '外しました' } else { $state = '登録しました' }
        }
        Write-Host "[$($t.Shell)] $($t.Path): $state"
    }

    if ($Uninstall) { return 0 }

    Write-Host ''
    foreach ($f in $Functions) {
        Write-Host ('  {0,-8} {1}' -f $f.Name, $f.Description)
    }

    $names = @($Functions | ForEach-Object { $_.Name })
    $conflicts = New-Object System.Collections.Generic.List[object]
    foreach ($t in $targets) {
        foreach ($c in (Find-Conflicts $t.Path $names)) {
            if (@($conflicts | Where-Object { $_.Path -eq $c.Path -and $_.LineNo -eq $c.LineNo }).Count -eq 0) {
                $conflicts.Add($c)
            }
        }
    }
    Write-Conflicts $conflicts.ToArray()

    # 実行ポリシーの確認 (プロファイルを指定したときは確認しない)
    if (-not $ProfilePath) {
        $command = 'Set-ExecutionPolicy -Scope CurrentUser -ExecutionPolicy RemoteSigned -Force'
        foreach ($t in $targets) {
            $policy = Invoke-PowerShellQuery $t.Shell 'Get-ExecutionPolicy'
            if ($BlockingPolicies -notcontains $policy) { continue }
            if ($SetExecutionPolicy) {
                $null = Invoke-PowerShellQuery $t.Shell $command
                Write-Host ''
                Write-Host "[$($t.Shell)] 実行ポリシーを $policy から RemoteSigned (現在のユーザー) にしました"
            } else {
                Write-Host ''
                Write-Host "注意 [$($t.Shell)]: 実行ポリシーが $policy のため、プロファイルが読み込まれず関数を使えません。"
                Write-Host "  次を PowerShell で実行するか、-SetExecutionPolicy を付けて再実行してください:"
                Write-Host "  $command"
            }
        }
    }

    Write-Host ''
    Write-Host 'PowerShell を開き直すと使えます (今のウィンドウでは `. $PROFILE` で読み込めます)。'
    return 0
}

# ドットソースしたときは関数を定義するだけ
if ($MyInvocation.InvocationName -eq '.') { return }

try {
    $code = Invoke-Install @PSBoundParameters
} catch {
    Write-Host "エラー: $($_.Exception.Message)"
    $code = 1
}
exit ([int](@($code)[-1]))
