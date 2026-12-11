# 科研示意图生成与编辑 Skill — 使用与方法说明

版本 1.1.0　｜　Skill 名：`scientific-schematic-builder`　｜　入口：`SKILL.md`

## 1. 这个 Skill 做什么

把科研材料变成**可追溯、可编辑、可导出**的示意图：

```
材料（PDF / 文本 / 数据表 / 已有 SVG）
  → 证据表 sources（材料、定位、逐字引文）
  → 图模型 model.json（实体、区室、关系、图表数据）
  → 分层 SVG（文字可编辑，每个元素带 data-source）
  → PDF（矢量）/ PNG（300 dpi）
  → 校验与导出检查
  → result.json
```

它不负责统计建模、海报排版、艺术插画和论文写作。

## 2. 安装与依赖

- Python ≥ 3.8。**渲染 SVG、导出 PDF/PNG 都只需标准库**，无需安装任何第三方包。
- 导出引擎按顺序自动选择：`cairosvg`（首选，真实 SVG 栅格化/矢量化）→ `reportlab`（PDF）与 `Pillow`（PNG）→ 内置标准库后端（`stdlib-pdf` / `stdlib-png`：嵌入 TrueType 字身子集的矢量 PDF，以及带 2×2 抗锯齿的 300 dpi PNG）。前两者缺失时结果不会变成"只有 SVG"。
- 想验证无第三方依赖的路径，加 `--backend stdlib` 强制使用内置后端。
- 导出检查（可选）：`pypdf`、`Pillow`；缺失时脚本用标准库直接读取 PDF 的页面框与字体流、PNG 的宽高。
- 字体（可选）：设置环境变量 `SCIFIG_FONT_FILE` / `SCIFIG_FONT_FILE_BOLD` 指向 TTF；否则自动查找 Arial（Windows）、DejaVu Sans / Liberation Sans（Linux），中文回退到 Microsoft YaHei / Noto Sans CJK。SVG 本身只写 `font-family` 栈，打开时按本机字体替换。

## 3. 调用步骤

```bash
SKILL_DIR=/path/to/this/directory

# 1) 生成骨架
python3 $SKILL_DIR/scripts/sci_figure.py new --case-id case-01 --materials /input/materials --out /app/work/model.json

# 2) 填写 model.json（sources / entities / compartments / relations / chart / uncertainty / change_records）

# 3) 构建并导出（--case 可省略：默认读取模型里记录的 /input/case.json）
python3 $SKILL_DIR/scripts/sci_figure.py build --model /app/work/model.json --out-dir /app/output --dpi 300 --case /input/case.json

# 4) 只校验
python3 $SKILL_DIR/scripts/sci_figure.py validate --model /app/work/model.json

# 5) 编辑已有 SVG（没有 model.json 的案例）
python3 $SKILL_DIR/scripts/sci_figure.py inspect --svg input.svg
python3 $SKILL_DIR/scripts/sci_figure.py edit --svg input.svg --out /app/output/figure.svg --ops edits.json --report /app/output/edit_report.json
python3 $SKILL_DIR/scripts/sci_figure.py export --svg /app/output/figure.svg --dpi 300
python3 $SKILL_DIR/scripts/sci_figure.py result --svg /app/output/figure.svg --out-dir /app/output --case /input/case.json

# 6) 重新生成 result.json（修改了 status / note 后）
python3 $SKILL_DIR/scripts/sci_figure.py result --model /app/output/model.json --status partial --note "..."
```

`build` 与 `result` 会读取 `case.json`：`result.json` 的 `case_id` 取自案例文件，并把案例 `output_contract` 点名的每个字段补到顶层（已有内容按别名复用，例如 `editable_source` ← `main_result.editable_source`；本次运行确实产不出的字段留 `null`，并在 `provenance.output_contract.filled` 中逐项说明，不会编造）。

## 4. 输入：model.json

完整 schema 见 `schema/model.schema.json`，要点：

- `sources`：证据表，每条含 `material`（材料 id）、`locator`（页/节/行/表号）、`quote`（逐字引文）。
- `entities`：`id, label, kind, source[]`；可选 `sublabel, fill, stroke, emphasis, pos{x,y}`。
- `compartments`：`id, label, members[], source[]`（包含/定位关系）。
- `relations`：`id, from, to, type, label?, source[]`；type 取值与语法见 `rules/relationship-grammar.md`。
- `chart`（可选）：`type: bar|line, x{key,label}, y{label,unit}, series[{key,label,color?}], rows[], error{key}, value_labels, data_table, source[]`。
- `legend.items`（可选）：显式图例文字，必须与线型/数据列一一对应；省略则自动生成。
- `uncertainty`：来源未说明或矛盾的内容；`human_confirmed`：需人工核对的条目；`change_records`：每次修改。

## 5. 输出与检查

| 文件 | 说明 |
|---|---|
| `figure.svg` | 分层可编辑源文件：`layer-canvas / compartments / relations / entities / chart / legend / notes / annotations`，元素 id 形如 `ent-E1-box`、`ent-E1-text`、`rel-R2`、`rel-R2-label`、`comp-C1-box`，并带 `data-source` |
| `figure.pdf` / `figure.png` | 导出件；PDF 页面尺寸 = 画布；PNG 300 dpi |
| `validation.json` | 可追溯性校验：缺来源、未知 id、包含关系用边、图例与线型不一致、图表图例与数据列不一致、标签/数值不在引文中（警告） |
| `export_checks.json` | 导出检查：文字可编辑、无位图、图层、最小字号/线宽、PDF 尺寸/字体、色彩空间、PNG 分辨率 |
| `export_report.json` | 导出引擎（每个格式实际使用的后端）与文件 |
| `result.json` | 结构化结果，字段见 SKILL.md §4；含 `data_mapping`（数据表列 → 系列 → 图例项）与 `provenance.output_contract`（契约字段的对齐情况） |
| `edit_report.json` | 编辑已有 SVG 时的改动记录 |

## 6. 关键方法

1. **来源绑定**：所有绘制元素都引用 `sources` 中的证据 id，SVG 上以 `data-source` 属性携带，评审可从图上元素回到原文定位与逐字引文。
2. **校验先于渲染**：缺来源、引用不存在的实体、用边表示包含、图表数据列与图例不符会在渲染前报错；标签或数值不在引文中给出警告并要求人工确认，防止出现来源没有的基因名、浓度、时间点或单位。
3. **确定性布局**：最长路径分层 + 重心排序，列间距随标签长度自适应；关系标签贴近目标实体的入口段，并在放置时避开实体框、区室标签和区室边框线，放不下时改到竖直干线的另一侧或中段，避免多条边共用竖直段时标签"挂错边"或压在区室框上。
4. **数据驱动图表**：`chart.rows` 直接来自数据表，图例由 `series` 生成，图例项数与数据列数天然一致；改数据后重新 `build` 即同步重绘。`result.json.data_mapping` 逐列列出"图例文字 ← 数据列 ← 颜色 ← 非空值个数"，可直接对照数据表复核。
5. **可编辑源文件**：SVG 只用 rect / line / path / polygon / circle / text 图元，文字不转路径，不含位图；可按图层、元素 id 继续编辑。
6. **定点编辑不重排**：`edit` 只改点名的元素；改长的实体标签自动缩小字号以留在原方框内（不低于 5 pt），仍放不下时在改动记录中如实提示。
7. **无依赖导出**：没有 cairosvg / reportlab / Pillow 时，内置后端仍然产出矢量 PDF（嵌入所用字形的 TrueType 子集，文字可检索复制）和 300 dpi PNG，结果不会退化为"只有 SVG"。
8. **导出检查**：对真实导出文件做检查（不是声明），记录字体嵌入、页面尺寸、有效分辨率与色彩空间。

## 7. 最小调用示例

见 `examples/minimal/`：

- 输入：`case.json`、`materials/notes.md`、`materials/data.csv`（**示例数据，虚构，仅用于演示接口**）
- 模型：`model.json`
- 输出：`out/figure.svg`、`out/validation.json`、`out/export_checks.json`、`out/result.json`（**示意输出，不是正式案例结果**）。为了让 Skill 目录只含 UTF-8 文本文件，`figure.pdf` / `figure.png` 导出件未随目录打包；运行下面的 `build` 命令即可重新生成
- 编辑示例：`edit-ops.example.json` → `out/figure_edited.svg`、`out/edit_report.json`

```bash
python3 scripts/sci_figure.py build --model examples/minimal/model.json --out-dir examples/minimal/out --dpi 300
```

## 8. 适用场景与限制

- 适用：机制图、分子/细胞关系示意图、实验流程图、概念关系图，以及由数据表驱动的柱状图/折线图；单图或"示意图 + 图表"双面板。
- 限制：
  - 自动布局适合数十个实体以内的图；特别复杂的图可对个别实体用 `pos` 手动定位。
  - 图表支持柱状图、折线图、误差棒；散点、箱线图、热图等不在本版本范围。
  - 色彩空间为 RGB；期刊要求 CMYK 时需在出版流程中转换并在记录中说明。
  - 文本宽度按字体度量估算（CJK 全宽、拉丁字符近似），特殊字体可能出现细微偏差，请以导出 PNG 预览为准。
  - PDF 字体嵌入取决于后端能找到的 TTF；找不到时使用阅读器内置 Helvetica（仅拉丁字符）并在检查中记录为"未嵌入的标准字体"。
  - 内置标准库后端只支持 TrueType 轮廓字体（.ttf / 含 TrueType 轮廓的 .ttc），不支持 CFF/OpenType（.otf）；遇到时自动换用其它字体。

## 9. 失败处理

见 `SKILL.md` §5：材料缺失 → 不画、标 partial；描述矛盾 → 列入 uncertainty；无法判断 → association 或不画；字体缺失 → 回退字体并记录；导出失败 → 保留 SVG 并标明缺失导出件；校验错误 → 修正模型后重建，必要时 `--force` 并保留错误列表。

## 10. 自查方法

运行 `build` 后逐项查看：`validation.json`（无 errors，warnings 已处理）、`export_checks.json`（全部 pass）、`figure.png`（无重叠、标签挂在正确的边上、区室包含正确、图例覆盖所有线型）。完整清单见 `SKILL.md` §6。

## 11. 维护

- 代码：`scripts/sci_figure.py`（单文件，标准库渲染与导出，可选更高质量的导出后端）
- 规则：`rules/relationship-grammar.md`；预设：`presets/journal-presets.json`；schema：`schema/model.schema.json`
- 新增关系类型：在 `RELATION_TYPES` 与 `schema/model.schema.json` 的 enum 中同时添加，并在 rules 文档中说明语义与线型。
- 新增期刊预设：在 `presets/journal-presets.json` 中添加宽度、最小字号、最小线宽、最小 dpi 与格式，并注明依据的作者指南。
- 许可：可自由用于科研绘图与教学；引用时请提及本 Skill 名称与版本。
