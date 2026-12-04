param([string]$ApiBase = 'https://agents-test.haier.net/api/proxy/api/v1')
$ErrorActionPreference = 'Stop'
$runtime = Join-Path ([Environment]::GetFolderPath('UserProfile')) '.cache/codex-runtimes/codex-primary-runtime/dependencies/node/bin/node.exe'
if (-not (Test-Path -LiteralPath $runtime)) { $runtime = (Get-Command node -ErrorAction Stop).Source }
$appKey = Read-Host '海拓应用 AppKey' -AsSecureString
$apiKey = Read-Host '海拓应用 Apikey' -AsSecureString
$access = Read-Host '设置 12 字符以上的网页访问码' -AsSecureString
if ($access.Length -lt 12 -or $appKey.Length -eq 0 -or $apiKey.Length -eq 0) { throw '请完整填写应用凭据与访问码。' }
function Get-Value([Security.SecureString]$secret) {
    $ptr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secret)
    try { [Runtime.InteropServices.Marshal]::PtrToStringBSTR($ptr) }
    finally { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($ptr) }
}
$p = [Diagnostics.ProcessStartInfo]::new()
$p.FileName = $runtime
$p.UseShellExecute = $false
$p.WorkingDirectory = $PSScriptRoot
[void]$p.ArgumentList.Add('server.mjs')
$p.Environment['HIAGENT_API_BASE'] = $ApiBase
$p.Environment['HIAGENT_APP_KEY'] = Get-Value $appKey
$p.Environment['HIAGENT_API_KEY'] = Get-Value $apiKey
$p.Environment['HAITOP_ACCESS_CODE'] = Get-Value $access
$job = [Diagnostics.Process]::Start($p)
$p.Environment.Remove('HIAGENT_API_KEY') | Out-Null
$p.Environment.Remove('HIAGENT_APP_KEY') | Out-Null
$p.Environment.Remove('HAITOP_ACCESS_CODE') | Out-Null
try { $job.WaitForExit() }
finally { if (-not $job.HasExited) { $job.Kill() } }
