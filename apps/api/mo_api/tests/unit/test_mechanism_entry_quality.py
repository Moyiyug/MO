"""Entry/phase/trace quality fixes found on YOLO, Mamba/FlashAttention and vLLM runs."""
from mo_api.services.mechanism.entries import choose_phases, is_backward, pick_entry
from mo_api.services.mechanism.source import from_digest
from mo_api.models.repo import RepoDigest
from mo_api.tests.unit.test_mechanism_trace import _indexed_trace


def test_phases_follow_topic_not_ann_vocabulary():
    assert choose_phases("对比 Mamba 与 FlashAttention 的内部机制（前向计算流程）", "", 2) == ["forward"]
    assert choose_phases("对比 llama.cpp 与 vLLM 的内部机制（推理流程）", "", 2) == ["load", "generate"]
    assert choose_phases("对比 ultralytics 与 YOLOv5 的内部机制（训练与推理流程）", "", 2) == ["train", "predict"]
    assert choose_phases("hnswlib 对比 Annoy", "", 2) == ["build", "query"]
    assert choose_phases("some unrelated topic", "", 2) == ["other"]


def test_backward_names():
    assert is_backward("_chunk_state_bwd_dx_kernel")
    assert is_backward("selective_scan_bwd")
    assert not is_backward("selective_scan_fwd")
    assert not is_backward("GetGradients")


YOLO_LIKE = {
    "train.py": "def train(hyp, opt):\n    model = Model(opt)\n    for e in range(3):\n        loss = model(e)\n    return loss\n",
    "detect.py": "def run(weights):\n    model = DetectMultiBackend(weights)\n    pred = model(weights)\n    return pred\n",
    "export.py": "def pipeline_coreml(model):\n    a = 1\n    b = 2\n    return model\n",
    "models/tf.py": "class TFModel:\n    def predict(self, x):\n        y = x\n        z = y\n        return z\n",
    "models/common.py": (
        "import torch\n\n"
        "class DetectMultiBackend:\n"
        "    def __init__(self, w):\n        self.w = w\n\n"
        "    def forward(self, im):\n        y = im * 2\n        y = y + 1\n        torch.save(y, 'x')\n        return y\n\n"
        "class Detections:\n"
        "    def save(self, d):\n        a = d\n        b = a\n        c = b\n        return c\n"
    ),
}


def test_yolo_entries_use_scripts_not_export():
    src, index, mapped = _indexed_trace(YOLO_LIKE)
    train = pick_entry("train", src, index, mapped, overrides=None)
    pred = pick_entry("predict", src, index, mapped, overrides=None)
    assert train is not None and train.definition.qualname == "train.train"
    assert pred is not None and pred.definition.path == "detect.py"


def test_instance_call_reaches_forward_and_external_module_is_not_project_method():
    from mo_api.tests.unit.test_mechanism_trace import _trace

    plan = _trace(YOLO_LIKE, "predict")
    names = [step.qualname for step in plan.steps]
    assert "models.common.DetectMultiBackend.forward" in names
    assert "models.common.Detections.save" not in names


MAMBA_LIKE = {
    "mamba_ssm/__init__.py": "from mamba_ssm.ops.scan import selective_scan_fn\n",
    "mamba_ssm/ops/scan.py": (
        "import torch\n"
        "import selective_scan_cuda\n\n"
        "class SelectiveScanFn(torch.autograd.Function):\n"
        "    @staticmethod\n"
        "    def forward(ctx, u, delta):\n"
        "        out = selective_scan_cuda.fwd(u, delta)\n"
        "        ctx.save_for_backward(u)\n"
        "        return out\n\n"
        "    @staticmethod\n"
        "    def backward(ctx, dout):\n"
        "        du = selective_scan_cuda.bwd(dout)\n"
        "        return du\n\n"
        "def selective_scan_fn(u, delta):\n"
        "    out = SelectiveScanFn.apply(u, delta)\n"
        "    return out\n"
    ),
    "csrc/scan.cpp": (
        "#include <torch/extension.h>\n"
        "std::vector<at::Tensor> selective_scan_fwd(const at::Tensor &u, const at::Tensor &d) {\n"
        "    auto out = u;\n    out = out + d;\n    return {out};\n}\n"
        "std::vector<at::Tensor> selective_scan_bwd(const at::Tensor &g) {\n"
        "    auto out = g;\n    out = out * 2;\n    return {out};\n}\n"
        "PYBIND11_MODULE(TORCH_EXTENSION_NAME, m) {\n"
        '    m.def("fwd", &selective_scan_fwd, "forward");\n'
        '    m.def("bwd", &selective_scan_bwd, "backward");\n'
        "}\n"
    ),
}


def test_forward_trace_crosses_autograd_and_pybind():
    from mo_api.tests.unit.test_mechanism_trace import _trace

    plan = _trace(MAMBA_LIKE, "forward")
    names = [step.qualname for step in plan.steps]
    assert names[0] == "mamba_ssm.ops.scan.selective_scan_fn"
    assert "mamba_ssm.ops.scan.SelectiveScanFn.forward" in names
    assert "selective_scan_fwd" in names
    assert not any("bwd" in name or "backward" in name for name in names)


def test_trimmed_digest_marks_source():
    digest = RepoDigest(summary="MO_TRIMMED: kept=10 dropped=7\nrest", tree="", content={"a.py": "x"}, source_uri="u")
    assert from_digest(digest, None).trimmed_files == 7
    plain = RepoDigest(summary="rest", tree="", content={"a.py": "x"}, source_uri="u")
    assert from_digest(plain, None).trimmed_files == 0
