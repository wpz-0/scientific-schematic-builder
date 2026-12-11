---
name: scientific-schematic-builder
description: 从科研材料（论文 PDF/文字、数据表、已有 SVG）生成或编辑可追溯、可编辑的科研示意图：机制图、关系示意图、流程图和由数据表驱动的图表。输出分层 SVG 源文件（文字可编辑）、PDF/PNG 导出件、来源定位与导出检查记录，以及 result.json。当用户要求画机制图/示意图/流程图/通路图、把文字描述或论文内容整理成图、根据数据表绘图并保证图例一致、修改已有示意图但保留其它元素、或要求可编辑源文件与期刊合规导出时使用。不用于统计方法选择、海报/封面版式设计、艺术插画和论文写作。
---

# 科研示意图生成与编辑（source-bound schematic）

本 Skill 把"材料 → 证据 → 图模型 → 可编辑 SVG → PDF/PNG → 检查 → result.json"做成一条可复核的链路。
**原则：图上每个实体、关系、数值和单位都必须能回到来源材料的逐字引文；来源没有的，不画，写进 `uncertainty`。**

脚本位置（相对本 SKILL.md 所在目录）：`scripts/sci_figure.py`
模型 schema：`schema/model.schema.json`；导出预设：`presets/journal-presets.json`；绘图语法：`rules/relationship-grammar.md`。

## 0. 适用判断

| 输入 | 做法 |
|---|---|
| 文字描述 / 论文正文 / 图注（md、txt、pdf 抽取文本） | 抽取实体与关系 → 机制图 / 关系示意图（本 Skill 主路径） |
| 数据表（csv、xlsx 导出的 csv、表格文本） | `chart` 字段驱动柱状图 / 折线图，图例由数据列自动生成 |
| 已有 SVG（需要改标签、方向、样式） | `inspect` → `edit` 定点编辑 → `export`，其余元素原样保留 |
| 材料缺失、互相矛盾、无法判断 | 不要补造：在 `result.json` 中分别标明缺失/矛盾/无法判断，并只画能确认的部分 |

不负责：统计检验与数值建模、海报/封面排版、艺术插画、论文写作。

## 1. 执行流程（每个案例按此顺序，尽量少的往返）

工作目录：`/app/work`；最终产物目录：`/app/output`。输入：`/input/case.json` 与 `/input/task.md`（材料按案例给出的路径读取，PDF 用平台提供的 pdf-text-tool 或 `pypdf` 抽取并记录页码）。

**第 1 步：读输入。** 读 `case.json`（含 `case_id`、任务说明、材料清单、可能的 `output_contract`）和 `task.md`。记下 `case_id` 与 output_contract 的字段名；`result.json` 必须包含这些字段。

**第 2 步：读材料，建立证据表。** 逐份读材料。对图上要出现的每个实体、关系、区室、数据表，记录：
`来源 id` → `材料文件`、`定位（页码/章节/行号/表号/图注）`、`逐字引文`。
引文必须是从材料复制的原句（可以截取，但不能改写）。证据表就是 `model.json` 的 `sources`。

**第 3 步：抽取实体与关系（按 `rules/relationship-grammar.md`）。**
- 实体：名称用来源中的写法（基因名、蛋白名、化合物、处理、样本、步骤）。
- 关系类型只能取：`activation`（促进/激活/磷酸化/上调，箭头指向被作用方）、`inhibition`（抑制/敲低/降低，T 形端在被抑制方）、`binding`（直接结合，无方向）、`association`（相关/未指明机制，点线）、`sequence`（流程先后）、`transformation`（转化为/转运到）、`regulates`（方向已知、机制未说明）、`uncertain`（来源中标注为推测）。
- 包含/定位关系（"位于细胞核""包含三个步骤"）用 `compartments`（虚线框）表达，**不要**用边表示包含。
- 方向：`from` 是作用方，`to` 是被作用方。"A 抑制 B" → from A, to B, type inhibition。
- 每个实体/关系/区室都必须带 `source` 列表；拿不准的关系放 `uncertain` 或不画。

**第 4 步：数据图表（如案例含数据表）。** 把表格逐行抄入 `chart.rows`（不要改数值、不要补行），`chart.series` 与表中的数据列一一对应，`chart.y.unit` 写表头单位，`chart.data_table` 写数据文件相对路径，`chart.source` 引用数据表的证据。图例由 series 自动生成，因此图例项数与数据列数始终一致。改数据只需改 `rows` 后重新 build。

**第 5 步：写模型并构建。** 先生成骨架：
```bash
python3 <SKILL_DIR>/scripts/sci_figure.py new --case-id <case_id> --materials <材料目录> --out /app/work/model.json
```
填好 `sources / entities / compartments / relations / chart / uncertainty` 后：
```bash
python3 <SKILL_DIR>/scripts/sci_figure.py build --model /app/work/model.json --out-dir /app/output --dpi 300 --case /input/case.json
```
`build` 一次完成：校验 → 布局 → 写 `figure.svg` → 导出 `figure.pdf`、`figure.png` → 导出检查 → 写 `validation.json`、`export_checks.json`、`export_report.json`、`result.json`。
导出不需要安装任何第三方包：没有 cairosvg / reportlab / Pillow 时自动使用内置后端，PDF 与 PNG 照常生成；不要因为"缺依赖"而放弃导出或把 status 直接写成 partial。
退出码：0 = complete；2 = partial（有警告或导出检查未通过）；1 = 校验失败（未渲染）。

**第 6 步：检查图面。** 阅读 `validation.json` 的 warnings 和 `export_checks.json`，并查看 `figure.png`（预览）。重点看：
实体框是否重叠、关系标签是否贴在对应的边上且没有压在区室框或其它文字上、区室框是否包含其成员且不与其它区室部分重叠、图例是否覆盖所有用到的线型、图中文字是否全部来自材料。需要调整时：
- 调整实体顺序/层次：修改 `entities` 的 `kind`，或给个别实体设置 `pos: {"x":..,"y":..}`（mm，画布坐标）手动定位；
- 调整画布：`figure.width_mm / height_mm`（双栏 183 mm、单栏 89 mm，高度按内容）；
- 文字太长：在 `label` 中保留来源写法，必要时用 `sublabel` 放补充说明。
每次修改都在 `change_records` 追加一条 `{"element","change","reason","source"}`，然后重新 `build`。

**第 7 步：核对 `result.json`。** `build` 已生成，并且已读取 `case.json`：`case_id` 取自案例文件，`output_contract` 点名的每个字段都已补到顶层。打开 `provenance.output_contract.filled` 看一眼：
值为 `null: …` 的字段表示本次运行确实产不出该内容——不要编造，在 `status_note` / `uncertainty` 中写明原因。若案例没有 `case.json` 或读取失败，按 `case.json` 的字段手工补齐（保留 `case_id`、`status`、`main_result`、`sources`、`evidence`、`validation`、`export_checks`、`uncertainty`、`change_records`、`human_confirmation` 这些键）。把 `human_confirmed` 填上需要人工确认的条目（例如标签是改写而非原文）。改过 `status` 或说明后用 `result --model … --case /input/case.json` 重新生成，保证字段仍与契约一致。

## 2. 输出目录约定（/app/output）

| 文件 | 内容 |
|---|---|
| `figure.svg` | 可编辑源文件：分层 `<g id="layer-…">`（Canvas/Compartments/Relations/Entities/Chart/Legend/Notes/Annotations），文字为 `<text>`，每个元素带 `data-source="S1,S2"`；无位图 |
| `figure.pdf` / `figure.png` | 导出件：PDF 矢量、页面尺寸 = 画布；PNG 300 dpi（可按预设调整） |
| `model.json` | 图模型（与 SVG 同源的"数据"），改图先改它 |
| `validation.json` | 来源可追溯性校验：错误 / 警告 |
| `export_checks.json` | 导出检查：文字可编辑、无位图、图层、最小字号、最小线宽、PDF 页面尺寸、字体嵌入、色彩空间、PNG 有效分辨率 |
| `export_report.json` | 导出引擎（每个格式实际使用的后端：cairosvg / reportlab / Pillow / 内置标准库后端）与文件列表 |
| `result.json` | 结构化结果（见 §4）；含 `data_mapping`（数据表列 → 系列 → 图例项）和 `provenance.output_contract`（契约字段对齐情况） |
| `edit_report.json` | 仅在编辑已有 SVG 时：每个改动的元素 id、前后值、来源、原因 |

## 3. 编辑已有 SVG（保留来源的定点编辑）

```bash
python3 <SKILL_DIR>/scripts/sci_figure.py inspect --svg input.svg
```
列出图层、分组、所有文字元素 id 与 `data-source`。然后写一个编辑操作列表（JSON 数组）：
```json
[
  {"op": "replace_text", "old": "原文标签", "new": "新标签", "source": "S1", "reason": "按来源第3页更正名称"},
  {"op": "set_text", "id": "ent-E2-text", "text": "新标签", "source": "S1", "reason": "..."},
  {"op": "set_source", "id": "rel-R1", "source": "S2", "reason": "补充证据定位"},
  {"op": "set_attr", "id": "rel-R1", "attr": "stroke-dasharray", "value": "2.2,1.4", "reason": "来源未证实该直接作用，改为虚线"},
  {"op": "delete", "id": "ent-E5-box", "reason": "该实体未在来源中出现"}
]
```
```bash
python3 <SKILL_DIR>/scripts/sci_figure.py edit --svg input.svg --out /app/output/figure.svg --ops edits.json --report /app/output/edit_report.json
python3 <SKILL_DIR>/scripts/sci_figure.py export --svg /app/output/figure.svg --dpi 300
python3 <SKILL_DIR>/scripts/sci_figure.py result --svg /app/output/figure.svg --out-dir /app/output --case /input/case.json
```
`edit` 只改被点名的元素，其余节点、属性、顺序原样保留；每个改动都进 `edit_report.json`。实体标签改长后会自动缩小字号以留在原方框内（不低于 5 pt），放不下时在改动记录的 `reason` 中提示。
没有 `model.json` 的编辑案例，用最后一条 `result --svg` 命令直接生成 `result.json`（改动记录、导出件信息、图层与文字可编辑性都会写入）；若案例同时提供了模型，改模型后重新 `build` 的布局更整齐。

## 4. result.json 字段

```json
{
  "schema": "sci-figure-result/v1",
  "case_id": "与 case.json 一致",
  "status": "complete | partial | failed",
  "status_note": "partial/failed 时说明缺什么、哪一步受限",
  "input": {"case_json": "...", "task_md": "...", "materials": [{"id","path","type","note"}]},
  "main_result": {
    "figure": {"id","title","width_mm","height_mm","preset"},
    "editable_source": {"path","format","text_editable","layers","raster_images"},
    "exports": [{"path","format","engine","bytes","page_mm","pixels","effective_dpi","fonts","color_space"}],
    "model": {"path","sha256","schema"}
  },
  "sources": {"S1": {"material","locator","quote"}},
  "evidence": [{"element","kind","label","sources"}],
  "provenance": {"generator","generated_at","layout","export_engine"},
  "validation": {"ok","errors","warnings","layout_warnings"},
  "export_checks": [{"check","result","detail"}],
  "data_mapping": {"data_table","x","y","n_rows","series":[{"legend_label","column","color","n_values"}],"legend_items","legend_matches_series"},
  "uncertainty": ["来源未说明的机制、无法判断的关系……"],
  "change_records": [{"element","change","reason","source"}],
  "human_confirmation": ["需要人工核对的条目"]
}
```

## 5. 异常处理

| 情况 | 处理 |
|---|---|
| 材料文件不存在或为空 | 不画该材料相关内容；`status` 设为 `partial`，在 `status_note` 和 `uncertainty` 写明文件名与缺失情况 |
| 两份材料对同一关系描述矛盾（如一处激活一处抑制） | 两种说法都列入 `uncertainty` 并附各自来源；图中按更直接/更新的来源画，并用 `uncertain` 线型或 `status_note` 标明争议；不要自行取舍后当作确定结论 |
| 关系方向或类型无法判断 | 用 `association`（无方向点线）或不画；写入 `uncertainty` |
| 图例与数据不符 / 数据列缺失 | `build` 校验会报错；按错误提示补齐 series/rows 后重建，不要手工改 SVG 绕过校验 |
| 字体缺失 | 找不到可用的 TTF 时，PDF 退回阅读器内置 Helvetica（仅拉丁字符）并在 `export_checks.json` 记录；可在模型运行前设置 `SCIFIG_FONT_FILE`（常规）/`SCIFIG_FONT_FILE_BOLD`（粗体）指向 TTF，或在 `uncertainty` 说明哪些字符无法显示 |
| 导出引擎不可用（无 cairosvg、无 reportlab/Pillow） | 不需要处理：脚本自动改用内置标准库后端，PDF（嵌入字体子集）与 PNG 照常生成，`export_report.json` 的 engine 会写明 `stdlib-pdf` / `stdlib-png`。只有内置后端也报错时才标 `partial`，并把 `engine_errors` 写进 `status_note` |
| 校验错误（缺来源、未知实体、包含关系用边表示） | 按提示修正模型后重建；确需强制渲染用 `--force`，并在 `result.json` 中保留错误列表 |
| 预算紧张（模型请求 64 次、900 秒） | 材料抽取和模型填写各用 1–2 次请求完成；`build` 一次出全部产物；只在检查发现问题时重建 |

## 6. 自查清单（提交 result.json 前）

- [ ] 每个实体、关系、区室、图表都有 `source`，且 `sources` 中每条都有 `locator` 与逐字 `quote`
- [ ] `validation.json` 无 errors；warnings 已逐条处理或写入 `human_confirmed`
- [ ] 抑制画成 T 形端在被抑制方；包含用虚线区室框；先后用 `sequence`
- [ ] 图中没有任何来源没有的名称、浓度、时间点、单位
- [ ] 图例覆盖所有线型，图表图例项数 = series 数
- [ ] `export_checks.json` 全部 pass；SVG 文字为 `<text>`，无 `<image>`；`figure.pdf` 与 `figure.png` 都已生成
- [ ] `result.json` 含 `case_id` 及 output_contract 的全部字段（`provenance.output_contract.filled` 中没有未说明的 `null`）；`status` 如实
- [ ] 每次改动都有 `change_records`

## 7. 依赖

- 必需：Python ≥ 3.8 标准库（渲染、PDF/PNG 导出、导出检查全部可用）
- 可选（画质更好）：`cairosvg`；或 `reportlab`（PDF）与 `Pillow`（PNG）
- 可选（导出检查更细）：`pypdf`、`Pillow`
- 字体：`SCIFIG_FONT_FILE`、`SCIFIG_FONT_FILE_BOLD` 指向 TTF；否则自动查找 Arial / DejaVu Sans / Liberation Sans，中文回退 Microsoft YaHei / Noto Sans CJK

更多说明（安装、方法、限制、示例）见 `README.md`。
