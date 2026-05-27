<#
.SYNOPSIS
  Neo4j 데이터베이스 dump → 로컬 백업 + 7일 회전.

.DESCRIPTION
  Phase 1~3 재실행은 3시간+ 걸려서 DB 손상 시 복구 비용 큼.
  이 스크립트는:
    1. neo4j-admin database dump neo4j → data/backups/neo4j_YYYYMMDD.dump
    2. 8일 이상 된 dump 삭제 (7일 회전)
  cron 또는 Windows 작업 스케줄러로 매일 1회 실행 권장.

  복원:
    neo4j-admin database load --from-path=data/backups/ --overwrite-destination=true neo4j

.PARAMETER Neo4jHome
  Neo4j 설치 경로. 기본은 Neo4j Desktop 2의 dbms 경로.

.PARAMETER OutDir
  백업 디렉터리 (기본: data/backups)
#>

param(
    [string]$Neo4jHome = "$env:USERPROFILE\.Neo4jDesktop2\Data\dbmss\dbms-b59a8bcf-b019-40f5-b668-c3720533b732",
    [string]$OutDir    = "data/backups",
    [int]$RetentionDays = 7
)

$ErrorActionPreference = "Stop"
$ts   = Get-Date -Format "yyyyMMdd_HHmm"
$root = (Get-Location).Path

# 출력 디렉터리
$outFull = Join-Path $root $OutDir
if (-not (Test-Path $outFull)) {
    New-Item -ItemType Directory -Path $outFull | Out-Null
}

$neoAdmin = Join-Path $Neo4jHome "bin\neo4j-admin.bat"
if (-not (Test-Path $neoAdmin)) {
    Write-Error "neo4j-admin 실행 파일을 찾을 수 없음: $neoAdmin"
    exit 1
}

Write-Host "[$ts] Neo4j dump 시작..."
& $neoAdmin database dump neo4j --to-path=$outFull
if ($LASTEXITCODE -ne 0) {
    Write-Error "dump 실패 (exit=$LASTEXITCODE)"
    exit $LASTEXITCODE
}

# 회전: $RetentionDays 일 이상 된 .dump 삭제
$cutoff = (Get-Date).AddDays(-$RetentionDays)
Get-ChildItem $outFull -Filter "*.dump" |
    Where-Object { $_.LastWriteTime -lt $cutoff } |
    ForEach-Object {
        Write-Host "  회전 삭제: $($_.Name) ($($_.LastWriteTime))"
        Remove-Item $_.FullName -Force
    }

Write-Host "[$ts] 완료 → $outFull"
