# MAIVERSE

**让 AI 用两只手打完整张舞萌谱。** 打开本地 Simai 谱面，看它怎么分手、什么时候换手，再放慢速度，试试自己的打法。

本次高难实测，AI 在 **41 张谱面中拿下 38 个 SSS+**，其中 **9 张达到 101.0000%**。

[**下载 Windows x64 便携版**](https://github.com/PorridgeX/MAIVERSE/releases/download/v1.1.4/MAIVERSE-1.1.4-Windows-x64.zip)　·　[**下载 Android APK**](https://github.com/PorridgeX/MAIVERSE/releases/download/v1.1.4/MAIVERSE-1.1.4.apk)　·　[AI 高难实测](#ai-高难实测)　·　[手机竖屏](#手机竖屏)　·　[使用指南](docs/guide.md)

![raputa MASTER 14.9，红色右手按住 1 号外键，蓝色左手沿内屏滑行](docs/screenshots/ai-raputa.png)

**《raputa》01:07.600**　右手要按住整整 6 秒的 HOLD，左手还得绕着它滑一大圈。AI 把右手留在 1 号外键，给左手让出内屏。这一局最终拿到了 **101.0000% · ALL PERFECT+**。

> **关于音符皮肤**　截图中的音符使用 MAIVERSE 自绘的非官方皮肤。Windows 版支持[切换本地皮肤](docs/guide.md#音符皮肤)。如需官方样式，请自行获取有权使用的官方皮肤素材，仓库和安装包均不附带。

## AI 自动打歌

选 **自动** 看标准谱面演示，选 **AI** 看双手怎么打。桌面端按 `F6` 就能切到 AI。

AI 会先读完整张谱，比较几种左右手分配，连下一段从哪里起手也一起考虑。开打后，速度、急停折返和连续落手都受动作限制。两只手的实际触点交给与手动模式相同的判定引擎，赶不及接键、提前蹭到星星尾巴，都会反映在成绩里。

| 《PANDORA PARADOXXX》00:45.56 · 双手分滑，准备接下一对交叉滑轨 | 《系ぎて》02:22.64 · 右手锁住外键，左手贴着内屏扫过 |
| --- | --- |
| ![两手分别沿左右两侧的弧线向下滑动](docs/screenshots/ai-pandora.png) | ![右手压住 1 号外键，左手沿内屏外沿连续扫键](docs/screenshots/ai-tsugite.png) |
| **《封焔の135秒》00:58.00 · 左手滑圆弧，右手扫外键** | **《Xaleid◆scopiX》03:33.12 · 短 HOLD、滑轨和 TOUCH 交织** |
| ![封焔の135秒，左手沿青色圆弧滑动，右手同时接下方连打](docs/screenshots/ai-fuuen.png) | ![Xaleid◆scopiX，右手接短长按，左手移向下一条滑轨](docs/screenshots/ai-xaleid.png) |

- **短纵连还是双手交替？** 两三下能单手接住，就让另一只手准备下一组。碰上长纵连或引导交互，再考虑纯内、内外或纯外拆法。
- **慢星中间夹了 TAP？** 可以先推一段，腾手接键，再回来收尾。尾部提前塞了 TOUCH，就要提防顺手把星星也蹭掉。
- **一串 TOUCH 要拍几次？** 相邻的触点可以张开一只手覆盖，沿途的 TOUCH 也能跟着滑轨一起带走。

打开 **设置 → AI → 显示双手轨迹**，就能看到最近半秒的动作。**左蓝右红，实线接触，虚线抬手。** 播放可调到 0.5×–2×，桌面端暂停后按 `.` 逐帧看落点。

## AI 高难实测

本次用默认 AI 跑了本地曲库中定数 **14.8–15.0** 的 **41 张谱面**，共计 **47,365 个音符**。3 张 15.0 白谱全部全连。《系ぎて》只出了 2 个 GREAT，《Xaleid◆scopiX》保持了整整 2,222 连。

| SSS+ | 全连及以上 | ALL PERFECT 及以上 | 101.0000% |
| :---: | :---: | :---: | :---: |
| **38 / 41** | **39 / 41** | **23 / 41** | **9 / 41** |

点击曲名可查看这一局的高清结算图。

| 曲目 | 难度 | 达成率 | 评级 | 连击 | DX 分 |
| --- | --- | ---: | :---: | :---: | ---: |
| [raputa](docs/screenshots/result-raputa.png) | MASTER 14.9 | **101.0000%** | SSS+ | AP+ | 3942 / 3948 |
| [系ぎて](docs/screenshots/results.png) | Re:MASTER 15.0 | **100.9798%** | SSS+ | FC+ | 4176 / 4200 |
| [PANDORA PARADOXXX](docs/screenshots/result-pandora.png) | Re:MASTER 15.0 | **100.4824%** | SSS | FC | 3933 / 4026 |
| [Xaleid◆scopiX](docs/screenshots/result-xaleid.png) | Re:MASTER 15.0 | **100.1169%** | SSS | FC | 6444 / 6666 |
| [封焔の135秒](docs/screenshots/result-fuuen.png) | MASTER 14.8 | **100.9944%** | SSS+ | AP | 3261 / 3276 |
| [Our Wrenally](docs/screenshots/result-our-wrenally.png) | MASTER 14.8 | **101.0000%** | SSS+ | AP+ | 2997 / 2997 |

| 《raputa》· 101.0000% | 《Our Wrenally》· 999 个 Critical Perfect |
| --- | --- |
| ![raputa 的 AI 理论值演出](docs/screenshots/raputa-finale.png) | ![Our Wrenally 的 AI 结算，DX 分 2997 / 2997](docs/screenshots/result-our-wrenally.png) |

**同样是 101%，DX 分也能不同。** 《raputa》有 3 个 TAP 和 3 个 HOLD 拿到 Perfect，77 个 BREAK 全部为 Critical Perfect，达成率仍然满分，DX 分少了 6 分。《Our Wrenally》则连 DX 分也拿满了。

<details>
<summary>展开全部 41 张谱面的成绩与测试条件</summary>

使用 [MAIVERSE v1.1.4](https://github.com/PorridgeX/MAIVERSE/releases/tag/v1.1.4) 默认 AI，全曲 1× 规划，开启动作限制，纵连拆法设为自动选择。定数以本次本地谱面文件为准，同一首歌的不同难度单独统计。同一套双手动作分别直接推进到曲尾、按 60 Hz 逐步回放，两种方式得到的逐音符判定等级一致。

这些是播放器内的模拟成绩。下表也保留了失误较多的《Xaleid◆scopiX (2)[DX]》短版，它和上面的 15.0 白谱分开计算。

| 曲目 | 难度 | 达成率 | 评级 | 连击 | MISS | DX 分 |
| --- | --- | ---: | :---: | :---: | ---: | ---: |
| 系ぎて | Re:MASTER 15.0 | 100.9798% | SSS+ | FC+ | 0 | 4176 / 4200 |
| PANDORA PARADOXXX | Re:MASTER 15.0 | 100.4824% | SSS | FC | 0 | 3933 / 4026 |
| Xaleid◆scopiX | Re:MASTER 15.0 | 100.1169% | SSS | FC | 0 | 6444 / 6666 |
| raputa | MASTER 14.9 | 101.0000% | SSS+ | AP+ | 0 | 3942 / 3948 |
| QZKago Requiem | Re:MASTER 14.9 | 100.9972% | SSS+ | AP | 0 | 3528 / 3543 |
| 7 Wonders | MASTER 14.9 | 100.9935% | SSS+ | AP | 0 | 3850 / 3855 |
| World's end BLACKBOX | MASTER 14.9 | 100.9888% | SSS+ | FC+ | 0 | 3961 / 3966 |
| 宙天 | MASTER 14.9 | 100.9883% | SSS+ | AP | 0 | 3170 / 3174 |
| PANDORA PARADOXXX | MASTER 14.9 | 100.9838% | SSS+ | AP | 0 | 3912 / 3927 |
| Schwarzschild | Re:MASTER 14.9 | 100.9799% | SSS+ | FC+ | 0 | 2620 / 2625 |
| sølips | MASTER 14.9 | 100.9418% | SSS+ | AP | 0 | 2903 / 2919 |
| Latent Kingdom | MASTER 14.9 | 100.9337% | SSS+ | FC+ | 0 | 4084 / 4113 |
| the EmpErroR | Re:MASTER 14.9 | 100.8947% | SSS+ | FC | 0 | 3154 / 3171 |
| Xaleid◆scopiX (2) [DX] | MASTER 14.9 | 76.6448% | BBB | — | 130 | 3824 / 4224 |
| In Chaos | Re:MASTER 14.8 | 101.0000% | SSS+ | AP+ | 0 | 2637 / 2640 |
| Garakuta Doll Play | Re:MASTER 14.8 | 101.0000% | SSS+ | AP+ | 0 | 3022 / 3030 |
| Our Wrenally | MASTER 14.8 | 101.0000% | SSS+ | AP+ | 0 | 2997 / 2997 |
| SILENT BLUE | MASTER 14.8 | 101.0000% | SSS+ | AP+ | 0 | 3251 / 3258 |
| the EmpErroR | MASTER 14.8 | 101.0000% | SSS+ | AP+ | 0 | 3168 / 3171 |
| チューリングの跡 | MASTER 14.8 | 101.0000% | SSS+ | AP+ | 0 | 2863 / 2868 |
| Straight into the lights | MASTER 14.8 | 101.0000% | SSS+ | AP+ | 0 | 3333 / 3333 |
| OV3RCLOCK | MASTER 14.8 | 101.0000% | SSS+ | AP+ | 0 | 2781 / 2781 |
| Aegisfortia | MASTER 14.8 | 100.9981% | SSS+ | AP | 0 | 3216 / 3222 |
| Customized Justice | MASTER 14.8 | 100.9973% | SSS+ | AP | 0 | 3220 / 3228 |
| WiPE OUT MEMORIES | MASTER 14.8 | 100.9972% | SSS+ | AP | 0 | 3310 / 3315 |
| Heavenly Blast | MASTER 14.8 | 100.9968% | SSS+ | AP | 0 | 3497 / 3507 |
| False Amber (…) | MASTER 14.8 | 100.9950% | SSS+ | AP | 0 | 3573 / 3576 |
| 封焔の135秒 | MASTER 14.8 | 100.9944% | SSS+ | AP | 0 | 3261 / 3276 |
| 魔法仕掛けのファンタジア | MASTER 14.8 | 100.9932% | SSS+ | AP | 0 | 3161 / 3165 |
| 雷切-RAIKIRI- | Re:MASTER 14.8 | 100.9891% | SSS+ | AP | 0 | 3488 / 3501 |
| QZKago Requiem | MASTER 14.8 | 100.9883% | SSS+ | AP | 0 | 3304 / 3315 |
| ℝ∈Χ LUNATiCA | MASTER 14.8 | 100.9882% | SSS+ | FC+ | 0 | 3303 / 3309 |
| Excalibur ～Revived resolution～ | MASTER 14.8 | 100.9844% | SSS+ | FC+ | 0 | 2910 / 2922 |
| larva | MASTER 14.8 | 100.9616% | SSS+ | FC+ | 0 | 3498 / 3519 |
| Glorious Crown | MASTER 14.8 | 100.9506% | SSS+ | FC | 0 | 3440 / 3450 |
| Alea jacta est! | Re:MASTER 14.8 | 100.9377% | SSS+ | FC+ | 0 | 3389 / 3411 |
| Divide et impera! | MASTER 14.8 | 100.9374% | SSS+ | FC | 0 | 3661 / 3675 |
| 怒槌 | MASTER 14.8 | 100.9207% | SSS+ | — | 1 | 3554 / 3564 |
| FLΛME/FRΦST | MASTER 14.8 | 100.8164% | SSS+ | FC | 0 | 3130 / 3138 |
| 氷滅の135小節 | MASTER 14.8 | 100.7613% | SSS+ | FC+ | 0 | 3342 / 3375 |
| VeRForTe αRtE:VEiN | MASTER 14.8 | 100.5315% | SSS+ | FC | 0 | 3147 / 3192 |

</details>

## 手机竖屏

**在 Android 上，单手选歌，竖屏就能看完一整局。** 首页左右滑动唱盘预览曲绘，进曲库选好难度，点 **AI** 就能在手机本地规划双手，无需连接电脑。

| 首页 | 选曲 | AI 打歌 | 结算 |
| :---: | :---: | :---: | :---: |
| ![安卓竖屏首页，唱盘和曲绘背景随歌曲变化](docs/screenshots/android-home.png) | ![安卓竖屏曲库，封面、筛选器和难度列表](docs/screenshots/android-library.png) | ![安卓竖屏 AI 演示，判定和进度条排在圆盘下方](docs/screenshots/android-ai.png) | ![安卓竖屏结算，系ぎて 100.9798% 和判定偏差图](docs/screenshots/android-results.png) |

竖屏时，**达成率在上，圆盘居中，判定明细和进度条在下**。想看清一段快滑，可以用前后 0.5 秒按钮反复定位，也可以旋转到横屏、锁定全屏，避免误触。

*以上为 v1.1.4 APK 内置界面在手机竖屏视口下的截图，可点开查看原图。*

## 尽力还原本家的读谱节奏和操作手感

![系ぎて Re:MASTER，双手轨迹、分段消除的滑轨与实时判定](docs/screenshots/hands.png)

**看星星怎么走。** 星星头的转速随滑轨长度和滑行时间变化。两条轨迹交叠时，先滑走的箭头显示在上层，清掉后自然露出下一条。还可以按拍调整滑轨出现的早晚，星星头的时机保持不变。

**看手碰到了哪里。** 手动和 AI 共用 **33 个内屏触区和 8 个外键**。TAP 看按下的时刻，HOLD 还看中途按住了多久。SLIDE 的箭头随经过的分区逐段消失，判定快慢看进入尾区的时机。相邻的同组 TOUCH 命中过半，其余触点也能一起判上。

**听出早了还是晚了。** 正解音跟着谱面走，判定音跟着实际命中走。可以分别试听，再对照 FAST / LATE 和全曲偏差图，找到总是抢拍的那一段。

结算表将 **Critical Perfect** 和 **Perfect** 分列，BREAK 单独一行。下图这局《系ぎて》里，100 个 BREAK 全部拿到 Critical Perfect，两次 GREAT 都出在 TAP。具体判定窗和部分复杂滑轨的近似处理见[判定说明](MECHANICS.md)。

![系ぎて Re:MASTER 的 AI 结算，1400 连击，100 个 BREAK 全部 Critical Perfect](docs/screenshots/results.png)

## 从唱盘到曲库

![MAIVERSE 工业黄首页，唱盘外圈随谱面密度起伏](docs/screenshots/home.png)

黑、白和工业黄贯穿整套界面。首页唱盘外圈的起伏来自谱面密度，鼠标移到曲目上，曲绘沿斜线展开，唱片也换上同一张封面。进入播放后，曲绘和实时成绩退到两侧，圆盘中央留给读谱。

| 首页 · 曲绘随选曲展开 | 曲库 · 搜索、筛选与难度切换 |
| --- | --- |
| ![悬停在 Aegisfortia 上时的曲绘背景](docs/screenshots/jacket.png) | ![曲库中的封面预览、谱师和难度](docs/screenshots/library.png) |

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

[使用与开发指南](docs/guide.md)　·　[判定规则与模拟边界](MECHANICS.md)　·　[AI 手法研究](docs/AI-video-training.md)　·　[全部版本](https://github.com/PorridgeX/MAIVERSE/releases)　·　[反馈问题](https://github.com/PorridgeX/MAIVERSE/issues)
