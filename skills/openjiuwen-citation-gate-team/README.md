# 引用核验专家团

在本目录运行以下任一示例。需要 openjiuwen>=0.1.20.post1。

```sh
python citation_gate.py fixtures/software_release_notes.json
python citation_gate.py fixtures/academic_lit_review.json
python citation_gate.py fixtures/enterprise_kb_qa.json
```

```python
import asyncio
import json
from pathlib import Path
from citation_gate import evaluate

data = json.loads(Path("fixtures/software_release_notes.json").read_text(encoding="utf-8"))
results = asyncio.run(evaluate(**data))
print([r for r in results if r["accepted"]])
```

- 软件文档按官方文档、发布博客、论坛分级。学术综述按同行评审、预印本、评论分级。企业问答按制度、内部百科、聊天记录分级。
- source_tiers 可传任意非空的层级名到整数的映射，数字越大越权威。省略时使用内置等级。evidence_items 各含唯一 id、url、tier、text。candidates 各含 text、evidence_id、source_url，可加 claimed_tier。prior_facts 可传历史事实字符串列表。
- 两个 ReActAgent 以本地确定性模型各调用一次批量工具。核验员检查非空正文、证据与 HTTP(S) 链接精确绑定。评论员将权威措辞视作最高级声明。检测新进展措辞时，数字集合相同且历史事实的中文单字及英文词覆盖率至少 65% 即判重复。
- 两票均接受且两次引用护栏检查通过才返回正文、编号、链接和真实等级。额外字段不进入模型或返回值。请仅在必填字段放可公开内容。规则不访问网页，也无法判定正文是否被证据语义蕴含。
