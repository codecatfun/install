"""Build the downloadable skill archive from the maintained public files."""
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED, ZipInfo

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'skill/image-gen'
FILES = ['SKILL.md', 'INSTALL.md', 'scripts/node/image-gen.js', 'scripts/python/image_gen.py',
         'references/api-recipes.md', 'agents/openai.yaml', 'package.json']

with ZipFile(SOURCE.with_suffix('.zip'), 'w', compression=ZIP_DEFLATED) as archive:
    for name in FILES:
        info = ZipInfo('image-gen/' + name, date_time=(2026, 11, 15, 0, 0, 0))
        info.compress_type = ZIP_DEFLATED
        info.external_attr = 0o100644 << 16
        archive.writestr(info, (SOURCE / name).read_bytes())
print(SOURCE.with_suffix('.zip'))
