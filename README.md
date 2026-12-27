# MAIVERSE

**舞萌玩家的本地 Simai 谱面播放器。** 看谱、拆手序、自己试打，再把想分享的几秒导成视频。

[**下载 Windows x64 便携版**](https://github.com/PorridgeX/MAIVERSE/releases/download/v1.1.4/MAIVERSE-1.1.4-Windows-x64.zip)　·　[**下载 Android APK**](https://github.com/PorridgeX/MAIVERSE/releases/download/v1.1.4/MAIVERSE-1.1.4.apk)　·　[全部版本](https://github.com/PorridgeX/MAIVERSE/releases)　·　[使用指南](docs/guide.md)

![MAIVERSE 首页，工业黄配色与环形谱面唱盘](docs/screenshots/home.png)

## 把一段难谱拆开看

左手按住外键 HOLD，右手能不能沿内屏转完这一圈？先用 **自动** 看清音符和滑轨，再按 `F6` 切到 **AI**，看看两只手分别去了哪里。打开 **显示双手轨迹**，蓝色是左手，红色是右手，实线表示接触，虚线表示抬手。

> **关于音符皮肤**　截图中的音符使用 MAIVERSE 自绘的非官方皮肤。Windows 版支持[切换本地皮肤](docs/guide.md#音符皮肤)。如需官方样式，请自行获取有权使用的官方皮肤素材，仓库和安装包均不附带。

![系ぎて Re:MASTER 的 AI 双手演示，左右两侧显示曲绘、实时达成率和各档判定](docs/screenshots/hands.png)

AI 会结合前后几小节安排分手。短纵连可以单手接，长串连打可以左右交替。遇到慢速滑轨，它会考虑先滑一段、腾手接其他音符，再回来收尾。手没赶到也会掉分，适合拿来比较手法。

想自己试一遍，切到 **手动** 即可。播放速度可调到 **0.5×–2×**，暂停后按 `.` 逐帧看落点。还可以只调滑轨出现的早晚，保留星星头原来的时机。

## 从选曲到结算

首页唱盘外圈的起伏来自谱面的音符密度。鼠标移到曲目上，曲绘沿斜线铺开，唱片也换上同一张封面。进入播放后，曲绘和实时成绩退到两侧，圆盘中央留给读谱。

| 首页 · 曲绘随选曲展开 | 曲库 · 搜索、筛选与难度切换 |
| --- | --- |
| ![悬停在 Aegisfortia 上时的曲绘背景](docs/screenshots/jacket.png) | ![曲库中的封面预览、谱师和难度](docs/screenshots/library.png) |

### 一颗绝赞丢了多少分？

手动和 AI 共用一套本地模拟判定，区分 **33 个内屏触区和 8 个外键**。HOLD 会检查按住了多久，SLIDE 按经过的分区推进，再看收尾时机。滑轨经过 TOUCH 时，时机合适就能顺手带走。

结算表按音符类型拆分 **Critical Perfect** 和 **Perfect**，可以单独看 BREAK。再看下方的偏差图，就能找到整段偏早或偏晚的位置。想听清偏差，还能分开播放跟随谱面的**正解音**和跟随实际命中的**判定音**。

![结算页展示达成率、DX 分、各类音符判定与全曲偏差](docs/screenshots/results.png)

## 把精彩的几秒分享出去

Windows 版播放时按 `[` 标起点、`]` 标终点，再按 `Ctrl + E` 即可导出 MP4。选 **纯谱面** 给朋友看配置，或选 **AI** 带上双手轨迹、曲绘和实时成绩。导出全曲或截到曲尾时，还能保留结算动画。

| 片段导出 · 1080p / 2K / 4K，最高 120 FPS | 结算演出 · SSS+、AP、AP+ 与 101% |
| --- | --- |
| ![导出视频时选择片段、帧率和画面内容](docs/screenshots/export.png) | ![101% 理论值专属结算演出](docs/screenshots/maximum.png) |

## 第一次打开

- **Windows**　完整解压后双击 `MAIVERSE.exe`，无需安装 Python。保留系统中的 Edge 或 Chrome，按 `F2` 打开自己的 `maidata.txt`。
- **Android**　安装 APK，在首页点 **选择曲库文件夹**，选中存放各首歌曲的上级目录。
- **iPad**　与电脑连接同一局域网，在电脑上双击 `MAIVERSE-iPad.cmd`，用 iPad 扫码打开电脑曲库。

没有曲库也能先试内置练习谱 **Pulse Circuit**。截图中的歌曲、谱面和曲绘仅用于演示，需由玩家自行准备。

[使用与开发指南](docs/guide.md)　·　[判定规则与模拟边界](MECHANICS.md)　·　[AI 手法研究](docs/AI-video-training.md)　·　[反馈问题](https://github.com/PorridgeX/MAIVERSE/issues)
