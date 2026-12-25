$ErrorActionPreference = 'Stop'
# Codecat OpenClaw: add a provider without onboarding or starting the gateway.
function Find-Cli([string]$Name) {
  foreach ($candidate in @("$Name.cmd", "$Name.exe", $Name)) {
    $cmd = Get-Command $candidate -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($cmd) { return $cmd.Source }
  }
}
function New-PrivateFile([string]$Path, [string]$Content) {
  [IO.File]::WriteAllText($Path, '')
  if ($env:OS -eq 'Windows_NT') {
    $sid = [System.Security.Principal.WindowsIdentity]::GetCurrent().User
    $acl = New-Object System.Security.AccessControl.FileSecurity
    $acl.SetOwner($sid)
    $acl.SetAccessRuleProtection($true, $false)
    $acl.AddAccessRule((New-Object System.Security.AccessControl.FileSystemAccessRule($sid, 'FullControl', 'Allow')))
    Set-Acl -LiteralPath $Path -AclObject $acl
  } else {
    & chmod 600 $Path
    if ($LASTEXITCODE -ne 0) { throw '无法限制配置文件权限。' }
  }
  [IO.File]::WriteAllText($Path, $Content, (New-Object System.Text.UTF8Encoding($false)))
}
function Get-ConfigObject([PSCustomObject]$Parent, [string]$Name) {
  if (-not $Parent.PSObject.Properties[$Name]) {
    $Parent | Add-Member -NotePropertyName $Name -NotePropertyValue ([PSCustomObject]@{})
  }
  $value = $Parent.PSObject.Properties[$Name].Value
  if ($value -isnot [PSCustomObject]) { throw "现有 $Name 配置不是对象，未修改文件。" }
  return $value
}

$OpenClaw = Find-Cli 'openclaw'
if (-not $OpenClaw) { throw '请先安装 OpenClaw：https://docs.openclaw.ai/install' }
$Channel = Read-Host 'Codecat 通道：1) Claude  2) OpenAI / Codex [1]'
if ([string]::IsNullOrWhiteSpace($Channel)) { $Channel = '1' }
if ($Channel -notin @('1', '2')) { throw '无效选择。' }
$Key = (New-Object System.Net.NetworkCredential('', (Read-Host '请输入 Codecat API Key' -AsSecureString))).Password
if ($Key -notmatch '^[A-Za-z0-9._-]+$') { throw 'API Key 为空或包含非法字符。' }

$Path = & $OpenClaw config file | Select-Object -Last 1
if ($LASTEXITCODE -ne 0 -or -not $Path) { throw '无法获取 OpenClaw 配置文件路径。' }
$Path = $Path.Trim()
if ($Path -match '^\$OPENCLAW_HOME[/\\]' -and $env:OPENCLAW_HOME) {
  $ConfigHome = $env:OPENCLAW_HOME
  if ($ConfigHome -match '^~[/\\]') { $ConfigHome = Join-Path $HOME $ConfigHome.Substring(2) }
  $Path = Join-Path ([IO.Path]::GetFullPath($ConfigHome)) ($Path -replace '^\$OPENCLAW_HOME[/\\]', '')
} elseif ($Path -match '^~[/\\]') {
  $Path = Join-Path $HOME $Path.Substring(2)
}
if (-not [IO.Path]::IsPathRooted($Path)) { throw '无法获取 OpenClaw 配置文件的绝对路径。' }
$Exists = Test-Path -LiteralPath $Path
if ($Exists) {
  $Item = Get-Item -LiteralPath $Path -Force
  if ($Item.PSIsContainer -or ($Item.Attributes -band [IO.FileAttributes]::ReparsePoint)) { throw 'OpenClaw 配置路径须指向普通文件。' }
}
$Old = if ($Exists) { [IO.File]::ReadAllText($Path) } else { '{}' }
try { $Data = ConvertFrom-Json -InputObject $Old } catch { throw '现有配置需要标准 JSON；JSON5 请使用 OpenClaw 官方配置工具，未修改文件。' }
if ($Data -isnot [PSCustomObject]) { throw '现有配置不是对象，未修改文件。' }
$Providers = Get-ConfigObject (Get-ConfigObject $Data 'models') 'providers'
$Provider = if ($Channel -eq '1') { 'codecat-claude' } else { 'codecat-codex' }
$Model = if ($Channel -eq '1') { 'claude-opus-5-5' } else { 'gpt-6.1-sol' }
$Endpoint = if ($Channel -eq '1') { 'https://api.catgw.com' } else { 'https://api.catgw.com/v1' }
$Protocol = if ($Channel -eq '1') { 'anthropic-messages' } else { 'openai-responses' }
$Entry = Get-ConfigObject $Providers $Provider
$Entry | Add-Member -Force -NotePropertyName baseUrl -NotePropertyValue $Endpoint
$Entry | Add-Member -Force -NotePropertyName apiKey -NotePropertyValue $Key
$Entry | Add-Member -Force -NotePropertyName api -NotePropertyValue $Protocol
$Models = @()
if ($Entry.PSObject.Properties['models']) {
  if ($Entry.models -isnot [array]) { throw '现有 Codecat 模型配置不是列表，未修改文件。' }
  $Models = $Entry.models
}
if ($Model -notin $Models.id) { $Models += [PSCustomObject]@{id = $Model; name = $Model} }
$Entry | Add-Member -Force -NotePropertyName models -NotePropertyValue $Models
$Defaults = Get-ConfigObject (Get-ConfigObject $Data 'agents') 'defaults'
if ($Defaults.model -is [string]) { $Defaults.model = [PSCustomObject]@{} }
$Selection = Get-ConfigObject $Defaults 'model'
$Selection | Add-Member -Force -NotePropertyName primary -NotePropertyValue "$Provider/$Model"
$Content = ConvertTo-Json -InputObject $Data -Depth 100

New-Item -ItemType Directory -Force -Path ([IO.Path]::GetDirectoryName($Path)) | Out-Null
$Suffix = [Guid]::NewGuid().ToString('N')
$Backup = "$Path.bak.$Suffix"
if ($Exists) { New-PrivateFile $Backup $Old }
$Temp = "$Path.tmp.$Suffix"
try {
  New-PrivateFile $Temp $Content
  if ($Exists) {
    if ($env:OS -eq 'Windows_NT') { Set-Acl -LiteralPath $Path -AclObject (Get-Acl -LiteralPath $Backup) }
    [IO.File]::Replace($Temp, $Path, [NullString]::Value)
  }
  else { [IO.File]::Move($Temp, $Path) }
} finally {
  if (Test-Path -LiteralPath $Temp) { Remove-Item -LiteralPath $Temp -Force }
  $Key = $null
}
Write-Host '已保存 Codecat 提供商；运行 openclaw chat 开始，未启动网关或模型请求。'
