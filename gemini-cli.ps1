& {
$ErrorActionPreference = 'Stop'
# Configure the official Gemini CLI to use Codecat by default.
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
    $cmd = Get-Command $candidate -CommandType Application -ErrorAction SilentlyContinue
    if ($cmd) { return @($cmd)[0].Source }
  }
  return $null
}
$InstallModel = Get-Variable -Name CodecatSetupModel -ValueOnly -ErrorAction SilentlyContinue
if (!$InstallModel) {
  $InstallModel = if ($env:CODECAT_INSTALL_MODEL) { $env:CODECAT_INSTALL_MODEL } else { 'gemini-4-neon' }
}
if ($InstallModel -cnotmatch '\A[A-Za-z0-9][A-Za-z0-9._-]*\z') { throw 'CODECAT_INSTALL_MODEL 包含非法字符。' }
function Test-Client {
  $Command = Find-Cli 'gemini'
  if (-not $Command) { return $false }
  $ErrorActionPreference = 'Continue'
  & $Command --version 2>$null | Out-Null
  return ($LASTEXITCODE -eq 0)
}
$Root = Join-Path $HOME '.local/share/codecat/gemini'
$Runtime = Join-Path $Root 'node'
$Cli = Join-Path $Root 'cli'
$OldPath = $env:PATH
Push-Location -LiteralPath $HOME
try {
  if (Test-Path -LiteralPath (Join-Path $Runtime 'node.exe') -PathType Leaf) {
    $env:PATH = $Runtime + [IO.Path]::PathSeparator + $env:PATH
  }
  if (Test-Path -LiteralPath (Join-Path $Cli 'gemini.cmd') -PathType Leaf) {
    $env:PATH = $Cli + [IO.Path]::PathSeparator + $env:PATH
  }
  if (-not (Test-Client)) {
    throw '请先安装 Gemini CLI：https://geminicli.com/docs/get-started/installation/'
  }
  $GeminiCommand = Find-Cli 'gemini'
} finally {
  $env:PATH = $OldPath
  Pop-Location
}
$ApiKey = Get-Variable -Name CodecatSetupKey -ValueOnly -ErrorAction SilentlyContinue
if ($null -eq $ApiKey) {
  $SecureKey = Read-Host '请输入 Codecat API Key' -AsSecureString
  $ApiKey = (New-Object System.Net.NetworkCredential('', $SecureKey)).Password
}
if ($ApiKey -notmatch '^[A-Za-z0-9._-]+\z') { throw 'API Key 为空或包含非法字符。' }

function Read-Config([string]$Path) {
  if (-not (Test-Path -LiteralPath $Path)) { return }
  $Item = Get-Item -LiteralPath $Path -Force
  if ($Item.PSIsContainer -or ($Item.Attributes -band [IO.FileAttributes]::ReparsePoint)) { throw '配置路径须指向普通文件。' }
  return [IO.File]::ReadAllText($Path)
}
function Get-ConfigObject([PSCustomObject]$Parent, [string]$Name) {
  if (-not $Parent.PSObject.Properties[$Name]) {
    $Parent | Add-Member -NotePropertyName $Name -NotePropertyValue ([PSCustomObject]@{})
  }
  $Value = $Parent.PSObject.Properties[$Name].Value
  if ($Value -isnot [PSCustomObject]) { throw '现有 Gemini 设置格式有误，未修改文件。' }
  return $Value
}
function Save-Config([string]$Path, $Before, [string]$After) {
  if ($Before -ceq $After) { return }
  $Suffix = [Guid]::NewGuid().ToString('N')
  $Temp = "$Path.tmp.$Suffix"
  try {
    [IO.File]::WriteAllText($Temp, '', $Utf8)
    Protect-File $Temp
    [IO.File]::WriteAllText($Temp, $After, $Utf8)
    if ($null -ne $Before) {
      $Backup = "$Path.bak.$Suffix"
      [IO.File]::WriteAllText($Backup, '', $Utf8)
      Protect-File $Backup
      [IO.File]::WriteAllBytes($Backup, [IO.File]::ReadAllBytes($Path))
      if ($env:OS -eq 'Windows_NT') { Protect-File $Path }
      [IO.File]::Replace($Temp, $Path, [NullString]::Value)
    } else {
      [IO.File]::Move($Temp, $Path)
    }
  } finally {
    Remove-Item -LiteralPath $Temp -ErrorAction SilentlyContinue
  }
}

$GeminiHome = if ($env:GEMINI_CLI_HOME) { $env:GEMINI_CLI_HOME } else { $HOME }
$Directory = Join-Path $GeminiHome '.gemini'
$Settings = Join-Path $Directory 'settings.json'
$EnvFile = Join-Path $Directory '.env'
$Utf8 = New-Object System.Text.UTF8Encoding($false)
$OldSettings = Read-Config $Settings
$OldEnv = Read-Config $EnvFile
try {
  $Data = if ($null -eq $OldSettings) { [PSCustomObject]@{} } else { ConvertFrom-Json -InputObject $OldSettings }
} catch { throw '现有 Gemini settings.json 无法解析，未修改文件。' }
if ($Data -isnot [PSCustomObject]) { throw '现有 Gemini 设置格式有误，未修改文件。' }
$Auth = Get-ConfigObject (Get-ConfigObject $Data 'security') 'auth'
if ($Auth.enforcedType -and $Auth.enforcedType -cne 'gemini-api-key') { throw '现有设置强制使用其他认证方式，未修改文件。' }
$NewSettings = $OldSettings
if ($Auth.selectedType -cne 'gemini-api-key') {
  $Auth | Add-Member -Force -NotePropertyName selectedType -NotePropertyValue 'gemini-api-key'
  $NewSettings = (ConvertTo-Json -InputObject $Data -Depth 100) + "`n"
}
$Keep = @($OldEnv -split '\r?\n' | Where-Object { $_ -cnotmatch '^\s*(?:export\s+)?(?:GEMINI_API_KEY|GOOGLE_GEMINI_BASE_URL|GEMINI_MODEL)\s*=' })
$Prefix = ($Keep -join "`n").TrimEnd("`r", "`n")
if ($Prefix) { $Prefix += "`n" }
$NewEnv = $Prefix + "GEMINI_API_KEY=$ApiKey`nGOOGLE_GEMINI_BASE_URL=https://api.catgw.com`nGEMINI_MODEL=$InstallModel`n"
New-Item -ItemType Directory -Force -Path $Directory | Out-Null
Save-Config $EnvFile $OldEnv $NewEnv
Protect-File $EnvFile
Save-Config $Settings $OldSettings $NewSettings
$ApiKey = $null
if ($GeminiCommand -eq (Find-Cli 'gemini')) {
  Write-Host '已将 Codecat 设为默认连接。运行 gemini 开始使用。'
} else {
  Write-Host '已将 Codecat 设为默认连接。请运行以下命令启动：'
  Write-Host ("& '" + $GeminiCommand.Replace("'", "''") + "'")
}
}
