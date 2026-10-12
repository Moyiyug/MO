# P4-16 机制解读：真实仓库验收（付费停止点 S4）

> 对应：决定 W7。前置：P4-15。规模：S。**这是付费步骤，需要负责人在对话里明确写出"授权 P4-16 真实验证（预算 ≤ X 元）"。没有这句话不要做。**

## 1. 目标
用真实仓库跑三个主题，开启 `MECHANISM_EXPLAINER=true`，再加上原有的报告流程（`REPORT_FLOW=slot`）：
1. hnswlib 对比 Annoy（build/query）；
2. FAISS 对比 hnswlib（build/query）；
3. LightGBM 对比 XGBoost（train/predict）。

## 2. 步骤
1. 本地启动后端和前端，按 `docs/MO_操作指南.md` 的流程从前端建任务、执行、生成报告。
2. 每个主题记录以下内容：
   - 机制解读的模型调用次数和 token（日志 `MECHANISM_DONE`）；
   - 模板比例；
   - unconfirmed 步骤数；
   - 未覆盖的项数。
3. 导出 `/workspace/reports/mech_<topic>.md`，截图放在 `/workspace/shots/mech_<topic>_{flow,cards,compare}.png`。**每张截图都要先看一遍，确认有内容再交付。**
4. 人工核对（先做自检，最后由负责人判断）：
   - 入口对不对：hnswlib 应为 `add_items`/`knn_query`，FAISS 应为 `add`/`search`，LightGBM 应为 `train`/`update`/`predict`；
   - 至少有一步落在 C++ 实现里；
   - 随机抽 5 个代码位置，打开源码核对行号；
   - 每一步读完，能说清"它做什么、为什么"；
   - 没有编造的参数或数字。

## 3. 验收（自检合格后交负责人）
- [ ] 三个主题都生成了"它内部怎么运作"这一章，`status` 为 ok 或 partial。
- [ ] 每仓模型调用 ≤ `MECHANISM_MAX_CALLS`，本轮总花费不超过授权预算。
- [ ] 模板比例 < 20%（目标 < 10%）；抽查的位置全部正确。
- [ ] 不合格项和原因写进 `docs/context/MO_Process.md`，由负责人决定下一步，比如调上限、加入口覆盖、改提示词。

## 4. Grok Build 提示词
```text
（仅在负责人授权后使用）你在仓库 MO 的 feature/p4-mechanism 分支。任务 P4-16：机制解读真实验收，预算 ≤ <X> 元。读 docs/maintenance/refactor-tasks/P4-16-paid-acceptance.md，按 §2 跑三个主题，导出报告与截图并逐张检查，填写 §3 验收与 MO_Process 记录。超预算或出现循环立即停止并报告。
```
