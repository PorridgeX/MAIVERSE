# 自定义音效

开场预备拍单独使用 `count-in-rim.wav`，长度 160 毫秒，48 kHz 16 位立体声。每一拍共用同一段音频。

Windows 版内置合成打击音。要替换音色，请把自备的 WAV 以表中名称放在此目录，重新启动 MAIVERSE。可以只替换其中几项，未提供的音色继续使用内置合成音。开场预备拍需要单独提供文件。

星头敲击与滑轨起滑分别触发。绝赞滑轨在收尾时叠加判定音和欢呼声。带 f 标记的触摸音符还会触发烟花音效。

## 经典方案

| 触发时机 | 文件名 |
| --- | --- |
| 普通滑轨开始滑行 | `slide_classic.wav` |
| 绝赞滑轨开始滑行 | `break_slide_start_classic.wav` |
| 绝赞滑轨完成判定 | `break_slide_judge_classic.wav` |
| 绝赞滑轨完成欢呼 | `break_slide_cheer_classic.wav` |
| 正解音 | `answer_classic.wav` |
| 普通判定 | `judge_classic.wav` |
| EX 判定 | `judge_ex_classic.wav` |
| 绝赞判定 | `break_judge_classic.wav` |
| 绝赞欢呼 | `break_cheer_classic.wav` |
| 触摸 | `touch_classic.wav` |
| 触摸长按上升音 | `touch_Hold_riser.wav` |
| 烟花 | `touch_hanabi.wav` |

星头敲击和滑轨起滑分开发声。同一时刻多条普通滑轨只播放一次滑行音。滑行 WAV 按文件原速播放，触摸长按上升音按长按时长拉伸。
