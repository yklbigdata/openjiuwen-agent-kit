import hashlib
import json
import subprocess
import sys
from zipfile import ZipFile

import pytest
import pack_and_verify as pack


def test_zero_coupling_links_and_secrets():
    assert pack.scan(pack.ROOT) > 0


def test_scan_rejects(tmp_path):
    probe = tmp_path / "probe"
    for data in ("seed" + chr(95) + "events", "sk-" + chr(88) * 28):
        probe.write_text(data)
        with pytest.raises(ValueError):
            pack.scan(tmp_path)
    probe.unlink()
    probe.symlink_to("missing")
    with pytest.raises(ValueError, match="符号链接"):
        pack.scan(tmp_path)


@pytest.mark.parametrize("name", pack.PACKAGES)
def test_metadata(name, tmp_path):
    source = pack.ROOT / "skills" / name
    pack.validate(source)
    target = tmp_path / name
    target.mkdir()
    for file in ("manifest.json", "SKILL.md"):
        content = (source / file).read_text(encoding="utf-8")
        if file == "SKILL.md":
            content = content.replace(name, "wrong-name")
        (target / file).write_text(content, encoding="utf-8")
    with pytest.raises(ValueError, match="技能头"):
        pack.validate(target)


def test_zip(tmp_path):
    command = [sys.executable, pack.__file__, "--output", str(tmp_path)]
    output = subprocess.check_output(command, text=True)
    assert output == subprocess.check_output(command, text=True)
    assert len(list(tmp_path.glob("*.zip"))) == 3
    for name, (kind, module) in pack.PACKAGES.items():
        file = tmp_path / (name + ".zip")
        assert hashlib.sha256(file.read_bytes()).hexdigest() in output
        with ZipFile(file) as archive:
            assert archive.testzip() is None
            assert json.loads(archive.read("manifest.json"))["package_type"] == kind
            assert {module, "LICENSE", "README.md"} <= set(archive.namelist())
            assert "SKILL.md" not in archive.namelist()
            assert all((item.external_attr >> 16) == 0o100644 for item in archive.infolist())
