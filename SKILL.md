---
name: scientific-figure-series
description: Unify a supplied series of scientific figures through confirmed asset reuse, role-based object/icon styles, colors and typography, including an added or replaced figure that must follow the same rules. Use when actual figure files, scientific object definitions, permitted assets, a reference style or explicit style rules, and an output contract are provided. Do not use for a single-image local patch, text-only or bilingual correction, redrawing a chart from raw data, inferring new scientific relationships, or creating an unrelated illustration from a text prompt.
---

# 科研系列图的素材与风格统一

## 目标与边界

把案例给定的多张图稿处理为可继续扩展的同一系列：同类对象采用一致画法、图标、配色和字体；指定素材准确复用；新增或替换图沿用同一配置。交付实际图稿、素材对应关系、样式配置和满足当前 `output_contract` 的 `result.json`。

科学内容来自案例，不由模型补造。保留每图的对象与节点数量、科学文字、连接和指向、布局方向及案例指定的其他内容。颜色若承担分组、数值、显著性或实验条件编码，就是科学内容，不能为了外观统一而改色。单图局部修改、纯文字双语修正和原始数据重绘不属于本 Skill。

## 1. 读取案例并建立逐图清单

1. 读取 `/input/case.json`、运行时 `task.md`、`environment/resources.yaml` 和实际输入文件。逐一打开图稿、参考图与素材，不按文件名猜内容。
2. 提取 `case_id`、图稿数量与标识、每图对象及节点、布局方向、必须保留的科学内容、指定素材及数量、参考样式、待增补或替换关系、文件格式和 `output_contract` 的全部字段。
3. 在 `/app/work` 建立逐图清单：来源文件、对象/节点及文字、允许统一的视觉属性、锁定的语义编码、素材使用位置、是否新增/替换、预期 SVG/PNG 和其他交付文件。案例给出的 `source_svg` 是权威源图，manifest 只能交叉核对；新增图明确写 `source_svg:null`，不得把输出自身当作源图。
4. 把契约字段逐项映射到真实产物。案例要求变化时跟随当前案例，不套用其他题或先前案例的固定字段、文件名和枚举。

## 2. 先固定可复用配置，再处理整套图

1. 样式来源优先级为：案例明确规则 > 指定参考图 > 案例确认的既有系列样式。若来源冲突或不足，记录冲突，不把个人审美伪装成案例要求。
2. 在 `/app/work/style.json` 建立角色化配置：每个角色只包含允许改变的 `fill`、`stroke`、线宽、字体和排版属性；使用 `figure_rules.<figure_id>.element_roles` 把 SVG 元素 ID 映射到角色。颜色、字号和线宽应写成明确值，不写“高级”“协调”等不可执行描述。
3. 同一科学角色在所有图中引用同一角色配置，不为每张图另造一套近似色或字体。语义颜色与锁定对象不进入可修改角色。
4. 配置须含 `case_id`、唯一 `config_version`、`roles` 和 `figure_rules`；新增或替换图也登记到同一 `figure_rules`，复用同一 `config_version`，不得另起未记录的风格。
5. 建立 `asset-map.json`：每个素材记录稳定 `asset_id`、实际来源路径、SHA-256 和 `uses`；每个使用位置必须给出 `figure_id`、实际 SVG `element_id` 及 `object_id`、`stage` 或 `role` 之一。逐一核对目标 `<image>/<use>` 的 `href` 实际文件哈希与使用次数；声明素材但未进入图稿、对象不存在和未登记的额外复用均不得通过。素材以实际文件和内容哈希为准，不按相似名称替换。

## 3. 结构化图稿优先确定性修改

1. 输入为 SVG 且只需统一样式时，保留图元与科学文字，使用加载 Skill 目录下的 `scripts/series_guard.py restyle` 按角色修改。源图和输出必须是不同路径，已有输出不得覆盖。
2. 不把整图交给模型随意重绘来“统一风格”。需要程序处理时，以本工具或运行时已有 SVG 工具完成；每次保存后重新解析，核对完整元素序列、扩展命名空间属性、ID、可见性、引用、几何、`<style>` 内容及含 `tspan` 尾部的科学文字。既有图文字替换或结构降级必须由原案例明确授权，manifest 不能自行批准。
3. 若案例允许替换素材或科学文字，必须在逐图清单和审核清单中明确声明目标及最终内容；不得用“风格统一”覆盖未获授权的改动。
4. 具体命令、配置结构和审核字段见 `references/series-guard.md`。脚本路径相对于实际加载的 Skill 目录解析，不假定当前工作目录。

## 4. 对需要生成或替换的视觉内容调用真实模型

1. 查看运行时实际可用的图片生成/编辑能力。对案例要求的增补、替换或新视觉素材，至少保留一次使用正确图稿、参考和素材的真实模型候选；调用失败要如实记录，不能只用提示词、占位框或无关图片代替结果。
2. 每次调用只使用本案指定的当前图、共同参考和所需素材，避免混入其他系列或旧版风格。多图分别生成时，每次都附同一已确认样式和素材规则，不依赖上一次模型“应该记得”。
3. 指令逐项列出：当前图及作用、对象和准确数量、节点及连接、布局方向、科学文字、指定素材及对应对象、角色色值/字体/线宽、必须保留内容、输出范围。不得写“等等”“同上”代替约束。
4. 可采用以下结构；方括号须替换为案例实际内容，定界文字不属于图内文字：

```text
Create or revise ONLY the assigned figure in an existing scientific series.
Attach/use the supplied current figure, confirmed reference and mapped assets.
FIGURE_ID: [exact id]
OBJECTS_AND_COUNTS: [every object and exact quantity]
NODES_CONNECTIONS_AND_ORIENTATION: [case-supplied structure]
SCIENTIFIC_TEXT: [exact supplied text, or none]
ASSET_MAPPING: [asset id -> exact object/stage]
CONFIRMED_STYLE: [role colors, rendering, fonts, strokes]
PRESERVE: [scientific content, node count, layout orientation and protected items]
Do not add, remove or reinterpret scientific content. Do not change semantic
colors, invent labels or data, add decorations, or add a watermark.
Return the actual figure image, not instructions or a design proposal.
```

5. 保存实际候选并记录来源与哈希。检查它是否真的使用指定素材、对象数量是否正确、节点和科学关系是否完整；模型返回成功不等于满足要求。失败时针对错误重试，不通过增加无关装饰掩盖问题。
6. 模型若附加案例禁止的水印、额外画布或与角色配置不一致的色值，不得直接交付。优先针对性重试；仅当水印位于完全独立、可分离的外画布且案例允许裁切时，才可移除整个外带，保留原候选与处理记录，并确认主体未被裁切。色值归一化等确定性处理必须记录输入/输出哈希和实际规则；不得在科学内容上涂抹、遮盖或伪造合规结果。

## 5. 可编辑 SVG 与 PNG 必须来自同一最终图

1. 案例要求可编辑 SVG 时，交付真实 SVG 图元及可编辑文字/对象。**把 PNG 嵌入 SVG 不等于完成可编辑矢量图。** 若仅含栅格素材是案例明确允许的组成部分，保留其他可编辑图元并在记录中说明；若只有模型栅格候选而无法形成合规 SVG，不得伪报完全可编辑。
2. 对已有 SVG 的样式修改保留矢量内容。新增或替换图需要矢量交付时，依据案例给定结构生成实际 SVG 图元，不伪造科学关系；在审核清单中列出必须可编辑的科学对象/文字元素 ID 和新增图的全量预期矢量数量，并检查目标唯一、类型适当且自身及祖先在直接属性和内联 CSS 中均可见。节点还须绑定科学对象和共享角色，栅格图标须绑定实际素材引用。无法可靠完成的部分明确标为未完成。
3. PNG 预览必须从最终保存的 SVG 渲染，不能另用一张模型候选冒充预览。运行时没有 SVG 渲染器时，记录阻塞并使用环境已有浏览器或渲染工具；不得把未经渲染的候选标为最终预览。
4. 统一画布比例、边距和同级文字层级，但不得为“看起来一致”改变案例锁定的布局方向、节点位置关系或数据比例。

## 6. 逐图与跨图读回

先运行确定性审核，再打开最终保存的每张 SVG/PNG，必要时生成仅用于检查的系列联系表：

- **内容与数量**：指定对象、素材、节点和连接完整，数量准确，科学文字逐字符合案例，布局方向保持。
- **保持范围**：未授权对象、语义颜色、数据关系、箭头指向和科学限定未改变。
- **跨图一致性**：同类对象画法、图标、角色配色、字体和线宽遵循同一配置；没有某一图遗漏规则或混入另一风格。
- **新增/替换图**：使用相同素材映射和 `config_version`，科学内容来自本案例，而非复制参考图的节点或文字。
- **文件一致性**：SVG 可解析且含要求的可编辑图元；PNG 是最终 SVG 的真实预览，无裁切、空白、缺字、重叠、接缝或水印。

像素、XML 和哈希检查不能证明语义或视觉质量。审核脚本固定写入 `visual_readback_performed=false`；只有真实打开最终文件并完成上述检查后，才能另写视觉核验记录。每图记录最终 SVG/PNG 的 SHA-256、实际读回文字、方向和裁切/缺字结论，审核时哈希或文字与最终文件不符即失败。含 `<style>` 的图还须用实际渲染器读回逐角色属性和可编辑元素可见性的 `computed_styles`，并保存提取命令；直接 XML 属性不等于最终计算样式。不得把请求文本复制为观测结果。

## 7. 审核与动态契约交付

1. 按 `references/series-guard.md` 建立审核 manifest，运行 `series_guard.py audit`。工具检查原案例图号/文字/数量、逐图完整结构与可见性、每张最终 SVG 的角色属性、素材实际引用及哈希、SVG/PNG、视觉证据哈希和递归契约规则；未支持的契约约束会显式失败。失败项必须修复或如实保留为未通过。
2. 最终交付只放当前案例要求的图稿、配置和记录。候选、提示词、中间联系表和调试审计留在 `/app/work`，除非契约明确要求。
3. 若案例未另行规定，可使用 `/app/output/style.json`、`asset-map.json`、逐图 SVG/PNG 和 `series-check.json`；一旦 `output_contract` 指定其他路径或结构，以当前契约为准。
4. `/app/output/result.json` 精确复制 `case_id`，包含真实状态、最终文件引用、配置版本、来源和未解决限制，并满足当前契约的全部必填字段、类型与枚举。不要用未要求的文件补齐数量。
5. 重新解析所有 JSON 和 SVG，重新打开所有 PNG，核对每个引用路径、文件哈希及配置版本。最终视觉记录必须针对这些实际交付文件；部分完成或受阻时按契约使用真实状态，不写“全部通过”。
