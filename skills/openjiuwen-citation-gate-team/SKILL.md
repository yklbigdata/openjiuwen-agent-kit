---
name: openjiuwen-citation-gate-team
description: 核查引用绑定、旧事实翻新和来源层级夸大
kind: swarm-skill
roles:
  - id: citation-verifier
    description: 核查证据编号和来源链接
  - id: novelty-tier-critic
    description: 核查事实新颖性和来源等级
---

# 引用核验专家团

输入含证据和候选的 JSON，运行 python citation_gate.py 文件名。只采用 accepted 为真的结果，保留编号和原始链接。拒答时展示 reasons。
