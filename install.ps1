# mishmish installer for Windows (PowerShell 5.1+ or PowerShell 7; no curl needed).
#
#   irm -Headers @{ Authorization = "token $(gh auth token)" } https://raw.githubusercontent.com/spyamine/mishmish/main/install.ps1 | iex
#
# The repository is private, so the download needs your GitHub CLI sign-in (gh auth login).
#
# What it does (in your user folder, no admin rights):
#   1. installs uv (https://docs.astral.sh/uv) if you don't have it; uv fetches Python 3.10+ if needed
#   2. installs mishmish as an isolated tool (its own environment, nothing touches your system Python)
#   3. puts the `mishmish` command on your PATH (for this window too)
#   4. asks which project your first mishmish should live in and runs `mishmish init` there
# Later, `mishmish update` fetches new versions (running this installer again works too).
#
# Options (set before running, e.g.  $env:MISHMISH_REF = "v0.2.0"):
#   MISHMISH_REF      branch, tag or commit to install (default: main)
#   MISHMISH_SOURCE   a local checkout or any pip-style URL instead of GitHub
#   MISHMISH_NO_INIT  install only, don't ask questions or plant a mishmish
#   MISHMISH_NO_MODIFY_PATH  don't change your saved user PATH
#
# Uninstall:  uv tool uninstall mishmish
#
# Everything is inside one script block that runs on the last line, so a half-downloaded script never runs.

& {
    $ErrorActionPreference = 'Stop'
    $Repo = 'spyamine/mishmish'
    $Package = 'mishmish'
    $LegacyPackage = 'minion-monster'  # what versions before 0.2.0 were installed as
    $PythonRequest = '>=3.10'

    # The old names (from when this was called minion) still work.
    foreach ($name in 'REF', 'SOURCE', 'NO_INIT', 'NO_MODIFY_PATH') {
        $old = [Environment]::GetEnvironmentVariable("MINION_$name")
        if ($old -and -not [Environment]::GetEnvironmentVariable("MISHMISH_$name")) {
            [Environment]::SetEnvironmentVariable("MISHMISH_$name", $old)
        }
    }

    function Say([string]$Text = '') { Write-Host $Text }
    function Step([string]$Text) { Write-Host '✾ ' -ForegroundColor Green -NoNewline; Write-Host $Text }
    function Ok([string]$Text) { Write-Host '  ✓ ' -ForegroundColor Green -NoNewline; Write-Host $Text }
    function Warn([string]$Text) { Write-Host '  ! ' -ForegroundColor Yellow -NoNewline; Write-Host $Text }
    function Die([string]$Text) { Write-Host "✗ $Text" -ForegroundColor Red; throw 'mishmish installation stopped' }
    function Has([string]$Name) { [bool](Get-Command $Name -ErrorAction SilentlyContinue) }

    # Native programs don't throw on failure: run one quietly and report whether it succeeded.
    function Test-Native([scriptblock]$Block) {
        $previous = $ErrorActionPreference
        $ErrorActionPreference = 'Continue'
        try { & $Block *> $null; return ($LASTEXITCODE -eq 0) } catch { return $false }
        finally { $ErrorActionPreference = $previous }
    }

    # Older Windows PowerShell defaults to TLS 1.0, which GitHub refuses.
    try {
        [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
    } catch { }

    function Find-Uv {
        $cmd = Get-Command uv -ErrorAction SilentlyContinue
        if ($cmd) { return $cmd.Source }
        foreach ($dir in @($env:XDG_BIN_HOME, (Join-Path $HOME '.local\bin'), (Join-Path $HOME '.cargo\bin'))) {
            if ($dir -and (Test-Path (Join-Path $dir 'uv.exe'))) { return (Join-Path $dir 'uv.exe') }
        }
        return $null
    }

    function Ensure-Uv {
        $uv = Find-Uv
        if ($uv) { Ok "uv found ($(& $uv --version))"; return $uv }
        Step 'Installing uv (a fast Python tool manager)…'
        Invoke-RestMethod https://astral.sh/uv/install.ps1 | Invoke-Expression | Out-Host  # Out-Host: keep its output out of our return value
        $uv = Find-Uv
        if (-not $uv) { Die "uv was installed but can't be found. Open a new PowerShell window and run this installer again." }
        Ok 'uv installed'
        return $uv
    }

    # Decide where to install mishmish from. The repository may be private, so try every way
    # this computer might already be signed in to GitHub.
    function Resolve-Source {
        $ref = if ($env:MISHMISH_REF) { $env:MISHMISH_REF } else { 'main' }
        if ($env:MISHMISH_SOURCE) { Ok "installing from $env:MISHMISH_SOURCE"; return $env:MISHMISH_SOURCE }

        $env:GIT_TERMINAL_PROMPT = '0'
        if (Has git) {
            if (Test-Native { git ls-remote "https://github.com/$Repo.git" }) {
                Ok 'GitHub reachable over HTTPS'
                return "git+https://github.com/$Repo.git@$ref"
            }
            $env:GIT_SSH_COMMAND = 'ssh -o BatchMode=yes'
            $viaSsh = Test-Native { git ls-remote "git@github.com:$Repo.git" }
            Remove-Item Env:GIT_SSH_COMMAND
            if ($viaSsh) {
                Ok 'GitHub reachable over SSH'
                return "git+ssh://git@github.com/$Repo.git@$ref"
            }
            if ((Has gh) -and (Test-Native { gh auth status })) {
                # Lend the GitHub CLI's sign-in to git for this install only (your git config is not changed).
                $gh = (Get-Command gh).Source -replace '\\', '/'
                $env:GIT_CONFIG_COUNT = '1'
                $env:GIT_CONFIG_KEY_0 = 'credential.https://github.com.helper'
                $env:GIT_CONFIG_VALUE_0 = "!`"$gh`" auth git-credential"
                if (Test-Native { git ls-remote "https://github.com/$Repo.git" }) {
                    Ok 'GitHub reachable with your GitHub CLI sign-in'
                    return "git+https://github.com/$Repo.git@$ref"
                }
                Remove-Item Env:GIT_CONFIG_COUNT, Env:GIT_CONFIG_KEY_0, Env:GIT_CONFIG_VALUE_0
            }
        }

        # No git (or no access through it): a public repository can still be installed from its archive.
        $archive = "https://github.com/$Repo/archive/$ref.zip"
        try {
            Invoke-WebRequest $archive -Method Head -UseBasicParsing | Out-Null
            Ok "downloading the $ref archive"
            return $archive
        } catch { }

        Die ("Can't reach https://github.com/$Repo.`n" +
             "  The repository is private: you need access to it and a signed-in GitHub, for example:`n" +
             "    winget install GitHub.cli   then   gh auth login`n" +
             "  then run this installer again.")
    }

    # Windows can't replace files that are in use (running as admin doesn't help), and trying leaves
    # the install half done. So look first, and say what to close.
    function Assert-NotRunning([string]$Uv) {
        $toolDir = Join-Path (& $Uv tool dir).Trim() $Package
        $legacyDir = Join-Path (& $Uv tool dir).Trim() $LegacyPackage
        $exe = Join-Path (& $Uv tool dir --bin).Trim() 'mishmish.exe'
        $running = @(Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | Where-Object {
            $_.ExecutablePath -and ($_.ExecutablePath -eq $exe -or
                $_.ExecutablePath.StartsWith("$toolDir\", [StringComparison]::OrdinalIgnoreCase) -or
                $_.ExecutablePath.StartsWith("$legacyDir\", [StringComparison]::OrdinalIgnoreCase))
        })
        if (-not $running) { return }

        Warn 'mishmish is still running, so its files are locked:'
        foreach ($process in $running) { Say "      PID $($process.ProcessId)  $($process.CommandLine)" }
        Say
        Say '  Close every mishmish window (chat, init, dashboard) and stop background ones (serve),'
        Say '  then run this installer again. To stop them all at once:'
        Say "      $(($running | ForEach-Object { "taskkill /T /F /PID $($_.ProcessId)" }) -join '; ')"
        Die 'Close the running mishmish first. Nothing was changed.'
    }

    function Install-Mishmish([string]$Uv, [string]$Spec) {
        Assert-NotRunning $Uv
        # An install from before the rename owns the same commands: take it out first (your mishmishes are not touched).
        if (@(& $Uv tool list 2>$null) -match "^$LegacyPackage ") {
            Step "Moving over from the old install name ($LegacyPackage)…"
            if (-not (Test-Native { & $Uv tool uninstall $LegacyPackage })) {
                Warn "couldn't remove the old $LegacyPackage tool; run: uv tool uninstall $LegacyPackage"
            }
        }
        Step 'Installing mishmish…'
        & $Uv tool install --reinstall --quiet --python $PythonRequest $Spec | Out-Host
        if ($LASTEXITCODE -ne 0) { Die 'Installation failed (see the messages above).' }
        $bin = (& $Uv tool dir --bin).Trim()
        $exe = Join-Path $bin 'mishmish.exe'
        if (-not (Test-Path $exe)) { Die "mishmish was installed but $exe is missing." }
        if (-not (Test-Native { & $exe --help })) { Die "mishmish was installed but doesn't start. Try: & '$exe' --help" }
        Ok "mishmish installed in $bin"
        return $bin
    }

    function Ensure-Path([string]$Uv, [string]$Bin) {
        # Saves it for new windows (your user PATH), and adds it to this window right away.
        if (-not $env:MISHMISH_NO_MODIFY_PATH) { Test-Native { & $Uv tool update-shell } | Out-Null }
        $paths = $env:Path -split ';'
        if ($paths -notcontains $Bin) { $env:Path = "$Bin;$env:Path" }
        $found = (Get-Command mishmish -ErrorAction SilentlyContinue | Select-Object -First 1).Source
        if ($found -and ($found -ne (Join-Path $Bin 'mishmish.exe'))) {
            Warn "another mishmish comes first on your PATH: $found"
            Warn 'remove it (or deactivate its virtual environment) so the new one is used'
        }
    }

    # Ask where the first mishmish should live, then hand over to `mishmish init`
    # (which asks the rest: git, which brain, sign-in, and wakes the mishmish up).
    function Plant-FirstMishmish([string]$Bin) {
        if ($env:MISHMISH_NO_INIT -or -not [Environment]::UserInteractive) { return '' }
        try { if ([Console]::IsInputRedirected) { return '' } } catch { }
        $exe = Join-Path $Bin 'mishmish.exe'
        $here = (Get-Location).Path
        $isHome = ($here -eq $HOME) -or ($here -eq $env:SystemRoot) -or ($here -like "$env:SystemRoot\*")

        Say
        if ($isHome) {
            Say '  A mishmish lives inside a project folder (it creates a .mishmish folder there).'
            $target = Read-Host '  Which project should it live in? (folder path, Enter to skip)'
        } else {
            $answer = Read-Host "  Plant your first mishmish in $here? [Y/n, or type another folder]"
            if ($answer -match '^(|y|yes)$') { $target = $here }
            elseif ($answer -match '^(n|no)$') { $target = '' }
            else { $target = $answer }
        }
        if (-not $target) { return '' }
        $target = $target.Trim('"').Trim()
        if ($target.StartsWith('~')) { $target = $HOME + $target.Substring(1) }
        if (-not (Test-Path $target -PathType Container)) {
            $create = Read-Host "  $target doesn't exist. Create it? [Y/n]"
            if ($create -match '^(n|no)$') { return '' }
            New-Item -ItemType Directory -Path $target -Force | Out-Null
        }

        Say
        Push-Location $target
        try {
            if (Test-Path (Join-Path $target '.mishmish')) {
                Ok "a mishmish already lives in $target, waking it up"
                & $exe chat
            } else {
                & $exe init
                if ($LASTEXITCODE -ne 0) { return "unfinished:$target" }
            }
        } finally { Pop-Location }
        return 'planted'
    }

    try {
        Say
        Write-Host '👾 Planting mishmish…'
        $uv = Ensure-Uv
        # Work from the home folder: git would otherwise obey the current folder's .git/config.
        # (A relative MISHMISH_SOURCE is your own choice, so stay put for that.)
        $startDir = (Get-Location).Path
        if (-not $env:MISHMISH_SOURCE) { Set-Location $HOME }
        $spec = Resolve-Source
        $bin = Install-Mishmish $uv $spec
        Ensure-Path $uv $bin
        Set-Location $startDir

        Say
        Write-Host '     ✿' -ForegroundColor Green
        Write-Host '  ❀  │  ✾   ' -ForegroundColor Green -NoNewline; Write-Host 'mishmish is installed'
        Write-Host '   ╲ │ ╱' -ForegroundColor Green
        Write-Host '  ◥◣╲│╱◢◤' -ForegroundColor Green

        # Something to double-click, so nobody needs this window again. A computer with no Desktop just goes without.
        # Optional, so it must never stop the install: in Windows PowerShell 5.1 a single stderr line from a
        # redirected program becomes an exception under 'Stop'.
        $previous = $ErrorActionPreference
        $ErrorActionPreference = 'Continue'
        try { $made = & (Join-Path $bin 'mishmish.exe') launcher 2>&1 | Out-String; $madeOk = ($LASTEXITCODE -eq 0) }
        catch { $made = $_.Exception.Message; $madeOk = $false }
        finally { $ErrorActionPreference = $previous }
        if ($madeOk) { Say '  No terminal needed from here: double-click Mishmish on your Desktop.'; Say }
        else {
            $why = ($made -split "`r?`n" | Where-Object { $_.Trim() } | Select-Object -Last 1)
            Warn "no Desktop shortcut this time$(if ($why) { ": $($why.Trim())" }). Make one later with: mishmish launcher"
            Say
        }

        $planted = Plant-FirstMishmish $bin

        Say
        if ($planted -eq 'planted') { Say '  Next time:  cd your-project; mishmish chat' }
        elseif ($planted -like 'unfinished:*') {
            Say "  Almost there:  cd `"$($planted.Substring(11))`"; mishmish auth   # give your mishmish a brain, then: mishmish chat"
        }
        else { Say '  Next:  cd your-project; mishmish init   # pick a brain and meet your mishmish' }
        Write-Host "  Get new versions: mishmish update · Uninstall: uv tool uninstall $Package" -ForegroundColor DarkGray
        Say
    } catch {
        if ($_.Exception.Message -ne 'mishmish installation stopped') { Write-Host "✗ $($_.Exception.Message)" -ForegroundColor Red }
    }
}
