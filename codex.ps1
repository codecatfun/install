& {
$ErrorActionPreference = 'Stop'
# Codecat; backs up the original config before writing a fresh one.
function Protect-File([string]$Path) {
  if ($env:OS -eq 'Windows_NT') {
    $sid = [System.Security.Principal.WindowsIdentity]::GetCurrent().User
    $acl = New-Object System.Security.AccessControl.FileSecurity
    $acl.SetOwner($sid)
    $acl.SetAccessRuleProtection($true, $false)
    $rule = New-Object System.Security.AccessControl.FileSystemAccessRule($sid, 'FullControl', 'Allow')
    $acl.AddAccessRule($rule)
    Set-Acl -LiteralPath $Path -AclObject $acl
  } else {
    & chmod 600 $Path
    if ($LASTEXITCODE -ne 0) { throw '无法限制配置文件权限。' }
  }
}
function Find-Cli([string]$Name) {
  foreach ($candidate in @("$Name.cmd", "$Name.exe", $Name)) {
    $cmd = Get-Command $candidate -ErrorAction SilentlyContinue
    if ($cmd -and $cmd.Source) { return $cmd.Source }
  }
  return $null
}
function Test-Client {
  $ErrorActionPreference = 'Continue'
  $Candidates = @()
  if ($env:CODEX_INSTALL_DIR) { $Candidates += Join-Path $env:CODEX_INSTALL_DIR 'codex.exe' }
  if ($env:LOCALAPPDATA) { $Candidates += Join-Path $env:LOCALAPPDATA 'Programs\OpenAI\Codex\bin\codex.exe' }
  $Candidates += Find-Cli 'codex'
  foreach ($Candidate in $Candidates) {
    if ($Candidate -and (Test-Path -LiteralPath $Candidate -PathType Leaf)) {
      & $Candidate --version 2>$null | Out-Null
      if ($LASTEXITCODE -eq 0) { return $true }
    }
  }
  return $false
}
$Directory = Join-Path $HOME '.codex'
$Path = Join-Path $Directory 'config.toml'
$Existing = Get-Item -LiteralPath $Path -Force -ErrorAction SilentlyContinue
if ($Existing) {
  if ($Existing.PSIsContainer -or ($Existing.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
    throw 'config.toml 须为普通文件，原配置未修改。'
  }
  Write-Host '脚本会备份旧 config.toml，再写入 Codecat 配置。原有 MCP、其他供应商等设置保留在备份中。'
}
$ApiKey = Get-Variable -Name CodecatSetupKey -ValueOnly -ErrorAction SilentlyContinue
if ($null -eq $ApiKey) {
  $SecureKey = Read-Host '请输入 Codecat API Key' -AsSecureString
  $ApiKey = (New-Object System.Net.NetworkCredential('', $SecureKey)).Password
}
if ($ApiKey -notmatch '^[A-Za-z0-9._-]+\z') { throw 'API Key 为空或包含非法字符。' }
$Content = @"
model_provider = "codecat"
model = "gpt-6.2-sol"
model_context_window = 270000

[model_providers.codecat]
name = "Codecat"
base_url = "https://api.catgw.com/v1"
wire_api = "responses"
requires_openai_auth = false
experimental_bearer_token = "$ApiKey"
"@
New-Item -ItemType Directory -Force -Path $Directory | Out-Null
$Utf8 = New-Object System.Text.UTF8Encoding($false)
if (Test-Path -LiteralPath $Path) {
  $Old = [IO.File]::ReadAllBytes($Path)
  $Backup = "$Path.bak.$([Guid]::NewGuid().ToString('N'))"
  try {
    [IO.File]::WriteAllBytes($Backup, [byte[]]@())
    Protect-File $Backup
    [IO.File]::WriteAllBytes($Backup, $Old)
  } catch {
    Remove-Item -LiteralPath $Backup -Force -ErrorAction SilentlyContinue
    throw '备份失败，原配置未修改。'
  }
  Write-Host "旧配置已备份到 $Backup"
}
$Temp = "$Path.tmp.$([Guid]::NewGuid().ToString('N'))"
try {
  [IO.File]::WriteAllText($Temp, '', $Utf8)
  Protect-File $Temp
  [IO.File]::WriteAllText($Temp, $Content, $Utf8)
  Move-Item -LiteralPath $Temp -Destination $Path -Force
} finally {
  if (Test-Path -LiteralPath $Temp) { Remove-Item -LiteralPath $Temp -Force -ErrorAction SilentlyContinue }
}
$ApiKey = $null
Write-Host '已保存 Codecat 配置；重启 Codex 后生效。'
if (-not (Test-Client)) { Write-Host '未检测到 CLI，如需使用请自行安装：https://developers.openai.com/codex/cli/' }
}
