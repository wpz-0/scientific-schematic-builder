# 关系语法与图面规则（rules/relationship-grammar.md）

本文件是 `sci_figure.py` 渲染与校验所依据的绘图语法。Agent 抽取关系时按此表选择 `type`，审稿人核对时也按此表读图。

## 1. 关系类型（线型语法）

| type | 含义 | 图形 | 方向 | 典型原文线索 |
|---|---|---|---|---|
| `activation` | 促进、激活、磷酸化、上调、诱导 | 实线 + 实心箭头，箭头在 `to` 端 | from → to | activates, promotes, phosphorylates, up-regulates, induces, increases |
| `inhibition` | 抑制、敲低、阻断、降低 | 实线 + T 形端，T 形在 `to` 端 | from ⊣ to | inhibits, suppresses, knockdown, reduces, blocks |
| `binding` | 直接结合、形成复合物，无方向 | 实线，无端点 | 无 | binds, interacts with, forms a complex with |
| `association` | 相关或未说明机制的联系 | 点线，无端点 | 无 | associated with, correlates with, linked to |
| `sequence` | 流程/时序先后 | 实线 + 箭头，箭头指向后一步 | from → to | then, followed by, before/after, step 1/2 |
| `transformation` | 转化、转运、生成 | 实线 + 箭头，箭头指向产物 | from → to | converts to, is transported to, produces, gives rise to |
| `regulates` | 方向已知、机制未说明 | 点线 + 箭头 | from → to | regulates, controls（未说明促进或抑制时**不要**猜成 activation/inhibition） |
| `uncertain` | 来源明确标注为推测/待验证 | 虚线 + 箭头 | from → to | may, might, proposed, hypothesized, remains to be determined |

禁止：用边表示包含/定位关系（应使用 `compartments`）；把"regulates"猜成激活或抑制；给无方向的结合关系加箭头。

## 2. 区室（compartments）

- 表示包含、定位、分组：细胞核、细胞膜、某个样本组、某个流程阶段。
- `members` 必须是实体 id；区室自动包围成员并留出 3 mm 边距；标签在左上角。
- 区室之间只能**嵌套**或**不相交**；部分重叠会在 `validation.layout_warnings` 中报出。
- 区室必须有 `source`（例："SUBSTRATE3 is located in the nucleus"）。

## 3. 实体形状（kind）

| kind | 形状 | 用途 |
|---|---|---|
| protein / gene / molecule / cell / other | 圆角矩形 | 分子、细胞、概念实体 |
| process / step / sample / dataset | 直角矩形 | 步骤、处理、样本、数据 |
| condition | 菱形 | 判断/条件 |

实体 `label` 用来源写法；可加 `sublabel`（灰字，放在框下方）补充来源中的限定语。

## 4. 布局规则（脚本自动执行）

1. 分层：按关系方向做最长路径分层，from 在左、to 在右；同一层按相邻层节点的重心排序减少交叉。
2. 列间距取 16 mm 与"最长关系标签 + 5 mm"中的较大者，保证标签放在竖直段右侧时不压到下一列实体。
3. 关系标签放在进入目标实体的水平段上方，与目标一一对应；若与实体框、区室标签或其它标签重叠，依次尝试上/下平移和左侧放置，取碰撞最少的位置。
4. 同层关系从下方绕行，反向关系从上方绕行，自环不画（校验警告）。
5. 区室包围成员并自动留白；嵌套区室先画大的。
6. 有数据图表时自动分成 a（示意图）b（图表）两个面板，面板标签加粗。

## 5. 图例规则

- 示意图图例由**实际画出的关系类型**自动生成（每种线型一项），不会出现图例有线型而图中没有、或反之的情况。
- 图表图例由 `chart.series` 自动生成，项数与数据列数一致，颜色按色盲友好调色板顺序分配，可按 series 指定颜色。
- 若在 `legend.items` 中显式给出文字，校验会检查其与实际线型/数据列一一对应。

## 6. 导出检查规则

| 检查项 | 通过标准（generic 预设；期刊预设见 presets/journal-presets.json） |
|---|---|
| 文字可编辑 | SVG 中存在 `<text>`，文字未转路径 |
| 无位图 | SVG 内无 `<image>` |
| 图层 | canvas / relations / entities / legend / annotations 图层存在 |
| 最小字号 | ≥ 5 pt（按画布宽度 mm 计算） |
| 最小线宽 | ≥ 0.25 pt |
| PDF 页面尺寸 | 与画布尺寸一致（±1 mm） |
| PDF 字体 | 嵌入（标准 14 号字体由阅读器提供，可接受但记录） |
| 色彩空间 | RGB；期刊要求 CMYK 时需另行转换并记录 |
| PNG 分辨率 | 有效 dpi ≥ 300 |
