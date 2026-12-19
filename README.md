# DJ Visualizer

打开网页就能听的 DJ 电台：曲库来自 B 站 UP 主 [Magnivincentw](https://space.bilibili.com/419578689)，
画面随音乐实时跳动，三套风格可切换（赛博朋克 / 悠扬 / 高能）。

**在线地址：<https://zhoujinq.github.io/dj-visualizer/>**

## 怎么用

- 点任意位置开始，**空格**播放/暂停，**← →** 切歌，**1 / 2 / 3** 切风格，**F** 全屏
- 左侧曲库按频道筛选、搜歌名；右下角调「灵敏度 / 动感 / 平滑」
- 第一次听某首歌要下载分片（约 4MB/段，8 分钟一段），之后走浏览器本地缓存，秒开、随意拖进度条

## 架构（v0.2）

纯静态站点，无后端、无构建：

| 层 | 做法 |
| --- | --- |
| 音频 | 每首切成 8 分钟分片（64kbps AAC，约 4MB/段），放仓库 `audio/<bvid>/pNNN.m4a`，由 jsDelivr 分发（GitHub Pages 兜底） |
| 播放 | 整段下载 → 存 IndexedDB → blob URL 播放；播当前段时后台预取下一段和下一首首段，播放走本地不占带宽 |
| 拖进度 | 跨分片 seek：定位到目标段，命中缓存直接播，未命中才下载 |
| 画面 | 单全屏四边形 + GLSL 片元着色器；频谱（对数频率轴）/ 波形以纹理喂入；三套主题各自一套着色器分支 |
| 曲库 | `static/library.js` 内联 25 首 / 134 段元数据（含各段起始时间与时长） |

为什么不用整首大文件：jsDelivr 对 >20MB 单文件返回 403，GitHub Pages 国内只有几十 KB/s；
分片 + 本地缓存后，只有第一次下载需要等，之后和本地文件一样快。

## 版本

| 版本 | 说明 |
| --- | --- |
| v0.1 | 首个可播版本：整首音频放仓库、2D Canvas 可视化。播放不稳、动效粗糙，已存档 |
| v0.2 | 分片 + CDN + IndexedDB 缓存、WebGL 着色器重做三套风格、进度条与切歌稳定性修复 |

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
