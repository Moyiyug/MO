# P5-11 卡片核对与模板回退（纯函数）

> 设计：[../2026-10-14-paper-research-design.md](../2026-10-14-paper-research-design.md)。分支：`feature/p5-papers`。代码根目录 `apps/api/mo_api/`。
> 对应：设计 §7.7 校验部分、R7、R9。前置：P5-10。规模：M（1 个提交）。
> **测试规则：**CI 额度用完了，只在本地跑本任务 §6 的相关测试；全套只在阶段结束或合并前跑（设计 §12）。测试一律离线（respx / 假网关 / 假嵌入），不发起真实网络或付费调用。

## 1. 目标
新建 `services/papers/validate.py`：把 `CardDraft.raw` 变成 `PaperCard`。每条引文回原文核对，数字必须出现在引文里，没核对上的字段不进报告正文；全部不行就退回模板卡。**这是"不编造"的最后一道关。**

## 2. 背景
- 原文 = `PaperText.joined()`（P5-09）。
- 思路同 P4-09 `services/mechanism/validate.py`：服务端说了算，模型只是提议。

## 3. 涉及文件
| 文件 | 改动 |
|---|---|
| `services/papers/validate.py` | 新建 |
| `tests/unit/test_paper_card_validate.py` | 新建 |

## 4. 步骤（提交 1）
```python
NUM_RE = re.compile(r"\d+(?:[.,]\d+)?%?|\d+(?:\.\d+)?[x×]")

def norm(s: str) -> str:   # 小写；"-\n" 去掉；连续空白→一个空格；统一引号和破折号
def locate_quote(quote: str, source: str, *, min_ratio: float = 0.85) -> str | None:
    """norm 后是子串 → 返回原文中对应原句；否则在 source 里滑窗（窗口长度=len(quote)±20%，步长 40 字符）用
       difflib.SequenceMatcher(None, a, b, autojunk=False).ratio() 找最好的，≥min_ratio 返回该原文窗口（修剪到句子边界）；否则 None。
       quote 少于 20 个字符一律 None（太短没法证明）。"""
def numbers_in(s: str) -> set[str]: ...   # 去掉千分位逗号，统一小数点
def check_field(raw: dict, source: str) -> CardField | None:
    # 三个子字段都空 → None
    # text 截到 400，quote 截到 300；locate_quote 成功 → verified=True、quote 替换为原文原句
    # text 里的数字 ⊄ quote 里的数字 → text 改为 f"见原文：{section or '正文'}"（verified 不变）
def check_numbers(items: list[dict], source: str) -> list[KeyNumber]:
    # quote 核对不过 → 丢；value 的数字不在 quote 里 → 丢；最多 5 条；metric/value/setting 截断到模型上限
def template_card(record: PaperRecord, kind: FulltextKind, paper_key: str) -> PaperCard:
    # 摘要按句切（". " 后跟大写或结尾）；problem=第 1 句、method=第 2~3 句，text 写 "原文摘录：" + 英文句子，quote=同句，verified=True（就是原文）
    # 其他字段 None，key_numbers=[]，status="template"
def build_card(draft: CardDraft, record: PaperRecord, text: PaperText, paper_key: str) -> PaperCard:
    # draft.error == MODEL_ERROR 或 raw 为空 → template_card
    # 逐字段 check；problem 和 method 都不是 verified → template_card（但保留已核对的 key_numbers）
    # 全部字段 verified → "extracted"；部分 → "partial"
    # cost_tokens = draft.usage 合计
```

## 5. 不要碰
不改 P5-10。

## 6. 测试
- `test_locate_exact_and_whitespace_variants`、`test_locate_fuzzy_above_threshold`、`test_locate_rejects_paraphrase`（改写过的句子 ratio < 0.85）、`test_locate_short_quote_rejected`。
- `test_text_number_not_in_quote_replaced`（text 写 "提升 3 倍"，quote 里没有 3）。
- `test_key_number_dropped_when_value_missing`、`test_key_numbers_capped`。
- `test_all_unverified_falls_back_to_template`、`test_model_error_template`、`test_template_sentences_from_abstract`。
- `test_status_extracted_vs_partial`。

```bash
apps/api/.venv/bin/python -m pytest -q -p no:cacheprovider apps/api/mo_api/tests/unit/test_paper_card_validate.py
```

## 7. 验收
- [ ] 测试通过；任何 `verified=True` 的 `quote` 在 `norm` 后都是原文子串（加一个 hypothesis 风格的循环测试：随机抽 20 个原文句子做 quote，全部通过）。

## 8. 回滚
删除新增文件。

## 9. Grok Build 提示词
```text
任务 P5-11：按 docs/maintenance/refactor-tasks/P5-11-card-validation-and-fallback.md 实现 services/papers/validate.py（引文回原文核对、数字必须在引文里、不过就模板卡）和 §6 的测试。纯函数。提交 "P5-11: validate paper cards against source text"。
```
