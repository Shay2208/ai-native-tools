# run-daily.ps1 — 每日编排：邮件取件 → 自动发布 → 结果推送
# 由 Task Scheduler 调用；日志追加到 service\logs\
# 用法: powershell -ExecutionPolicy Bypass -File service\run-daily.ps1 [-SvcDir <service 目录>]
param([string]$SvcDir = '')
$ErrorActionPreference = 'Continue'
if (-not $SvcDir) { $SvcDir = $PSScriptRoot }
$svc = $SvcDir
$logs = Join-Path $svc 'logs'
New-Item -ItemType Directory -Force $logs | Out-Null
# lark-cli --output 只允许 cwd/TEMP 内的路径：计划任务默认 cwd=System32 会全部失败，必须先切到工作区
Set-Location (Split-Path $svc -Parent)
$log = Join-Path $logs ("daily-{0:yyyyMMdd}.log" -f (Get-Date))
function Log($m) { $line = ("{0:yyyy-MM-dd HH:mm:ss} {1}" -f (Get-Date), $m); $line | Out-File $log -Append -Encoding utf8; Write-Output $line }

Log '=== run-daily start ==='

# 1. 邮件取件（识别平台/下载素材/建队列记录）
Log '[1/3] ingest...'
node (Join-Path $svc 'ingest.mjs') 2>&1 | ForEach-Object { Log "  $_" }

# 2. 自动发布（头条）
Log '[2/3] publish...'
node (Join-Path $svc 'publish-toutiao.mjs') 2>&1 | ForEach-Object { Log "  $_" }

# 3. 结果推送
Log '[3/3] notify...'
node (Join-Path $svc 'notify.mjs') (Join-Path $svc 'tmp\publish-results.json') 2>&1 | ForEach-Object { Log "  $_" }

Log '=== run-daily end ==='
