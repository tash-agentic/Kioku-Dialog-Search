"""Build and validate the exact archive the updater will accept."""

import hashlib
import json
from pathlib import Path
import sys
from zipfile import ZipFile, ZIP_DEFLATED

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import updater


def build(tag, output):
    updater.version(tag)
    output.mkdir(parents=True, exist_ok=True)
    archive = output / updater.ASSET
    manifest = json.loads((ROOT / "manifest.json").read_bytes())
    if manifest["human_version"] != updater.VERSION:
        raise ValueError("Source version mismatch")
    manifest["human_version"] = tag[1:]
    with ZipFile(archive, "w", ZIP_DEFLATED) as package:
        package.writestr("manifest.json", json.dumps(manifest, indent=2))
        paths = [ROOT / name for name in ("__init__.py", "config.json", "updater.py")]
        for path in paths + sorted((ROOT / "kioku_dialog_search").glob("*.py")):
            data = path.read_bytes()
            if path.name in ("updater.py", "__init__.py"):
                data = data.replace(f'"{updater.VERSION}"'.encode(), f'"{tag[1:]}"'.encode())
            package.writestr(path.relative_to(ROOT).as_posix(), data)
    data = archive.read_bytes()
    updater.unpack(data, tag)
    (output / (archive.name + ".sha256")).write_text(
        f"{hashlib.sha256(data).hexdigest()}  {archive.name}\n", encoding="ascii", newline="\n")
    return archive


if __name__ == "__main__":
    build(sys.argv[1], Path(sys.argv[2]))

