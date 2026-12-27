# 用真人手元训练分手网络

双击 [MAIVERSE-AI-Video.cmd](../MAIVERSE-AI-Video.cmd) 进入曲库，选曲后看状态栏的「手元学习」，也可按 F6。普通 [AI](../MAIVERSE-AI.cmd) 沿用原版模型。两种入口都能离线播放，不需要安装训练工具。

运行 `python -m handstudy.report` 可用下方离线复测环境生成 `research/imitation/review.html`。打开复盘页后可以切换录像，单独看跨侧、预测不同或判断正确的跨侧。每一项都能跳到原录像。黄色框标出这一拍对应的键，绿色深浅表示从录像估计出的手套信号。网络的右手概率是模型输出，未做概率校准。

## 学了哪些数据

| 用途 | 录像 | 对齐后的按键事件 | 左右手标注 |
| --- | --- | ---: | ---: |
| 训练 | [Remiria《系ぎて》Re:MASTER](https://www.bilibili.com/video/BV1Ui421X7WE/) | 952 | 121 |
| 训练 | [Yoshiki《RondeauX of RagnaroQ》](https://www.bilibili.com/video/BV1dX43enEAs/) | 880 | 87 |
| 训练 | [llsama_《Vallista》](https://www.bilibili.com/video/BV1Bx4y1J79k/) | 539 | 163 |
| 训练 | [llsama_《神々が恋した幻想郷》](https://www.bilibili.com/video/BV1G4XvYoEHP/) | 799 | 176 |
| 选训练轮数 | [llsama_《宿星審判》](https://www.bilibili.com/video/BV1JL39zwEEV/) | 666 | 122 |
| 独立测试 | [ARALE君《Boys O’Clock》](https://www.bilibili.com/video/BV1WfypB7EKj/) | 468 | 152 |

共采样 11,823 个画面时刻。视频时钟和谱面时钟不能直接相加使用同一偏移量。例如白系约需加 13.89 秒，Vallista 约需减 1.59 秒。每段视频分别标出八个环上基准点，校正透视，再搜索手套信号与按键事件最吻合的时间差。按五个连续时间段检查漂移。最近画面相差超过 64 毫秒时屏蔽该时刻，不补造缺帧。

[人工标注](../handstudy/annotations.json)按本地谱面的 TAP 和 HOLD 起点顺序计数，包括星头。标注来自静音画面或画面提取的手套和前臂轮廓。对看不清的样本跳过左右手监督。遮挡、手套颜色、相邻按键和每秒约 12 至 19 次的采样速度都会引入误差。这些记录没有真实机器的传感器日志，不能确定指尖击中的毫秒时刻，也不能可靠区分内屏和外键。

## 网络怎样学习

[训练程序](../handstudy/train.py)从随机权重开始。每拍输入当前和前后各四个按键事件的位置、时间间隔、长按时长、双押相对位置，以及同时存在的滑轨起终点。左右镜像同时翻转标签和画面信号。不输入曲名、玩家名、歌曲编号或绝对时间。训练集没有原 AI 的分手输出或达成率标签。

同一个 32 单元隐藏层接两个训练目标。

1. 对 547 个有左右手标注的击打，预测哪只手打这一颗。
2. 对 3,170 个对齐的训练事件，预测击打前后 −160、−80、0、80、160 毫秒的八区手套信号。画面经过分区、背景扣除和归一化。信号也会受到暗背景和游戏特效影响。这个目标只提供动作线索，无法单独区分左右手。

根据《宿星審判》的左右手验证损失选中第 24 轮。播放器加载[新权重](../orbit/video_policy.json)时只保留分手输出。它给独立 TAP、HOLD 和星头提供左右手选择。纵连拆分、连扫、TOUCH 组合、滑轨走法、手被占用时的修正和移动限制仍由已有规划器处理。当前还不能从像素端到端生成整套双手轨迹。

## 学习效果与局限

对《Boys O’Clock》的 152 个可辨认样本，先比较网络原始选择，再另行检查整谱。跨侧指左手打 1 至 4 号或右手打 5 至 8 号，实际手臂不一定相交。

| 方案 | 与录像一致 | 其中跨侧正确 |
| --- | ---: | ---: |
| 左右半圈固定分手 | 139 / 152 | 0 / 13 |
| 只用左右手标注训练 | 143 / 152 | 4 / 13 |
| 左右手标注和画面信号联合训练 | 139 / 152 | 4 / 13 |

联合模型认出了四次跨侧，也把四个同侧击打判成了跨侧。例如[约 104 秒](https://www.bilibili.com/video/BV1WfypB7EKj/?t=103)的左手打 1 号位预测正确，[约 22 秒](https://www.bilibili.com/video/BV1WfypB7EKj/?t=21)的右手打 8 号位预测错误。左右手均由画面人工辨认，存在标注噪声。没有证据表明加上这版画面特征会稳定提高分手准确率。

额外做了[按玩家分组的交叉检查](../handstudy/crosscheck.py)。每次把同一玩家的所有录像一起留出，另一个玩家用于选轮数。四轮分别重新训练，累计 821 个标注，联合模型答对 722 个，固定半圈答对 728 个，纯标注训练答对 723 个。这里每轮的训练集不同，不能和单个导出模型的独立测试混为一谈。

[207 张整谱回放](../handstudy/compare.py)共 153,179 个音符，使用原项目留出集并排除本轮六个参考曲名和短版万花筒。按 1×、默认跳区和自动纵连方式重跑。原版 22 MISS、平均 100.9818%，实验版 23 MISS、平均 100.9806%。199 张达成率持平，8 张下降。两版均没有超出项目速度上限的轨迹段。当前保留独立试用入口。

[训练脚本](../handstudy/train.py) 会在 `research/imitation/` 下生成对应的 `*-metrics.json`，其中记录样本量、对齐检查和各组结果。测试只覆盖能标注的击打，不能推断任意新谱或所有玩家的准确率。

## 离线复测

在项目根目录使用 Python 3.12 环境。只做离线训练时读取[八区数值](../handstudy/signals/)、左右手标注和本机相应谱面，无需重新播放网页。训练工具会优先使用本机 research/imitation 下同名的手套特征文件。推理只依赖 Python 标准库和现有项目代码。

```powershell
.\.venv\Scripts\python.exe -m pip install -r handstudy/requirements.txt
.\.venv\Scripts\python.exe -m handstudy.train --out research/imitation/replica.json
.\.venv\Scripts\python.exe -m handstudy.train --aux 0 --out research/imitation/labels-only.json
.\.venv\Scripts\python.exe -m handstudy.crosscheck
.\.venv\Scripts\python.exe -m handstudy.compare
.\.venv\Scripts\python.exe -m handstudy.report
```

[采样工具](../handstudy/capture.py)支持公开播放器的可见静音画面以及本地视频。新录像需要按[机位配置](../handstudy/sources.json)标定裁切框和八个环上基准点，核对同一版谱面并独立标注左右手，再明确划分训练、验证和测试曲目。不能把旧录像的分手标注挪到另一个人的手元上。训练程序不自动替换原版手序网络。
