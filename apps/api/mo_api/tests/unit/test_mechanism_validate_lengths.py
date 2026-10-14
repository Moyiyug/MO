from types import SimpleNamespace

from mo_api.services.mechanism.validate import _display_len, _shorten_io, step_problems


def _draft():
    return SimpleNamespace(
        params_candidates=["q", "k", "v"],
        excerpt="def flash_attn_func(q, k, v, softmax_scale=None): return FlashAttnFunc.apply(q, k, v)",
        qualname="flash_attn.flash_attn_interface.flash_attn_func",
    )


def test_qualname_counts_as_tail():
    assert _display_len("`flash_attn.flash_attn_interface._flash_attn_forward` 前向") == len("_flash_attn_forward 前向")


def test_long_io_item_is_shortened_not_rejected():
    item = "`q`：查询张量（batch_size, seqlen, nheads, headdim），半精度"
    out = _shorten_io(item)
    assert _display_len(out) <= 40 and out.startswith("`q`")


def test_flash_style_step_with_long_qualname_is_kept():
    index = SimpleNamespace(by_name={"FlashAttnFunc": [], "flash_attn_func": []})
    raw = {
        "step_id": "s1", "title": "对外的注意力入口",
        "what": "`flash_attn.flash_attn_interface.flash_attn_func` 接收 `q`、`k`、`v` 和 `softmax_scale`，"
                "把它们原样交给 `flash_attn.flash_attn_interface.FlashAttnFunc` 的前向，由它负责在需要时保存反向所需的中间量。",
        "why": "把用户接口和自动求导的实现分开，用户只调一个函数，求导细节都留在内部类里处理。",
        "inputs": ["`q`、`k`、`v`：形状为（batch_size, seqlen, nheads, headdim）的张量"],
        "outputs": ["注意力输出"], "params": ["q"], "chosen_candidate": "",
    }
    assert step_problems(raw, _draft(), index) == []
