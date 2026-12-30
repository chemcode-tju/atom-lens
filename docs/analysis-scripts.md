# 用分析脚本把图表和结构连起来

在桌面版中，选 **文件 → 分析脚本** 就可以使用。打开结构后也可从 **分析 → 分析脚本** 进入。

脚本决定怎样读取数据、计算什么量、每个数据点对应哪些结构。Atom Lens 负责参数表单、轨迹读取、绘图和结构跳转。两个脚本可以处理同一种输入，同一个脚本也可以处理来自不同程序的轨迹。

## 两分钟试用

1. 打开 [界面轨迹](../examples/analysis/interface.extxyz)，选择 **分析 → 分析脚本 → 质子共享**。这个示例只有两个氧和一个氢，直接运行即可。
2. 在底部 **脚本结果** 的下拉菜单选 **Transfer distribution**。点击有颜色的格子，结构窗口跳到第一个命中帧。右侧的下拉框和左右箭头可切换同格其他帧。空格子不会改动结构。
3. 拖动时间轴。当前帧在图上对应的所有点或格子都会高亮。也可以让图表获得键盘焦点，再用方向键和回车定位。
4. 选 **保存图表和结构**，将本次运行的全部图表和关联结构写成一个 `*.lens.json` 文件。重新打开该文件即可继续查看。分享前请确认结构、图中数据、标签和备注可以公开。

**换个数据源试试。** 选择 **文件 → 分析脚本 → NEB 反应路径**，选中 [neb](../examples/analysis/neb) 目录。示例的第 3 帧对应编号 02，反应坐标约 1.0504 Å，采样能量最高点相对初态为 0.44 eV。三个数各有含义。点击跳转使用脚本提供的帧号。

## 比较两个能量点

在 **脚本结果** 或 **分析 → 曲线** 打开能量曲线。图表旁的菜单可选择参考点。常规读数最多显示五位小数，悬停在读数上可查看原值。

- **原始值** 显示脚本或轨迹提供的数值。折线图同时显示当前点减去前一个采样点的差值。如果使用了步长，前一个采样点可能与当前点相隔多帧。
- **相对首点** 和 **相对最低点** 分别使用本条曲线的首个点和最低点作为零点。整条曲线的跨度小于 0.00005 个输入单位时，默认选用首点，切回原始值时纵轴仍标明相对首点的偏移。
- **以选中点为零** 适合比较任意两步。先点击 A 点，选中此项，再点击 B 点，读数里的 ΔE 就是 E(B) − E(A)。零点固定在 A，直到你更换参考点。

能量差直接用未舍入的数据计算。标有 eV、meV 或 μeV 的曲线会按差值大小选择单位。纵轴使用统一的单位，读数单独选择易读的单位。切换参考点只影响显示，不会重新运行脚本，也不会改写 CSV 或 `.lens.json`。NEB 脚本提供的原始曲线已经相对初态归零。

## 直接使用服务器数据

在服务器文件浏览器中，按手上的数据选择入口。

| 手上的数据 | 操作 |
| --- | --- |
| 单个结果文件 | 双击 `OUTCAR`，或勾选后点 **分析文件…**。也可以在地址栏粘贴文件绝对路径并回车。确认服务器和输入文件，选 **离子弛豫 → 在服务器运行**。点击自由能曲线上的点，查看该步的结构。 |
| 结构或轨迹 | 双击直接打开。想把原文件交给其他脚本时，单独勾选它再点 **分析文件…**。需要当前帧或选中原子的分析，请先打开轨迹。 |
| 轨迹和配套文件 | 先打开轨迹，再双击同次计算的 `COLVAR`。核对当前轨迹、变量列和时间单位，再运行。 |
| 整个目录 | 进入 NEB 等计算的父目录，不勾选文件，点 **分析此目录**。 |

推荐只根据文件名生成，选择文件不会自动执行脚本。可在左侧换用其他脚本，或直接导入能处理该文件的脚本，原路径会保留。切换服务器会清空旧路径。内置的离子弛豫与增强采样脚本也可读取 `OUTCAR.gz` 和 `COLVAR.gz`。

也可以从 **文件 → 分析脚本** 选择主机，浏览或粘贴绝对路径。**数据来源**决定从哪里读，**运行位置**决定在哪台机器执行。普通 SSH 默认在数据所在的服务器运行。分析失败会显示错误，不会自动下载重试。

- **文件和目录**使用服务器上的 Python 3.9+ 直接读原始数据。脚本生成的结构在服务器临时目录中逐帧压缩。结果标签页先打开图表和第一帧，点曲线、热图或播放时按需读取其余帧。关闭标签页、断开连接或连续一小时没有请求新帧后，服务器会清除临时结果。过期后重新运行即可。
- **当前轨迹**与配套文件需要在同一台 SSH 服务器上。服务器还需有 Node.js 18.13+，用于复用查看器的轨迹解析和原子映射。脚本按帧读取，只返回图表，点图直接跳转原标签页。若打开的是旧连接中的轨迹，请重新连接并打开原文件。文件已变化时先重新打开再分析。
- **本机**适合仅在本机安装了脚本依赖的情况。只读 SFTP 连接无法执行服务器脚本，选择 **下载并分析** 会临时取回输入，完成后清理。本机下载按可用磁盘空间检查，已取消 512 MiB 输入上限。保存为独立的 `.lens.json` 时会读取全部关联帧，请留意传输量。

服务器任务通过当前 SSH 账户在连接的主机上启动，不会安装常驻服务或自动提交调度作业。请遵守所在集群的登录节点使用规定。导入的脚本在服务器上首次及后续运行时均需确认，拥有该账户的文件和网络权限。仅运行可信代码。

- **NEB 反应路径** 选择包含 00、01… 的父目录。曲线上的 `NEB 04 · 帧 5` 同时给出目录名和帧号。填入两个从 1 开始的原子序号，还可查看最近镜像距离和能量与距离的散点图。两项保持 0 跳过距离图。
- **[水层密度](../plugin/recipes/water_density.py)** 打开含水轨迹。几何判据把 H 分给截断距离内最近的 O，恰有两个 H 的 O 归为水。选中氧可限制统计范围。以晶胞原点为起点，沿 a、b 平面的法向分层，用每帧层体积归一化后做等权平均。支持倾斜晶胞，要求法向高度不变。质量按每个水氧 18.01528 g/mol 折算。质子共享、反应或非水含氧基团可能改变判定。
- **[增强采样 · COLVAR](../plugin/recipes/colvar.py)** 打开轨迹，再选择含 `#! FIELDS time …` 的 [PLUMED 输出](https://www.plumed.org/doc-v2.10/user-doc/html/_p_r_i_n_t.html)。第一、第二变量列从 time 后第 1 列开始计数，第二列填 0 可关闭联合分布。按[文件时间单位](https://www.plumed.org/doc-v2.10/user-doc/html/_u_n_i_t_s.html)填写换算系数，ps 填 1000，fs 填 1。偏置列保留原值。热图是匹配帧的原始计数，未重加权，不能作为自由能面解读。
- **[电极电势与电子数](../plugin/recipes/electrode.py)** 给轨迹配对含 `time_fs,U_V,electron` 的 CSV，自动读取可选的 `T_K,model_eV,bias_eV` 列，展示时间曲线和电子数与电势的散点图。

配套文件脚本默认使用每帧的 `time_fs`。缺少时间时请填写相邻保存帧的间隔与首帧时间，例如每 0.5 fs 输出一条采样数据，每 20 步保存一次结构，保存间隔填 10 fs。跳帧读取时仍用原始帧号。时间重复或倒序时请先拆分重启段。未匹配的采样点不会跳到附近结构。

## 可运行案例

示例数据是[生成的几何和数值测试样本](../examples/analysis/build_examples.py)，用于检验软件。请勿把它们当作实际计算结果。

| 输入和脚本 | 可以检查什么 | 关键验证 |
| --- | --- | --- |
| [教程轨迹](../examples/path-sites.extxyz) · [CO 碳间距](../plugin/recipes/co_distance.py) | 选 C #37 和 #39，绘制最近镜像距离随时间的变化 | 点 300 fs 回到第 31 帧。若有帧缺少有效的 `time_fs`，整条横轴改用原始帧号 |
| [OUTCAR 片段](../examples/analysis/OUTCAR) · [离子弛豫](../plugin/recipes/relaxation.py) | 离子步自由能、最大受力、原子受力热力图 | 8 个完整步骤，跳过电子迭代和缺能量的尾步。按列点击各原子受力，返回同一离子步 |
| [五个 NEB 构型](../examples/analysis/neb) · [NEB 反应路径](../plugin/recipes/neb.py) | 非等间距的路径能量、每步最大原子位移 | 跨周期边界的 X 位移为 0.62 Å。缺少一个中间像或缺能量会报错 |
| [Cu 表面轨迹](../examples/path-sites.extxyz) · [XY 占据分布](../plugin/recipes/occupancy.py) | 选 K 原子 #41 查看平面分布，或多选几个原子 | 同一帧可以落入多个格子。同一格可命中多帧。多原子贡献分开计数，帧列表去重 |
| [同一 Cu 轨迹](../examples/path-sites.extxyz) · [吸附物靠近过程](../plugin/recipes/coupling.py) | 选 C #37 和 #39，表面基准 Z 设为 4 Å。对照 C–C 距离与平均高度 | X/Y 按最小镜像取距离，非周期 Z 保留源坐标。每隔 5 帧采样时第二个点对应第 6 帧 |
| [界面轨迹](../examples/analysis/interface.extxyz) · [位点配位变化](../plugin/recipes/shell.py) | Cu 邻居数随时间变化，默认取前 24 个铜原子中实际存在的位点 | 截断半径 3 Å 时，位点 #6 在第 1、61、121 帧的邻居数为 4、0、4 |
| [同一界面轨迹](../examples/analysis/interface.extxyz) · [质子共享](../plugin/recipes/proton.py) | Δr = r(O₁,H) − r(O₂,H) 与 O–O 距离的联合分布 | 看同一区间中的不同构型，或沿时间轴往回找。Δr 的正负取决于选氧顺序 |

**复用已经读进来的属性。** 在离子弛豫的结果标签页导入 [force_components.py](../examples/analysis/force_components.py)，指定表面法向并运行，可查看法向和面内受力的均方根。它只需要三分量 `forces` 列，单位为 eV/Å。相同脚本也能用于有这列的 extxyz。用真实 OUTCAR 离线运行时可让 ASE 提供结构和受力。

### 对科学量的约定

- 离子弛豫示例按每个完整 POSITION/TOTAL-FORCE 块之后的离子自由能摘要读取 TOTEN。它需要 POTCAR 元素、ions per type 和晶格。有限展宽下自由能、去熵能和外推能量的含义不同，详见 [VASP OUTCAR](https://vasp.at/wiki/OUTCAR) 和 [展宽说明](https://vasp.at/wiki/Smearing_technique)。
- 逐原子受力热图超过 50 万格时会按连续原子编号分组，显示各组内的最大力模，标题标注每组最多包含的原子数。分组只影响热图，每一步的能量、最大受力和结构中的原始力矢量均保留。若步数本身超过 50 万，脚本仅绘制曲线并给出提示。
- NEB 使用固定晶胞和固定原子顺序，按编号从 00 连续读入，支持倾斜晶胞和单个正缩放因子。优先取 CONTCAR，回退 POSCAR 时提示核对。能量优先取各像最后一条 [OSZICAR 的 E0](https://vasp.at/wiki/OSZICAR)。如有缺失，整条曲线改用逐像编号的 neb.dat 第 3 列。已有 E0 的像之间相对能量若与表中数值相差超过 5 meV 会停止。只用于已确认能量与坐标对应的静态快照。路径长度是相邻构型间最小镜像位移在 3N 维空间的长度累加。图上最高点只表示给定像中的最大值，过渡态与收敛情况需另行核验。[VASP NEB 说明](https://vasp.at/wiki/Nudged_elastic_bands)
- 使用 distance 的早期示例仅接受轴对齐的周期向量。三斜晶胞可用 Lattice(cell, pbc).separation(a, b)。XY 使用输入坐标，CO 高度以固定平面为基准，配位数按不同源原子计数。结果只描述几何，不自动判定反应、离子或缺陷。

## 和 Agent 一起写脚本

在 **设置 → 使用教程 → 全部主题** 选择 **让 Agent 写一个可复用的脚本**。点 **复制指令** 得到铜表面双 CO 案例的任务和接口说明，粘贴给你选择的 Agent。复制操作不会发送轨迹。下一张卡 **点曲线，回看对应结构** 可以打开已选中两颗碳的合成轨迹。任选已审阅并导入的脚本或随附的 **CO 碳间距**，点 **运行分析** 后点击曲线回看结构。

点 **复制 Agent 指令**，粘贴到本地 Agent 的会话，补充目标、单位、输入字段和测试样例。Atom Lens 只复制接口说明，用户选择是否分享数据。一个合适的补充请求是

> 用当前轨迹和选中的两颗碳原子做一张距离与高度的二维直方图。高度用我填的表面 Z 作基准，X/Y 按周期边界处理。保留每格全部原始帧号，另画距离随帧变化的曲线。请给我一个独立的 Python 文件，测试跨边界、重复观测和跳帧后的映射。

在 **导入脚本** 中选择单个 Python 文件。导入预览静态读取元数据和参数，检查源码后确认信任。脚本按源码摘要保存到本机用户配置旁的 analysis-scripts 目录，重新启动仍可用。更新脚本时重新导入，新旧内容可以并存。每次点击运行只分析选中的输入。

- 轨迹脚本使用 `ctx.frames()` 迭代原始帧。勾选的原子会按标识重新映射。没有稳定 ID 时依赖源行顺序和元素一致，请核实重排。帧范围包含两端，步长相对于起始帧。归一化后的源坐标不含显示中的 Wrap、平铺、漂移校正或镜头变换。
- 文件和目录脚本使用 `ctx.path`。若希望支持将服务器目录下载到本机分析，声明 `remote_files = "neb.dat #/POSCAR #/CONTCAR #/OSZICAR"`。空格分隔文件名，`#/` 表示下一层纯数字子目录。仅此下载模式要求 SFTP 和文件清单，最多取 512 个文件。在服务器直接运行时可按脚本逻辑遍历目录。
- 桌面端和服务器端均提供 Python 标准库和 [atomlens_analysis.py](../plugin/atomlens_analysis.py)。脚本源码上限 256 KiB。本机执行超时 120 秒，服务器执行超时 30 分钟。服务器返回的图表数据、按需传输的单帧和独立结果文件分别有 64 MiB 上限。可用取样或分组缩小图表。
- 结果文件作为数据读取。没有脚本加载、网络下载或按文件中提供的路径读取其他文件的机制。MCP 可以检查结果，没有安装或执行 Python 的工具。

## v1 接口

一个脚本对应一次分析，可生成多张图。轨迹脚本声明顶层字符串 `companion = "COLVAR"` 可让用户选择配套文件，脚本通过 `ctx.companion` 读取。调用 `ctx.match_times(times_fs, frame_interval_fs, first_time_fs)` 得到从 0 起的表格行索引和从 1 起的原始帧号。可提供与帧数等长的 `ctx.frame_labels`，用 `label_参数名` 和 `label_zh_参数名` 顶层字符串定制输入框标题。下面的示例可以直接作为单个 Python 文件导入。

```python
from __future__ import annotations

# Configuration
analysis_id = "demo.mean-height"
title = "Mean height"
version = "1.0"
mode = "trajectory"
description = "Average Z of the selection or all atoms relative to a plane in Å."
input_path = "path-sites.extxyz"
output_path = "mean-height.lens.json"

from pathlib import Path
from atomlens_analysis import Analysis, export_trajectory


def analyze(ctx: Analysis, surface_z: float = 4.0) -> None:
    frames, heights = [], []
    for frame in ctx.frames():
        positions = frame["positions"]
        chosen = frame["selection"] or range(1, len(positions) + 1)
        heights.append(sum(positions[i-1][2] for i in chosen) / len(chosen) - surface_z)
        frames.append(frame["number"])
    ctx.line("Mean height", "Frame", "Height (Å)", frames, heights, frames)


if __name__ == "__main__":
    export_trajectory(analyze, Path(input_path), Path(output_path))
```

模式选 trajectory、file 或 directory。标题、ID、版本、模式和说明均为顶层字符串常量，可补充 title_zh 与 description_zh。analyze 的第一个参数是上下文，其余参数仅使用有限整数或浮点数的默认值，桌面会据此生成输入框。

文件脚本和需要配套文件的轨迹脚本可以声明 `file_patterns = "OUTCAR OUTCAR.* *.outcar"`。用空格分隔最多 16 个文件名模式，每个最多 100 个字符，忽略大小写，允许在开头或结尾使用一个 `*`。只匹配文件名，不能指定目录或额外读取文件。多个脚本可匹配同一文件，当前会话最近用过的匹配脚本优先选中。没有声明的文件脚本仍可手动选择。

| 接口 | 含义 |
| --- | --- |
| ctx.frames() | 逐帧返回 number、selection、positions、elements、ids、cell、pbc、info、fields。原子号和帧号从 1 起，Python 数组从 0 起。fields 的每列包含 type、width 和按原子展平的 data |
| ctx.path | 文件或目录模式下，用户选择的 pathlib.Path。解析规则由脚本定义 |
| ctx.add_frame(symbols, positions, cell, pbc, forces=...) | 嵌入结构，返回可直接用于 links 的帧号。可额外传入单个数值的帧属性 |
| ctx.add_atoms(atoms) | 离线环境可传入 ASE Atoms，写入元素、坐标、晶格和周期性 |
| ctx.line / ctx.scatter | 参数依次为标题、X 标签、Y 标签、X 数组、Y 数组、links |
| ctx.histogram2d | 与散点图相同，末尾再传 bins。计数并自动保留贡献的帧列表 |
| ctx.heatmap | 传标题、X 标签、Y 标签、色标名称、X 边界、Y 边界、展平的 values 和 links。按 Y 从低到高排列，每行 X 最快变化 |
| ctx.warnings | 可追加文字，明确告诉用户缺失数据或回退选择 |

### 文件和帧的对应关系

[OVITO 的时间序列](https://www.ovito.org/manual/reference/pipelines/modifiers/time_series.html)是帧与表格行对应的一种常见形式。这里将结构编号单独放进 links，横坐标可以是时间、距离、反应坐标，也可以重复或非单调。

- 每个点或格子有一个 links 项。单帧用整数，多帧用列表，无结构用 Python None 或 JSON null。列表按脚本提供的顺序跳转。空热力图格子用数值 0 和 null。
- 例子包含 2 列 2 行。左下格来自第 7、12 帧，右下格为空，左上格来自第 3 帧，右上格来自第 12 帧。查看第 12 帧会高亮两个格子。

```json
{
  "kind": "heatmap",
  "title": "Observations",
  "xLabel": "X (Å)",
  "yLabel": "Y (Å)",
  "colorLabel": "Count",
  "x": [0, 1, 4],
  "y": [-2, 0, 1],
  "values": [2, 0, 1, 1],
  "links": [[7, 12], null, 3, 12]
}
```

- 可移植结果使用 format 值 atom-lens.analysis/1，包含 title、source、frames 和 plots。source.kind 为 embedded，source.count 与 frames 长度一致。frames 的每项是单帧 extxyz 文本，plots 是上面的图表对象列表。provenance 保存脚本标识、版本、摘要和运行参数。无需使用 Python，其他语言也能生成同样的数据。
- 当前标签的临时结果使用 current 模式，并绑定启动分析时的文档实例、代次和帧数。更换结构会失效。单独打开的文件不能采用 current 模式。分析结束后可在结果面板导出 embedded 版本。
- 离线执行时将 SDK 和脚本放到同一个工作目录，编辑脚本顶部的 input_path 与 output_path 后直接运行。文件或目录模式使用 export，轨迹模式使用 export_trajectory 并需要 ASE 和稳定的原子行顺序。输出路径已存在时会停止，避免覆盖数据。

### 验证与维护

- [SDK](../plugin/atomlens_analysis.py) 负责输出和数据检查。[本地脚本库](../native/analysis_library.py) 负责静态检查、信任和运行。[桌面入口](../native/analysis_scripts.html) 负责输入、参数和取消。
- [结果验证与帧索引](../plugin/web/linked-data.js) 和 [图表交互](../plugin/web/linked-plots.js) 只识别通用图表协议。新增科学量优先增加独立脚本。现有 v1 读取器会拒绝未支持的版本，以免静默猜测新字段。
- [Python 测试](../tests/test_analysis_scripts.py)、[数据契约测试](../tests/test_linked_data.cjs)、[桌面端到端测试](../tests/browser_analysis_scripts.cjs) 分别覆盖解析、关联关系和实际跳转。
