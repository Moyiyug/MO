# P4-12A 机制解读：论文插图式流程图（布局函数 + 确定性 SVG + 导出嵌图）

> 对应：设计 §8.1、§9.1。前置：P4-12。规模：M（3 个提交：1 布局，2 SVG 序列化与快照字段，3 导出嵌图）。**不调用模型，不联网，不新增依赖。**
> 负责人决定（2026-10-12）：报告是“论文式文档”，**不用** `@xyflow/react` 可拖动画布。流程图做成静态竖向步骤图，像论文 Figure 一样带编号和图注；页面和导出用**同一张**图。

## 1. 目标
1. `services/mechanism/figure_layout.py`：纯函数 `layout_figure(...) -> FigureLayout`。输入一条阶段（phase）的 1～2 条路径和 `PhaseAlignment`，输出带坐标的布局（固定网格，一行一步）。**布局只在后端算一次**，前端不再算坐标。
2. `services/mechanism/figure_svg.py`：`render_svg(layout) -> str`，输出确定性的独立 SVG 字符串（同样输入 → 字节级相同输出）。
3. `ReportSnapshot.mechanism_figures: list[MechanismFigure] = []`（只新增字段），每张图含 `layout` 和 `svg`。
4. 导出的 Markdown 用 `![图 4-1 …](data:image/svg+xml;base64,…)` 嵌入同一张 SVG，后面跟图注。默认**不再输出 mermaid**；仅当 `settings.mechanism_export_mermaid=True`（默认 False）时，在 `<details>` 里附 mermaid 文本作为兜底。

## 2. 背景
- 为什么后端出图：导出是单个 `.md` 文件（`routers/report.py::export_report`，`media_type="text/markdown"`），PDF 也从它转。图必须是自包含的静态图，所以由后端生成 SVG；前端用 React 按**同一份 layout JSON** 画 `<svg>` 元素（P4-13），只负责交互，不负责排版。这样页面和导出不会“两套布局各长各的”。
- 不用 `dangerouslySetInnerHTML` 把后端 SVG 字符串塞进页面（XSS 面）；页面用 layout JSON 逐元素渲染，导出才用 SVG 字符串。
- 文本宽度不能依赖浏览器测量（后端没有字体），用**确定性的字宽估算**（§4 提交 1），前后端一致。
- 数据来源：P4-12 写入快照的 `MechanismExplainer.repos[*].paths` 和 `alignments`。

## 3. 涉及文件
| 文件 | 改动 |
|---|---|
| `apps/api/mo_api/models/mechanism_figure.py` | 新建：`FigureLayout`、`FigureRow`、`FigureCell`、`FigureEdge`、`MechanismFigure` |
| `apps/api/mo_api/services/mechanism/figure_layout.py` | 新建：字宽估算、折行、网格布局 |
| `apps/api/mo_api/services/mechanism/figure_svg.py` | 新建：SVG 序列化、样式常量 |
| `apps/api/mo_api/models/report_v3.py` | `ReportSnapshot` 加 `mechanism_figures` |
| `apps/api/mo_api/services/reader_report_pipeline.py` | 组装快照时，对每个 phase 调 `layout_figure` + `render_svg` |
| `apps/api/mo_api/services/mechanism_render.py` | 在每个 phase 小节开头插入图片和图注（替换 P4-12 留下的 `figure_md` 钩子） |
| `apps/api/mo_api/core/config.py`（实际文件以 `rg -n "mechanism_explainer" apps/api/mo_api` 为准） | 新增 `mechanism_export_mermaid: bool = False` |
| `apps/api/mo_api/tests/unit/test_mechanism_figure.py` | 新建 |
| `apps/api/mo_api/tests/fixtures/mechanism/figures/*.svg` | 新建：SVG 金样（P4-15 复用） |

## 4. 步骤

### 提交 1：布局（纯函数）
数据模型：
```python
class FigureCell(BaseModel):          # 一个步骤框
    step_id: str; repo_index: int      # 0=左栏 1=右栏
    order: int; lines: list[str]       # 已折行的标题，≤2 行
    status: StepStatus                 # confirmed / unconfirmed / template
    x: int; y: int; w: int; h: int
class FigureRow(BaseModel):
    index: int; y: int; h: int
    cells: list[FigureCell | None]     # 长度 = 栏数；None = 该仓库这一步没有对应
    diff: bool                         # 是否高亮差异（规则见下）
class FigureEdge(BaseModel):
    kind: Literal["next", "loop"]; repo_index: int
    source: str; target: str; d: str   # SVG path 数据，整数坐标
    label: str | None                  # loop 为 "循环"
class FigureLayout(BaseModel):
    figure_id: str                     # "fig-4-1"
    number: str                        # "图 4-1"
    caption: str                       # "hnswlib 与 Annoy：查询流程"
    columns: list[str]                 # 仓库名，1～2 个
    width: int; height: int
    rows: list[FigureRow]; edges: list[FigureEdge]
    desc: str                          # 无障碍长描述（见 §4 提交 2）
class MechanismFigure(BaseModel):
    phase: Phase; layout: FigureLayout; svg: str
```

布局常量（全部整数像素，写成模块级常量，前端 P4-13 原样复制到 `figureTokens.ts`）：
```python
FONT_PX = 13; LINE_H = 18
PAD = 24                 # 图四周留白
GUTTER = 28              # 左侧行号栏宽（显示 1、2、3…）
COL_W = 260              # 两栏时每栏框宽；单栏时 COL_W_SINGLE = 360
COL_GAP = 48             # 两栏间距（中间放差异标记）
HEADER_H = 32            # 栏标题（仓库名）高度
BOX_PAD_X = 12; BOX_PAD_Y = 10
ROW_GAP = 20             # 行间距，用来画向下箭头
LOOP_LANE = 24           # 每栏右侧留给回环箭头的宽度
MAX_LINES = 2            # 标题最多两行，超出用 "…"
MAX_ROWS = 16
```

算法（固定网格，不引入布局库）：
1. **行来源**：两仓时按 `alignment.step_pairs` 的顺序，每对一行；单仓时按 `order`，每步一行。超过 `MAX_ROWS` 截断，最后一行换成灰色“…其余 n 步见下方步骤表”。
2. **字宽估算** `text_width(s)`：CJK（`\u2e80-\u9fff`、全角标点）记 `FONT_PX`；ASCII 字母数字记 `round(FONT_PX*0.6)`；空格记 `round(FONT_PX*0.3)`；其他记 `FONT_PX`。只用这一套规则，前端不用 `measureText`。
3. **折行** `wrap(title, max_w)`：`max_w = col_w - 2*BOX_PAD_X - 24`（24 给序号圆点）。按字符累加，超宽就换行；ASCII 单词（`[A-Za-z0-9_.:]+`）不拆开，整词放不下才硬切。超过 `MAX_LINES` 时最后一行截断并加 “…”。`unconfirmed` 的标题后追加 “（未确认）”再折行，状态不只靠颜色。
4. **行高**：`h = max(各格 len(lines)) * LINE_H + 2*BOX_PAD_Y`；同一行两格**等高**、**顶对齐**，这就是“同一步在同一行”。
5. **坐标**：`x_col(i) = PAD + GUTTER + i*(col_w + LOOP_LANE + COL_GAP)`；`y` 从 `PAD + HEADER_H` 起逐行累加 `h + ROW_GAP`。`width = PAD*2 + GUTTER + n_cols*(col_w+LOOP_LANE) + (n_cols-1)*COL_GAP`；`height` 为末行底 + `PAD + 28`（图注不画进图里，图注在图外由 Markdown/React 渲染；28 留给图例一行）。
6. **边**：每栏内相邻两个非空格之间画竖直箭头 `M cx,y1 V y2`（中间若隔着 None 行，直接穿过占位行）。`kind=="loop"` 的边画在该栏右侧回环道：`M x+w,ys H x+w+16 V yt H x+w`，虚线，中点标 “循环”。`call` 边在图上不单独画（与 `next` 合并为竖线），避免线太乱。
7. **差异高亮** `diff=True` 的规则（只这三条，可单测）：一侧为 None；两侧 `status` 不同；两侧 `locations[0].language` 不同（比如一边 Python 一边 C++）。
8. **编号**：同一份报告内按 phase 出现顺序编号 `图 4-1`、`图 4-2`…（前缀常量 `FIGURE_CHAPTER = "4"`，见设计 §11 第 7 条）。图注模板：两仓 `"{A} 与 {B}：{PHASE_LABEL}流程"`，单仓 `"{A}：{PHASE_LABEL}流程"`。

### 提交 2：SVG 序列化 + 快照字段
SVG 结构（元素顺序固定，属性按字母序输出，坐标全是整数，不含时间戳和随机 id）：
```xml
<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 W H" width="W" height="H"
     role="img" aria-labelledby="fig-4-1-title fig-4-1-desc" font-family="..." font-size="13">
  <title id="fig-4-1-title">图 4-1 hnswlib 与 Annoy：查询流程</title>
  <desc id="fig-4-1-desc">左栏 hnswlib 共 5 步：1 随机决定层数；2 …。右栏 Annoy 共 4 步：…。第 3 行两者不同：Annoy 无对应步骤。</desc>
  <defs><marker id="fig-4-1-arrow" .../></defs>
  <g class="mo-fig-header">  栏标题（仓库名，加粗）</g>
  <g class="mo-fig-rows">
    <g class="mo-fig-row" data-row="0" data-diff="false">
      <rect class="mo-fig-diffband" .../>        仅 diff 行：整行浅底色带，左侧行号旁加 “≠” 字符
      <text class="mo-fig-rowno">1</text>
      <g class="mo-fig-step" data-step-id="hnswlib:query:1" data-status="confirmed">
        <rect rx="4" .../> <circle .../> <text>1</text> <text><tspan x= dy=>…</tspan></text>
      </g>
      <g class="mo-fig-empty"> 虚线框 + “无对应步骤” </g>    cell 为 None 时
    </g>
  </g>
  <g class="mo-fig-edges"> <path marker-end="url(#fig-4-1-arrow)" .../> </g>
  <g class="mo-fig-legend"> ── 实线框 已确认　┄ 虚线框 未确认　灰框 仅定位　▒ 差异行 </g>
</svg>
```
样式令牌（**内联到属性里**，不用 `<style>`/CSS 变量，保证导出到任何查看器、PDF、打印都一致；前端复用同一组值）：
```python
INK = "#1f2933"      # 正文、框线
MUTED = "#6b7280"    # 行号、图例、template 文字
LINE = "#9aa5b1"     # 箭头
PAPER = "#ffffff"    # 框填充
DIFF_BAND = "#fbf3e0"; DIFF_MARK = "#9a6b16"   # 差异行底色与 “≠”（灰度打印仍能分辨）
ACCENT = "#2f5d8a"   # 序号圆点（唯一的彩色）
STROKE = 1.25; DASH = "4 3"
FONT = "'Noto Sans SC','PingFang SC','Microsoft YaHei',sans-serif"
```
- `confirmed`：实线 `INK` 边框；`unconfirmed`：虚线边框 + 标题带“（未确认）”；`template`：`MUTED` 边框和文字。
- 文字全部走 `xml.sax.saxutils.escape`（含引号）；标题里的换行、控制字符先清掉。
- `<desc>` 由程序按行生成，屏幕阅读器能读出完整流程。

快照：
```python
# models/report_v3.py
mechanism_figures: list[MechanismFigure] = Field(default_factory=list)
# reader_report_pipeline.py，P4-12 组装 mechanism 之后
figures = build_figures(mechanism) if mechanism else []   # 每个 phase 一张，编号顺序 = phasesOf 顺序
```
`build_figures` 写在 `figure_layout.py`，内部调 `layout_figure` + `render_svg`。

### 提交 3：导出嵌图
`render_mechanism_markdown(m, *, figure_md, safe)`：P4-12 已留好 `figure_md` 钩子（引言之后、仓库小节之前，按 phase 顺序）。本任务实现 `figure_markdown(fig: MechanismFigure) -> str` 并在渲染器里传入，每张图输出
```markdown
![图 4-1 hnswlib 与 Annoy：查询流程](data:image/svg+xml;base64,PHN2Zy...)

*图 4-1　hnswlib 与 Annoy：查询流程。实线框为已确认步骤，虚线框为未确认，底色行表示两者在这一步不同。*
```
- base64 用标准编码、无换行。单张 SVG 超过 200KB（不应发生）时改为只放图注和“图过大，见网页版”。
- `settings.mechanism_export_mermaid=True` 时，在图注后追加 `<details><summary>流程图文本（mermaid）</summary>` + P4-12 原有 mermaid 生成逻辑；默认关闭。
- 前端页面不走这段 markdown（页面用 P4-13 组件），所以这里只影响导出和纯文本视图。

## 5. 不要碰
- 不引入任何新依赖（不加 cairosvg、graphviz、dagre、elk）；不用 `@xyflow/react`。
- 不改 `CANONICAL_SECTION_KEYS`、大纲、立场检查、发布档位。
- 不把 SVG 写进证据账本。

## 6. 测试
- `test_text_width_cjk_ascii`、`test_wrap_keeps_ascii_words_and_ellipsis`、`test_unconfirmed_suffix_in_lines`
- `test_layout_two_repos_rows_aligned`：同一行两格 `y`、`h` 相等；None 格对应行 `diff=True`。
- `test_layout_single_repo_uses_single_width`
- `test_layout_truncates_at_max_rows`
- `test_diff_rules`：三条规则各一例，其余为 False。
- `test_loop_edge_on_right_lane`：loop 的 path 横坐标都 ≥ 框右边。
- `test_svg_deterministic`：同一输入渲染两次字节相同。
- `test_svg_snapshot[hnsw_like|faiss_like|lgbm_like]`：输入是测试里手写的 3 份 `MechanismExplainer`（仿 P4-05 的夹具仓库：两仓 query、单仓 build、含 loop 与未确认），与 `tests/fixtures/mechanism/figures/<name>.svg` 金样逐字节比较；更新金样需显式环境变量 `MO_UPDATE_FIGURE_SNAPSHOTS=1`。
- `test_svg_escapes_text`、`test_svg_has_title_desc_role`、`test_svg_parses`（`xml.etree.ElementTree.fromstring` 能解析）。
- `test_export_embeds_data_uri_and_caption`；`test_export_no_mermaid_by_default`；`test_export_mermaid_when_flag_on`。
- `test_snapshot_old_payload_still_loads`（无 `mechanism_figures` 字段）。
```bash
apps/api/.venv/bin/python -m pytest -q -p no:cacheprovider apps/api/mo_api/tests/unit/test_mechanism_figure.py apps/api/mo_api/tests/unit/test_mechanism_report.py
cd apps/web && npm run test:contracts
```

## 7. 验收
- [ ] 上述用例全绿；contracts 通过（必要时把 `mechanism_figures` 类型提前加进 `types/reportV3.ts`）。
- [ ] 用浏览器直接打开 3 个金样 SVG 截图，放 `docs/maintenance/screenshots/p4/figure_*.png`：两栏对齐、差异行有底色和 “≠”、未确认是虚线、文字不溢出框。
- [ ] 用 Typora 或 VS Code 预览导出的 `.md`，图能显示。

## 8. 回滚
撤回 3 个提交；`mechanism_figures` 是可选字段，旧快照不受影响。

## 9. Grok Build 提示词
```text
你在仓库 MO 的 feature/p4-mechanism 分支。任务 P4-12A：机制解读论文插图式流程图。读 docs/maintenance/refactor-tasks/P4-12A-mechanism-figure-svg.md。
第 1 步：models/mechanism_figure.py + figure_layout.py（字宽估算、折行、固定网格、差异规则）+ 测试，提交 "P4-12A (1): ..."。
第 2 步：figure_svg.py（确定性 SVG、内联样式、title/desc）+ 快照字段 + 金样 SVG 测试，提交 "P4-12A (2): ..."。
第 3 步：导出 markdown 嵌入 data URI 图片和图注，mermaid 默认关闭，提交 "P4-12A (3): ..."。
不加新依赖，不用 @xyflow/react，不调用模型。
```
