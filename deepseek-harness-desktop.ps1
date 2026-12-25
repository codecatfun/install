& {
$ErrorActionPreference = 'Stop'
$Directories = @(
  "$env:LOCALAPPDATA\Programs\DeepSeek Harness",
  "$env:ProgramFiles\DeepSeek Harness"
)
$Directories += Get-ItemProperty -Path 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\*',
  'HKLM:\Software\Microsoft\Windows\CurrentVersion\Uninstall\*',
  'HKLM:\Software\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall\*' -ErrorAction SilentlyContinue |
  Where-Object { $_.DisplayName -eq 'DeepSeek Harness' -and $_.InstallLocation } |
  Select-Object -ExpandProperty InstallLocation
$App = $null
foreach ($Directory in $Directories) {
  if (-not $Directory) { continue }
  $Candidate = Join-Path $Directory 'DeepSeek Harness.exe'
  if ((Test-Path -LiteralPath $Candidate -PathType Leaf) -and
      (Test-Path -LiteralPath (Join-Path $Directory 'resources\app.asar') -PathType Leaf)) {
    $App = $Candidate
    break
  }
}
if (-not $App) { throw '未找到 DeepSeek Harness 桌面应用，请先安装：https://www.deepseek.com/en/harness/' }
$Script = Join-Path $PSScriptRoot 'deepseek-harness.cjs'
$OldRunAsNode = $env:ELECTRON_RUN_AS_NODE
try {
  $ApiKey = Get-Variable -Name CodecatSetupKey -ValueOnly -ErrorAction SilentlyContinue
  if ($null -eq $ApiKey) {
    $SecureKey = Read-Host '请输入 Codecat API Key' -AsSecureString
    $ApiKey = (New-Object System.Net.NetworkCredential('', $SecureKey)).Password
  }
  if ($ApiKey -notmatch '^[A-Za-z0-9._-]+\z') { throw 'API Key 为空或包含非法字符。' }
  $OutputEncoding = New-Object System.Text.UTF8Encoding($false)
  $env:ELECTRON_RUN_AS_NODE = '1'
  $ApiKey | & $App $Script desktop --key-stdin | Out-Host
  if ($LASTEXITCODE -ne 0) { throw 'DeepSeek Harness desktop setup failed.' }
} finally {
  $ApiKey = $null
  $env:ELECTRON_RUN_AS_NODE = $OldRunAsNode
}
}
