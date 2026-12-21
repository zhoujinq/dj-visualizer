# DJ Visualizer

打开网页就能听的音乐电台：曲库来自 B 站 UP 主 [Magnivincentw](https://space.bilibili.com/419578689) 等，
画面随音乐实时跳动，三大主题（DJ / lofi / 古典）自动跟随歌曲分类切换。

**在线地址：<https://zhoujinq.github.io/dj-visualizer/>**

## 怎么用

- 点任意位置开始，**空格**播放/暂停，**← →** 切歌，**1 / 2 / 3** 切主题，**F** 全屏
- 左侧曲库按分类筛选（全部 / 收藏 / DJ / lofi / 古典）、搜歌名；右下角调「灵敏度 / 动感 / 平滑」
- 第一次听某首歌要下载分片（约 4MB/段，8 分钟一段），之后走浏览器本地缓存，秒开、随意拖进度条
- **点分类按钮，主题立刻跟着换**：点「lofi」换 lofi 背景，点「古典」换风景轮播，点「DJ」换黑胶频谱；点「全部 / 收藏」不动主题。播放时主题也会跟着当前歌曲的分类自动切。手动点过右上角主题按钮后，锁定为你选的那套

## 想加歌怎么办

曲库是构建时内联进 `library.js` 的，**页面上没有"粘贴 BV 号加歌"的入口**——B 站接口对跨域请求直接返回 403、不支持 JSONP，音频流还强制校验 Referer，纯前端拿不到音频，留着只会是一个必然报错的输入框。要加歌就把 BV 号发给维护者，跑 `python tools/add_songs.py --only BVxxx` 后重新发布。

## 三套主题

| 主题 | 画面 | 用在哪 |
| --- | --- | --- |
| DJ | 黑胶唱片旋转 + 环形频谱 + 透视网格地面，鼓点能量环，低频推着网格前冲 | 27 首 DJ |
| lofi | Lofi Girl 动画背景循环（8 秒无缝循环），不做节奏动效 | lofi |
| 古典 | 阿尔卑斯山风景图轮播，每张停 40 秒，缓推镜头 + 交叉淡入 | 古典 |

## 架构（v1.0）

纯静态站点，无后端、无构建：

| 层 | 做法 |
| --- | --- |
| 音频 | 每首切成 8 分钟分片（DJ 64kbps / lofi 与古典 48kbps AAC），放仓库 `audio/<bvid>/pNNN.m4a`，由 jsDelivr 分发（GitHub Pages 兜底）；分片全部 faststart（索引在文件头），拿到几十 KB 就能出声 |
| 播放 | 未缓存 → 直接用 CDN 地址流式出声（浏览器按需 Range），同时后台整段下载进 IndexedDB；已缓存 → 本地 blob，秒开 |
| 拖进度 | 跨分片 seek：定位到目标段，命中缓存直接播，未命中走流式；换源后等元数据再定位，避免浏览器忽略 offset |
| 画面 | DJ 主题走 WebGL 单全屏四边形 + GLSL 片元着色器，频谱以纹理喂入；lofi 走 `<video>` 背景层；古典走双 `<img>` 交叉淡入层。WebGL 不可用时退化为精简 2D Canvas |
| 曲库 | `curate.json` 人工维护分类与清洗后的标题（≤20 字）→ `tools/add_songs.py` 下载转码切分 → `tools/build_library.py` 生成 `static/library.js`（33 首 / 256 段） |
| 素材 | `media/lofi_loop.mp4` 由 `tools/fetch_lofi_clip.py` 自动寻找循环接缝生成；`img/alps_*.jpg` 由 `tools/fetch_alps.py` + `tools/select_alps.py` 从 Unsplash 取图筛选 |

为什么不用整首大文件：jsDelivr 对 >20MB 单文件返回 403，GitHub Pages 国内只有几十 KB/s；
分片 + faststart + 流式后，线上实测首播约 2 秒出声、拖进度约 2 秒恢复，听过的段落走本地缓存。

## 版本

| 版本 | 说明 |
| --- | --- |
| v0.1 | 首个可播版本：整首音频放仓库、2D Canvas 可视化。播放不稳、动效粗糙，已存档 |
| v0.2 | 分片 + CDN + IndexedDB 缓存、WebGL 着色器重做三套风格、进度条与切歌稳定性修复 |
| v0.2.1 | 未缓存分片改流式播放（不必下完整段）+ 后台入缓存；换源后等元数据再定位 |
| v0.2.2 | 全部分片重封装为 faststart（moov 前置）。线上实测首播 2.6s、拖进度 2.1s |
| v0.2.3 | 修复「播着播着就卡」：后台下载调度器（一次一路、播放缓冲吃紧立刻让路、自适应限速）、看门狗（播放头 4 秒不动自动换 CDN 续播）、缓冲提示延迟显示、IndexedDB LRU 淘汰 |
| v0.3 | 动效重做：一个主体 + 一个背景层 + 青/品红两主色，删掉隧道、飞散光点、扫描线等光污染；网格随低频前冲、鼓点冲击环、fwidth 抗锯齿。线上实测首播 1.9s、拖进度 6.7s |
| **v1.0.0** | **三大主题收敛为 DJ / lofi / 古典**：DJ = 黑胶唱片 + 环形频谱 + 透视网格（一个主体 + 一层地面 + 真实辉光，青→紫→品红三段插值）；lofi = Lofi Girl 动画 8 秒无缝循环背景；古典 = 阿尔卑斯山 9 张图轮播、每张 40 秒。曲库扩到 33 首 / 256 段 / 828MB（DJ 27、lofi 1、古典 5），标题智能清洗（≤20 字，去掉「6861 Radio 第 XX 期」这类期数噪音），主题自动跟随歌曲分类切换 |
| **v1.0.1** | 修复分类筛选完全失效的 bug（chip 存的是显示名「古典」，歌曲字段是 id「classical」，两者永远不相等，点任何分类都是空列表）；点分类按钮立即联动切换主题；lofi 循环片重做为 0.5 倍慢放 + 24fps 插帧（14.7s，松弛感）；删除「粘贴 BV 号加歌」入口（B 站跨域 403 + 不支持 JSONP + 音频流 Referer 校验，纯前端不可能实现）与静态模式下无效的「刷新曲库」按钮；新增 `tests/ui_check.py` 回归测试 |
| **v1.0.2** | **去掉进页面的开场遮罩**：一进来就默认选中第一首（列表高亮 + 左上角显示歌名），不自动出声，等用户点左下角播放键（AudioContext 仍在用户手势里创建）；音量默认 100%。**重写鼓点检测让动效真正对上鼓点**——旧版四个硬伤：①用带平滑的频谱判 onset，瞬态被抹成缓坡，阈值随机落在坡上，画面晚 50–80ms；②脉冲按帧衰减，120Hz 屏比 60Hz 屏快一倍；③完全不补偿音频输出延迟（蓝牙耳机尤其明显）；④只取前 16 个 bin 平均，底鼓能量被稀释。新版：独立零平滑分析器 + 40–150Hz 线性能量通量 + 自适应阈值 + 按真实时间衰减 + 输出延迟队列（取最近几次中位数稳住抖动）。`tests/beat_check.py` 用鼓点时刻精确已知的合成音轨实测：120/174 BPM 命中率 96%/94%，画面点亮相对「声音到耳朵」偏差 -7ms / -5ms，蓝牙 200ms 延迟下 -6ms。「平滑」滑块改控制柱子跟随速度，不再影响鼓点判定 |
| **v1.1.0** | **修掉「歌名没有辨识度」**：v1.0 一刀切去掉期数，结果 18 首「金融DJ电台」全部同名，列表里完全分不清。改为**只在重名时**补回原标题里逐字存在的字段（如「第十八期」「第二十七期 圣诞特辑」），频道前缀「6861 Radio」照旧去掉。33 个标题现已全部唯一。**每首歌显示 B 站播放量，列表按播放量从高到低排**，最高那首标「最热」。播放量由新增的 `tools/fetch_meta.py` 从 B 站 API 抓快照写入 `cache/meta.json`。顺带修掉分类 chip 在窄窗口下被右边缘截断且滚动条隐藏看不见的问题（改换行）。`tests/ui_check.py` 新增三条断言：标题不得重名、播放量不得缺失且列表须倒序、chip 不得被截断 |
| **v1.2.0** | **播放彻底不再卡**：旧架构下未缓存的分片被下载两遍（浏览器流式一遍 + 后台入缓存一遍），后台还会在缓冲吃紧时"让路"，越让路越没缓存，于是永远卡——线上实测 150 秒累计卡顿 43.8 秒、只播了 79.3 秒。改为**下载与播放彻底解耦**：播放只用本地 blob，网络只负责提前把分片搬回家，播放不再依赖网络，预取永远不用让路。分片从 8 分钟缩到 2 分钟（≈0.95MB）。新增 `tools/cdn_speed.py`（实测各 CDN 真实分片速率）、`tests/stall_check.py`（缓冲复现）。**新增纯本地模式**：`tools/make_local.py` 把音频+页面打成一个自包含文件夹，`bases` 为相对路径时前端跳过 IndexedDB 与预取、直接读硬盘，本地服务 60 秒实测 waiting 0 次、卡顿 0ms。UI：背景改纯黑并加可隐藏按钮（快捷键 `B`）、曲库换配色且可收起、分类 chip 强制单行、标题带版本号 + 内联 SVG logo、lofi 循环片从 0.5 倍慢放改回原速 |

## 待实现

见 [`TODO.md`](TODO.md)。当前登记：听歌识曲两项（B 站号/视频全量 BGM 识别；独立的 5 秒听歌识曲项目）。


## 本地开发

**最省事：本地文件夹直读（v1.2.0 起，零网络依赖）**

```bash
python tools/make_local.py                      # 打包到 D:\私人资料\豆包工作的Agent文件夹\12-21周一 DJ听歌
# 然后双击该目录下的「启动听歌.bat」，或：
cd "D:\私人资料\豆包工作的Agent文件夹\12-21周一 DJ听歌" && python -m http.server 8765
```

产物是自包含文件夹：`index.html` / `viz.js` / `library.js`（`bases:["audio/"]` 相对路径）/ `audio/` / `img/` / `media/`。
前端识别到 bases 不是 http 就跳过 IndexedDB 与预取，直接读硬盘——实测 60 秒 waiting 0 次、卡顿 0ms。

```bash
python tests/local_check.py 60   # 本地版 21 项自测（需先起服务）
```

**其余**

```bash
python server.py            # 本地服务模式：http://127.0.0.1:8765 ，音频从 B 站现抽并缓存
python tests/viz_check.py   # 渲染验证（需先起 server.py）
python tests/static_check.py  # 静态模式端到端：首播 / 拖进度 / 切歌 / 缓存
python tests/audio_check.py   # 校验 dist/library.json 与磁盘分片一致
```

工具链：

```bash
python tools/fetch_audio.py     # 从 B 站拉音频并转码到 dist/audio/
python tools/split_audio.py     # 切成 8 分钟分片，写 dist/library.json
python tools/resplit_audio.py   # 8 分钟分片 → 2 分钟分片（-c:a copy，不重编码，带时长守恒校验）
python tools/restore_parts.py <bvid>   # 从 CDN 拉回某首歌的原始分片
python tools/build_library.py   # 生成 static/library.js
python tools/cdn_speed.py       # 实测各 CDN 拉真实分片的速率
python tools/publish.py --skip-audio --tag v1.2.0   # 上传代码到 GitHub（走 REST API）
```

> ⚠️ `dist/library.json` 现在记录的是**本地 2 分钟分片**。仓库里的 `audio/` 仍是线上用的 8 分钟分片，
> `static/library.js` 与之配套。**在把 2 分钟音频上传之前，不要用 `build_library.py` 重新生成
> `static/library.js`**，否则线上会指向不存在的文件。

## 目录

```
static/      index.html（播放器 + 界面）  viz.js（WebGL 渲染器）  library.js（曲库）
tools/       抓取 / 切分 / 生成曲库 / 发布
tests/       渲染验证、静态模式端到端、单测
dist/        本地产物（分片音频 + library.json），不提交
cache/       B 站原始音频缓存，不提交
```
