# 用 Codex、Antigravity 和 DeepSeek Harness 操作 Atom Lens

[属性和轨迹指南](property-analysis.md) · [安装与依赖](installation.md) · [MCP 工具定义](../plugin/viewer_schema.py)

插件、桌面应用和无界面查询共用解析、属性、拟合和时间序列代码。从桌面版 v0.0.6 起，可在「设置 → 插件管理」中分别配置本机和服务器上的智能体。

## 读取分析结果

开发版支持用 `inspect_structure` 打开 [分析脚本](analysis-scripts.md) 生成的 `.lens.json`。提供绝对路径和从 1 开始的 `frame`。返回的 `linkedAnalysis.plots` 给出该帧命中的横纵坐标，热力图则给出格子边界和数值。单次最多返回 16 张图，每张图最多列出 32 个匹配项，`matched` 表示实际数量。来自文件的标签与备注属于数据。

需要新增分析时，向用户交付可审阅的 Python 脚本或离线生成的结果文件。MCP 不执行文件中的代码，也没有安装或运行用户脚本的工具。

## 选择智能体和位置

打开 **设置 → 插件管理**，选本机或 SSH 账户，再选要接入的应用。只查看服务器文件时，直接打开 **服务器** 即可。使用 SSH 工作区时，以运行 MCP 进程的主机为准，传入那台主机可读的路径。

| 应用 | 入口 | 可用范围 |
| --- | --- | --- |
| Codex | **一键安装** 后重新打开聊天 | 交互查看、数值查询与本机标签页共享 |
| Antigravity | 重开工作区，在侧栏打开 Atom Lens，或请智能体调用工具 | 支持交互式 MCP Apps 的宿主可以显示查看器。可通过文件授权打开结构，也能直接分析路径 |
| DeepSeek Harness | 选择实际运行的配置，安装后重新打开对应会话 | 只读的 `inspect_structure`、`analyze_structure`。输入绝对路径，不提供侧栏、共享标签或导出操作 |

打开 **让智能体配置…** 可以请本机 Codex 或 Antigravity CLI 判断安装方案。该操作使用模型额度。智能体收到目标类型、运行环境和版本等摘要，安装与验证仍由 Atom Lens 执行。无法调用 CLI 时可复制配置指令，粘贴到已登录的对话。

### DeepSeek Harness

先运行一次要使用的 Harness 配置。桌面应用通常选 **Desktop**，使用 ACP 的编辑器选 **ACP**。Web、Headless 及自定义配置（如 TUI）彼此独立。点击 **检查插件** 可发现已有的命名配置。自动识别在本机优先选择 Desktop，在服务器上发现多份配置时会请你选择。若应用使用自定义目录，请填写对应的 `DSH_HOME` 和 `dsh` 路径。

同时使用 DeepSeek 桌面版和 Papilot 时，分别安装 **Desktop** 与 **ACP**。安装后退出并重开桌面版。已有 ACP 进程可能仍在使用旧工具列表，请在任务完成后重新连接 ACP 或重启 Papilot。在 Papilot 中使用桌面账号时，选择 **DeepSeek Account** 下的模型。如果所选模型要求 API Key，请先确认选对了服务商。

安装自检会在本机或选定的服务器上用 [water.xyz](../examples/water.xyz) 验证读取和测距，无需登录模型。实际对话另需可用的模型。试着问“用 Atom Lens 读取 `/work/run/water.xyz`，列出元素和帧数，再给出每帧 1、2 号原子的距离”。请替换为实际路径。样例包含 3 个原子、2 帧，距离约为 0.911 和 0.937 Å。

### Antigravity

使用 **一键安装**，或运行 `python3 packaging/build_antigravity.py` 构建独立包。将 `dist/antigravity/Atom-Lens-Antigravity.zip` 解压到单独的 `atom-lens` 目录，在上级目录运行 `agy plugin install ./atom-lens`。独立包使用 PATH 中的 `python3`，需要 Python 3.9+。建议只选一种安装方式，避免注册冲突。

在侧栏选择 [property-wave.extxyz](../examples/property-wave.extxyz)，检查能否播放到第 41 帧。也可给智能体绝对路径，要求分析属性或几何。直接数值分析还需要可用的 Node.js 18.13+。

## Codex 与交互工具

从源码安装 Codex 插件时，在仓库根目录运行 `python3 install.py` 可安装这份源码中的插件。安装会更新当前账户的 Codex 插件配置。只使用桌面分析时，直接打开应用即可。如果使用已经安装到「应用程序」的同版 Mac 包，优先从应用内安装，后续更新可共用运行时。

## 先选入口

按路径打开时也支持 `.xyz.gz`、`.extxyz.gz`、`.lammpstrj.gz` 和 `.dump.gz`。例如可请求“打开当前计算目录下的 run.lammpstrj.gz，检查第 1 帧与第 50 帧的原子数”。分析和查看共用文件主机上的分帧索引。远程环境需要先更新对应主机上的插件，再打开新会话。侧栏中的“下载源文件”依赖宿主文件下载能力，超大文件可用桌面版的分块传输。

| 场景 | 操作 |
| --- | --- |
| 在 Codex 侧栏打开文件 | **设置 → 插件管理 → Codex → 一键安装**，重新打开聊天。从源码安装见 [README](../README.zh-CN.md#快速安装)。远程聊天在相应服务器上安装或更新插件。 |
| 继续分析桌面已打开的标签页 | 在当前标签页点 **分析 → 共享给 Codex…** 并确认。让同机、同一用户下的本地插件调用 `list_shared_structures`，再使用返回的 `session`。点 **Codex ×**、关闭标签页或关闭应用即可撤销。 |
| 只要数值结果 | 给 `inspect_structure` 或 `analyze_structure` 提供插件所在机器上的文件绝对路径。直接模式需要 Node.js 18.13+，可用 `STRUCTURE_VIEWER_NODE` 指定可执行文件。有界面的会话直接在查看器里计算。 |

桌面共享默认关闭。共享后本机同一账户下的客户端可以读取该标签页的结构和轨迹、查询属性、调整画面和获取快照。每个标签页使用独立的临时访问凭据。共享接口只接受本轨迹内的参考帧。远程 Codex 插件不会通过这条本机连接发现你的 Mac 标签页。要比较不同文件，请在插件所在主机上用授权的路径打开侧栏会话。

### 可以直接对 Codex 说

- “列出我共享的 Atom Lens 标签页。检查当前轨迹有哪些逐原子属性和帧属性，告诉我列宽和单位。”
- “打开 property-wave.extxyz，按 charge 着色并固定在 ±0.45 e，只显示 upper 层，用箭头表示 forces。返回一张带色标的透明 PNG。”
- “保持我选中的原子，按选择顺序绘制距离、角度或二面角。列出极值对应的帧号，再跳到最大值所在帧。”
- “统计每一帧 `site` 等于 `bridge` 的原子数，检查它们的配位数。再切换到桥位数量最多的那一帧。”
- “用第 1 帧做参考，在第 21 帧寻找 Cu 邻居发生交换的原子，截断半径 3.05 Å。列出新增和失去的邻居数，再按新增数着色。”

## 工具与完成状态

工具通过 [MCP Apps](https://apps.extensions.modelcontextprotocol.io/api/documents/overview.html) 的侧栏资源和结构化结果通信。以 `tools/list` 中的输入约束为准。每段 JSON 都是相应工具的参数。替换示例路径和会话标识，帧号、原子行号、视口、参考帧和体数据通道从 1 开始。`offset` 是从 0 开始的分页偏移。原子 `ids` 是文件中的标识符，按字符串输入。

1. `open_structure_path` 打开文件或目录，配套文件放进 `companions`。返回 `session`。如果有初始 `scene`，还会返回 `ticket`。目录存在多个候选时，先在侧栏选定数据。
2. `get_structure_state` 传 `session` 检查 `connection`、`state.ready`、`revision` 和当前场景。发送下一次修改时可携带 `expectedRevision`，防止覆盖期间用户改变的状态。
3. 会话模式的 `inspect_structure`、`analyze_structure`、`control_structure` 和 `render_structure` 先返回 `queued`。用同一 `session` 和 `ticket` 再调 `get_structure_state`。`queued` 与 `running` 仍在处理，`applied` 表示界面已确认，`failed` 时查看 `error`。切勿把入队当成执行成功。`pending` 时需等侧栏挂载，`stale` 时先恢复该标签页。失联或关闭后重新获取会话。
4. 结果在 `structuredContent.result`，PNG 同时出现在 `content` 的图像项里。及时取出图像，后续渲染会替换旧预览。会话在内存中保留最近 24 项命令，空闲一小时过期。路径模式直接返回结果，无需查票据。

### 查字段与取样

`inspect_structure` 可以按 `fieldOffset` 查看更多字段。只查询需要的列。遇到多种格式可先查该文件实际提供的字段。

总帧数看 `totalFrames`。值为 `null` 时，`framesIndexed` 只是已索引的帧数。路径查询默认会尝试为小型未压缩 XYZ 一次补齐索引。设 `indexAll: false` 可跳过这一步。需要准确的完整帧数时设 `indexAll: true`，大文件可能需要扫描整条轨迹。若返回 `indexWarning`，请检查文件是否仍在写入或被截断。

```json
{
  "path": "/absolute/path/property-wave.extxyz",
  "frame": 9,
  "selection": {"ids": ["31", "33"]},
  "fields": ["charge", "forces", "forces:z", "local_order", "energy", "@frame/energy"],
  "indexAll": true,
  "limit": 2
}
```

`forces` 在取样时返回原始向量，在标量映射或统计时取模长。`forces:x`、`forces:y`、`forces:z` 取单个分量。数字列支持 `mean`、`min`、`max`、`sum`、`rms`、`count`。内置键包括 `@element`、`@index`、`@position:x`、`@cn`、`@gained`、`@lost`、`@deltaCN`、`@displacement`。原始列名以 `@` 开头时再加一个 `@`。字段区分大小写。

### 计算曲线

测距和属性曲线默认一次分析整段轨迹。顶层 `frame` 决定在哪一帧选原子。只计算第 7 帧的距离时，传 `"selection": {"indices": [1, 2]}` 和 `"analysis": {"kind": "geometry", "first": 7, "last": 7}`。检查结果的 `frames` 与 `values` 即可逐帧对应。

测距也可以单独传 `"analysis": {"kind": "geometry", "pairs": [[1, 2]]}`，一次只接受一对原子。需要计算角度或二面角时，按测量顺序传 `selection.indices`，不再传 `pairs`。

`analyze_structure` 下例按帧重新筛选上层并计算平均电荷。若要跟踪同一批原子，用外层 `selection` 指定初始帧的原子。可以同时提供固定选择与动态筛选。直接查询数值时使用 `path`，也可替换为 `session` 以显示曲线。会话查询加 `"show": false` 可保留原画面。结果太长时用 `offset` 和 `limit` 分页，`stats` 基于全段有效数据。

```json
{
  "path": "/absolute/path/property-wave.extxyz",
  "analysis": {
    "kind": "property", "field": "charge", "op": "mean",
    "filter": {"field": "layer", "equals": "upper"},
    "first": 1, "last": 41, "step": 1
  }
}
```

| `analysis.kind` | 常用参数 |
| --- | --- |
| `property` | 逐原子数值列用 `field` 和 `op` 指定统计量。`@frame/energy` 等整帧属性直接返回每帧的值，请省略 `op`、原子选择和筛选。对逐原子属性，`analysis.filter` 会逐帧重新筛选，`selection.filter` 固定一组原子。字符串列可用 `"field": "layer", "op": "count", "category": "upper"` 统计上层原子数。 |
| `geometry` | 在外层 `selection.indices` 中按测量顺序给出 2、3 或 4 个原子。`periodic` 控制最近镜像。 |
| `rdf` | `a`、`b`、`rMax`、`bins`。选择限制中心组。检查 `bulk` 后再解读纵轴。 |
| `rmsd`、`rmsf` | `reference` 或 `referencePath`，统计组 `scope`、拟合组 `align`、`mode`、`pbcMode`。蛋白质 MD 支持 `whole` 重接主链。 |
| `alignment` | 刚体、平移或原始坐标比较。可指定显式原子对 `pairs`。 |
| `trails` | 选 1–64 个原子。用 `first`、`last`、`step` 设置帧范围，`periodic` 控制连续展开。`siteElement` 指定最近邻元素。按帧分页返回坐标和最近邻，`lengths` 和 `displacement` 覆盖完整区间。 |
| `sasa`、`sasaSeries` | 分别返回当前帧的 `area` 和逐原子 `items`，或面积序列 `values`。探针 `probe` 单位 Å，`points` 为每原子采样数。可设 `scope`、`element`、`excludeWater`、`periodic`、`environment` 和 `side`。 |
| `coordinationEvents` | 选择 1–64 个中心原子，设 `neighbor`、`cutoff`（Å）、`minFrames`。在 `first` 到 `last` 内逐帧确认邻居获得、丢失和交换。`offset` 和 `limit` 对事件分页。 |
| `neighbors`、`section` | 邻居分析给出每个原子的配位数、变化和最多 64 个邻居明细。`section` 接收下文的平面定义，并返回所用坐标系。 |
| `water`、`contacts` | 水离子候选、局部接触。默认按结构的周期边界搜索，静态蛋白默认关闭。设 `periodic: false` 只看原始坐标，设为 `true` 仅在文件声明的周期方向搜索。结果中的 `periodic` 表示实际设置。 |
| `volume` | 体数据平面平均。`axis` 取 0、1、2 表示 a、b、c。 |

### 跟踪吸附物与溶剂可及表面

下面的 `scene` 片段可传给 `open_structure_path` 或 `control_structure`。对应[合成示例](../examples/path-sites.extxyz)的编号，换文件时先用 `inspect_structure` 核对。

- 跟踪两颗 C 并只保留 Cu 背景，使用 `{"selection":{"indices":[37,39]},"panel":"paths","orientation":"xy","trails":{"periodic":true,"focus":true,"siteElement":"Cu","contextElement":"Cu","trailMode":"growing","colorBy":"atom","radius":0.05}}`。改用 `"trailMode":"full"` 查看完整路径。清空临时选择可保留已画出的线。
- 用 `analyze_structure` [定位配位事件](property-analysis.md#追踪配位事件)。传入 `{"path":"/absolute/path/path-sites.extxyz","selection":{"indices":[37]},"analysis":{"kind":"coordinationEvents","neighbor":"Cu","cutoff":2.5,"minFrames":2}}`。返回 4 次变化，第一次发生在第 17 帧（160 fs）。换成挂载的 `session` 时，可直接在结果列表中点击事件回看。
- 只计算 Cu 上表面，使用 `{"panel":"surface","surface":{"element":"Cu","probe":1.4,"points":960,"environment":"isolated","side":"top","axis":2,"periodic":true,"atoms":"target","opacity":0.42}}`。改用 `"environment":"context"` 统计其他原子同时遮挡时的剩余面积。场景中 `atoms` 控制显示范围，隐藏水分子不改变遮挡条件。
- 用 `analyze_structure` 获取数值。示例参数为 `{"path":"/absolute/path/path-sites.extxyz","analysis":{"kind":"sasaSeries","element":"Cu","side":"top","axis":2,"environment":"context","first":1,"last":61,"step":5}}`。使用挂载会话时用 `session` 代替 `path`，加 `"show":false` 可保留当前界面。面积单位是 Å²。`axis` 是表面法向的索引，`timeAxis` 控制横轴。详见[方法与适用范围](paths-sasa.md)。

### 控制界面和导出

`control_structure` 只修改传入的场景项。`mapping`、`overlays`、`selection` 在传入时整体替换。传 `"mapping": {}`、`"overlays": []`、`"selection": {"clear": true}`、`"clearSection": true`、`"clearTrails": true` 或 `"clearSurface": true` 可分别清除。

```json
{
  "session": "<session>",
  "scene": {
    "frame": 9, "panel": "map", "orientation": "xy", "cell": false, "fit": true,
    "mapping": {
      "color": {"field": "charge", "palette": "coolwarm", "min": -0.45, "max": 0.45},
      "size": {"field": "local_order", "small": 0.52, "large": 0.84},
      "vector": {"field": "forces", "scale": 2.3, "every": 1},
      "filter": {"field": "layer", "equals": "upper"}
    }
  }
}
```

比较两帧，沿 (112) 方向取 3.5 Å 厚的截面。`section.normal` 是三个 Miller 指数，改用 `cartesian` 时输入笛卡尔法向量。

查询截面原子时，`analyze_structure` 的 `analysis.coordinateSpace` 在窗口中默认用 `display`，包含 Wrap 和消漂移效果。按文件路径计算时默认用 `source` 原始坐标。若仅希望应用周期折回，两种入口均可指定 `wrapped`。截面计数先于属性筛选和隐藏操作，可用窗口的 `sectionCount` 核对整帧结果。

```json
{
  "session": "<session>",
  "scene": {
    "frame": 21, "selection": {"indices": [31, 32, 38]},
    "overlays": [{"frame": 1, "mode": "rigid", "scope": "all", "periodic": true}],
    "mapping": {"color": {"field": "@displacement"}},
    "section": {"normal": [1, 1, 2], "basis": "hkl", "width": 3.5, "guide": true},
    "panel": "slice", "orientation": "section", "fit": true
  }
}
```

要**重复显示晶胞**，给 `open_structure_path` 或 `control_structure` 传入 `"scene": {"repeat": [2, 2, 1]}`，按 a、b、c 矢量平铺，传 `[1, 1, 1]` 复原。每轴 1–12 份，包含源晶胞，重复后按源原子数计最多 200 万。只修改 `repeat` 可在播放中直接更新当前视图。对已展开的场景，`get_structure_state` 返回 `repeat`、可见源原子数 `visible` 和含副本的显示数 `visibleImages`。原子编号、选择与分析仍对应源结构。参见[晶胞重复](usage.md#晶胞重复)。

`scene` 还可设置视口、相机、鼠标模式、播放、元素隐藏、选区样式、蛋白质链与配体、邻域、配位、水离子和体数据。参考 [完整场景定义](../plugin/viewer_schema.py)。

用 `render_structure` 请求 `{"session":"<session>","dpi":300,"legend":true,"transparent":true}`。图像超过 3.5 MB 时调低 DPI 或使用导出窗口。`control_structure` 的 `scene.exportDialog` 与 `scene.exportSettings` 可预填图像或动画选项，保存由用户在导出窗口确认。工具没有任意脚本执行、SSH 账户管理或改写输入轨迹的接口。

### 晶胞、材质与水层

打开 [Cu–CO–K 水溶液示例](../examples/aqueous-interface.extxyz)，在 `open_structure_path` 或 `control_structure` 中传入以下 `scene` 即可透过水层查看 K 和 CO。这里的示例是合成结构。

```json
{
  "light": "porcelain",
  "cell": true,
  "cellStyle": {"color": "#6989a5", "width": 0.07, "dashed": true},
  "solvent": {"mode": "gel", "color": "#51b6d9", "opacity": 0.27, "sigma": 1.65},
  "orientation": "xz",
  "fit": true
}
```

- `light` 可选 `studio`、`matte`、`porcelain`、`alloy`、`rim`、`ink`、`gloss`、`side`、`depth`。
- `cellStyle.color` 支持 `auto` 或 `#RRGGBB`。线宽为 0 时使用单像素细线，最大直径为 0.30 Å。
- `solvent.mode` 可选 `atoms`、`gel`、`hidden`。不透明度范围为 0.05 到 0.85，平滑宽度为 1.00 到 2.50 Å。可以单独改颜色或不透明度。原有的 `protein.water` 布尔值仍可切换水原子的显隐。
- 在上述场景中设置 `"repeat": [2, 2, 1]`，相邻晶胞的水氧密度会在生成表面前叠加。切换重复次数时会自动更新水层，单独改变颜色或透明度会复用表面。
- `get_structure_state` 返回当前设置。`solvent.count` 只计参与显示的源水氧，`triangles` 是存储的网格三角形数，重复使用的面片只计一次。`spacing` 为最大网格间距，单位为 Å。若坐标跨度超出网格预算，`fallback` 为真，保留原子。查看[识别规则与限制](desktop.md#透明水层)。
