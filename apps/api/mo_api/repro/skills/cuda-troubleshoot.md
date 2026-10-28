# skill: cuda-troubleshoot
- 三方版本必须对齐：驱动支持的最高 CUDA（nvidia-smi 右上角）≥ torch 轮子的 CUDA（torch.version.cuda）。
- `Torch not compiled with CUDA enabled`：装成了 CPU 版 torch；有 GPU 则按 CUDA 版本重装，无 GPU 则改代码/参数走 CPU。
- 无 GPU 时：`--device cpu`、`CUDA_VISIBLE_DEVICES=`、`torch.load(..., map_location='cpu')`、把硬编码的 `.cuda()` 改为 `.to(device)`（fix_log 记录）。
- `no kernel image is available`：显卡算力太新/太旧，换对应的 torch 版本。
- OOM：减小 batch_size、序列长度、图片尺寸，或开 fp16（GPU）；CPU 上减小数据规模。
- 只能在 GPU 跑的组件（apex、flash-attn、deepspeed、bitsandbytes、triton 自定义核）：没有 GPU 就诚实说明无法复现该部分，或寻找纯 PyTorch 替代实现（需在报告中注明）。
