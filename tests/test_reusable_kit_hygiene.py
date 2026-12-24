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


@pytest.mark.parametrize("group,name", list(pack.PACKAGES))
def test_metadata(group, name, tmp_path):
    source = pack.ROOT / group / name
    pack.validate(source)
    group_dir = tmp_path / group
    target = group_dir / name
    target.mkdir(parents=True)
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
    assert len(list(tmp_path.glob("*.zip"))) == len(pack.PACKAGES)
    assert (tmp_path / "SHA256SUMS").is_file()
    for (group, name), (kind, module) in pack.PACKAGES.items():
        file = tmp_path / (name + ".zip")
        assert hashlib.sha256(file.read_bytes()).hexdigest() in output
        with ZipFile(file) as archive:
            assert archive.testzip() is None
            manifest = json.loads(archive.read("manifest.json"))
            assert manifest["package_type"] == kind
            if group == "plugins":
                assert manifest["id"] == name
            assert {module, "LICENSE", "README.md"} <= set(archive.namelist())
            assert "SKILL.md" not in archive.namelist()
            assert all((item.external_attr >> 16) == 0o100644 for item in archive.infolist())
