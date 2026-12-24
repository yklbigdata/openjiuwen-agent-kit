# openJiuwen 通用智能体工具包

三项资产可以独立复制。引用审核用本地规则驱动两个 ReActAgent，工具护栏在模型下一轮读取前清理工具输出，兼容性诊断只需 Python 标准库即可启动。

## 接入 Agentic Hub

1. 将本目录内容放在独立 Git 仓库根目录，确保 main 分支下直接存在 skills 目录，仅提交源码、文档、清单和夹具。禁止符号链接。
2. 在 [Agentic Hub](https://agentichub.openjiuwen.com/) 打开「个人中心 → Git 源 → 从 Git 仓库批量接入」，填入可访问的仓库地址，分支选 main，技能根目录填 skills。
3. 核对三个目录名和预览类型。引用审核是 Swarm Skill，其余为 Skill。单独发布专家团或插件时使用下方脚本生成的 ZIP，引用审核选专家团，其余选插件。ZIP 根目录保留 manifest.json，排除 SKILL.md 以免类型冲突。

## 本地验证

使用 Python 3.11+，在仓库根目录执行。验证基线为 openjiuwen 0.1.20.post1。

```sh
python -m pip install '.[agents]' pytest
python -m pytest tests -v
python scripts/pack_and_verify.py --output ../kit-dist
python skills/openjiuwen-compat-preflight/compat_preflight.py --json
```

脚本检查名称、角色、清单、项目专属词、常见密钥特征和符号链接，输出三个可复现 ZIP 的 SHA-256。本地检查范围见[发布指南](https://github.com/openJiuwen-ai/skillhub/blob/develop/marketplace/publish-guide.md)，线上解析与审核结果以平台为准。每项资产的调用方式见其目录内的 README.md。

按 Apache-2.0 发布，全文见 LICENSE。再分发请保留许可证、适用的归属声明并标注修改。
