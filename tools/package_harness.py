"""Build single-file entry points for terminals without a checkout."""
from pathlib import Path

root = Path(__file__).resolve().parents[1]
output = root / 'raw'
output.mkdir(exist_ok=True)
source = (root / 'deepseek-harness.cjs').read_text().rstrip()
for name in ('deepseek-harness', 'deepseek-harness-desktop'):
    sh = (root / f'{name}.sh').read_text()
    start = sh.index('script="$(dirname')
    end = sh.index('\n', start)
    bundle = '''work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
script="$work/deepseek-harness.cjs"
cat > "$script" <<'CODECAT_JS'
''' + source + '\nCODECAT_JS'
    (output / f'{name}.sh').write_text(sh[:start] + bundle + sh[end:])

    ps = (root / f'{name}.ps1').read_text(encoding='utf-8-sig').rstrip()
    before, after = ps.split("$Script = Join-Path $PSScriptRoot 'deepseek-harness.cjs'")
    assert after.endswith('\n}') and "\n'@" not in source
    bundle = """$Work = New-Item -ItemType Directory -Path (Join-Path ([IO.Path]::GetTempPath()) ([guid]::NewGuid()))
try {
$Script = Join-Path $Work.FullName 'deepseek-harness.cjs'
$Source = @'
""" + source + "\n'@\n[IO.File]::WriteAllText($Script, $Source)"
    cleanup = '\n} finally { Remove-Item -LiteralPath $Work.FullName -Recurse -Force }\n}\n'
    (output / f'{name}.ps1').write_text(before + bundle + after[:-2] + cleanup, encoding='utf-8-sig')
