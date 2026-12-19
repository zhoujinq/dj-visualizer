# DJ 可视化播放器

B 站 UP 主 [Magnivincentw](https://space.bilibili.com/419578689/video) 的 25 支 DJ mix 做音频源，画面随音乐节拍实时跳动。三套可切换风格，参数可调。

**在线版（无需安装任何东西）**：<https://zhoujinq.github.io/dj-visualizer/>

## 怎么用

打开网页就能听。音频托管在 GitHub Pages 上，别人在自己电脑上打开同一个网址也一样能听、能看画面跳。

- 左侧曲库：频道 tab、搜索框、收藏（♥，存在浏览器本地）。
- 点一首歌直接播，播完自动下一首，会预取下一首。
- 顶部右侧切风格；⚙ 参数面板；☰ 开关曲库；⛶ 全屏。
- 底部 DJ 台：上一首 / 播放 / 下一首 / 随机 / 单曲循环 / 进度 / 音量。

快捷键：`空格` 播放暂停 · `←/→` 切歌 · `↑/↓` 音量 · `1/2/3` 切风格 · `F` 全屏 · `L` 曲库 · `P` 参数 · `S` 随机 · `R` 循环。

## 三套风格

| 风格 | 画面 | 预设（灵敏度 / 动感 / 平滑） |
| --- | --- | --- |
| 赛博朋克 | 霓虹频谱环 + 透视网格 + 镜像柱 + 波形，节拍闪屏爆粒子 | 1.2 / 1.0 / 0.6 |
| 悠扬（古典） | 呼吸光晕 + 频谱调制丝带 + 漂浮光尘，不闪屏 | 0.8 / 0.55 / 0.92 |
| 高能 | 旋转放射线 + 扩张圆环，强脉冲 | 1.6 / 1.5 / 0.5 |

换风格会载入该风格的参数预设；也可以手动拖三个滑块：
- **灵敏度**：节拍触发门槛，越高越容易跳。
- **动感**：节拍脉冲与粒子强度，0 = 只跟随频谱不爆点。
- **平滑**：频谱跟随速度，越高越柔。

## 架构：为什么是静态网页

浏览器**不能**直接播 B 站 CDN 的音频（强制校验 `Referer: https://www.bilibili.com/`，其他来源一律 403），公共 CORS 代理也不可靠。所以：

1. 本地一次性把 25 支视频的音轨抽出来，转成 AAC m4a 放进仓库 `audio/`；
2. GitHub Pages 提供带 `Access-Control-Allow-Origin: *` 的静态音频；
3. 前端用 `<audio crossorigin="anonymous">` + Web Audio `AnalyserNode` 实时分析，驱动 Canvas。

结果：只有 HTML + JS + 静态音频文件，**没有后端、没有 Python、没有 ffmpeg**，任何人在自己电脑上打开网址即可。

> 注意：GitHub Release 里的资源不带 CORS 头，音频能放但分析器读不到数据（画面不会跳），所以不用 Release 做音源。

## 目录

```
index.html          前端单文件（Canvas 可视化 + DJ 台 + 曲库 + 主题）
library.js          静态曲库（由 tools/build_library.py 生成，内联 25 首元数据 + 音频根地址）
audio/*.m4a         25 首 AAC 音频
config.json         BV 列表、仓库、UP 主信息
tools/fetch_audio.py    下载并转码（自适应码率）
tools/build_library.py  生成 library.js
tools/publish.py        用 GitHub REST API 发布（blob → tree → commit → ref），并启用 Pages
tests/              单元测试 + 真实链路 + 浏览器验证
```

## 本地开发（可选）

想加歌或改曲库才需要：

```
python server.py        # 或双击 run.bat，打开 http://127.0.0.1:8765
```

本地服务模式会现场从 B 站拉视频、抽音轨并缓存到 `cache/`；静态网页里点「添加」会提示需要本地服务。

改曲库流程：改 `config.json` 的 `bvids` → `python tools/fetch_audio.py`（加 `--rebuild` 用缓存重新转码）→ `python tools/build_library.py` → `python tools/publish.py`。

## 测试

```
python tests/static_check.py     # 静态模式：file:// 打开 → 能播 → 画面在动 → 三套主题 → 无报错
python tests/static_check.py https://zhoujinq.github.io/dj-visualizer/   # 同样一套检查跑线上
python -m unittest discover -s tests                                      # 单元测试
```

## 已知边界

- 音频压到 64 kbps AAC（超长曲目自动降到 60 kbps 左右），单文件 ≤ 30 MB——GitHub API 单次上传有体积上限，再高传不上去。
- 静态网页不能直接调 B 站接口（跨域），加歌必须走本地服务再重新发布。
- 节拍阈值是对着 174 BPM 的 DnB 标定的；慢歌（古典）建议用「悠扬」风格并把灵敏度调高。
