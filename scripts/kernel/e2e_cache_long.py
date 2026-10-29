"""Long realistic conversation cache measurement (~20k+ prompt tokens, 8 turns, a memory confirmed mid-way).
usage: python3 e2e_cache_long.py <web> <api> <sessions_dir> <out_dir>   (stack started by e2e_stack.sh)
Writes <out_dir>/cache_long.json with per-call rows and per-turn hit rates."""
import json, os, sys, time
sys.path.insert(0, os.path.dirname(__file__))
from e2e_memory import OUT, balance, cache_rows, mem_events, new_chat, req, send  # noqa: E402

NOTES = [
    ("GCN 原论文笔记", "Kipf & Welling 2017 提出用一阶切比雪夫近似的谱图卷积，传播规则 H' = σ(D^-1/2 (A+I) D^-1/2 H W)。"
     "在 Cora/Citeseer/Pubmed 上做半监督节点分类，Cora 准确率 81.5%。两层模型，隐藏 16 维，dropout 0.5，学习率 0.01，权重衰减 5e-4。"),
    ("GAT 笔记", "Veličković 2018 用掩码自注意力为邻居分配权重，多头注意力（8 头×8 维），Cora 83.0%。注意力系数 LeakyReLU(a^T[Wh_i||Wh_j]) 后 softmax。"),
    ("过平滑", "Li 2018 指出 GCN 本质是拉普拉斯平滑，层数加深后节点表示趋同；Oono & Suzuki 2020 证明表达能力指数下降。缓解：残差、DropEdge、PairNorm、APPNP 个性化 PageRank 传播。"),
    ("GraphSAGE", "Hamilton 2017 归纳式学习，邻居采样 + 聚合器（mean/LSTM/pooling），适合大图，minibatch 训练，Reddit 数据集 F1 0.95。"),
    ("评测协议", "Shchur 2018 指出固定划分导致结论不稳，建议多次随机划分 + 多随机种子，报告均值与标准差；超参在验证集上选。"),
    ("CPU 训练经验", "小图（几千节点）全图训练在 CPU 上每个 epoch 毫秒级；PyG 的 SparseTensor 可减少内存；num_workers 对全图训练无意义。"),
    ("消融设计", "每次只改一个因素：层数、隐藏维度、dropout、是否自环、归一化方式；固定其余超参，跑 10 个种子。"),
    ("写作提纲", "引言—相关工作—方法—实验设置—主结果—消融—局限—结论；图表统一字体，表格加粗最好结果。"),
]
QUESTIONS = [
    "请帮我把这段笔记整理成 5 条要点，并指出哪些数字需要我回原文核对。",
    "结合前面的笔记，比较一下它和上一段的方法，各给 3 条优缺点。",
    "这对我做实验设计有什么启发？给一个具体的小实验。",
    "顺便说一下我的习惯，请长期记住：以后所有表格里的数字统一保留三位小数，并且表格后面要附一句话结论。现在请把前面几段笔记的关键数字做成一张表。",
    "继续：把这段笔记的要点加进前面的表格思路里，按我的习惯输出一张新表。",
    "根据目前所有笔记，帮我列一个两周的实验计划，按天给出。",
    "检查一下前面所有回答里有没有前后矛盾的地方，列出来。",
    "最后，按我的习惯给一张汇总表，并写一段 200 字的总结。",
]


def main_rows(rows):
    return [r for r in rows if (r.get("fp") or {}).get("n_tools")]


def run():
    b0 = balance()
    cid = new_chat("e2e 长对话缓存")
    turns, prev_prompt = [], None
    mode = os.environ.get("CACHE_MODE", "paste")  # paste: big pasted excerpts each turn; chat: short realistic messages
    pad = "" if mode == "chat" else "（以下是我从论文里摘的原文片段，供参考）" + "这一段原文讨论了实验设置、数据划分、超参数选择与统计显著性检验的细节，作者强调结果需要多次重复。" * 30
    extra = ["把第 {k} 段笔记里最容易被误解的一点讲清楚。", "针对第 {k} 段，给出一个能在 CPU 上半天内跑完的验证实验。"]
    plan = list(NOTES) + ([(f"追问{k}", "") for k in range(1, 9)] if mode == "chat" else [])
    QS = QUESTIONS + [extra[k % 2].format(k=k % 8 + 1) for k in range(8)]
    for i, (title, note) in enumerate(plan):
        c0 = len(cache_rows())
        ans, _ = send(cid, (f"【{title}】{note}\n\n{pad}\n\n{QS[i]}" if note else QS[i]), timeout=600)
        time.sleep(2)
        rows = main_rows(cache_rows()[c0:])
        hit = sum(int(r.get("prompt_cache_hit_tokens") or 0) for r in rows)
        tot = sum(int(r.get("prompt_tokens") or 0) for r in rows)
        reuse = (round(int(rows[0].get("prompt_cache_hit_tokens") or 0) / prev_prompt, 3) if rows and prev_prompt else None)
        t = {"turn": i + 1, "calls": len(rows), "prompt_tokens": tot, "hit_tokens": hit,
             "hit_rate": round(hit / tot, 3) if tot else None, "first_call_prompt": rows[0]["prompt_tokens"] if rows else None,
             "prefix_reuse_vs_prev_turn": reuse, "answer_head": ans[:120]}
        if rows:
            prev_prompt = int(rows[-1].get("prompt_tokens") or 0)
        if i == 3:  # mid-conversation memory: accept the proposal like the chat card would
            for _ in range(30):
                props = [m for m in mem_events(cid)["memories"] if m["status"] == "proposed"]
                if props or [m for m in mem_events(cid)["memories"] if m["status"] == "active"]:
                    break
                time.sleep(3)
            for m in props:
                req("POST", f"/api/memory/{m['id']}/confirm", {})
            t["memory_confirmed"] = [m["content"] for m in mem_events(cid)["memories"] if m["status"] == "active"]
        turns.append(t)
        print(json.dumps(t, ensure_ascii=False), flush=True)
    ev = [e for e in mem_events(cid)["compactions"]]
    allrows = [r for t in turns for r in [t]]
    later = [t for t in turns if t["turn"] >= 2]
    hit = sum(t["hit_tokens"] for t in later); tot = sum(t["prompt_tokens"] for t in later)
    b1 = balance()
    res = {"chat": cid, "turns": turns, "compactions": len(ev),
           "hit_rate_turns_2plus": round(hit / tot, 3) if tot else None,
           "hit_rate_after_memory_update": None, "max_prompt_tokens": max((t["first_call_prompt"] or 0) for t in turns),
           "spend_cny": round(b0 - b1, 4) if b0 is not None and b1 is not None else None}
    after = [t for t in turns if t["turn"] >= 5]
    h2 = sum(t["hit_tokens"] for t in after); t2 = sum(t["prompt_tokens"] for t in after)
    res["hit_rate_after_memory_update"] = round(h2 / t2, 3) if t2 else None
    res["mode"] = mode
    json.dump(res, open(os.path.join(OUT, f"cache_long_{mode}.json"), "w"), ensure_ascii=False, indent=1)
    print(json.dumps({k: v for k, v in res.items() if k != "turns"}, ensure_ascii=False))


if __name__ == "__main__":
    run()
