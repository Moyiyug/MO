import json
C = [
 {"name":"micrograd","url":"https://github.com/karpathy/micrograd","kind":"easy"},
 {"name":"pygcn","url":"https://github.com/tkipf/pygcn","paper":"arXiv:1609.02907","notes":"想对照论文 Cora 上的 81.5% 准确率","kind":"paper"},
 {"name":"nanoGPT","url":"https://github.com/karpathy/nanoGPT","notes":"复现 shakespeare_char 的结果","kind":"gpu-scale"},
 {"name":"makemore","url":"https://github.com/karpathy/makemore","kind":"easy-scale"},
 {"name":"pytorch-cifar","url":"https://github.com/kuangliu/pytorch-cifar","kind":"gpu+data"},
 {"name":"Jack-Cherish-ML","url":"https://github.com/Jack-Cherish/Machine-Learning","notes":"跑通 kNN 和决策树的例子就行","kind":"cn-broken"},
 {"name":"lawlite19-ML","url":"https://github.com/lawlite19/MachineLearning_Python","notes":"跑线性回归和逻辑回归两个例子","kind":"cn-broken"},
 {"name":"ML-From-Scratch","url":"https://github.com/eriklindernoren/ML-From-Scratch","notes":"跑两三个监督学习的 demo","kind":"broken-deps"},
 {"name":"pyGAT","url":"https://github.com/Diego999/pyGAT","paper":"arXiv:1710.10903","notes":"论文 Cora 83.0%","kind":"paper-gpu"},
 {"name":"stable-diffusion-diag","url":"https://github.com/CompVis/stable-diffusion","mode":"diagnose","kind":"diagnose"},
 {"name":"pytorch-examples-q","url":"https://github.com/pytorch/examples","notes":"这个仓库有很多例子，我还没决定跑哪个，请先列几个让我选","prefer":["mnist","MNIST","CPU","缩小"],"kind":"question:experiment"},
 {"name":"pygcn-q","url":"https://github.com/tkipf/pygcn","notes":"我想用自己机器上的数据集跑，数据路径请先问我；我的偏好请记住","text":{"path":"data/cora","dataset":"data/cora","other":"就用仓库自带的 data/cora，以后也默认这样"},"kind":"question:path+remember"},
 {"name":"PyTorchZeroToAll","url":"https://github.com/hunkim/PyTorchZeroToAll","notes":"跑 05 线性回归和 07 宽深网络两个例子","kind":"new"},
 {"name":"PyTorch-GAN","url":"https://github.com/eriklindernoren/PyTorch-GAN","notes":"复现 implementations/gan 的 MNIST GAN","kind":"new:gpu-scale"},
]
import sys
for c in C:
    if c["name"] in sys.argv[1:]: print(json.dumps(c, ensure_ascii=False))
