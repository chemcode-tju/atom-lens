# 开发与仓库结构

[返回 README](../README.md)

macOS 与 Windows 独立 App、Codex 侧栏插件和 Linux 远程后端共用核心实现。`tests/preview_host.py` 用于协议与界面开发。

| 路径 | 用途 |
| --- | --- |
| `install.py` / `Install.command` | 共用安装器与 Mac 双击入口 |
| `native/Desktop.m` / `native/desktop.html` | 原生 WebKit 窗口、文件面板、主机切换与远端安装界面 |
| `native/desktop_host.py` / `desktop_backend.py` / `desktop_worker.py` | 私有回环宿主、持久 STDIO/SSH 会话与桌面后端接口 |
| `native/remote_bootstrap.py` | 校验并安装服务器后端，可选注册远程 Codex 插件 |
| `native/Installer.m` / `packaging/build_macos.py` | 可选本地插件安装器与内置运行环境的 DMG 构建 |
| `native/windows/` / `packaging/build_windows.py` | Windows 原生文件面板与窗口宿主，以及带运行时的 NSIS 安装包构建 |
| `plugin/` | MCP 服务、格式解析、导出和 WebGL 界面。独立应用和 Codex 均由 server.widget_html() 生成查看器 |
| `plugin/web/fields.js` · `layers.js` · `series.js` | 属性与映射、参考层和截面、时间序列和 RDF。桌面、MCP 侧栏与直接查询共用数值实现 |
| `plugin/web/workbench.js` · `lab-charts.js` · `field-render.js` | 分析面板的状态、图表交互、三维图层及导出 |
| `plugin/viewer_schema.py` · `viewer_sessions.py` · `desktop_link.py` | [MCP 控制](mcp.md)的类型约束、状态与确认、桌面单标签页共享 |
| `plugin/analysis_service.py` · `analysis_worker.cjs` · `web/structure-query.js` | 通过受限文件句柄读取指定数据，在 Node.js 或会话内运行同一套查询 |
| `.agents/plugins/marketplace.json` | 仓库市场清单 |
| `native/` | 可选的 Mac 保存助手与 SSH 导出队列连接 |
| `examples/` | 小型结构及配套文件示例 |
| `tests/` | Python、JavaScript 回归与开发宿主 |
| `docs/` | 安装、使用、实现说明 |
| `design/` | 已选 A 方案的比例修订、Mac 图标与早期候选 |

展示名称是 Atom Lens，机器标识 `structure-viewer`、`atomic-structure-tools`、资源 URI、缓存与助手设置路径保持兼容。更改安装标识会影响旧用户升级和助手查找远程插件，不应只为改名而修改。

运行回归：

```sh
python3 -m unittest discover -s tests -p 'test_*.py'
for test in tests/test_*.cjs; do node "$test" || exit 1; done
```

安装 ASE、NumPy 和 Node.js 18.13+ 后，Python 回归还会执行斜晶胞下的独立参考测试。浏览器验收需要 Chrome 和可由 Node 加载的 Playwright。用 `node tests/browser_mcp.cjs` 验证真实 STDIO 服务、侧栏会话、文档样例、图层及 300 DPI 图像。安装 FFmpeg 后可用 `ATOM_LENS_TEST_MOVIE=1 node tests/browser_mcp.cjs` 检查 MP4 编码，结果保存在 `output/playwright/analysis/`。

动画测试需要可用的 FFmpeg/ffprobe。安装器测试在临时目录中检查完整运行包、缺失资源、重复安装和失败恢复，不修改用户真实 Codex 配置。

桌面 HTTP 仅绑定 `127.0.0.1` 随机端口，使用每次启动的新路径令牌、Origin/Host 和 JSON 请求头检查；页面不加载外部资源。原生导航限制在自身地址。本地和最多 4 个远程连接各自持有 worker、文件会话和查看器。切换仅改变当前查看位置；RPC 和导出始终按来源查看器的会话 ID 路由，断开后旧 ID 失效。隐藏查看器暂停后台索引和播放。远端额外的目录列表与导出分块接口只存在于桌面 worker，Codex 工具协议保持兼容。

由 Mac 应用或受管服务器安装的 Codex 插件只缓存清单与启动入口，MCP 直接运行安装位置的 `plugin/server.py`。远程缓存还保留旧保存助手需要的队列入口。独立运行 `python install.py` 仍会复制完整运行时，源码目录可移动。

测试真实 CLI 安装时，将 `CODEX_HOME` 指向临时目录，再运行安装器；核对缓存里的解释器、环境和插件版本。安装器自检不等于桌面端入口已刷新，也不等于远程保存验收。

正式发布前，在 Mac 新聊天验证：本地 XYZ/POSCAR、侧栏入口、保存／取消；在目标 Linux 远程聊天验证：主文件及配套文件、随机切帧、导出到服务器、可选助手导出到 Mac。缺少实际 Linux 环境时应明确标注未验收。

Mac DMG 的构建见 [macOS 打包说明](macos-release.md)。

## 桌面版发布

1. 在 [desktop_version.py](../packaging/desktop_version.py) 递增两端共用的 `release_version`，保留 `preview_revision = None`。同时递增 Mac 打包脚本内部使用的 `mac_bundle_revision`。补充 `docs/releases/X.Y.Z.md`，更新两份 README 的下载链接和更新记录。
2. 合入主分支后，可在 [Actions → Desktop release](https://github.com/chemcode-tju/atom-lens/actions/workflows/desktop-release.yml) 选择 **Run workflow**。手动运行只产出两份测试安装包，保留 7 天。
3. 在已验证的提交上推送同名的 `vX.Y.Z` 标签。工作流核对标签与版本，运行 Python、JavaScript 回归。Mac 任务挂载并校验 DMG，Windows 任务在临时目录执行首次安装和覆盖安装。两端都要用内置 Python 打开示例并读取两帧。
4. 验收通过后才会创建草稿，上传 DMG、Setup.exe 和 `SHA256SUMS.txt`。核对 GitHub 返回的三份摘要和资产名后，才会将草稿设为公开最新版本。上传后验收失败时先检查草稿，避免覆盖已公开的文件。

发布新修订时请递增公开版本号，保留历史 Release。插件、查看器和桌面宿主握手时使用的插件版本均取自 `plugin/.codex-plugin/plugin.json`。只改查看器功能时，无需单独构建或发布侧栏。

## Windows 打包

构建需要 Python 3.11+ 和 NSIS 3（`makensis` 在 PATH 中）。在 macOS 上可用 `brew install makensis` 安装。在仓库根目录运行：

```sh
python packaging/build_windows.py
```

脚本校验并缓存 Windows x64 Electron 和 Python，输出到 `dist/windows-x64/`。安装程序在当前用户的 `%LOCALAPPDATA%\Programs\Atom Lens` 安装应用，并添加开始菜单快捷方式和卸载入口。
