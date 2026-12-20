# DJ Visualizer

打开网页就能听的音乐电台：曲库来自 B 站 UP 主 [Magnivincentw](https://space.bilibili.com/419578689) 等，
画面随音乐实时跳动，三大主题（DJ / lofi / 古典）自动跟随歌曲分类切换。

**在线地址：<https://zhoujinq.github.io/dj-visualizer/>**

## 怎么用

- 点任意位置开始，**空格**播放/暂停，**← →** 切歌，**1 / 2 / 3** 切主题，**F** 全屏
- 左侧曲库按分类筛选（全部 / 收藏 / DJ / lofi / 古典）、搜歌名；右下角调「灵敏度 / 动感 / 平滑」
- 第一次听某首歌要下载分片（约 4MB/段，8 分钟一段），之后走浏览器本地缓存，秒开、随意拖进度条
- 主题默认跟随当前歌曲的分类自动切换；手动点过主题按钮后锁定为你选的那套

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

## 本地开发

```bash
python server.py            # 本地服务模式：http://127.0.0.1:8765 ，音频从 B 站现抽并缓存
python tests/viz_check.py   # 渲染验证（需先起 server.py）
python tests/static_check.py  # 静态模式端到端：首播 / 拖进度 / 切歌 / 缓存
```

工具链：

```bash
python tools/fetch_audio.py     # 从 B 站拉音频并转码到 dist/audio/
python tools/split_audio.py     # 切成 8 分钟分片，写 dist/library.json
python tools/build_library.py   # 生成 static/library.js
python tools/publish.py --tag v0.2   # 上传并提交到 GitHub（走 REST API）
```

## 目录

```
static/      index.html（播放器 + 界面）  viz.js（WebGL 渲染器）  library.js（曲库）
tools/       抓取 / 切分 / 生成曲库 / 发布
tests/       渲染验证、静态模式端到端、单测
dist/        本地产物（分片音频 + library.json），不提交
cache/       B 站原始音频缓存，不提交
```
