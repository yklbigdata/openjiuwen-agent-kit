"""校验本套件采用的发布格式，按固定顺序和时间戳生成裸包。"""
import argparse
import hashlib
import json
import re
from pathlib import Path
from zipfile import ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1]
SKILL_NAMES = ("openjiuwen-citation-gate-team", "openjiuwen-tool-output-guard", "openjiuwen-compat-preflight")
PACKAGES = {
    "openjiuwen-citation-gate-team": ("agent_group", "citation_gate.py"),
    "openjiuwen-tool-output-guard": ("plugin", "tool_output_guard.py"),
    "openjiuwen-compat-preflight": ("plugin", "compat_preflight.py"),
    "openjiuwen-memory-safe-plugin": ("plugin", "memory_safe.py"),
    "openjiuwen-eval-holdout-plugin": ("plugin", "eval_holdout.py"),
    "openjiuwen-snapshot-paginator-plugin": ("plugin", "snapshot_paginator.py"),
}
# 用字符类表示项目专属词，避免把被检查的字面量写进源码。
PROJECT = re.compile(r"aura[t]racer|guan[l]an|ce-b529285[c]262b|seed[_]events|it[之]家|/api/comp[a]nion", re.I)
SECRET = re.compile(
    r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY|gh[pousr]_\w{30,}|github_pat_\w{30,}"
    r"|\bsk-[\w-]{12,}|AKIA[A-Z0-9]{16}|(?i:bearer\s+[\w.-]{12,})"
    r"""|(?i:(?:password|api[_-]?key|token|secret)["']?\s*[:=]\s*["']?[\w./+-]{12,})"""
)
PRIVATE_IP = re.compile(
    r"(?<![\d.])(?:10\.\d{1,3}\.\d{1,3}\.\d{1,3}"
    r"|192\.168\.\d{1,3}\.\d{1,3}"
    r"|172\.(?:1[6-9]|2\d|3[01])\.\d{1,3}\.\d{1,3}"
    r"|169\.254\.\d{1,3}\.\d{1,3})(?![\d.])"
)
EMAIL = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
LOCAL_PATH = re.compile(r"/(?:home|Users)/[A-Za-z0-9_.-]+/")
NAME = re.compile(r"[a-z][a-z0-9]*(?:-[a-z0-9]+)*")
SEMVER = re.compile(r"(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)")
ROLE_LINES = re.compile(
    r"kind: swarm-skill\nroles:\n"
    r"  - id: citation-verifier\n    description: [^\n]+\n"
    r"  - id: novelty-tier-critic\n    description: [^\n]+"
)


def scan(root):
    count = 0
    for path in [root, *root.rglob("*")]:
        relative = path.relative_to(root)
        if any(part in {".git", ".venv", "__pycache__", ".pytest_cache", "logs"} for part in relative.parts):
            continue
        if path.is_symlink():
            raise ValueError(f"符号链接 {path}")
        if PROJECT.search(relative.as_posix()):
            raise ValueError(f"路径含项目专属词 {path}")
        if path.is_file():
            content = path.read_bytes().decode("utf-8", "replace")
            if PROJECT.search(content):
                raise ValueError(f"文件含项目专属词 {path}")
            if PRIVATE_IP.search(content) or EMAIL.search(content) or LOCAL_PATH.search(content):
                raise ValueError(f"非公开地址或本机路径 {path}")
            if SECRET.search(content):
                raise ValueError(f"疑似密钥 {path}")
            count += 1
    return count


def validate(folder):
    name = folder.name
    kind, entry = PACKAGES[name]
    if not NAME.fullmatch(name) or len(name) > 64:
        raise ValueError(f"{name} ID 无效")
    if any(p.is_symlink() for p in folder.rglob("*")):
        raise ValueError(f"{name} 含符号链接")
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    for key, value in dict(version="1.0.0", license="Apache-2.0",
                           package_type=kind, entrypoint=entry).items():
        if manifest.get(key) != value:
            raise ValueError(f"{name} 清单字段错误 {key}")
    if not SEMVER.fullmatch(manifest["version"]):
        raise ValueError(f"{name} 版本无效")
    if (kind == "plugin" and manifest.get("id") != name) or (folder.parent.name == "skills" and manifest.get("name") != name):
        raise ValueError(f"{name} 清单 ID 无效")
    if not isinstance(manifest.get("tags", []), list) or any(not isinstance(t, str) or not t.strip() for t in manifest.get("tags", [])):
        raise ValueError(f"{name} 标签无效")
    if not isinstance(manifest.get("display_name"), str) or not 1 <= len(manifest["display_name"].strip()) <= 128:
        raise ValueError(f"{name} 显示名无效")
    text = (folder / "SKILL.md").read_text(encoding="utf-8")
    front, sep, body = text.partition("\n---\n")
    header = f"---\nname: {name}\ndescription: "
    if not (front.startswith(header)
            and sep and body.strip()):
        raise ValueError(f"{name} 技能头或正文无效")
    description, _, roles = front[len(header):].partition("\n")
    if not description.strip() or description != manifest["description"]:
        raise ValueError(f"{name} 简介无效")
    if (kind == "agent_group" and not ROLE_LINES.fullmatch(roles)) or (kind == "plugin" and roles):
        raise ValueError(f"{name} 角色配置无效")
    files = [folder / filename for filename in ("manifest.json", "README.md", entry)]
    if folder.parent.name == "plugins":
        if not manifest.get("tags") or not isinstance(manifest.get("description"), str):
            raise ValueError(f"{name} 缺少插件描述或标签")
        files.append(folder / "SKILL.md")
        files.extend(sorted((folder / "fixtures").glob("*.json")) if (folder / "fixtures").exists() else [])
        for path in files:
            if path.suffix == ".json":
                json.loads(path.read_text(encoding="utf-8"))
    if kind == "agent_group":
        for stem in ("software_release_notes", "academic_lit_review", "enterprise_kb_qa"):
            path = folder / "fixtures" / (stem + ".json")
            json.loads(path.read_text(encoding="utf-8"))
            files.append(path)
    if any(not path.is_file() or not path.stat().st_size for path in files):
        raise ValueError(f"{name} 缺少发布文件")
    return files


def pack(root, output):
    count = scan(root)
    skills = root / "skills"
    if {folder.name for folder in skills.iterdir()} != set(SKILL_NAMES):
        raise ValueError("技能目录与发布列表不一致")
    plugins = root / "plugins"
    if {folder.name for folder in plugins.iterdir()} != set(PACKAGES) - set(SKILL_NAMES):
        raise ValueError("插件目录与发布列表不一致")
    assets = {skills / name: validate(skills / name) for name in SKILL_NAMES}
    assets.update({plugins / name: validate(plugins / name) for name in PACKAGES if name not in SKILL_NAMES})
    print(f"扫描 {count} 个文件，项目专属词 0，符号链接 0，常见密钥特征 0，技能头与清单通过 {len(assets)} 项")
    output.mkdir(parents=True, exist_ok=True)
    hashes = {}
    for folder, files in assets.items():
        path = output / (folder.name + ".zip")
        if path.is_symlink():
            raise ValueError("输出文件为符号链接")
        with ZipFile(path, "w") as archive:
            for source in [*files, root / "LICENSE"]:
                name = "LICENSE" if source.name == "LICENSE" else source.relative_to(folder).as_posix()
                entry = ZipInfo(name)
                entry.create_system = 3
                entry.external_attr = 0o100644 << 16
                archive.writestr(entry, source.read_bytes())
        with ZipFile(path) as archive:
            if archive.testzip() is not None:
                raise ValueError(f"压缩包校验失败 {path}")
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        hashes[path.name] = digest
        print(digest, path.name)
    (output / "SHA256SUMS").write_text("".join(f"{digest}  {name}\n" for name, digest in hashes.items()), encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path, help="输出目录")
    pack(ROOT, parser.parse_args().output)
