# 本次公开实验材料

真实模型测试版本：master `39f09fb`。实验脚本和输入材料由测试者在 MO 外准备；本目录另收录 MO 实际输出与人工恢复后的验证记录。不能据此声称 MO 自主完成了从实验设计到运行的全过程。

最终兼容性合并代码为 `3c1384f`；快速回归与历史记录重载核对在该代码上通过，未重复整个真实模型旅程。

入库文本统一为 LF 换行，数值和原回答未改写；原始 Windows 换行版本仍保留在本机审计目录。校验值针对本目录发布的字节。

- `experiment.py`：digits kNN、条件 bootstrap、两个独立合成检索工作负载、200个合成十臂问题。
- `requirements.txt`：直接依赖版本；`environment.txt`：实际实验环境的完整安装版本。
- `results.json`：含每次检索计时、曲线、版本和条件；`summary.json`：简表。
- `digits-splits-and-predictions.npz`：本次分类的数据划分、测试标签和预测，便于独立核对355/360；`manifest.json`：材料校验值。
- `experiment-overview.png`：实际数据绘图。
- `proposal_countercheck.py` 与 `proposal-countercheck.json`：验证不同候选库不能共用同一真值并保证重合率为1。
- `language-measurements.json`：本轮三领域回答的字符数和端到端时间。
- `language-samples.json`：15份实际模型回答及引导学习第一步反馈；保留原始错误，只摘取展示文本，没有运行日志、凭据或内部推理。
- `verification-summary.json`：MO 内经人工恢复后的固定目标验证、独立结果核对、证据包目录和本轮模型用量；原始运行日志不入库。

使用独立 Python 3.11 环境安装这里的依赖后，从仓库根运行：

```powershell
python docs/research/assets/2026-11-11-product-audit/experiment.py --out output/recheck-knn
```

`proposal_countercheck.py` 默认将结果写到脚本旁的 `results/`。再次运行的计时不应与本轮完全相同；随机数、数据划分和数值检查固定。运行 `experiment.py` 成功时打印 `checks_passed=1`，但这只表示脚本中的检查成立，不代表完整课程作业或论文复现。

主试验的两个规模使用不同的随机底库和查询，因此跨规模差异不是严格单变量因果估计；同一规模内所有方法使用相同数据、查询和真值。检索耗时是256次查询整批计时，除以256后的值不是逐条查询延迟分布，也没有测 p95/p99。
