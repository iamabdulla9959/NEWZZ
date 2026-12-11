param(
    [string]$ProjectName = "newzz",
    [switch]$BuildApk
)

$ErrorActionPreference = "Stop"
$RepoRoot = Resolve-Path (Join-Path $PSScriptRoot "..")
Set-Location $RepoRoot

if (-not (Get-Command railway -ErrorAction SilentlyContinue)) {
    throw "Railway CLI is not installed. Run: npm install -g @railway/cli"
}

Write-Host "Checking Railway authentication..."
railway whoami | Out-Host
if ($LASTEXITCODE -ne 0) {
    throw "Not logged in to Railway. Run: railway login"
}

# Link existing Railway project or initialize a new one
$statusCheck = railway status 2>&1
if ($LASTEXITCODE -ne 0) {
    Write-Host "Initializing Railway project '$ProjectName'..."
    railway init --name $ProjectName
    if ($LASTEXITCODE -ne 0) { throw "Failed to initialize Railway project." }
}

# Read local .env cleanly without echoing secret values
$envMap = @{}
$dotEnv = Join-Path $RepoRoot ".env"
if (Test-Path $dotEnv) {
    Get-Content $dotEnv | ForEach-Object {
        $line = $_.Trim()
        if ($line -and -not $line.StartsWith("#") -and $line.Contains("=")) {
            $idx = $line.IndexOf("=")
            $k = $line.Substring(0, $idx).Trim()
            $v = $line.Substring($idx + 1).Trim().Trim('"').Trim("'")
            if ($v) { $envMap[$k] = $v }
        }
    }
}

$statusJson = railway status --json | ConvertFrom-Json
$existingServices = @()
if ($statusJson.services -and $statusJson.services.edges) {
    $existingServices = $statusJson.services.edges | ForEach-Object { $_.node.name }
}

if (-not ($existingServices -contains "Postgres")) {
    Write-Host "Provisioning Railway PostgreSQL database..."
    railway add --database postgres --json | Out-Null
}
if (-not ($existingServices -contains "newzz-api")) {
    Write-Host "Creating service 'newzz-api'..."
    railway add --service newzz-api --json | Out-Null
}
if (-not ($existingServices -contains "newzz-worker")) {
    Write-Host "Creating service 'newzz-worker'..."
    railway add --service newzz-worker --json | Out-Null
}

# Generate domain for API first so CORS_ORIGINS includes the Railway origin
Write-Host "Ensuring public domain for newzz-api..."
$domainOut = railway domain --service newzz-api --json 2>&1
$apiDomain = $null
try {
    $parsedDomain = $domainOut | ConvertFrom-Json
    if ($parsedDomain.domain) { $apiDomain = $parsedDomain.domain }
    elseif ($parsedDomain.domains -and $parsedDomain.domains.Count -gt 0) { $apiDomain = $parsedDomain.domains[0].domain }
} catch {}

$corsOrigins = "https://newszzzz.netlify.app"
if ($apiDomain) {
    $corsOrigins = "$corsOrigins,https://$apiDomain"
}

# Generate strong 48-char ADMIN_API_KEY if missing or default
$adminKey = $envMap["ADMIN_API_KEY"]
if (-not $adminKey -or $adminKey -eq "change-me-local-only" -or $adminKey.Length -lt 32) {
    $bytes = New-Object byte[] 32
    [System.Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
    $adminKey = [System.Convert]::ToBase64String($bytes) -replace '[^a-zA-Z0-9]', ''
}

$optionalKeys = @(
    "GEMINI_API_KEY", "GROQ_API_KEY", "OPENROUTER_API_KEY", "LLM_API_KEY",
    "LLM_BASE_URL", "LLM_MODEL", "GROQ_MODEL", "BHASHINI_USER_ID",
    "BHASHINI_API_KEY", "NEWSDATA_API_KEY", "CURRENTS_API_KEY", "LOCATIONIQ_API_KEY"
)

function Set-RailwayVarSafe([string]$ServiceName, [string]$Key, [string]$Value) {
    $Value | railway variable set $Key --service $ServiceName --stdin --skip-deploys | Out-Null
}

Write-Host "Configuring environment variables on newzz-api and newzz-worker..."
foreach ($svc in @("newzz-api", "newzz-worker")) {
    Set-RailwayVarSafe $svc "APP_ENV" "production"
    Set-RailwayVarSafe $svc "DATABASE_URL" '${{Postgres.DATABASE_URL}}'
    Set-RailwayVarSafe $svc "ADMIN_API_KEY" $adminKey
    if ($svc -eq "newzz-api") {
        Set-RailwayVarSafe $svc "CORS_ORIGINS" $corsOrigins
        Set-RailwayVarSafe $svc "RAILWAY_DOCKERFILE_PATH" "Dockerfile"
    } else {
        Set-RailwayVarSafe $svc "RAILWAY_DOCKERFILE_PATH" "Dockerfile.worker"
    }
    foreach ($k in $optionalKeys) {
        if ($envMap.ContainsKey($k)) {
            Set-RailwayVarSafe $svc $k $envMap[$k]
        }
    }
}

Write-Host "Deploying newzz-api and newzz-worker..."
railway up --service newzz-api --detach
if ($LASTEXITCODE -ne 0) { throw "newzz-api deploy failed." }
railway up --service newzz-worker --detach
if ($LASTEXITCODE -ne 0) { throw "newzz-worker deploy failed." }

if ($apiDomain) {
    $apiUrl = "https://$apiDomain"
    Write-Host "Deployed NEWZZ API target: $apiUrl"
    if ($BuildApk) {
        $env:JAVA_HOME = "C:\Program Files\Android\Android Studio\jbr"
        Push-Location (Join-Path $RepoRoot "apps\mobile_app")
        try {
            flutter build apk --release --dart-define="NEWZZ_API_BASE_URL=$apiUrl"
        } finally {
            Pop-Location
        }
    }
}
