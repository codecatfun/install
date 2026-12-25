& {
$ErrorActionPreference = 'Stop'
function Find-HarnessNode {
  $Node = Get-Command node.exe -ErrorAction SilentlyContinue
  if (-not $Node -or -not (Get-Command npm.cmd -ErrorAction SilentlyContinue)) { return }
  $Version = & $Node.Source -v
  if ($Version -match '^v(\d+)\.(\d+)\.' -and
      ([int]$Matches[1] -gt 24 -or ([int]$Matches[1] -eq 24 -and [int]$Matches[2] -ge 9))) {
    return $Node.Source
  }
}
$Node = Find-HarnessNode
if (-not $Node) { throw '需要 Node.js 24.9+ 和 npm：https://nodejs.org/' }
$Script = Join-Path $PSScriptRoot 'deepseek-harness.cjs'
& $Node $Script web
if ($LASTEXITCODE -ne 0) { throw 'DeepSeek Harness setup failed.' }
}
