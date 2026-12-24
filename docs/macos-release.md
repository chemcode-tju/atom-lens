# Mac 图形安装包

[返回 README](../README.md) · [安装说明](installation.md)

## 普通用户流程

Release 下载 DMG → 拖动 **Atom Lens** 到 **Applications** → 直接打开结构文件。需要聊天侧栏时，再打开“Codex 插件”注册。基础查看不要求用户自行安装 Python、conda、Git 或 Apple Command Line Tools。

这是独立结构查看器，同时提供可选的 Codex 插件安装。请保留 Applications 中的应用；本地插件使用其内置运行环境。普通晶体 CIF、特定 GROMACS 拓扑和动画编码仍属于可选依赖，见安装说明。

当前支持 **Apple Silicon (`macOS-arm64`)** 与 **Intel (`macOS-x86_64`)** 双架构（macOS 12+），均通过 GitHub Actions 云端在对应芯片构建机上原生编译并校验。App 可通过 SSH 上传 Linux 后端，服务器需已有 Python 3.9+；远程 Codex 插件为可选安装。

## 构建

维护者可在对应芯片的 Mac 上准备 Python、Command Line Tools，以及已经渲染好的 `design/app-icon.png`（默认按本机架构构建，也可用 `--arch arm64|x86_64` 显式指定）：

```sh
python3 design/render_icons.py
python3 packaging/build_macos.py
python3 packaging/verify_macos.py
```

构建结果位于 `dist/macos-<arch>/`，包括应用、DMG 和 SHA256 校验文件。安装包名使用公开 `release_version`，预览构建附加预览修订号。图标修改时需要本机 Inkscape。图标源图、暗色版本和小尺寸加重版本由同一脚本生成，16/32 pt ICNS 图层采用加重版本。`dist/` 已忽略，不应把运行环境二进制提交到源码仓库。

公开版本使用 [双平台发布流程](development.md#桌面版发布)。每次正式更新递增版本号，安装包保留原始文件名和空白的 GitHub 资产标签。旧版更新器会把空标签解析为修订号 0，因此应用内的 `desktop-release.json` 也写入 0。macOS 的 `CFBundleVersion` 单独递增，仅用于系统识别应用。

Python 采用 Astral 的 python-build-standalone 官方发布包，固定版本、下载 URL 和 SHA256，校验后才解包。运行时、动态库和原有许可证一并保留。构建器在本机预编译安装界面与保存助手，因此用户安装时无需编译。

内置运行环境的来源及许可记录在应用的 `Contents/Resources/RUNTIME-NOTICE.txt`。目前提供基础标准库运行环境，不把全部科学计算依赖强行打包。

## 验证边界

预览需要检查：DMG 完整性、应用签名结构、运行环境移动后的可用性、隔离 `CODEX_HOME` 中的首次安装与更新，以及安装缓存中的结构打开和逐帧读取。原生界面需实际打开核对完成状态。

构建器在签名前使用应用内置 Python 和资源生成一次服务器部署包；缺少任何必需文件时停止构建。`verify_macos.py` 将应用复制到带空格的临时目录，只提供系统 PATH。它从移动后的 App 生成部署包，在临时目录完成后端首次／重复安装、许可证核对和两帧读取；再验证独立宿主读取两帧且不创建 Codex 配置，并使用本机 Codex CLI 执行可选插件首次／重复安装。它会从真实 Codex 缓存启动 MCP 服务，比对其返回的查看器与桌面端 HTML 是否逐字节一致。运行前后检查应用签名。它不修改用户真实 Codex 配置，也不连接远程服务器。

图形安装包不自动改写用户的 SSH 配置。只有用户勾选保存助手时，才安装助手及用户登录项。应用不能直接从只读 DMG 或 App Translocation 位置注册插件，会提示先拖入 Applications。

## 公开 Release 前

当前构建器执行的是 **ad-hoc 本地签名**，尚未通过 Apple 公证。不能将“本机运行成功”等同于“其他用户下载后无提示打开”。

正式分发应使用 Developer ID Application 对应用及嵌套可执行组件按 Apple 要求签名，启用相应 hardened runtime 配置，再对分发包公证并装订票据；随后在另一台干净 Mac 上验证 Gatekeeper、安装与升级。相关凭据不写入仓库。

维护者推送正式版本标签后，工作流会挂载 DMG，通过应用更新器复制并校验安装包，验证内置查看器与服务器部署包。用户安装时请选择 DMG 资产。

参考：[Python 运行时说明](https://gregoryszorc.com/docs/python-build-standalone/main/running.html)、[Apple 软件公证说明](https://developer.apple.com/documentation/security/notarizing-macos-software-before-distribution)。
