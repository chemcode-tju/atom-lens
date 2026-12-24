<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="design/atom-lens-dark.svg">
    <img src="design/atom-lens.svg" alt="" width="68">
  </picture>
</p>

<h1 align="center">Atom Lens</h1>

<p align="center">
  <strong>在模拟运行的地方，直接查看原子结构和分子动力学轨迹。</strong><br>
  打开本地文件，通过 SSH 按需读取服务器上的轨迹，或在 Codex 侧栏里查看结构。
</p>

<p align="center">
  <a href="https://github.com/chemcode-tju/atom-lens/releases/download/v0.0.5/Atom-Lens-0.0.5-macOS-arm64.dmg"><strong>Mac · Apple Silicon</strong></a> &nbsp; · &nbsp;
  <a href="https://github.com/chemcode-tju/atom-lens/releases/download/v0.0.5/Atom-Lens-0.0.5-macOS-x86_64.dmg"><strong>Mac · Intel</strong></a> &nbsp; · &nbsp;
  <a href="https://github.com/chemcode-tju/atom-lens/releases/download/v0.0.5/Atom-Lens-0.0.5-Windows-x64-Setup.exe"><strong>Windows · x64</strong></a> &nbsp; · &nbsp;
  <a href="https://github.com/chemcode-tju/atom-lens/releases/download/v0.0.5/Atom-Lens-0.0.5-Windows-arm64-Setup.exe"><strong>Windows · ARM64</strong></a>
</p>
<p align="center">
  <a href="README.md">English</a> · <a href="https://github.com/chemcode-tju/atom-lens/releases/tag/v0.0.5">v0.0.5 更新说明</a> · <a href="#快速安装">快速安装</a> · <a href="https://chemcode-tju.github.io/atom-lens/">功能图集</a>
</p>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/workspace-dark.png">
  <img width="100%" alt="Atom Lens 分屏显示按链着色的血红蛋白和第 37 帧的银水界面 XZ 正视图" src="docs/images/workspace-light.png">
</picture>

<p align="center"><sub>左侧为血红蛋白（<a href="https://www.rcsb.org/structure/4HHB">PDB 4HHB</a>），右侧为银水界面模型的 XZ 正视图。每个窗格独立保留视角、帧号和显示设置。</sub></p>

## 从计算目录到单个原子

- **大轨迹留在服务器上。** 通过 SSH 打开 Linux 计算目录，自动匹配配套文件。先显示首帧，再按需读取后续帧。对于仍在追加的轨迹，重新打开即可查看新增帧。
- **并排比较两次计算。** 本地和远程结构可以同屏查看。输入帧号直接跳转，点按 **← / →** 逐帧移动，长按以 2× 倒放或快进。按 **⌥W** 或 **Alt+W** 切换周期折回。
- **单独突出活性位点。** 用「选择」点选或框选，再框一次即可取消。「显示」自动作用于选中原子，清空选择后调整全部原子。依次选中 2、3、4 个原子可测量距离、夹角和二面角。
- **查看蛋白质。** 打开 PDB 或 mmCIF，单独查看某条链，在卡通、丝带、Cα 主链与原子视图之间切换，逐帧比较多个构象。[查看蛋白质示例](docs/desktop.md#查看蛋白质)
- **导出图像和动画。** 选择[光影](docs/desktop.md#原子光影)、晶胞边框颜色和线宽，导出透明 PNG、JPEG 或 PDF。安装 FFmpeg 后可把指定帧段导出为 GIF、MOV 或 MP4。

### v0.0.5 新功能

- **应用内更新红点与下载进度条**。有新版本时在工具栏和菜单显示红点，点击 **立即更新** 在框内实时下载、校验并重启升级，无需跳回浏览器。
- **内置零依赖读取 LAMMPS `data` 与晶体 `CIF`**。Windows、macOS 和远端 Linux 无需安装 ASE，即可直接打开常见 LAMMPS `data` 与带对称操作的晶体 `CIF`。
- **GROMACS 自动降级与 `TRR + GRO`**。目标主机无 `gmx`/`MDAnalysis` 时自动改用同目录 `.gro` 打开轨迹（含 `TRR + GRO`），不再被 `.tpr`/`.top` 报错拦停。
- **Windows 细节修复**。修复 SSH 反斜杠 `Include` 路径解析、隐藏外部工具命令行闪窗，并补齐 Windows FFmpeg 与 conda 探测。

### v0.0.4 亮点

- 直接打开本地或远程的 **gzip 压缩轨迹**。先看首帧，文件所在主机在内存中建立索引，无需额外保存解压副本。
- 点 **＋** 继续在当前主机打开，右键选择其他主机。把标签拖到另一个标签中央即可对比，拖到标签之间可排序。[文件与分屏](docs/desktop.md#文件与分屏)
- **下载源文件** 保留原始内容和压缩格式。**导出结构** 可将当前帧的全部、已选或可见原子写成 extxyz、XYZ 或 POSCAR。[导出说明](docs/desktop.md#下载源文件与导出结构)
- 打开 [Cu–CO–K 水溶液合成示例](examples/aqueous-interface.extxyz)，在 **显示 → 水分子 → 透明水层** 中隔着水层点选 K，或切回单个原子。[对比四种新光影](docs/images/atom-finishes.png)

![同一铜表面的水分子、透明水层与隐藏水效果](docs/images/water-gel.png)

## 结构分析

**把自己的指标直接画在原子上。** 打开 [41 帧 Cu 样例](examples/property-wave.extxyz)，进入 **显示 → 属性与分析**。按 `charge` 着色，用 `local_order` 调整半径，用 `forces` 画箭头，把 `layer` 筛选为 `upper`。在直方图上拖选数值范围，可以[跟踪同一个原子](docs/images/analysis-charge.png)，也可以逐帧重新筛选。

[![按电荷着色、按局域指标调整大小、叠加力矢量的 Cu 表层](docs/images/analysis-properties.png)](docs/property-analysis.md)

两个桌面安装包均提供分析工具和[新版 MCP 控制](docs/mcp.md)。打开**使用教程 → 跟踪运动，测量表面 → 打开合成示例**，即可跟着 C #37 观察跨晶胞运动，或[计算铜表面的溶剂可及面积](docs/paths-sasa.md)。

| 想看什么 | 怎么操作 |
| --- | --- |
| 哪一帧发生了键角变化？ | [按顺序选择 2–4 个原子](docs/property-analysis.md)，绘制距离、夹角或有符号二面角曲线，点击曲线跳转到相应帧。 |
| 吸附物移动到了哪里？ | 用 [Cu 和 CO 合成示例](examples/path-sites.extxyz)选中 C #37，点 **路径**。查看跨胞连续的三维线，点最近邻色带回到相应帧。桌面版可保存 OBJ。 |
| 哪些表面能被探针接触？ | 在 **分析 → 表面** 选 Cu 和探针半径，[比较有无环境遮挡时的上表面](docs/paths-sasa.md)，查看逐原子贡献和 SASA 时间曲线。 |
| 哪些原子发生了移动？ | 叠加并对齐多个结构，显示位移矢量。输入法向量或晶面指数查看截面。 |
| 铜表面哪里发生重构？ | [按配位数着色](docs/images/analysis-copper.png)，点击直方图筛选位点，复制对应原子编号和坐标。 |
| 金属中心周围有哪些残基？ | [展开 5 Å 邻域](docs/images/analysis-site.png)，联动查看完整残基、附近水分子与序列。 |
| 哪一帧、哪个原子变化最大？ | [点击 RMSD 或 RMSF 曲线](docs/images/analysis-rmsd.png)跳到对应帧或选中原子。拟合组与统计组可以分开选择。 |
| 电荷密度在哪里变化？ | [打开 VASP 体数据](docs/images/analysis-volume.png)，对照正负等值面、晶胞切片和平面平均曲线。 |

[图文指南与核对方法](docs/analysis.md) · [生成 Cu 模型](examples/build_cu_surfaces.py) · [生成 VASP 测试网格](examples/build_vasp_grids.py)

## 用三帧看一次质子转移

打开[三帧合成轨迹](examples/proton-transfer.extxyz)，勾选 **显示 → 水离子候选**，按两次 **→**。点击右上角的计数即可定位对应原子。

| 第 1 帧 · H₃O⁺ 和 OH⁻ 候选 | 第 2 帧 · 共享氢 | 第 3 帧 · 中性水 |
| :---: | :---: | :---: |
| ![粉色和蓝色分别标记水合氢离子和氢氧根候选](docs/images/ion-pair.png) | ![橙色标记两个氧之间的共享氢](docs/images/shared-proton.png) | ![两个位点恢复为中性水](docs/images/neutral-water.png) |

高亮依据 O–H 几何关系，表面吸附的 OH 也可能被选中。分析界面体系时，可以先限定水层中的氧，再查看相邻帧判断是否发生了反应。[判据与局限](docs/desktop.md#定位水离子候选)

## 快速安装

两个桌面安装包都自带基础运行环境。可以先打开 [water.xyz](examples/water.xyz)，也可以直接拖入计算目录。从 **打开与连接 → 使用教程** 可重看图解。

| 平台 | 安装方法 |
| --- | --- |
| macOS 12+ · Apple Silicon / Intel | M 系列芯片选 `macOS-arm64.dmg`，Intel 芯片选 `macOS-x86_64.dmg`。打开 DMG，将 **Atom Lens** 拖入「应用程序」。Mac 版采用本地 ad-hoc 签名，尚未通过 Apple 公证。 |
| Windows 10/11 · x64 / ARM64 | 常见 Intel/AMD 电脑选 `Windows-x64-Setup.exe`，骁龙本或 Mac ARM 虚拟机选 `Windows-arm64-Setup.exe`。运行安装程序，从开始菜单打开（安装包尚未做代码签名）。仅连接远程服务器时需要 Windows OpenSSH 客户端。 |

**更新应用**

选择 **打开与连接 → 检查更新… → 立即更新**（有新版时会出现红点提醒）。如果旧版只提供下载选项，手动覆盖安装一次 v0.0.5 即可。[版本记录和 SHA-256 校验值](https://github.com/chemcode-tju/atom-lens/releases)

<details>
<summary><strong>连接 Linux 服务器</strong></summary>

选择现有的 OpenSSH 主机别名或填写 `user@host`。服务器需提供 Python 3.9+，并支持密钥或 SSH agent 登录。依次点击 **安装／更新** 和 **连接**，应用会通过 SSH 传输后端，无需 sudo 或服务器访问 GitHub。在浏览器的路径栏粘贴文件或目录的绝对路径，按回车即可打开。

</details>

<details>
<summary><strong>在 Codex 侧栏使用同一套查看器</strong></summary>

在 Mac 上选择 **打开与连接 → Codex 插件… → 安装到 Codex**，重新打开聊天，试试「用 Atom Lens 打开当前目录的 POSCAR」。旧版提示「重新安装以同步」时重新安装一次。之后本机侧栏会直接加载「应用程序」中的查看器。

远程首次安装时，勾选「未安装时添加 Codex 插件」。从「应用程序」首次打开新版 Mac 应用时，会自动同步托管的本地插件和已保存服务器上的后端、插件。可在 **检查更新 → 插件与后端** 查看结果或单独重试。Atom Lens 会在请求之间重载，旧连接可能需要在 Codex 中重新连接。重载后请重新打开结构。

</details>

<details>
<summary><strong>从源码安装插件</strong></summary>

```sh
git clone https://github.com/chemcode-tju/atom-lens.git
cd atom-lens
python3 install.py
```

</details>

## 支持格式与可选依赖

| 格式／功能 | 额外依赖 |
| --- | --- |
| XYZ / extxyz、VASP（`POSCAR` / `CONTCAR` / `XDATCAR`）、ASE `.traj`、LAMMPS 文本 `dump` 与单独 `data`、标准晶体 `CIF`、GROMACS `.gro`、`XTC + GRO` 与 `TRR + GRO`、CP2K `.xyz` + `.cell` | 无（内置） |
| PDB 和含笛卡尔坐标的 mmCIF（`.pdb`、`.cif`、`.mmcif`，每个模型最多 100 万条原子记录） | 无（内置） |
| 未附带对称操作表的非 P1 晶体 CIF、LAMMPS `hybrid` data | `ase` |
| `.lammpstrj.gz`、`.dump.gz`、`.xyz.gz`、`.extxyz.gz` | 内置，SSH 连接需同时更新文件所在主机的后端 |
| GROMACS `GRO + TOP/ITP`（或 `XTC + GRO + TOP`） | `MDAnalysis`（标准力场另需 GROMACS 库或 `GMXLIB`） |
| GROMACS `TRR + TPR` / `XTC + TPR` | `GROMACS`（需兼容生成该 TPR 的版本） |
| 动画导出（`GIF` / `MOV` / `MP4`） | `FFmpeg` |

请在读取文件或编码动画的主机上安装可选依赖。远程服务器可在设置中指定 Python 路径。从源码安装时，先激活目标环境，再运行 `python install.py`。

## 详细文档

- [独立 App 与远程 SSH 连接](docs/desktop.md)
- [完整使用手册与常见问题](docs/usage.md)
- [安装、可选依赖与卸载说明](docs/installation.md)
- [开发与仓库结构](docs/development.md) · [Mac 打包说明](docs/macos-release.md) · [更新记录](CHANGELOG.md)

## 许可证

源码采用 [MIT 许可证](LICENSE)。内置第三方组件许可见 [3Dmol.js](plugin/web/vendor/LICENSE-3Dmol.txt) 与 [Mol* XTC 解码器（MIT）](plugin/web/vendor/LICENSE-Molstar.txt)。
