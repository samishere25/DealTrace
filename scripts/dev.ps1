<#
.SYNOPSIS
  DealTrace developer commands for Windows (Windows PowerShell 5.1 or PowerShell 7). Same commands as the Makefile.

.DESCRIPTION
  Run from anywhere:  .\scripts\dev.ps1 <command> [arguments]

    up            Build and start every service, wait until healthy (checks Docker Desktop and backend/.env first)
    down          Stop every service (data volumes are kept)
    logs [svc]    Follow logs, e.g. .\scripts\dev.ps1 logs api
    ps            Service status
    migrate       alembic upgrade head as dealtrace_owner
    seed          Tenant, demo users, hero deal DT-10482 and 2,000 synthetic deals through the ingestion API
    llm-check     Groq keys, model and answer cache (one tiny request; pass --no-chat to skip it). Never prints a key
    test          Backend ruff, mypy and pytest in a Linux container, then frontend typecheck, lint, tests and build
                  (.\scripts\dev.ps1 test backend   or   .\scripts\dev.ps1 test frontend)
    demo-warm     Ask every demo question and the replay drafting once (LLM_CACHE_MODE=readwrite, spaced for Groq's
                  limits), then ask them again in read mode: every answer must come from the cache
    replay-demo   Offline RegWatch scenarios (REGWATCH_MODE=replay, LLM_CACHE_MODE=read)
    tamper-demo   Change one hero-deal event, show the broken hash chain, restore it
    tamper-pack   Put a changed copy of DT-10482's latest evidence pack on top of the locked original (Verify: Mismatch)
    restore-pack  Remove the changed copy again (Verify: Verified)
    web           Frontend dev server (proxies /api to the API port from the root .env)
    web-lan       Same, also reachable from a phone on the same Wi-Fi (for the customer QR page)
    secrets       Create backend/.env with generated values (never the Groq or Open States keys)

  Secrets live in backend/.env, which this script never reads. The optional root .env (see .env.example) sets the
  compose project name and host ports.
#>
param(
    [Parameter(Position = 0)] [string] $Command = 'help',
    [Parameter(Position = 1, ValueFromRemainingArguments = $true)] [string[]] $Rest = @()
)

$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

function Get-ComposeSetting([string] $Name, [string] $Default) {
    # The root .env holds only the project name and ports (no secrets), so it is safe to read here.
    $file = Join-Path $Root '.env'
    if (Test-Path $file) {
        foreach ($line in Get-Content $file) {
            if ($line -match "^\s*$Name\s*=\s*(\S+)\s*$") { return $Matches[1] }
        }
    }
    return $Default
}

function Invoke-Checked([string] $Exe, [string[]] $ArgList) {
    # Docker and npm write progress to stderr. Windows PowerShell 5.1 would turn that into errors when the caller
    # redirects it, so success is judged by the exit code alone.
    $ErrorActionPreference = 'Continue'
    & $Exe @ArgList
    if ($LASTEXITCODE -ne 0) { throw "$Exe $($ArgList -join ' ') failed (exit code $LASTEXITCODE)" }
}

function Invoke-Compose([string[]] $ArgList) { Invoke-Checked 'docker' (@('compose') + $ArgList) }

function Assert-Env {
    if (-not (Test-Path (Join-Path $Root 'backend\.env'))) {
        throw "backend/.env is missing. Run '.\scripts\dev.ps1 secrets', then add GROQ_API_KEY to it yourself."
    }
}

function Assert-Docker {
    # Windows PowerShell 5.1 turns a native command's stderr into an error under 'Stop', so relax it for this probe.
    $ErrorActionPreference = 'Continue'
    docker info --format '{{.ServerVersion}}' *> $null
    if ($LASTEXITCODE -ne 0) { throw 'Docker Desktop is not running. Start it, wait until it says "Engine running", then retry.' }
}

function Invoke-BackendTests {
    Assert-Docker
    # Linux, like the images and CI: psycopg's async driver cannot use Windows' default event loop. The backend image
    # brings the same Python and uv as production (build it with 'up'); the dev virtualenv and uv's cache live in named
    # volumes, and Testcontainers reaches its containers through host.docker.internal.
    $ErrorActionPreference = 'Continue'  # judged by the exit code (see Invoke-Checked)
    docker image inspect dealtrace-backend:local *> $null
    if ($LASTEXITCODE -ne 0) { throw "The backend image is missing. Run '.\scripts\dev.ps1 up' first." }
    $script = "uv sync --frozen && uv run ruff check . && uv run ruff format --check . && uv run mypy && uv run pytest -m 'not live' -q"
    Invoke-Checked 'docker' @(
        'run', '--rm', '--user', 'root', '--entrypoint', 'sh',
        '-v', "${Root}:/repo", '-w', '/repo/backend',
        '-v', '/var/run/docker.sock:/var/run/docker.sock',
        '-v', 'dealtrace-test-venv:/venv', '-v', 'dealtrace-uv-cache:/root/.cache/uv',
        '-e', 'UV_PROJECT_ENVIRONMENT=/venv', '-e', 'UV_LINK_MODE=copy', '-e', 'UV_PYTHON_DOWNLOADS=never',
        '-e', 'TESTCONTAINERS_HOST_OVERRIDE=host.docker.internal',
        'dealtrace-backend:local', '-c', $script
    )
}

function Invoke-FrontendTests {
    Push-Location (Join-Path $Root 'frontend')
    try {
        if (-not (Test-Path 'node_modules')) { Invoke-Checked 'npm' @('ci') }
        foreach ($step in @('typecheck', 'lint', 'test', 'build')) { Invoke-Checked 'npm' @('run', $step) }
    } finally { Pop-Location }
}

switch ($Command) {
    'up' {
        Assert-Env; Assert-Docker
        Invoke-Compose @('up', '-d', '--build', '--wait', '--wait-timeout', '300')
    }
    'down' { Invoke-Compose @('down') }
    'logs' { Invoke-Compose (@('logs', '-f', '--tail=200') + $Rest) }
    'ps' { Invoke-Compose @('ps', '-a') }
    'migrate' { Assert-Env; Invoke-Compose @('run', '--rm', 'migrate') }
    'seed' { Assert-Env; Invoke-Compose @('exec', '-T', 'api', 'dealtrace', 'seed') }
    'llm-check' {
        $opts = if ($Rest.Count) { $Rest } else { @('--chat') }
        Invoke-Compose (@('exec', '-T', 'api', 'dealtrace', 'llm', 'check') + $opts)
    }
    'test' {
        $which = if ($Rest.Count) { $Rest[0] } else { 'all' }
        if ($which -in @('all', 'backend')) { Invoke-BackendTests }
        if ($which -in @('all', 'frontend')) { Invoke-FrontendTests }
    }
    'demo-warm' {
        Write-Host '1/3 assistant questions (readwrite: Groq only on a cache miss)'
        Invoke-Compose (@('exec', '-T', '-e', 'LLM_CACHE_MODE=readwrite', 'api', 'dealtrace', 'demo', 'warm', '--mode', 'readwrite') + $Rest)
        Write-Host '2/3 replay drafting (readwrite)'
        Invoke-Compose @('exec', '-T', '-e', 'REGWATCH_MODE=replay', '-e', 'LLM_CACHE_MODE=readwrite', 'api', 'dealtrace', 'demo', 'replay')
        Write-Host '3/3 read mode: every answer from the cache, no Groq client at all'
        Invoke-Compose @('exec', '-T', '-e', 'LLM_CACHE_MODE=read', 'api', 'dealtrace', 'demo', 'warm', '--mode', 'read')
    }
    'replay-demo' {
        Invoke-Compose @('exec', '-T', '-e', 'REGWATCH_MODE=replay', '-e', 'LLM_CACHE_MODE=read', 'api', 'dealtrace', 'demo', 'replay')
    }
    'tamper-demo' { Invoke-Compose @('exec', '-T', 'api', 'dealtrace', 'demo', 'tamper') }
    'tamper-pack' { Invoke-Compose (@('exec', '-T', 'api', 'dealtrace', 'demo', 'tamper-pack') + $Rest) }
    'restore-pack' { Invoke-Compose (@('exec', '-T', 'api', 'dealtrace', 'demo', 'tamper-pack', '--restore') + $Rest) }
    { $_ -in @('web', 'web-lan') } {
        $env:DEALTRACE_API_URL = "http://localhost:$(Get-ComposeSetting 'API_PORT' '8000')"
        $port = Get-ComposeSetting 'WEB_PORT' '5173'
        # web-lan also listens on this computer's network address, so a phone on the same Wi-Fi can open the customer
        # QR page (set PUBLIC_BASE_URL in backend/.env to http://<LAN IP>:<port>). Windows may ask to allow Node.js.
        $hostArgs = if ($Command -eq 'web-lan') { @('--host', '0.0.0.0') } else { @() }
        Push-Location (Join-Path $Root 'frontend')
        try {
            if (-not (Test-Path 'node_modules')) { Invoke-Checked 'npm' @('ci') }
            Invoke-Checked 'npm' (@('run', 'dev', '--', '--port', $port, '--strictPort') + $hostArgs)
        } finally { Pop-Location }
    }
    'secrets' { Invoke-Checked 'python' @('backend/scripts/make_secrets.py') }
    default { Get-Help $PSCommandPath -Detailed | Out-Host }
}
