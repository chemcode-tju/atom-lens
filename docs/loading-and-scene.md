# Loading and shared scene / 加载与统一场景

## 读取流程

1. 请求一个完整帧，解析、绘制后再启动索引任务，不等完整扫描。
2. 主机后台索引每轮最多 4096 帧或约 8 MiB，之后让出事件循环。文本索引只保存字节位置；不保存每帧坐标或所有原始文本。
3. 切帧命中缓存直接使用；未命中时从对应偏移读取、解析一帧。快速拖动合并成最新目标，导航最多一个读取请求在途。
4. 缓存采用 LRU：最多 16 帧，文本和原子对象估算预算 64 MiB。为允许大结构，单帧可超过预算；该预算不限制文件大小或轨迹帧数。

当前显示帧、固定的质心参考帧及导出中的场景可以额外持有常数个帧。估算预算不是整个浏览器进程的硬内存上限；帧索引随帧数增长，WebGL 模型、标签纹理、导出画布另占内存。

MCP `read_trajectory_frames` 新增 `indexOnly` 和响应中的 `offsets`。正常文本读取仍以 32 帧/约 256 KiB 为单批上限；当前导航请求一帧。主机索引模式可扫描 4096 帧/约 8 MiB，只返回位置。固定范围会话也覆盖偏移 0 的重新读取。

浏览器本地文件使用 64 KiB 字节块建索引，再通过 `Blob.slice()` 读取目标帧；UTF-8 和 CRLF 均按字节定位。`.traj` 使用文件自带 ULM 索引，直接提供总帧数。原名 POSCAR/CONTCAR 读取单帧，不将速度数据当作第二帧。XDATCAR 可包含重复的晶胞头部，按需重读时会定位到对应帧的头部。

未扫描到的文本帧暂不可跳转；错误尾帧不清除此前已建立的索引和当前画面。旧宿主若不提供源路径，仍只能回退到宿主的完整文本接口；要获得首帧优先的按需读取，应使用支持路径元数据的文件入口或“按路径打开”。

## 正在写入的文件

主机路径首次 stat／读帧时记录文件身份和字节末端，后续请求共用不透明会话标识。XYZ／VASP／dump／GRO／TRR 仅索引该范围内的完整帧，忽略边界处的未完成帧，完成后不继续追踪追加内容。更新通知不会自动重载；重新打开才获得新的边界。日志和 CELL 也固定各自打开时的范围，CP2K 仍按步号严格配对，不以相邻晶胞补缺失步。

不先复制或扫描完整文件：起始块和末端块先保存摘要，索引／读取经过的 256 KiB 块逐步记录 SHA-256，重新访问时复核。文件被替换、变短或同大小改写会报错；增长后若复核到旧块变化，也会报错。这依赖模拟程序只追加的约定，不能保证发现尚未访问区间被改写后同时追加的情况。需要任意修改下的严格时间点快照时，应先提供稳定副本。

摘要只保存元数据，不保存整条轨迹；帧索引和摘要随文件长度增长，坐标缓存仍有限。ASE ULM `.traj` 会更新文件头，继续严格版本检查；旧版 API 的文件版本标识保持原有严格行为。本地浏览器 File 输入维持固定 File 的读取逻辑，不提供实时追踪。

## 场景与光影

`scene.js` 捕获显示规则并统一执行：固定原子组质心校正 → Wrap → 原子样式/显隐。相机投影、视角、画布比例以及光照由预览和导出共同使用。动画将设置固定在开始导出时，按 ID 或兼容的原子顺序映射局部样式；不改变交互预览的帧号、选择或相机。

切换 Wrap 时，各视口按新的显示范围重新居中和取景，保留旋转方向。拖动平移后仍绕结构中心旋转。之后播放和切帧会保留已调整的相机位置与缩放。

快照和动画沿用同一 WebGL 渲染器、半径、配色、编号、氢键。临时选择圈、测量线和界面控件仍不导出。PNG 可以透明，JPEG/PDF 和动画使用白底；画布尺寸受实际 GPU 能力限制。

光影预设在 `scene.js` 集中定义主光方向、补光、漫反射、高光强度与高光指数。`renderer_adapter.py` 为原子球与键添加相同的材质参数，切换光照复用现有模型。默认影棚保留柔和主光和宽高光。环境遮蔽使用 [3Dmol.js 的 WebGL 着色器](https://github.com/3dmol/3Dmol.js/tree/master/src/WebGL/shaders)，视觉效果参考 [Speck 的环境遮蔽示例](https://github.com/wwwtyro/speck#ambient-occlusion)。该模式在 WebGL 2 上启用屏幕空间环境遮蔽，WebGL 1 保留相同的光源和材质参数。着色器适配会校验固定版本的匹配数量。

## Validation / 验证

- Backend: first frame before a malformed tail; >64 MiB XDATCAR; offset-only XYZ/VASP indexing; exact random refetch; file replacement detected even at offset 0.
- Browser readers/cache: CRLF and UTF-8 across chunk boundaries; POSCAR/CONTCAR/XDATCAR; early availability; LRU count/byte eviction and refetch; duplicate request coalescing; ASE logical offsets.
- Scene/navigation: last requested frame wins; stale file responses ignored; fixed style/camera during export; COM before wrap; atom-ID style mapping; original coordinates unchanged.
- Local browser protocol host: first frame displayed while indexing, random jump to frame 750 of 800, transparent cropped PNG and four-frame MP4 exported. Native Codex host and remote UI acceptance remain separate from these tests.

Run the regression suite from the repository root:

```sh
python3 -m unittest discover -s tests -p 'test_*.py'
for test in tests/test_*.cjs; do node "$test" || exit 1; done
```

远程打开 CP2K XYZ＋CELL 时，插件在文件所在主机校验并缓存 CELL 步号表。每次读取坐标都核对同一 CELL 文件版本，将当帧晶胞随 XYZ 一并返回。后台索引只返回偏移，不传坐标或晶胞表。
