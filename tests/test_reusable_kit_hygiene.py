import hashlib
import json
import subprocess
import sys
import os
from zipfile import ZipFile

import pytest
import pack_and_verify as pack


def folder(name):
    category = 'skills' if name in pack.SKILL_NAMES else 'plugins'
    return pack.ROOT / category / name


def test_zero_coupling_links_secrets_and_private_addresses():
    assert pack.scan(pack.ROOT) > 0


def test_scan_rejects(tmp_path):
    probe = tmp_path / 'probe'
    for data in ('seed' + chr(95) + 'events', 'sk-' + chr(88) * 28,
                 '.'.join(['169', '254', '169', '254']), 'someone' + chr(64) + 'private.example'):
        probe.write_text(data)
        with pytest.raises(ValueError):
            pack.scan(tmp_path)
    probe.unlink()
    probe.symlink_to('missing')
    with pytest.raises(ValueError, match='符号链接'):
        pack.scan(tmp_path)


@pytest.mark.parametrize('name', pack.PACKAGES)
def test_metadata(name, tmp_path):
    source = folder(name)
    pack.validate(source)
    target = tmp_path / ('plugins' if name not in pack.SKILL_NAMES else 'skills') / name
    target.mkdir(parents=True)
    for file in ('manifest.json', 'SKILL.md'):
        content = (source / file).read_text()
        if file == 'SKILL.md':
            content = content.replace(name, 'wrong-name')
        (target / file).write_text(content)
    with pytest.raises(ValueError, match='技能头'):
        pack.validate(target)


@pytest.mark.parametrize('name', [name for name in pack.PACKAGES if name not in pack.SKILL_NAMES])
def test_plugin_manifest_rejects_invalid_fields(name, tmp_path):
    import shutil
    original = folder(name)
    copy = tmp_path / 'plugins' / name
    shutil.copytree(original, copy, ignore=shutil.ignore_patterns('__pycache__', '*.pyc'))
    manifest = copy / 'manifest.json'
    data = json.loads(manifest.read_text())
    for field, bad in [('package_type', 'skill'), ('id', 'wrong'), ('version', 'v1.0.0'),
                       ('tags', ['']), ('display_name', '')]:
        changed = {**data, field: bad}
        manifest.write_text(json.dumps(changed))
        with pytest.raises(ValueError):
            pack.validate(copy)


def test_zip(tmp_path):
    command = [sys.executable, pack.__file__, '--output', str(tmp_path)]
    output = subprocess.check_output(command, text=True)
    assert output == subprocess.check_output(command, text=True)
    assert len(list(tmp_path.glob('*.zip'))) == 6
    sums = (tmp_path / 'SHA256SUMS').read_text()
    assert len(sums.splitlines()) == 6
    for name, (kind, module) in pack.PACKAGES.items():
        file = tmp_path / (name + '.zip')
        digest = hashlib.sha256(file.read_bytes()).hexdigest()
        assert digest in output and f'{digest}  {file.name}' in sums
        with ZipFile(file) as archive:
            assert archive.testzip() is None
            assert json.loads(archive.read('manifest.json'))['package_type'] == kind
            assert {module, 'LICENSE', 'README.md'} <= set(archive.namelist())
            assert ('SKILL.md' in archive.namelist()) == (name not in pack.SKILL_NAMES)
            assert all('__pycache__' not in item and not item.endswith('.pyc') for item in archive.namelist())
            assert all((item.external_attr >> 16) == 0o100644 for item in archive.infolist())
            extracted = tmp_path / 'unpacked' / name
            extracted.mkdir(parents=True)
            archive.extractall(extracted)
        env = os.environ.copy()
        env['PYTHONPATH'] = str(extracted)
        subprocess.check_call([sys.executable, '-c',
                               f'import importlib; importlib.import_module({module[:-3]!r})'],
                              env=env, cwd=extracted)
