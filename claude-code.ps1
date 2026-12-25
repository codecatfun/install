& {
$ErrorActionPreference = 'Stop'
# Codecat Claude Code; credentials stay in the restricted user settings file.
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
  $Candidates += Join-Path $HOME '.local\bin\claude.exe'
  $Candidates += Find-Cli 'claude'
  foreach ($Candidate in $Candidates) {
    if ($Candidate -and (Test-Path -LiteralPath $Candidate -PathType Leaf)) {
      & $Candidate --version 2>$null | Out-Null
      if ($LASTEXITCODE -eq 0) { return $true }
    }
  }
  return $false
}
$ApiKey = Get-Variable -Name CodecatSetupKey -ValueOnly -ErrorAction SilentlyContinue
if ($null -eq $ApiKey) {
  $SecureKey = Read-Host '请输入 Codecat API Key' -AsSecureString
  $ApiKey = (New-Object System.Net.NetworkCredential('', $SecureKey)).Password
}
if ($ApiKey -notmatch '^[A-Za-z0-9._-]+\z') { throw 'API Key 为空或包含非法字符。' }
$Directory = Join-Path $HOME '.claude'
$Path = Join-Path $Directory 'settings.json'
$Old = if (Test-Path -LiteralPath $Path) { [IO.File]::ReadAllText($Path) } else { '{}' }
$Data = ConvertFrom-Json -InputObject $Old
if ($Data -isnot [PSCustomObject]) { throw '现有 settings.json 不是对象，未修改文件。' }
if (-not $Data.PSObject.Properties['env']) { $Data | Add-Member -NotePropertyName env -NotePropertyValue ([PSCustomObject]@{}) }
if ($Data.env -isnot [PSCustomObject]) { throw '现有 env 不是对象，未修改文件。' }
$Data.env | Add-Member -Force -NotePropertyName ANTHROPIC_BASE_URL -NotePropertyValue 'https://api.catgw.com'
$Data.env | Add-Member -Force -NotePropertyName ANTHROPIC_AUTH_TOKEN -NotePropertyValue $ApiKey
$Data.env | Add-Member -Force -NotePropertyName ANTHROPIC_MODEL -NotePropertyValue 'claude-opus-5-5'
$Content = ConvertTo-Json -InputObject $Data -Depth 100
New-Item -ItemType Directory -Force -Path $Directory | Out-Null
$Utf8 = New-Object System.Text.UTF8Encoding($false)
if (Test-Path -LiteralPath $Path) {
  $Backup = "$Path.bak.$([Guid]::NewGuid().ToString('N'))"
  [IO.File]::WriteAllText($Backup, '', $Utf8)
  Protect-File $Backup
  [IO.File]::WriteAllText($Backup, $Old, $Utf8)
}
$Temp = "$Path.tmp.$([Guid]::NewGuid().ToString('N'))"
[IO.File]::WriteAllText($Temp, '', $Utf8)
Protect-File $Temp
[IO.File]::WriteAllText($Temp, $Content, $Utf8)
Move-Item -LiteralPath $Temp -Destination $Path -Force
$ApiKey = $null
Write-Host '已保存 Codecat 配置并保留其他设置；重启 Claude Code 后生效。'
if (-not (Test-Client)) { Write-Host '未检测到 CLI，如需使用请自行安装：https://code.claude.com/docs/zh-CN/setup' }
}
