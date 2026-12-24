"""校验本套件采用的发布格式（skills/ 与 plugins/），按固定顺序和时间戳生成裸包。"""
import argparse
import hashlib
import json
import re
from pathlib import Path
from zipfile import ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1]
PACKAGES = {
    ("skills", "openjiuwen-citation-gate-team"): ("agent_group", "citation_gate.py"),
    ("skills", "openjiuwen-tool-output-guard"): ("plugin", "tool_output_guard.py"),
    ("skills", "openjiuwen-compat-preflight"): ("plugin", "compat_preflight.py"),
    ("plugins", "openjiuwen-memory-safe-plugin"): ("plugin", "memory_safe.py"),
    ("plugins", "openjiuwen-eval-holdout-plugin"): ("plugin", "eval_holdout.py"),
    ("plugins", "openjiuwen-snapshot-paginator-plugin"): ("plugin", "snapshot_paginator.py"),
}
FIXTURES_BY_PKG = {
    "openjiuwen-citation-gate-team": ("software_release_notes", "academic_lit_review", "enterprise_kb_qa"),
    "openjiuwen-eval-holdout-plugin": ("ticket_routing_eval", "doc_retrieval_eval"),
}
# 用字符类表示项目专属词，避免把被检查的字面量写进源码。
PROJECT = re.compile(r"aura[t]racer|guan[l]an|ce-b529285[c]262b|seed[_]events|it[之]家|/api/comp[a]nion", re.I)
SECRET = re.compile(
    r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY|gh[pousr]_\w{30,}|github_pat_\w{30,}"
    r"|\bsk-[\w-]{12,}|AKIA[A-Z0-9]{16}|(?i:bearer\s+[\w.-]{12,})"
    r"""|(?i:(?:password|api[_-]?key|token|secret)["']?\s*[:=]\s*["']?[\w./+-]{12,})"""
)
ROLE_LINES = re.compile(
    r"kind: swarm-skill\nroles:\n"
    r"  - id: citation-verifier\n    description: [^\n]+\n"
    r"  - id: novelty-tier-critic\n    description: [^\n]+"
)


def scan(root):
    count = 0
    for path in [root, *root.rglob("*")]:
        if path.is_symlink():
            raise ValueError(f"符号链接 {path}")
        relative = path.relative_to(root)
        if relative.parts[:1] == (".git",) or "__pycache__" in relative.parts or path.suffix == ".pyc":
            continue
        if PROJECT.search(relative.as_posix()):
            raise ValueError(f"路径含项目专属词 {path}")
        if path.is_file():
            content = path.read_bytes().decode("utf-8", "replace")
            if PROJECT.search(content):
                raise ValueError(f"文件含项目专属词 {path}")
            if SECRET.search(content):
                raise ValueError(f"疑似密钥 {path}")
            count += 1
    return count


def validate(folder):
    parent_name = folder.parent.name
    name = folder.name
    kind, entry = PACKAGES[(parent_name, name)]
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    for key, value in dict(name=name, version="1.0.0", license="Apache-2.0",
                           package_type=kind, entrypoint=entry).items():
        if manifest.get(key) != value:
            raise ValueError(f"{name} 清单字段错误 {key}")
    if parent_name == "plugins" and manifest.get("id") != name:
        raise ValueError(f"{name} 插件清单缺少匹配的 id")
    if not 1 <= len(manifest["display_name"].strip()) <= 128:
        raise ValueError(f"{name} 显示名无效")
    text = (folder / "SKILL.md").read_text(encoding="utf-8")
    front, sep, body = text.partition("\n---\n")
    header = f"---\nname: {name}\ndescription: "
    if not (re.fullmatch("[a-z][a-z0-9-]{0,63}", name) and front.startswith(header)
            and sep and body.strip()):
        raise ValueError(f"{name} 技能头或正文无效")
    description, _, roles = front[len(header):].partition("\n")
    if not description.strip() or description != manifest["description"]:
        raise ValueError(f"{name} 简介无效")
    if (kind == "agent_group" and not ROLE_LINES.fullmatch(roles)) or (kind == "plugin" and roles):
        raise ValueError(f"{name} 角色配置无效")
    files = [folder / filename for filename in ("manifest.json", "README.md", entry)]
    for stem in FIXTURES_BY_PKG.get(name, ()):
        path = folder / "fixtures" / (stem + ".json")
        json.loads(path.read_text(encoding="utf-8"))
        files.append(path)
    if any(not path.is_file() or not path.stat().st_size for path in files):
        raise ValueError(f"{name} 缺少发布文件")
    return files


def pack(root, output):
    count = scan(root)
    for group in ("skills", "plugins"):
        expected = {name for (g, name) in PACKAGES if g == group}
        actual = {folder.name for folder in (root / group).iterdir() if folder.is_dir()}
        if actual != expected:
            raise ValueError(f"{group} 目录与发布列表不一致: actual={actual} expected={expected}")
    assets = {root / group / name: validate(root / group / name) for (group, name) in PACKAGES}
    print(f"扫描 {count} 个文件，项目专属词 0，符号链接 0，常见密钥特征 0，技能头与清单通过 {len(assets)} 项")
    output.mkdir(parents=True, exist_ok=True)
    sums = []
    for folder, files in assets.items():
        path = output / (folder.name + ".zip")
        if path.is_symlink():
            raise ValueError("输出文件为符号链接")
        with ZipFile(path, "w") as archive:
            for source in [*files, root / "LICENSE"]:
                arcname = "LICENSE" if source.name == "LICENSE" else source.relative_to(folder).as_posix()
                entry = ZipInfo(arcname)
                entry.create_system = 3
                entry.external_attr = 0o100644 << 16
                archive.writestr(entry, source.read_bytes())
        with ZipFile(path) as archive:
            if archive.testzip() is not None:
                raise ValueError(f"压缩包校验失败 {path}")
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        sums.append(f"{digest}  {path.name}")
        print(digest, path.name)
    (output / "SHA256SUMS").write_text("\n".join(sums) + "\n", encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path, help="输出目录")
    pack(ROOT, parser.parse_args().output)
