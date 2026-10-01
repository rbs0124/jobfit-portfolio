<#
.SYNOPSIS
  JobFit - 새 Windows 데스크탑 초기 세팅 자동화 스크립트.

.DESCRIPTION
  docs/SETUP.md 의 "1. 외부 의존성 설치" ~ "3. 데이터 준비"(Kaggle 파일 확인)까지를 자동화한다.
  Phase 1~4 파이프라인 실행과 API 서버 기동(docs/SETUP.md 4~5절)은 의도적으로 여기 포함하지 않는다.
    - Kaggle 데이터 파일과 GEMINI_API_KEY는 사람이 직접 준비해야 하는 항목이라
      이게 안 끝난 상태로 Phase 1을 돌리면 실패하거나 의미 없는 산출물이 나온다.
    - Phase 4 실제 학습은 CPU 기준 2~6시간 걸려서 무인 자동 실행 대상이 아니다.
  스크립트 마지막에 "다음 단계" 안내를 출력하고 끝난다.

  자동화 범위:
    1. winget으로 Git / Python 3.11 / Docker Desktop / Node.js LTS 설치 확인 및 설치
    2. 저장소 clone + phase/v0.1-prealpha-defects 브랜치 체크아웃 (이미 있으면 스킵)
    3. Python venv 생성 + requirements.txt 설치 (torch_geometric 실패 시 fallback)
    4. .env 파일 생성 (docker-compose 자격증명에 맞춤 + SECRET_KEY 자동 생성)
    5. docker compose로 Neo4j(+GDS 플러그인) / PostgreSQL 기동 + healthy 대기
    6. SBERT 모델(all-MiniLM-L6-v2) 사전 다운로드
    7. (선택) 프론트엔드 npm install
    8. Kaggle 원본 데이터(data/raw/job_descriptions.csv) 존재 여부 확인

  자동화 불가 (사람이 직접 해야 함):
    - Kaggle 로그인 후 job_descriptions.csv 다운로드 (로그인 필요 — 자격증명 자동 입력 금지)
    - .env 의 GEMINI_API_KEY 입력 (개인 API 키라 자동 발급 불가)
    - Docker Desktop 최초 설치 시 요구되는 WSL2 활성화/재부팅

.PARAMETER ProjectDir
  프로젝트를 clone/사용할 디렉터리. 기본값: 현재 위치의 .\jobfit
  이미 이 디렉터리 안에서 실행 중이면(run_phase1.py가 현재 폴더에 있으면) 그대로 사용.

.PARAMETER SkipFrontend
  프론트엔드 npm install 스킵.

.PARAMETER SkipDocker
  Docker/Neo4j/PostgreSQL 기동 스킵 (이미 다른 방식으로 떠 있는 경우).

.EXAMPLE
  .\setup_windows.ps1
.EXAMPLE
  .\setup_windows.ps1 -SkipFrontend
#>

param(
    [string]$ProjectDir = ".\jobfit",
    [switch]$SkipFrontend,
    [switch]$SkipDocker
)

$ErrorActionPreference = "Stop"
$RepoUrl = "https://github.com/rbs0124/jobfit.git"
$Branch  = "phase/v0.1-prealpha-defects"

function Write-Step($msg) { Write-Host "`n=== $msg ===" -ForegroundColor Cyan }
function Write-Ok($msg)   { Write-Host "[OK]   $msg" -ForegroundColor Green }
function Write-Warn($msg) { Write-Host "[WARN] $msg" -ForegroundColor Yellow }
function Write-Fail($msg) { Write-Host "[FAIL] $msg" -ForegroundColor Red }
function Test-Cmd($name)  { return [bool](Get-Command $name -ErrorAction SilentlyContinue) }

# ── 0. winget 확인 ──────────────────────────────────────────────────────────
Write-Step "0. 사전 확인"
if (-not (Test-Cmd "winget")) {
    Write-Fail "winget이 없습니다. Windows 10 21H2+/Windows 11 필요. Microsoft Store에서 'App Installer' 설치 후 재실행하세요."
    exit 1
}
Write-Ok "winget 확인됨"

# ── 1. 외부 의존성 설치 ──────────────────────────────────────────────────────
Write-Step "1. Git / Python / Docker Desktop / Node.js 확인 및 설치"

function Install-IfMissing($cmdName, $wingetId, $displayName) {
    if (Test-Cmd $cmdName) {
        Write-Ok "$displayName 이미 설치됨"
        return
    }
    Write-Warn "$displayName 없음 -> winget으로 설치 시도 ($wingetId)"
    winget install --id $wingetId -e --source winget --accept-package-agreements --accept-source-agreements
    if (Test-Cmd $cmdName) {
        Write-Ok "$displayName 설치 완료"
    } else {
        Write-Warn "$displayName 설치는 실행됐지만 PATH에서 아직 안 보입니다. 터미널을 새로 열고 스크립트를 다시 실행하세요."
    }
}

Install-IfMissing "git"    "Git.Git"             "Git"
Install-IfMissing "python" "Python.Python.3.11"  "Python 3.11"
Install-IfMissing "node"   "OpenJS.NodeJS.LTS"   "Node.js LTS"
Install-IfMissing "docker" "Docker.DockerDesktop" "Docker Desktop"

if (Test-Cmd "python") {
    $pyVersionStr = (python --version) 2>&1
    Write-Host "Python 버전: $pyVersionStr"
    if ($pyVersionStr -match "Python (\d+)\.(\d+)") {
        $maj = [int]$matches[1]; $min = [int]$matches[2]
        if ($maj -lt 3 -or ($maj -eq 3 -and $min -lt 10)) {
            Write-Fail "Python 3.10 이상 필요 (torch_geometric 호환). 현재: $pyVersionStr"
            exit 1
        }
    }
}

# ── 2. 저장소 clone + 브랜치 체크아웃 ────────────────────────────────────────
Write-Step "2. 저장소 준비"
if (Test-Path ".\run_phase1.py") {
    Write-Ok "현재 폴더가 이미 프로젝트 루트로 보임 -> clone 스킵"
} elseif (Test-Path (Join-Path $ProjectDir "run_phase1.py")) {
    Write-Ok "이미 clone된 프로젝트 감지: $ProjectDir"
    Set-Location $ProjectDir
} else {
    if (-not (Test-Path $ProjectDir)) {
        git clone $RepoUrl $ProjectDir
    }
    Set-Location $ProjectDir
    git fetch origin
    git checkout $Branch
    Write-Ok "clone + $Branch 체크아웃 완료"
}

# ── 3. Python venv + 패키지 설치 ─────────────────────────────────────────────
Write-Step "3. Python 가상환경 + 패키지 설치"
if (-not (Test-Path ".venv")) {
    python -m venv .venv
    Write-Ok ".venv 생성"
} else {
    Write-Ok ".venv 이미 존재"
}

# 반드시 dot-source 해야 현재 세션에 PATH/venv가 반영됨 (& 로 호출하면 하위 스코프에서 사라짐)
. ".\.venv\Scripts\Activate.ps1"
python -m pip install --upgrade pip | Out-Null

pip install -r requirements.txt
if ($LASTEXITCODE -ne 0) {
    Write-Warn "requirements.txt 설치 실패 (torch_geometric 관련 가능성 높음) -> fallback 시도"
    pip install torch==2.1.0
    pip install torch_geometric
    pip install pyg_lib torch_scatter torch_sparse -f https://data.pyg.org/whl/torch-2.1.0+cpu.html
    pip install -r requirements.txt
    if ($LASTEXITCODE -ne 0) {
        Write-Fail "패키지 설치가 계속 실패합니다. docs/SETUP.md 1-3절의 torch_geometric 안내를 참고해 수동으로 해결하세요."
        exit 1
    }
}
Write-Ok "패키지 설치 완료"

# ── 4. .env 생성 ─────────────────────────────────────────────────────────────
Write-Step "4. .env 파일 생성"
if (Test-Path ".env") {
    Write-Ok ".env 이미 존재 -> 건드리지 않음"
} else {
    Copy-Item ".env.example" ".env"

    $bytes = New-Object byte[] 32
    [System.Security.Cryptography.RandomNumberGenerator]::Fill($bytes)
    $secretKey = -join ($bytes | ForEach-Object { $_.ToString("x2") })

    (Get-Content ".env") `
        -replace "^NEO4J_URI=.*",      "NEO4J_URI=bolt://127.0.0.1:7687" `
        -replace "^NEO4J_PASSWORD=.*", "NEO4J_PASSWORD=jobfit_password" `
        -replace "^SECRET_KEY=.*",     "SECRET_KEY=$secretKey" `
        | Set-Content ".env"

    Write-Ok ".env 생성 완료 (Neo4j/Postgres 자격증명은 docker-compose.yml과 일치, SECRET_KEY 자동 생성됨)"
    Write-Warn ".env 의 GEMINI_API_KEY는 직접 채워야 합니다 -> https://aistudio.google.com/apikey"
}

# ── 5. Docker Compose (Neo4j + PostgreSQL) ──────────────────────────────────
if (-not $SkipDocker) {
    Write-Step "5. Docker (Neo4j + PostgreSQL) 기동"
    $dockerReady = $false
    docker info *> $null
    if ($LASTEXITCODE -eq 0) { $dockerReady = $true }

    if (-not $dockerReady) {
        Write-Warn "Docker 엔진이 꺼져 있음 -> Docker Desktop 실행 시도"
        $dockerExe = "C:\Program Files\Docker\Docker\Docker Desktop.exe"
        if (Test-Path $dockerExe) { Start-Process $dockerExe }
        Write-Host "Docker 엔진 기동 대기 중 (최대 2분)..."
        $tries = 0
        while ($tries -lt 24) {
            Start-Sleep -Seconds 5
            docker info *> $null
            if ($LASTEXITCODE -eq 0) { $dockerReady = $true; break }
            $tries++
        }
    }

    if ($dockerReady) {
        docker compose up -d
        Write-Host "Neo4j / PostgreSQL healthy 대기 중 (최초 실행은 GDS 플러그인 다운로드 때문에 더 걸릴 수 있음, 최대 3분)..."
        $tries = 0
        $neo4jStatus = ""; $pgStatus = ""
        do {
            Start-Sleep -Seconds 5
            $neo4jStatus = (docker inspect --format "{{.State.Health.Status}}" jobfit-neo4j 2>$null)
            $pgStatus    = (docker inspect --format "{{.State.Health.Status}}" jobfit-postgres 2>$null)
            $tries++
        } while (($neo4jStatus -ne "healthy" -or $pgStatus -ne "healthy") -and $tries -lt 36)

        if ($neo4jStatus -eq "healthy" -and $pgStatus -eq "healthy") {
            Write-Ok "Neo4j(bolt://127.0.0.1:7687) + PostgreSQL(localhost:5432) 정상 기동"
        } else {
            Write-Warn "아직 healthy 상태가 아닙니다 (Neo4j=$neo4jStatus, Postgres=$pgStatus)."
            Write-Warn "'docker ps' 와 'docker logs jobfit-neo4j' 로 직접 상태 확인 필요할 수 있음 (계속 진행함)."
        }
    } else {
        Write-Fail "Docker 엔진을 못 띄웠습니다. Docker Desktop을 수동 실행한 뒤 'docker compose up -d'를 직접 실행하세요."
    }
} else {
    Write-Warn "5. Docker 기동 스킵됨 (-SkipDocker)"
}

# ── 6. SBERT 모델 사전 다운로드 ──────────────────────────────────────────────
Write-Step "6. SBERT 모델(all-MiniLM-L6-v2) 캐시 다운로드"
python -c "from sentence_transformers import SentenceTransformer; SentenceTransformer('all-MiniLM-L6-v2')"
if ($LASTEXITCODE -eq 0) { Write-Ok "SBERT 모델 캐시 완료" } else { Write-Warn "SBERT 다운로드 실패 - 인터넷 연결 확인 필요 (Phase 1 실행 시 자동 재시도됨)" }

# ── 7. 프론트엔드 npm install ────────────────────────────────────────────────
if (-not $SkipFrontend) {
    Write-Step "7. 프론트엔드 의존성 설치"
    if (Test-Path "frontend\package.json") {
        Push-Location "frontend"
        npm install
        Pop-Location
        if ($LASTEXITCODE -eq 0) { Write-Ok "프론트엔드 npm install 완료" } else { Write-Warn "npm install 실패 - Node.js 설치 상태 확인 필요" }
    } else {
        Write-Warn "frontend/package.json 없음 - 스킵"
    }
} else {
    Write-Warn "7. 프론트엔드 설치 스킵됨 (-SkipFrontend)"
}

# ── 8. Kaggle 원본 데이터 확인 ────────────────────────────────────────────────
Write-Step "8. Kaggle 원본 데이터 확인"
New-Item -ItemType Directory -Force -Path "data\raw" | Out-Null
$rawCsv = "data\raw\job_descriptions.csv"
if (Test-Path $rawCsv) {
    Write-Ok "$rawCsv 존재함"
} else {
    Write-Warn "$rawCsv 없음. Kaggle 로그인이 필요해 자동 다운로드는 하지 않습니다. 아래에서 직접 받으세요:"
    Write-Host "  https://www.kaggle.com/datasets/ravindrasinghrana/job-description-dataset"
    Write-Host "  다운받은 zip을 풀어서 'data\raw\job_descriptions.csv' 로 저장"
}

# ── 마무리 ───────────────────────────────────────────────────────────────────
Write-Step "세팅 완료 -> 다음 단계 (사람이 직접 실행)"
Write-Host @"
아래는 이 스크립트가 자동 실행하지 않는 파이프라인 단계입니다.
.env 의 GEMINI_API_KEY 입력 + data\raw\job_descriptions.csv 준비가 끝났으면 순서대로 실행하세요:

  1) python run_phase1.py
  2) python run_phase2.py --reset
  3) python run_phase3.py
  4) python run_phase4_mock.py            (빠른 동작 확인용)
     또는 python run_phase4.py --epochs 100   (실제 학습 - CPU 기준 2~6시간)
  5) uvicorn src.api.main:app --host 127.0.0.1 --port 8001

각 단계 산출물/소요시간/트러블슈팅은 docs\SETUP.md 4~8절 참고.
"@
