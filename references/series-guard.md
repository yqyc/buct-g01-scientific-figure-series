# series_guard.py 配置与调用

工具位于加载 Skill 目录的 `scripts/series_guard.py`，依赖 Python 3 和 Pillow。所有命令使用显式输入/输出路径；失败返回非零退出码。工具核对声明结构、最终样式、实际素材引用和证据哈希，不独立判断科学语义或视觉质量。

## 1. 角色化样式配置

```json
{
  "case_id": "case-demo",
  "config_version": "series-style-v1",
  "roles": {
    "primary-node": {"fill": "#4C78A8", "stroke": "#2F4B6E", "stroke-width": "2"},
    "series-label": {"fill": "#1F2933", "font-family": "Arial", "font-size": "16"}
  },
  "figure_rules": {
    "figure-a": {
      "element_roles": {"node-a": "primary-node", "label-a": "series-label"}
    },
    "figure-new": {
      "element_roles": {"node-b": "primary-node", "label-b": "series-label"}
    }
  }
}
```

`element_roles` 的键是最终 SVG 中唯一且实际存在的元素 `id`。角色只允许明确的表现属性：颜色、描边、线宽、线帽/连接、字体、字号、字重、字距和文字对齐。几何、ID、可见性、引用、marker、科学数据属性和其他未授权属性均锁定。

审核器对**每张最终 SVG**重新读回角色属性，而非只检查 `restyle` 中间文件。`result.json` 的 `config_version` 必须与样式配置一致。新增和替换图同样执行，不能用空 `figure_rules` 或仅在文本中声称复用来通过。

## 2. 对已有 SVG 统一样式

```bash
python scripts/series_guard.py restyle \
  --source ../input/figure-a.svg \
  --output ../work/figure-a-styled.svg \
  --style ../work/style.json \
  --figure-id figure-a
```

工具拒绝覆盖源图或已有输出。它保存后重新解析，检查完整元素序列、全部非表现属性及科学文字，并逐项读回最终角色属性。属性比较保留 ElementTree 扩展名 `{namespace-uri}local`，不会把不同命名空间的同名科学属性折叠。文字提取使用完整 `itertext()`，包含嵌套 `tspan` 和尾部文字；默认按 SVG 常见空白规则折叠空白，声明 `xml:space="preserve"` 的文本容器保留原始字符。

内联 `style` 中的同名声明优先于直接表现属性，并参与角色值和可见性判断；`!important`、大小写及零值百分比不能绕过隐藏检查。`restyle` 不推断 `<style>` 外部 CSS，遇到此类源图会拒绝直接改写；可先按授权规则内联，或在最终审核中提供实际渲染器的计算样式记录。

## 3. 原案例是科学要求的来源

若 `case.json` 含 `figures` 列表，每项以 `figure_id` 与 manifest 精确对账，图号和数量必须一致。可使用以下字段：

```json
{
  "figure_id": "figure-a",
  "text": ["Reactant", "Adsorbed"],
  "allow_text_change": false,
  "chemical_state_nodes": 2,
  "catalyst_icons": 1,
  "edges": 1,
  "arrows": 1,
  "orientation": "left-to-right"
}
```

- 已有图未提供案例最终文字时，始终与源 SVG 比较，manifest 无权自行批准改字。
- 案例最终文字与源图不同且确属授权替换时，案例项必须明确 `allow_text_change=true`；最终图与该案例文字逐项一致。
- manifest 的 `expected_text` 只能用于和案例最终文字交叉核对，不能覆盖案例。新增图必须在原案例中给出 `text` 或 `expected_text`；确实无文字时使用空数组。
- 对案例给出的数量，manifest 用 `node_elements`、`icon_elements`、`edge_elements`、`arrow_elements` 列出实际 SVG 元素 ID，数量和每个 ID 的存在性均会核验。
- 工具也接受对应的 `node_count`、`icon_count`、`edge_count`、`arrow_count` 字段。未结构化的科学要求仍需人工读回，不能自行换算成看似完整的数字。
- 案例给出 `source_svg` 时，该路径相对 `case.json` 解析并作为结构比较的权威源；manifest 中的源路径必须解析到同一文件。禁止以输出自身替代源图进行自我比较。
- 新增图在案例中用 `source_svg:null` 明确标记，manifest 不得再给它配置源图。既有图的结构变化只有案例明确 `allow_structure_change=true` 时才可关闭 `preserve_structure`；manifest 无权自行降级。
- 数量对应的 ID 还必须是适合的科学图元：节点为可见非文字矢量并具有共享角色，新增节点还须含 `data-node-id` 或 `data-object-id`；栅格图标须与真实 asset use 交叉绑定，矢量图标须绑定角色；边/箭头须为路径或线图元。案例若另给 `node_elements` 等语义 ID 列表，manifest 必须逐项一致。

## 4. 审核 manifest

```json
{
  "case_id": "case-demo",
  "style_config": "../output/style.json",
  "asset_map": "../output/asset-map.json",
  "result": "../output/result.json",
  "visual_review": "../output/visual-review.json",
  "style_required_paths": ["config_version", "roles", "figure_rules"],
  "require_assets": true,
  "figures": [
    {
      "figure_id": "figure-a",
      "source_svg": "../input/figure-a.svg",
      "svg": "../output/figure-a.svg",
      "png": "../output/figure-a.png",
      "preserve_structure": true,
      "editable_vector": true,
      "editable_elements": ["panel", "edge", "node-a", "label-a"],
      "node_elements": ["node-a"],
      "icon_elements": ["catalyst-icon"],
      "allow_new_raster_assets": false
    },
    {
      "figure_id": "figure-new",
      "svg": "../output/figure-new.svg",
      "png": "../output/figure-new.png",
      "editable_vector": true,
      "editable_elements": ["panel", "edge", "node-b", "label-b"],
      "expected_text": ["Start", "Product"],
      "expected_vector_counts": {"rect": 1, "path": 1, "circle": 1, "text": 2},
      "node_elements": ["node-b"]
    }
  ]
}
```

- 既有图比较完整元素序列、扩展命名空间属性及 `<style>/<script>` 内容。只有角色配置中明确列出的表现属性可变化；素材 `href` 变化还必须存在对应的实际素材使用声明。
- `editable_elements` 是必须具备真实可编辑图元/文字的元素 ID。每个元素须唯一、属于矢量或文字标签，并且自身及祖先没有直接或内联 CSS 的 `display:none`、`visibility:hidden/collapse`、数值或百分比零透明度；`!important` 不构成绕过。
- 新增图在 `editable_vector=true` 时还须声明非空 `expected_vector_counts`，键只能是受支持的矢量/文字标签、值为正整数，并与最终 SVG 的全部矢量标签精确相等；未声明的额外图元同样会失败。一个全画布栅格加隐藏矢量元素不能伪装成可编辑科学图。
- 只有案例允许新增栅格组件时才设置 `allow_new_raster_assets=true`；既有图的矢量图元数量仍须保持。
- PNG 必须真实可读、非空且长宽比与 SVG 的 `viewBox` 或像素尺寸相符（相对容差 3%）。这不证明 PNG 来自最终 SVG，须由运行记录和视觉读回补足。
- 无外部素材的案例可设 `require_assets=false`，但仍交付合法的空 `assets` 列表和完整配置。

## 5. 素材对应关系必须绑定实际引用

```json
{
  "case_id": "case-demo",
  "assets": [
    {
      "asset_id": "catalyst-icon",
      "source": "../output/assets/catalyst.png",
      "sha256": "actual-64-character-sha256",
      "uses": [
        {"figure_id": "figure-a", "element_id": "catalyst-a", "object_id": "catalyst"},
        {"figure_id": "figure-new", "element_id": "catalyst-b", "stage": "activation"}
      ]
    }
  ]
}
```

每个 `uses` 项必须包含真实 SVG 元素 `element_id`，并含 `object_id`、`stage` 或 `role` 之一。目标必须是 `<image>` 或 `<use>`；提供 `object_id` 时，目标还须有相同值的 `data-object-id`。

工具只把无命名空间 `href` 或标准 SVG 1.1 `{http://www.w3.org/1999/xlink}href` 作为素材引用；任意外部命名空间的 `foo:href` 不会被接受。对相对文件或 data URI 计算实际 SHA-256，并与素材登记值比较。声明但未出现、对象 ID 不符、错误 href、重复登记，以及对同一素材的未登记额外使用均会失败。网络 URL 不被静默抓取，须先由运行时明确取得并保存实际文件。素材出现在提示词中不等于在图稿中使用。

## 6. 视觉记录绑定最终文件

`visual_review` 是必需 JSON。其 `visual_readback_performed=true`、`status="pass"`，且 `figures` 与 manifest 图号精确一致。每图至少记录：

```json
{
  "figure_id": "figure-a",
  "svg_sha256": "final-svg-hash",
  "png_sha256": "final-png-hash",
  "observed_text": ["Reactant", "Adsorbed"],
  "orientation": "left-to-right",
  "clipping_or_missing_glyphs": false
}
```

审核器核对哈希与当前最终文件、观察文字与 SVG 实际文字；案例规定方向时也核对观察值。它只验证视觉证据没有过期，不代替人/模型实际看图。审核报告自身仍保留 `visual_readback_performed=false`，以区分计算检查与独立视觉记录。

若最终 SVG 含 `<style>`，该图记录还须包含 `computed_styles`：以元素 ID 为键，记录实际渲染器 `getComputedStyle` 读回的全部角色属性，以及每个 `editable_elements` 的 `display`、`visibility`、`opacity`。这些值与角色配置或可见性要求不符即失败。该机制验证记录与最终文件哈希一致，但不独立证明记录确由渲染器生成；须同时保存实际计算样式提取命令和运行日志。无 `<style>` 的图不需要此字段。

## 7. 运行动态契约审核

```bash
python scripts/series_guard.py audit \
  --case ../input/case.json \
  --manifest ../work/series-manifest.json \
  --output-dir ../output \
  --report ../output/series-check.json
```

支持 `output_contract` 中常见的 `required_fields`、`required_result_fields`、`required_files`、`fields` 内的 `required/type/enum`，以及递归 JSON Schema 子集：`type`、`enum`、`required`、`properties`、`additionalProperties`、`items`、`minItems/maxItems`、`minLength/maxLength`。嵌套对象和数组元素均逐项检查；`additionalProperties:false` 会拒绝未在 `properties` 声明的字段，Schema 对象形式则递归检查额外字段。

在读取 result 数据前，工具静态遍历整棵契约，因而缺失可选属性或空数组不会掩盖未支持约束。`oneOf`、`anyOf`、`allOf`、`not`、`$ref`、正则、条件、`format`、`const`、`propertyNames`、内容编码及其他列出的未支持约束会生成明确失败项，要求另行验证，不能静默漏掉。

审核报告拒绝覆盖。若 `required_files` 包含当前审核报告本身，该自引用会单列；只有报告成功写入并重新解析后才可能返回0。报告不含自身哈希。

## 8. 审核边界

通过审核表示所声明的结构、文字、最终角色样式、素材实际引用、文件和证据哈希一致，仍不独立证明：

- 科学内容在语义上正确，或模型正确理解了参考图；
- 多张图在视觉上美观、协调；
- PNG 确实由最终 SVG 渲染，需保留实际渲染命令/工具记录；
- 复杂 SVG 的所有滤镜、外部字体、脚本或专有属性在目标运行时可用；
- 未转化为案例明确字段的科学要求已经满足。

这些项目必须结合实际文件、运行时渲染和最终视觉读回另行判断。
