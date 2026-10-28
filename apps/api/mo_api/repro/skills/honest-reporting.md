# skill: honest-reporting
- 结论只由证据决定：run_and_verify 的 verified=true 才算通过；口头“应该能跑”不算。
- 结论四档：reproduced（实验步骤验证通过且数值在容差内或无可对照数值但实验跑通）、partially_reproduced（只有冒烟/缩小规模通过，或部分指标偏差大）、not_reproduced（跑通但数值明显不符，或跑不通）、blocked（缺硬件/数据/凭据且用户无法提供）。
- 缩小规模、改过源码、换过依赖版本都要写进报告；没验证的项写“未验证”。
- 数值对比用 compare_results；不要自己心算偏差。
- 报告语言：中文，简洁；先结论，再证据（命令+退出码+关键输出），再问题与修复，再未完成项与下一步建议。
