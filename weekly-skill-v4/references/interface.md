# 使用、复现与维护

## 环境

本目录可直接复制为 /skills/weekly-skill。核心读写使用 Python 3.10+ 标准库。只读可信、已检查的本地图稿，不执行材料内代码。脚本和示例均随包提供。运行目录 /app/work，默认输入 /input，输出 /app/output。所有路径均可用 --input、--spec、--out、--index 覆盖。相对材料路径从输入目录解析，custom 相对 spec。不要在源目录写输出。建议清洁环境按需安装，先探测平台预装资源。

```sh
python3 -m pip install 'Pillow>=10' 'PyMuPDF>=1.23' 'playwright>=1.43'
python3 -m playwright install chromium
fc-list :lang=zh family | head
fc-match 'Noto Sans CJK SC'
```

已有 chromium 可用 CHROME_BIN 指明可执行文件，或使用 Node 18+ 可解析的 playwright 包。Debian 可安装 fonts-dejavu-core fonts-noto-cjk fontconfig poppler-utils，运行 fc-cache -f。检查字体许可与实际字体替代。无需网络即可使用预装工具，平台限时下不要盲目下载。导出按 Python Playwright、Node Playwright、Inkscape、CairoSVG、PyMuPDF 顺序尝试，可设 FIG_ENGINE 为 playwright、node、inkscape、cairosvg、pymupdf 之一。复杂 SVG 优先浏览器或 Inkscape。最后一种按 96 CSS px/in 处理，样式、物理单位和字形支持有限。复查真实 PDF、PNG 与源图的尺寸、字体、端点及布局，将具体发现写在 review.fallback_check。仍有偏差则换引擎或标 partial。Pillow 与 PyMuPDF 用于附加检查。若失败，读 audit.json 的 attempts，换引擎或使用平台实际渲染器重导并单独记录，勿将缺失检查称为通过。

## 共用接口

先阅读 ../examples/spec.json 与 ../examples/edit.json。build 每次从真实文件生成，spec 是可编辑 JSON，重复修改前保留上一版。一个案例可多次调用处理不同变体。

- title、subtitle、caption、font 为标题、副标题、描述与字体栈。stem 默认 figure。dpi 默认 300。width_mm、height_mm 设置物理尺寸，width_px、height_px 指 CSS 尺寸。只给宽度则等比缩放，双维度按 viewBox 居中留白。PNG 目标宽 P 像素时设 width_px=P×96/dpi。target_pixels 可写 [宽,高] 检查。min_pt 默认 6.5，在改尺寸时检测。required_font 对照 PDF 基础字体名。edit 与 custom 保留 SVG 自身尺寸，需在源内按需求设置。
- refs 为 ID 到来源的映射。每条给 file 和 loc，如物理页、图号、行号或表号。正文给 quote，PDF 另给从 1 开始的 page。脚本按 NFKC 去空白定位。图内证据给 visual=true 和 observation，人工比对后写入 review。CSV/TSV 可给 data=true，哈希仅标识版本。图、表、实体、关系、区室、变更记录各带 refs 数组。带单位和条件的文字也应定位。输入本身在 case.json 时直接引用相应字段。可使用绝对路径读取指定资源。
- conclusion 填科学回答。changes 为带 id、reason、refs 的版本记录数组。version、uncertainty、human_confirmation、review 分别记录版本、剩余疑点、真实人工确认状态、实际核查。只有完成复核后才显式给 status。result 为合并进结果根的字典，可指定契约规定的 main_result、evidence 等结构。case_id 必须和输入完全一致，状态出现问题时回到 partial。
- recipe.json 保存原始参数，evidence.json 保存对象、来源哈希、定位检查、数据或路由、版本与修改。audit.json 包含输出检查与原始契约。audit 比对输入和输出文件哈希及常见契约字段。它不证明科学正确，不替代完整 JSON Schema 验证。若有正式 schema 可用 jsonschema 验证。脚本报错时修正原因重新运行，核对 result.json 和每个实际文件，不提交陈旧版本。

## 选择模式

**关系、机制和流程**。最小结构在 spec 根使用 nodes、edges。若有多图，在 panels 数组放各自带 title 的关系图或数据图，自动纵排。节点与边 ID 全局唯一。各面板内部生成的保留 ID 以 p0-、p1- 等开头。坐标见 evidence.json，组合时加 offset_x 和 offset_y 再应用 viewBox。每个节点给 id、label、refs，可给 sub、kind、row、col，行列从 0 起且不能重占。kind 取 condition、sample、step、readout、gene、rna、protein、complex、receptor、cell、family、metabolite、other。groups 为带 label、refs 的区室数组，row 决定归属，每行一个区室，也可用 band 指定名称。membranes 为需要膜示意的行号。深层嵌套改用 custom。

每条边给 id、from、to、type、refs，可给 note、label、condition、uncertain。类型有 activate、inhibit、bind、associate、unknown、regulate、recruit、phosphorylate、ubiquitinate、modify、transport、express、convert、flow、process、cause、reversible、increase、decrease。参看 science.md。符号未知用 regulate，方向也不明用 unknown，假说用 uncertain=true。names 字典按 kind 或 type 翻译图例，legend_title 指定图例标题。短标签优先。脚本先排近邻，搜索折线路径，对穿框、重线、交叉和折弯加罚，报告冲突。先调行列，必要时给边 points 数组指定完整正交折线。节点中心见 centers，左右端口偏移 98，上下偏移 40。共享线或端口相接仍须目检。

**实表联动**。chart 给 file、kind、x、y、xlabel、ylabel、refs。UTF-8 CSV 或 TSV，默认首行唯一表头，x 为列名，y 为有序列名数组，最多六列。kind 为 bar、line 或 scatter。空字段、NA、N/A 留空，缺值不连线。负数与真零分开。可选 colors 六位十六进制颜色数组、delimiter 和 legend，提供的 legend 必须与 y 同序。observations 给出原始值、从 1 开始的数据记录号、列名、颜色、图元 ID 与坐标。若需将数值绑定到节点，给该节点引用的来源加 `"cell":{"record":1,"column":"Probe A","node":"x"}`，图中增加 `"scale":{"domain":[-1,3],"label":"Signal (mV)"}`，重绘自动取值。超出域需复核，灰色为缺测。复杂表、工作簿先按真实 sheet 与单元格导出无损数据，保留原文件定位和转换代码。多条件长表、置信区间、非线性坐标和精确复刻用 custom，禁止擅自简化。

**局部编辑**。edit 为原 SVG 路径，expected_sha256 可锁定版本。changes 每条加 old、new，为原 UTF-8 源中唯一的、互不重叠的字面片段。重复文本用附近 ID 或完整标签消歧。protect 列出必须原样保留的子树 ID，preview_original=true 同时导出原图。原文件保留为 original.svg，修改范围为原字节左闭右开区间。对照保留字节、变动 ID、祖先节点和图例引用，必要时比较两版同尺度像素差异。无 ID 时保留原局部字节和可定位描述。external href、脚本、事件属性、DOCTYPE 等需先审查并制作安全副本，记录预处理。程序检查不能代替隔离环境。

**定制图**。自编生成程序放 work。使用原数据和能保留文本的矢量工具，例如 Matplotlib 设置 svg.fonttype 为 none、pdf.fonttype 为 42。给图元稳定 gid 和清晰图层。以 custom 指向生成的自包含 SVG，claims 数组逐项给 id、refs、note，mapping 给出绘图规则和逐项值，仍通过 build 导出核验。原件为 PPTX 等时保留原生编辑格式及原稿，用相应编辑器仅修改目标对象，另导出 SVG 及预览。位图不能直接恢复原文字层，记录重建与原件的差异。非 RGB、EPS 或 TIFF 另行按实际要求处理并用相应工具检查色彩配置、字体和分辨率。

## 维护和可复查改进

此版本以原作者公开的 [示意图项目](https://github.com/wpz-0/scientific-schematic-builder) 为任务背景，图元、索引和渲染模块改编自同一作者的 [生物通路绘图工具](https://github.com/wpz-0/bio-pathway-diagram-skill/tree/main/weekly-skill-v2)。使用本包无需下载旧版。合成示例只测试接口。运行 scripts/selftest.py 可检查原表变更、负数、非等距轴、缺测、错误引用、图例冲突、局部保留与真实导出。测试把一条读数从 2 改为 1，在同一尺度下验证只有 p1-obs-0-1 位置改变，旧版审核应识别输入版本过期。演示针对手抄数据漂移和整图重绘风险，不提供平台质量增益估计。扩展关系类型时同步更新 diagram.py 的 KEY、图例、科学定义和回归测试。
