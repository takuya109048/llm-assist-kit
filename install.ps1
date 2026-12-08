<#
.SYNOPSIS
llm-assist-kit の初期設定: Python を用意して PATH を通し、PowerShell のプロファイルに関数 (ctx など) を登録する

.DESCRIPTION
キットのフォルダで次のように実行する (ダウンロードした zip から展開したスクリプトも動くよう、
実行ポリシーはこの実行だけ Bypass にする):

    powershell -ExecutionPolicy Bypass -File .\install.ps1

1. Python 3.11 以上を探す (py ランチャー、PATH の python / python3、
   %LOCALAPPDATA%\Programs\Python、%ProgramFiles% の順)。
2. 見つからなければ (Windows のみ) python.org の公式インストーラー (署名を確かめる) を
   現在のユーザーだけに入れる。管理者の権限は要らない。
3. その Python のフォルダと Scripts フォルダを、ユーザーの環境変数 PATH の先頭に足す
   (既に通っていれば何もしない)。今のウィンドウの PATH にも足す。
4. install.py を実行して、プロファイルに関数を登録する (何度実行しても同じ)。

.PARAMETER Uninstall
登録した関数を外す (Python と PATH はそのまま)。

.PARAMETER Print
プロファイルに書き込む内容を表示するだけ (何も変えない)。

.PARAMETER SetExecutionPolicy
実行ポリシーが Restricted などでプロファイルが読み込まれないとき、現在のユーザーだけ RemoteSigned にする。

.PARAMETER Python
使う python.exe のパス (省くと探し、無ければ入れる)。

.PARAMETER PythonVersion
Python が無いときに入れる版。3.13 のように書くとその系列の最新、3.13.1 のように書くとその版 (既定 3.13)。

.PARAMETER NoInstallPython
Python が見つからなくても入れずに終わる。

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
    [string[]]$ProfilePath
)

$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'  # Windows PowerShell 5.1 はダウンロードの進み具合の表示で遅くなる

# 出力をファイルやパイプへ渡すときは UTF-8 にする (install.py の出力も UTF-8。画面に出すときは変えない)
try {
    if ([Console]::IsOutputRedirected) { [Console]::OutputEncoding = New-Object System.Text.UTF8Encoding $false }
} catch {
}

$Kit = $PSScriptRoot
$MinVersion = [version]'3.11'
$OnWindows = ($PSVersionTable.PSEdition -eq 'Desktop') -or ($IsWindows -eq $true)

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
# main
# ---------------------------------------------------------------------------

try {
    $changesNothing = $Print -or $Uninstall
    if ($Python) {
        $py = Test-Python $Python
        if (-not $py) {
            Write-Host "エラー: $Python は Python $MinVersion 以上として実行できません。"
            exit 1
        }
    } else {
        $py = Find-Python
        if (-not $py) {
            foreach ($old in $script:TooOld) { Write-Host "古い Python は使いません: $old" }
            if ($changesNothing -or $NoInstallPython -or -not $OnWindows) {
                Write-Host "エラー: Python $MinVersion 以上が見つかりません。入れてから、もう一度実行してください。"
                exit 1
            }
            Install-Python $PythonVersion
            $py = Find-Python
            if (-not $py) {
                Write-Host 'エラー: Python を入れましたが見つかりません。PowerShell を開き直して、もう一度実行してください。'
                exit 1
            }
        }
    }
    Write-Host "Python: $($py.Version) ($($py.Exe))"

    if ($OnWindows -and -not $changesNothing) {
        Add-PythonToPath $py.Exe
    }

    $pyArgs = @((Join-Path $Kit 'install.py'), '--python', $py.Exe)
    if ($Uninstall) { $pyArgs += '--uninstall' }
    if ($Print) { $pyArgs += '--print' }
    if ($SetExecutionPolicy) { $pyArgs += '--set-execution-policy' }
    foreach ($p in $ProfilePath) { $pyArgs += @('--profile', $p) }
    if (-not $Print) { Write-Host '' }
    & $py.Exe @pyArgs
    exit $LASTEXITCODE
} catch {
    Write-Host "エラー: $($_.Exception.Message)"
    exit 1
}
