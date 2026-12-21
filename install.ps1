# SC2 Spotter installer for Windows: Windows PowerShell 5.1 or later, no administrator rights.
#
# In PowerShell (or the Run box, Win+R):
#   powershell -ExecutionPolicy ByPass -c "irm https://raw.githubusercontent.com/kouxing2000/sc2-spotter/master/install.ps1 | iex"
# With parameters, in a PowerShell window:
#   & ([scriptblock]::Create((irm https://raw.githubusercontent.com/kouxing2000/sc2-spotter/master/install.ps1))) -China
# Or from a downloaded copy (an install has one: run it to update):
#   powershell -ExecutionPolicy ByPass -File install.ps1 -Dir D:\Games\sc2-spotter
#
# Parameters:
#   -Dir DIR           where to install (default: %USERPROFILE%\sc2-spotter)
#   -Ref REF           a branch, tag or commit of github.com/kouxing2000/sc2-spotter instead of the
#                      latest release
#   -ZipPath FILE      install this source zip (a GitHub source zip, or `git archive --format zip`)
#                      instead of downloading one
#   -China             mirrors for mainland China: uv from a PyPI mirror's uv wheel, the packages
#                      from USTC's PyPI mirror, Python from NJU's mirror of python-build-standalone
#   -AcceptMapLicense  you accept Blizzard's AI and Machine Learning License for the map pack:
#                      do not ask
#   -NoShortcut        make no desktop shortcut
#   -NoLaunch          do not open the start window at the end
#   -Lang zh|en        the language of its lines (default: Windows' display language)
#
# The steps, each saying what it does in English or Chinese (Windows' display language):
#   1. uv: the one on this computer (0.9.17 or later), else Astral's official installer, which
#      puts it on your PATH (UV_INSTALL_DIR, UV_NO_MODIFY_PATH are its own settings). -China: uv.exe
#      and uvw.exe from the uv wheel on a PyPI mirror, checked against the mirror's sha256, into the
#      same folder; PATH is left alone.
#   2. The code, without Git: the latest release's source zip from GitHub (if GitHub's API does not
#      answer: master).
#   3. Into DIR. Running this again updates: the new code replaces the old, and the files the old
#      version had and the new one does not are removed (.install-manifest.txt lists what this
#      script put there). What is yours stays and is never overwritten: runs\, .venv\, your
#      pictures (images\*.png, images\maps\), config\user.yaml. A folder that is a Git clone, or
#      holds files this script did not put there, is refused.
#   4. uv sync --no-dev: Python 3.12 and the packages, without the developers' tools.
#   5. The maps: when Simple64 is missing, it explains Blizzard's license, asks, and runs
#      `copilot maps get-melee --accept-license` (a version without get-melee: the steps by hand).
#   6. `copilot preflight`; when it is not READY, its fix lines, and the script stops.
#   7. The desktop shortcut (`copilot gui --shortcut`; LNK_DIR: another folder), then the start
#      window.
# It stops at the first error and names the step. It changes nothing in the StarCraft II folder but
# Maps\Melee (through get-melee), and PATH only through uv's own installer.
#
# The file is ASCII. Windows PowerShell 5.1 reads a script file without a byte order mark in the
# system's code page, and `irm | iex` cannot take a byte order mark; so the Chinese lines are
# \uXXXX escapes (python -c "print('...'.encode('unicode_escape').decode())" makes them).
# tests/test_install_script.py checks that, the escapes, and that PowerShell parses the file.

param(
    [string]$Dir = '',
    [string]$Ref = '',
    [string]$ZipPath = '',
    [switch]$China,
    [switch]$AcceptMapLicense,
    [switch]$NoShortcut,
    [switch]$NoLaunch,
    [ValidateSet('', 'zh', 'en')]
    [string]$Lang = ''
)

& {
    $ErrorActionPreference = 'Stop'
    $ProgressPreference = 'SilentlyContinue'  # Invoke-WebRequest is many times slower with its bar

    $Repo = 'kouxing2000/sc2-spotter'
    $MinUv = [version]'0.9.17'  # pyproject.toml's exclude-newer = "7 days" needs it
    # USTC's index has upload times, which exclude-newer needs (Tsinghua's lacks some: uv sync
    # then fails); the uv wheel comes from either
    $ChinaIndex = 'https://mirrors.ustc.edu.cn/pypi/simple'
    $ChinaWheelIndexes = @($ChinaIndex, 'https://pypi.tuna.tsinghua.edu.cn/simple')
    $ChinaPython = 'https://mirror.nju.edu.cn/github-release/astral-sh/python-build-standalone'
    $MapPackUrl = 'https://blzdistsc2-a.akamaihd.net/MapPacks/Melee.zip'
    $LicenseUrl = 'https://blzdistsc2-a.akamaihd.net/AI_AND_MACHINE_LEARNING_LICENSE.html'
    $ManifestName = '.install-manifest.txt'
    # USTC's PyPI mirror refuses browser-like user agents (Invoke-WebRequest's default: 403)
    $UserAgent = 'sc2-spotter-install (WindowsPowerShell)'
    # never removed, never overwritten, never in the manifest: the user's (.gitignore)
    $Protected = @(
        'runs/*', '.venv/*', 'images/*.png', 'images/maps/*', 'config/user.yaml',
        'launch/*', 'dist/*', 'TODO.md', '.claude/*', $ManifestName,
        '__pycache__/*', '*/__pycache__/*', '*.pyc'
    )
    $UseZh = if ($Lang) { $Lang -eq 'zh' } else { (Get-UICulture).Name -like 'zh*' }
    $Steps = 7
    $State = @{ Step = ''; Temp = $null; Version = '' }
    $Started = Get-Date

    function T([string]$En, [string]$Cn) {
        if ($UseZh) { [regex]::Unescape($Cn) } else { $En }
    }

    function Show-Step([int]$Number, [string]$Title) {
        $State.Step = (T '{0}/{1} ({2})' '{0}/{1}\uff08{2}\uff09') -f $Number, $Steps, $Title
        Write-Host ''
        Write-Host ('[{0}/{1}] {2}' -f $Number, $Steps, $Title) -ForegroundColor Cyan
    }

    function Stop-Install([string]$Message) {
        throw [System.Exception]::new($Message)
    }

    function Get-Download([string]$Url, [string]$OutFile, [int]$TimeoutSec = 300) {
        Invoke-WebRequest -UseBasicParsing -Uri $Url -OutFile $OutFile -TimeoutSec $TimeoutSec -UserAgent $UserAgent
    }

    function Get-Text([string]$Url, [int]$TimeoutSec = 60) {
        $headers = @{ Accept = 'text/html' }
        (Invoke-WebRequest -UseBasicParsing -Uri $Url -Headers $headers -TimeoutSec $TimeoutSec -UserAgent $UserAgent).Content
    }

    function Get-UvVersion([string]$Uv) {
        $line = (& $Uv --version) | Select-Object -First 1
        if ($line -match '^uv (\d+\.\d+\.\d+)') { return [version]$Matches[1] }
        return $null
    }

    function Get-UvDir {
        if ($env:UV_INSTALL_DIR) { return $env:UV_INSTALL_DIR }
        if ($env:XDG_BIN_HOME) { return $env:XDG_BIN_HOME }
        if ($env:XDG_DATA_HOME) { return (Join-Path (Split-Path $env:XDG_DATA_HOME) 'bin') }
        return (Join-Path $HOME '.local\bin')
    }

    function Find-Uv {
        # UV_INSTALL_DIR set: only that folder counts (a test, or a chosen place)
        if ($env:UV_INSTALL_DIR) {
            $exe = Join-Path $env:UV_INSTALL_DIR 'uv.exe'
            if (Test-Path -LiteralPath $exe -PathType Leaf) { return $exe }
            return $null
        }
        $cmd = Get-Command uv.exe -CommandType Application -ErrorAction SilentlyContinue |
            Select-Object -First 1
        if ($cmd) { return $cmd.Source }
        foreach ($folder in @((Get-UvDir), (Join-Path $HOME '.cargo\bin'))) {
            $exe = Join-Path $folder 'uv.exe'
            if (Test-Path -LiteralPath $exe -PathType Leaf) { return $exe }
        }
        return $null
    }

    function Install-UvOfficial {
        Write-Host (T "Installing uv with Astral's installer (https://astral.sh/uv)" '\u7528 Astral \u5b98\u65b9\u5b89\u88c5\u7a0b\u5e8f\u5b89\u88c5 uv\uff08https://astral.sh/uv\uff09')
        # its own process: the installer exits on failure, which would end this window too.
        # Out-Host: its lines are shown, not returned (Get-Uv's caller takes its output)
        $command = '[Net.ServicePointManager]::SecurityProtocol = ' +
            '[Net.ServicePointManager]::SecurityProtocol -bor 3072; ' +
            'irm https://astral.sh/uv/install.ps1 | iex'
        & powershell.exe -NoProfile -ExecutionPolicy ByPass -Command $command | Out-Host
        if ($LASTEXITCODE -ne 0) {
            Stop-Install ((T "Astral's uv installer failed (exit code {0})." 'uv \u5b89\u88c5\u7a0b\u5e8f\u5931\u8d25\uff08\u9000\u51fa\u7801 {0}\uff09\u3002') -f $LASTEXITCODE)
        }
    }

    function Install-UvFromMirror {
        $arch = $env:PROCESSOR_ARCHITEW6432
        if (-not $arch) { $arch = $env:PROCESSOR_ARCHITECTURE }
        $tag = switch ($arch) { 'ARM64' { 'win_arm64' } 'x86' { 'win32' } default { 'win_amd64' } }
        $pattern = 'href="([^"]*?/uv-(\d+\.\d+\.\d+)-py3-none-' + $tag + '\.whl)#sha256=([0-9a-f]{64})"'
        $errors = @()
        foreach ($index in $ChinaWheelIndexes) {
            try {
                $page = "$index/uv/"
                $best = $null
                foreach ($m in [regex]::Matches((Get-Text $page), $pattern)) {
                    $version = [version]$m.Groups[2].Value
                    if ($null -eq $best -or $version -gt $best.Version) {
                        $best = @{ Version = $version; Href = $m.Groups[1].Value; Sha = $m.Groups[3].Value }
                    }
                }
                if ($null -eq $best) { throw "no uv wheel for $tag on $page" }
                $url = ([Uri]::new([Uri]$page, $best.Href)).AbsoluteUri
                Write-Host ((T 'Installing uv {0} from {1}' '\u4ece {1} \u5b89\u88c5 uv {0}') -f $best.Version, $index)
                $wheel = Join-Path $State.Temp 'uv.whl'
                Get-Download $url $wheel
                $sha = (Get-FileHash -LiteralPath $wheel -Algorithm SHA256).Hash
                if ($sha -ne $best.Sha) { throw "the uv wheel from $url does not match its sha256" }
                $target = Get-UvDir
                [void][IO.Directory]::CreateDirectory($target)
                Add-Type -AssemblyName System.IO.Compression.FileSystem
                $zip = [IO.Compression.ZipFile]::OpenRead($wheel)
                try {
                    $found = 0
                    foreach ($entry in $zip.Entries) {
                        if ($entry.FullName -match '\.data/scripts/(uv|uvw|uvx)\.exe$') {
                            $out = Join-Path $target $entry.Name
                            [IO.Compression.ZipFileExtensions]::ExtractToFile($entry, $out, $true)
                            $found += 1
                        }
                    }
                } finally {
                    $zip.Dispose()
                }
                if ($found -lt 2) { throw "the uv wheel from $url has no uv.exe and uvw.exe" }
                return
            } catch {
                $errors += "${index}: $($_.Exception.Message)"
                Write-Host ((T 'The mirror {0} did not work ({1}).' '\u955c\u50cf {0} \u4e0d\u53ef\u7528\uff08{1}\uff09\u3002') -f $index, $_.Exception.Message) -ForegroundColor Yellow
            }
        }
        Stop-Install ((T 'Could not get uv from the mirrors: {0}' '\u65e0\u6cd5\u4ece\u955c\u50cf\u4e0b\u8f7d uv\uff1a{0}') -f ($errors -join '; '))
    }

    function Get-Uv {
        $uv = Find-Uv
        if ($uv) {
            $version = Get-UvVersion $uv
            Write-Host ((T 'Using uv {0} ({1})' '\u4f7f\u7528\u5df2\u5b89\u88c5\u7684 uv {0}\uff08{1}\uff09') -f $version, $uv)
            if ($null -ne $version -and $version -lt $MinUv) {
                Write-Host ((T 'uv {0} is older than {1}: updating it (uv self update)' 'uv {0} \u6bd4 {1} \u65e7\uff0c\u6b63\u5728\u66f4\u65b0\uff08uv self update\uff09') -f $version, $MinUv)
                & $uv self update | Out-Host
                $updated = $LASTEXITCODE -eq 0
                $version = Get-UvVersion $uv
                if (-not $updated -or $null -eq $version -or $version -lt $MinUv) {
                    Stop-Install ((T 'This uv ({0}) is too old and could not update itself. Update it the way you installed it (winget upgrade astral-sh.uv, pip install -U uv, ...), then run this again.' '\u8fd9\u4e2a uv\uff08{0}\uff09\u592a\u65e7\uff0c\u800c\u4e14\u6ca1\u80fd\u81ea\u52a8\u66f4\u65b0\u3002\u8bf7\u7528\u4f60\u5f53\u521d\u5b89\u88c5\u5b83\u7684\u65b9\u5f0f\u66f4\u65b0\uff08winget upgrade astral-sh.uv\u3001pip install -U uv \u7b49\uff09\uff0c\u7136\u540e\u518d\u8fd0\u884c\u4e00\u6b21\u3002') -f $uv)
                }
            }
            return $uv
        }
        if ($China) { Install-UvFromMirror } else { Install-UvOfficial }
        $uv = Join-Path (Get-UvDir) 'uv.exe'
        if (-not (Test-Path -LiteralPath $uv -PathType Leaf)) {
            Stop-Install ((T 'uv was installed but is not in {0}.' 'uv \u5df2\u5b89\u88c5\uff0c\u4f46 {0} \u91cc\u627e\u4e0d\u5230\u5b83\u3002') -f (Get-UvDir))
        }
        Write-Host ((T 'uv {0} is in {1}' 'uv {0} \u88c5\u5728 {1}') -f (Get-UvVersion $uv), (Split-Path $uv))
        if ($China) {
            Write-Host ((T 'uv is not on your PATH (the shortcut does not need it). To use uv in a new terminal, run: "{0}" tool update-shell' 'uv \u4e0d\u5728 PATH \u91cc\uff08\u5feb\u6377\u65b9\u5f0f\u7528\u4e0d\u5230\u5b83\uff09\u3002\u60f3\u5728\u65b0\u7684\u7ec8\u7aef\u91cc\u76f4\u63a5\u7528 uv\uff0c\u8fd0\u884c\uff1a"{0}" tool update-shell') -f $uv)
        }
        return $uv
    }

    function Get-Source {
        if ($ZipPath) {
            $zip = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($ZipPath)
            if (-not (Test-Path -LiteralPath $zip -PathType Leaf)) {
                Stop-Install ((T 'There is no file {0}.' '\u6ca1\u6709\u6587\u4ef6 {0}\u3002') -f $zip)
            }
            Write-Host ((T 'Using {0}' '\u4f7f\u7528 {0}') -f $zip)
            $State.Version = 'zip ' + (Split-Path $zip -Leaf)
            return $zip
        }
        if ($Ref) {
            if ($Ref -notmatch '^[A-Za-z0-9._/-]+$') {
                Stop-Install ((T '-Ref {0}: not a branch, tag or commit name.' '-Ref {0}\uff1a\u4e0d\u662f\u5206\u652f\u3001\u6807\u7b7e\u6216\u63d0\u4ea4\u7684\u540d\u5b57\u3002') -f $Ref)
            }
            $url = "https://codeload.github.com/$Repo/zip/$Ref"
            $State.Version = $Ref
        } else {
            try {
                $release = Invoke-RestMethod -UseBasicParsing -TimeoutSec 30 -UserAgent $UserAgent -Uri "https://api.github.com/repos/$Repo/releases/latest"
                $tag = [string]$release.tag_name
            } catch {
                $tag = ''
                Write-Host ((T 'Could not ask GitHub for the latest release ({0}); taking the master branch instead.' '\u65e0\u6cd5\u5411 GitHub \u67e5\u8be2\u6700\u65b0\u7248\u672c\uff08{0}\uff09\uff0c\u6539\u7528 master \u5206\u652f\u3002') -f $_.Exception.Message) -ForegroundColor Yellow
            }
            if ($tag) {
                Write-Host ((T 'Latest release: {0}' '\u6700\u65b0\u7248\u672c\uff1a{0}') -f $tag)
                $url = "https://codeload.github.com/$Repo/zip/refs/tags/$tag"
                $State.Version = $tag
            } else {
                $url = "https://codeload.github.com/$Repo/zip/refs/heads/master"
                $State.Version = 'master'
            }
        }
        Write-Host ((T 'Downloading {0}' '\u6b63\u5728\u4e0b\u8f7d {0}') -f $url)
        $zip = Join-Path $State.Temp 'source.zip'
        try {
            Get-Download $url $zip
        } catch {
            Stop-Install ((T 'The download failed: {0}' '\u4e0b\u8f7d\u5931\u8d25\uff1a{0}') -f $_.Exception.Message)
        }
        return $zip
    }

    function Expand-Source([string]$Zip) {
        $out = Join-Path $State.Temp 'source'
        Add-Type -AssemblyName System.IO.Compression.FileSystem
        try {
            [IO.Compression.ZipFile]::ExtractToDirectory($Zip, $out)
        } catch {
            Stop-Install ((T '{0} is not a zip that can be read: {1}' '{0} \u4e0d\u662f\u80fd\u8bfb\u7684 zip\uff1a{1}') -f $Zip, $_.Exception.Message)
        }
        $root = $out
        $top = @(Get-ChildItem -LiteralPath $out -Force)
        if ($top.Count -eq 1 -and $top[0].PSIsContainer) { $root = $top[0].FullName }
        $ok = (Test-Path -LiteralPath (Join-Path $root 'pyproject.toml') -PathType Leaf) -and
            (Test-Path -LiteralPath (Join-Path $root 'copilot') -PathType Container)
        if (-not $ok) {
            Stop-Install ((T "{0} is not SC2 Spotter's source (no pyproject.toml and copilot folder in it)." '{0} \u4e0d\u662f\u661f\u9645\u966a\u7ec3\u7684\u6e90\u4ee3\u7801\uff08\u91cc\u9762\u6ca1\u6709 pyproject.toml \u548c copilot \u6587\u4ef6\u5939\uff09\u3002') -f $Zip)
        }
        return $root
    }

    function Test-Protected([string]$Rel) {
        foreach ($pattern in $Protected) { if ($Rel -like $pattern) { return $true } }
        return $false
    }

    function Test-SafeRel([string]$Rel) {
        if (-not $Rel -or $Rel.Contains(':') -or $Rel.StartsWith('/') -or $Rel.Contains('\')) { return $false }
        return -not ($Rel.Split('/') -contains '..')
    }

    function New-PathSet {
        return New-Object 'System.Collections.Generic.HashSet[string]' ([StringComparer]::OrdinalIgnoreCase)
    }

    function Write-Manifest([string]$Path, [string]$Version, $Files) {
        $lines = @(
            "# SC2 Spotter's install.ps1: the files it put in this folder. An update removes the ones",
            '# the new version no longer has; files not listed here are never removed. Do not edit.',
            "# version: $Version"
        ) + @($Files | Sort-Object)
        [IO.File]::WriteAllLines($Path, [string[]]$lines, (New-Object Text.UTF8Encoding $false))
    }

    function Assert-NotRunning([string]$Target) {
        $venv = (Join-Path $Target '.venv') + '\'
        $running = @(Get-Process -ErrorAction SilentlyContinue | Where-Object {
            $path = $null
            try { $path = $_.Path } catch { $path = $null }
            $path -and $path.StartsWith($venv, [StringComparison]::OrdinalIgnoreCase)
        })
        if ($running.Count -gt 0) {
            Stop-Install ((T 'SC2 Spotter is running from {0} (the start window or a game). Close it, then run this again.' '\u661f\u9645\u966a\u7ec3\u6b63\u5728\u4ece {0} \u8fd0\u884c\uff08\u5f00\u5c40\u7a97\u53e3\u6216\u6e38\u620f\uff09\u3002\u8bf7\u5148\u5173\u6389\u5b83\uff0c\u518d\u8fd0\u884c\u4e00\u6b21\u3002') -f $Target)
        }
    }

    function Install-Files([string]$Source, [string]$Target) {
        $manifest = Join-Path $Target $ManifestName
        $old = New-PathSet
        $oldVersion = ''
        if (Test-Path -LiteralPath $Target -PathType Container) {
            if (Test-Path -LiteralPath $manifest -PathType Leaf) {
                foreach ($line in [IO.File]::ReadAllLines($manifest)) {
                    $rel = $line.Trim()
                    if ($rel.StartsWith('# version:')) { $oldVersion = $rel.Substring(10).Trim(); continue }
                    if ($rel.StartsWith('#') -or -not (Test-SafeRel $rel)) { continue }
                    [void]$old.Add($rel)
                }
            } elseif (Test-Path -LiteralPath (Join-Path $Target '.git')) {
                Stop-Install ((T '{0} is a Git clone. Update it with git pull and uv sync, or install somewhere else with -Dir.' '{0} \u662f\u4e00\u4e2a Git \u4ed3\u5e93\u3002\u8bf7\u7528 git pull \u548c uv sync \u66f4\u65b0\u5b83\uff0c\u6216\u8005\u7528 -Dir \u88c5\u5230\u522b\u7684\u6587\u4ef6\u5939\u3002') -f $Target)
            } elseif (@(Get-ChildItem -LiteralPath $Target -Force).Count -gt 0) {
                Stop-Install ((T '{0} already has files that this installer did not put there. Choose a new or empty folder with -Dir.' '{0} \u91cc\u5df2\u7ecf\u6709\u4e0d\u662f\u8fd9\u4e2a\u5b89\u88c5\u7a0b\u5e8f\u653e\u8fdb\u53bb\u7684\u6587\u4ef6\u3002\u8bf7\u7528 -Dir \u9009\u4e00\u4e2a\u65b0\u7684\u6216\u7a7a\u7684\u6587\u4ef6\u5939\u3002') -f $Target)
            }
            Assert-NotRunning $Target
        }
        $new = New-PathSet
        $sourceFull = (Resolve-Path -LiteralPath $Source).Path.TrimEnd('\')
        foreach ($file in Get-ChildItem -LiteralPath $sourceFull -Recurse -File -Force) {
            $rel = $file.FullName.Substring($sourceFull.Length + 1).Replace('\', '/')
            if (-not (Test-Protected $rel)) { [void]$new.Add($rel) }
        }
        [void][IO.Directory]::CreateDirectory($Target)  # not New-Item: [ ] in a name are wildcards
        # first the union: a run stopped halfway still knows every file it may have put here
        $union = New-PathSet
        $union.UnionWith($old)
        $union.UnionWith($new)
        $interim = if ($oldVersion) { $oldVersion } else { '(unfinished)' }
        Write-Manifest $manifest $interim $union
        $removed = 0
        $folders = New-PathSet
        foreach ($rel in $old) {
            if ($new.Contains($rel) -or (Test-Protected $rel)) { continue }
            $path = Join-Path $Target ($rel.Replace('/', '\'))
            if (Test-Path -LiteralPath $path -PathType Leaf) {
                Remove-Item -LiteralPath $path -Force
                $removed += 1
            }
            [void]$folders.Add((Split-Path $path))
        }
        foreach ($rel in $new) {
            $from = Join-Path $sourceFull ($rel.Replace('/', '\'))
            $to = Join-Path $Target ($rel.Replace('/', '\'))
            [void][IO.Directory]::CreateDirectory((Split-Path $to))
            [IO.File]::Copy($from, $to, $true)
        }
        # folders left empty (or holding only __pycache__) by the removed files
        $targetFull = (Resolve-Path -LiteralPath $Target).Path.TrimEnd('\')
        foreach ($folder in @($folders | Sort-Object Length -Descending)) {
            $current = $folder
            while ($current -and $current.Length -gt $targetFull.Length -and
                   (Test-Path -LiteralPath $current -PathType Container)) {
                $rel = $current.Substring($targetFull.Length + 1).Replace('\', '/') + '/'
                if (Test-Protected $rel) { break }
                $items = @(Get-ChildItem -LiteralPath $current -Force)
                $onlyCache = $items.Count -eq 1 -and $items[0].PSIsContainer -and $items[0].Name -eq '__pycache__'
                if ($onlyCache) { Remove-Item -LiteralPath $items[0].FullName -Recurse -Force }
                elseif ($items.Count -gt 0) { break }
                Remove-Item -LiteralPath $current -Force
                $current = Split-Path $current
            }
        }
        Write-Manifest $manifest $State.Version $new
        if ($oldVersion) {
            Write-Host ((T 'Updated {0} -> {1}: {2} files, {3} old ones removed. Kept: runs, .venv, your pictures in images, config/user.yaml.' '\u5df2\u4ece {0} \u66f4\u65b0\u5230 {1}\uff1a{2} \u4e2a\u6587\u4ef6\uff0c\u5220\u6389 {3} \u4e2a\u65e7\u6587\u4ef6\u3002\u4fdd\u7559\u4e86 runs\u3001.venv\u3001images \u91cc\u4f60\u7684\u56fe\u7247\u548c config/user.yaml\u3002') -f $oldVersion, $State.Version, $new.Count, $removed)
        } else {
            Write-Host ((T 'Installed {0} ({1} files) into {2}' '\u5df2\u628a {0}\uff08{1} \u4e2a\u6587\u4ef6\uff09\u88c5\u5230 {2}') -f $State.Version, $new.Count, $Target)
        }
    }

    function Invoke-Uv([string]$Uv, [string[]]$UvArgs) {
        # native output straight on; the caller reads $LASTEXITCODE
        & $Uv @UvArgs
    }

    function Test-Uv([string]$Uv, [string[]]$UvArgs) {
        # quietly: did it exit 0? (stderr redirected: only with 'Continue', 5.1 throws on it)
        $ErrorActionPreference = 'Continue'
        & $Uv @UvArgs 2>&1 | Out-Null
        return ($LASTEXITCODE -eq 0)
    }

    function Install-Python([string]$Uv, [string]$Target) {
        # -China only: Python from the mirror first, then from uv's default address
        if (Test-Uv $Uv @('--directory', $Target, 'python', 'find', '--no-python-downloads')) { return }
        Write-Host ((T 'Python 3.12 from {0}' '\u4ece {0} \u4e0b\u8f7d Python 3.12') -f $ChinaPython)
        $env:UV_PYTHON_INSTALL_MIRROR = $ChinaPython
        # --no-bin, --no-registry: no python3.12.exe in uv's bin folder, nothing in the registry
        $install = @('--directory', $Target, 'python', 'install', '--no-bin', '--no-registry')
        Invoke-Uv $Uv $install
        if ($LASTEXITCODE -eq 0) { return }
        Write-Host (T 'The Python mirror did not work; trying the default download.' 'Python \u955c\u50cf\u4e0d\u53ef\u7528\uff0c\u6539\u7528\u9ed8\u8ba4\u4e0b\u8f7d\u5730\u5740\u3002') -ForegroundColor Yellow
        Remove-Item Env:\UV_PYTHON_INSTALL_MIRROR -ErrorAction SilentlyContinue
        Invoke-Uv $Uv $install
        if ($LASTEXITCODE -ne 0) {
            Stop-Install ((T 'Python 3.12 could not be installed (exit code {0}).' 'Python 3.12 \u6ca1\u80fd\u88c5\u597d\uff08\u9000\u51fa\u7801 {0}\uff09\u3002') -f $LASTEXITCODE)
        }
    }

    function Show-ManualMaps([string]$MapsDir) {
        Write-Host ((T '  1. Download {0}' '  1. \u4e0b\u8f7d {0}') -f $MapPackUrl)
        Write-Host (T '  2. Unzip it with the password iagreetotheeula (entering it accepts the license above).' '  2. \u7528\u5bc6\u7801 iagreetotheeula \u89e3\u538b\uff08\u8f93\u5165\u8fd9\u4e2a\u5bc6\u7801\u5c31\u8868\u793a\u63a5\u53d7\u4e0a\u9762\u7684\u8bb8\u53ef\uff09\u3002')
        Write-Host ((T "  3. Move the Melee folder that holds Simple64.SC2Map into {0} (Windows' Extract All makes Melee\Melee: take the inner one)." '  3. \u628a\u542b\u6709 Simple64.SC2Map \u7684 Melee \u6587\u4ef6\u5939\u79fb\u5230 {0} \u91cc\uff08Windows \u7684\u201c\u5168\u90e8\u89e3\u538b\u7f29\u201d\u4f1a\u591a\u4e00\u5c42 Melee\\Melee\uff0c\u53d6\u91cc\u9762\u90a3\u4e00\u5c42\uff09\u3002') -f $MapsDir)
    }

    function Install-Maps([string]$Uv, [string]$Target) {
        # 10: Simple64 is there; 11: it is not; 12: no StarCraft II folder. The Maps folder on
        # the last line. preflight's own functions, in the installed version
        $probe = 'import sys; from copilot import preflight as p; d = p.maps_folder(); ' +
            'print(d); r = None if d is None else d.parent; ' +
            'sys.exit(12 if r is None or not (r / ''Versions'').is_dir() else ' +
            '10 if d.is_dir() and p.find_map(d, ''Simple64'') else 11)'
        $mapsDir = @(& $Uv --directory $Target run --no-dev python -c $probe) | Select-Object -Last 1
        $code = $LASTEXITCODE
        if ($code -eq 10) {
            Write-Host (T 'Simple64 and the other test maps are there.' 'Simple64 \u7b49\u6d4b\u8bd5\u5730\u56fe\u5df2\u7ecf\u88c5\u597d\u4e86\u3002')
            return
        }
        if ($code -eq 12) {
            Write-Host (T 'StarCraft II was not found; the check below says what to do.' '\u6ca1\u6709\u627e\u5230\u661f\u9645\u4e89\u9738 II\uff0c\u4e0b\u9762\u7684\u68c0\u67e5\u4f1a\u8bf4\u660e\u600e\u4e48\u529e\u3002') -ForegroundColor Yellow
            return
        }
        if ($code -ne 11) {
            Write-Host ((T 'Could not tell whether the maps are there (exit code {0}); the check below will.' '\u65e0\u6cd5\u5224\u65ad\u5730\u56fe\u662f\u5426\u5df2\u7ecf\u88c5\u597d\uff08\u9000\u51fa\u7801 {0}\uff09\uff0c\u4e0b\u9762\u7684\u68c0\u67e5\u4f1a\u8bf4\u660e\u3002') -f $code) -ForegroundColor Yellow
            return
        }
        $melee = Join-Path $mapsDir 'Melee'
        Write-Host (T "SC2 Spotter plays on Blizzard's Melee map pack (Simple64 and other test maps), which is not installed yet." '\u661f\u9645\u966a\u7ec3\u7528\u66b4\u96ea\u7684 Melee \u5730\u56fe\u5305\uff08Simple64 \u7b49\u6d4b\u8bd5\u5730\u56fe\uff09\uff0c\u73b0\u5728\u8fd8\u6ca1\u6709\u88c5\u3002')
        Write-Host (T "The pack's zip has a password, and using it means you accept Blizzard's AI and Machine Learning License:" '\u5730\u56fe\u5305\u7684 zip \u6709\u5bc6\u7801\uff0c\u4f7f\u7528\u8fd9\u4e2a\u5bc6\u7801\u5c31\u8868\u793a\u4f60\u63a5\u53d7\u66b4\u96ea\u7684\u300aAI and Machine Learning License\u300b\uff08\u4eba\u5de5\u667a\u80fd\u4e0e\u673a\u5668\u5b66\u4e60\u8bb8\u53ef\uff09\uff1a')
        Write-Host "  $LicenseUrl"
        Write-Host ((T 'The maps go into {0}' '\u5730\u56fe\u4f1a\u653e\u8fdb {0}') -f $melee)
        if (-not (Test-Path -LiteralPath (Join-Path $Target 'copilot\melee_pack.py') -PathType Leaf)) {
            Write-Host (T 'This version has no "copilot maps get-melee"; install the maps by hand:' '\u8fd9\u4e2a\u7248\u672c\u8fd8\u6ca1\u6709 copilot maps get-melee\uff0c\u8bf7\u624b\u52a8\u5b89\u88c5\u5730\u56fe\uff1a') -ForegroundColor Yellow
            Show-ManualMaps $mapsDir
            return
        }
        if ($AcceptMapLicense) {
            Write-Host (T 'You accepted the license with -AcceptMapLicense.' '\u4f60\u5df2\u7528 -AcceptMapLicense \u63a5\u53d7\u4e86\u8bb8\u53ef\u3002')
        } else {
            $answer = Read-Host (T 'Type yes to accept the license and download the maps (anything else: skip)' '\u63a5\u53d7\u8bb8\u53ef\u5e76\u4e0b\u8f7d\u5730\u56fe\u8bf7\u8f93\u5165 yes\uff08\u8f93\u5165\u5176\u4ed6\u5185\u5bb9\u5219\u8df3\u8fc7\uff09')
            if ("$answer".Trim() -ne 'yes') {
                Write-Host (T 'Maps not downloaded. Without them no game can start: run this again to get them, or install them by hand:' '\u6ca1\u6709\u4e0b\u8f7d\u5730\u56fe\u3002\u6ca1\u6709\u5730\u56fe\u5c31\u5f00\u4e0d\u4e86\u6e38\u620f\uff1a\u518d\u8fd0\u884c\u4e00\u6b21\u5b89\u88c5\u7a0b\u5e8f\uff0c\u6216\u8005\u624b\u52a8\u5b89\u88c5\uff1a') -ForegroundColor Yellow
                Show-ManualMaps $mapsDir
                Stop-Install (T 'the map license was not accepted.' '\u6ca1\u6709\u63a5\u53d7\u5730\u56fe\u8bb8\u53ef\u3002')
            }
        }
        $getMelee = @('--directory', $Target, 'run', '--no-dev', 'copilot', 'maps', 'get-melee', '--accept-license')
        if ($Lang) { $getMelee += @('--lang', $Lang) }
        Invoke-Uv $Uv $getMelee
        if ($LASTEXITCODE -ne 0) {
            Stop-Install ((T 'copilot maps get-melee failed (exit code {0}); see above.' 'copilot maps get-melee \u5931\u8d25\uff08\u9000\u51fa\u7801 {0}\uff09\uff0c\u89c1\u4e0a\u9762\u7684\u8bf4\u660e\u3002') -f $LASTEXITCODE)
        }
    }

    function Test-Setup([string]$Uv, [string]$Target) {
        $lines = @(& $Uv --directory $Target run --no-dev copilot preflight)
        $code = $LASTEXITCODE
        foreach ($line in $lines) {
            if ($line -match '\[FAIL\]') { Write-Host $line -ForegroundColor Red }
            elseif ($line -match '^\s*fix:') { Write-Host $line -ForegroundColor Yellow }
            elseif ($line -match 'result: READY') { Write-Host $line -ForegroundColor Green }
            else { Write-Host $line }
        }
        if ($code -ne 0) {
            Write-Host ''
            foreach ($line in $lines) {
                if ($line -match '^\s*fix:') { Write-Host $line.Trim() -ForegroundColor Yellow }
            }
            Stop-Install (T 'the setup check is not READY. Do what the fix: lines say, then run this installer again (what is done stays done).' '\u5b89\u88c5\u68c0\u67e5\u6ca1\u6709\u901a\u8fc7\uff08\u4e0d\u662f READY\uff09\u3002\u6309 fix: \u884c\u8bf4\u7684\u53bb\u505a\uff0c\u7136\u540e\u518d\u8fd0\u884c\u4e00\u6b21\u5b89\u88c5\u7a0b\u5e8f\uff08\u5df2\u7ecf\u5b8c\u6210\u7684\u90e8\u5206\u4f1a\u4fdd\u7559\uff09\u3002')
        }
    }

    function Start-Window([string]$Uv, [string]$Target) {
        Write-Host (T 'Opening the start window' '\u6b63\u5728\u6253\u5f00\u5f00\u5c40\u7a97\u53e3')
        $uvw = Join-Path (Split-Path $Uv) 'uvw.exe'
        $arguments = "run --no-dev --directory `"$Target`" pythonw -m copilot.main gui"
        if (Test-Path -LiteralPath $uvw -PathType Leaf) {
            Start-Process -FilePath $uvw -ArgumentList $arguments -WorkingDirectory $Target
        } else {
            Start-Process -FilePath $Uv -ArgumentList $arguments -WorkingDirectory $Target -WindowStyle Hidden
        }
    }

    function Invoke-Install {
        if ($env:OS -ne 'Windows_NT') {
            Stop-Install (T 'SC2 Spotter runs on Windows only.' '\u661f\u9645\u966a\u7ec3\u53ea\u80fd\u5728 Windows \u4e0a\u8fd0\u884c\u3002')
        }
        [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
        $target = if ($Dir) { $Dir } else { Join-Path $HOME 'sc2-spotter' }
        $target = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($target).TrimEnd('\')
        Write-Host ((T 'SC2 Spotter installer: into {0}' '\u661f\u9645\u966a\u7ec3\u5b89\u88c5\u7a0b\u5e8f\uff1a\u5b89\u88c5\u5230 {0}') -f $target) -ForegroundColor Cyan
        if ($China) { Write-Host (T 'Using mirrors for mainland China (-China).' '\u4f7f\u7528\u4e2d\u56fd\u5927\u9646\u955c\u50cf\uff08-China\uff09\u3002') }

        Show-Step 1 'uv'
        $uv = Get-Uv
        $uvDir = Split-Path $uv
        if (-not (($env:Path -split ';') -contains $uvDir)) { $env:Path = "$uvDir;$env:Path" }

        Show-Step 2 (T 'Downloading SC2 Spotter' '\u4e0b\u8f7d\u661f\u9645\u966a\u7ec3')
        $source = Expand-Source (Get-Source)

        Show-Step 3 ((T 'Installing into {0}' '\u5b89\u88c5\u5230 {0}') -f $target)
        Install-Files $source $target

        Show-Step 4 (T 'Python 3.12 and the packages (uv sync)' 'Python 3.12 \u548c\u4f9d\u8d56\u5305\uff08uv sync\uff09')
        Write-Host (T 'The first time takes a minute or two.' '\u7b2c\u4e00\u6b21\u9700\u8981\u4e00\u4e24\u5206\u949f\u3002')
        if ($China) {
            $env:UV_DEFAULT_INDEX = $ChinaIndex
            Install-Python $uv $target
        }
        Invoke-Uv $uv @('--directory', $target, 'sync', '--no-dev')
        if ($LASTEXITCODE -ne 0) {
            Stop-Install ((T 'uv sync failed (exit code {0}).' 'uv sync \u5931\u8d25\uff08\u9000\u51fa\u7801 {0}\uff09\u3002') -f $LASTEXITCODE)
        }

        Show-Step 5 (T 'Maps' '\u5730\u56fe')
        Install-Maps $uv $target

        Show-Step 6 (T 'Checking the setup (copilot preflight)' '\u68c0\u67e5\u5b89\u88c5\uff08copilot preflight\uff09')
        Test-Setup $uv $target

        Show-Step 7 (T 'Desktop shortcut and start window' '\u684c\u9762\u5feb\u6377\u65b9\u5f0f\u548c\u5f00\u5c40\u7a97\u53e3')
        if ($NoShortcut) {
            Write-Host (T 'No shortcut (-NoShortcut).' '\u4e0d\u5efa\u5feb\u6377\u65b9\u5f0f\uff08-NoShortcut\uff09\u3002')
        } else {
            Invoke-Uv $uv @('--directory', $target, 'run', '--no-dev', 'copilot', 'gui', '--shortcut')
            if ($LASTEXITCODE -ne 0) {
                Stop-Install ((T 'Could not make the desktop shortcut (exit code {0}).' '\u6ca1\u80fd\u5efa\u7acb\u684c\u9762\u5feb\u6377\u65b9\u5f0f\uff08\u9000\u51fa\u7801 {0}\uff09\u3002') -f $LASTEXITCODE)
            }
        }
        if ($NoLaunch) {
            Write-Host (T 'Not opening the start window (-NoLaunch).' '\u4e0d\u6253\u5f00\u5f00\u5c40\u7a97\u53e3\uff08-NoLaunch\uff09\u3002')
        } else {
            Start-Window $uv $target
        }

        $took = (Get-Date) - $Started
        $time = '{0}:{1:00}' -f [int][Math]::Floor($took.TotalMinutes), $took.Seconds
        Write-Host ''
        Write-Host ((T 'Done in {0}. SC2 Spotter {1} is in {2}.' '\u5b8c\u6210\uff0c\u7528\u65f6 {0}\u3002\u661f\u9645\u966a\u7ec3 {1} \u88c5\u5728 {2}\u3002') -f $time, $State.Version, $target) -ForegroundColor Green
        if (-not $NoShortcut) {
            Write-Host (T 'Start it any time with the "SC2 Spotter" shortcut on the desktop.' '\u4ee5\u540e\u53cc\u51fb\u684c\u9762\u4e0a\u7684 \u201cSC2 Spotter\u201d \u5feb\u6377\u65b9\u5f0f\u5c31\u80fd\u542f\u52a8\u3002')
        }
        Write-Host (T 'To update, run the same install line again.' '\u4ee5\u540e\u8981\u66f4\u65b0\uff0c\u518d\u8fd0\u884c\u4e00\u6b21\u540c\u6837\u7684\u5b89\u88c5\u547d\u4ee4\u5373\u53ef\u3002')
    }

    # what this run changes in the session, put back at the end (irm | iex runs in yours)
    $saved = @{}
    foreach ($name in @('Path', 'UV_DEFAULT_INDEX', 'UV_PYTHON_INSTALL_MIRROR', 'PYTHONIOENCODING')) {
        $saved[$name] = [Environment]::GetEnvironmentVariable($name, 'Process')
    }
    $savedEncoding = $null
    $failure = $null
    try {
        # Python's prints read the same way through PowerShell as on the console
        $env:PYTHONIOENCODING = 'utf-8'
        try {
            $savedEncoding = [Console]::OutputEncoding
            [Console]::OutputEncoding = New-Object Text.UTF8Encoding $false
        } catch {
            $savedEncoding = $null
        }
        $State.Temp = Join-Path ([IO.Path]::GetTempPath()) ('sc2-spotter-install-' + [guid]::NewGuid().ToString('N').Substring(0, 8))
        New-Item -ItemType Directory -Force -Path $State.Temp | Out-Null
        Invoke-Install
    } catch {
        $failure = $_
    } finally {
        foreach ($name in $saved.Keys) { [Environment]::SetEnvironmentVariable($name, $saved[$name], 'Process') }
        if ($null -ne $savedEncoding) { try { [Console]::OutputEncoding = $savedEncoding } catch { } }
        if ($State.Temp -and (Test-Path -LiteralPath $State.Temp)) {
            Remove-Item -LiteralPath $State.Temp -Recurse -Force -ErrorAction SilentlyContinue
        }
    }
    if ($null -ne $failure) {
        Write-Host ''
        $where = if ($State.Step) { $State.Step } else { '0' }
        Write-Host ((T 'Stopped at step {0}: {1}' '\u5728\u7b2c {0} \u6b65\u505c\u6b62\uff1a{1}') -f $where, $failure.Exception.Message) -ForegroundColor Red
        if (-not $China -and $State.Step -match '^[12]/') {
            Write-Host (T 'In mainland China? Try again with -China (mirrors).' '\u5728\u4e2d\u56fd\u5927\u9646\uff1f\u52a0\u4e0a -China \u53c2\u6570\u518d\u8bd5\u4e00\u6b21\uff08\u4f7f\u7528\u56fd\u5185\u955c\u50cf\uff09\u3002') -ForegroundColor Yellow
        }
        if ($PSCommandPath) { exit 1 }
        break
    }
}
