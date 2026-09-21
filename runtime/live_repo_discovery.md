# Live RepoDiscovery 结果

cases=6 ok=6

## rag_template

- goal: RAG 架构调研：对比 LangChain、LlamaIndex、Haystack 的工程成熟度、RAG 管道设计与静态可复现性
- template: rag_framework_comparison
- ok: True  elapsed_ms: 37437
- count: 8

| repo | stars | lang | by | sel | score | reason |
|---|---:|---|---|---|---:|---|
| `langchain-ai/langchain` | 95000 | Python | github_search | True | 0.98 | 内置 RAG 架构调研候选：LLM/RAG 应用编排生态代表。 |
| `run-llama/llama_index` | 38000 | Python | github_search | True | 0.96 | 内置 RAG 架构调研候选：面向 RAG 数据索引与检索链路。 |
| `deepset-ai/haystack` | 17000 | Python | github_search | True | 0.94 | 内置 RAG 架构调研候选：搜索/检索管道与生产 RAG 场景代表。 |
| `infiniflow/ragflow` | 90981 | Go | model_recall | False | 0.7 | RAGFlow is a RAG engine relevant as a comparative reference for RAG pipeline design, though not one of the three primary |
| `langgenius/dify` | 156414 | TypeScript | model_recall | False | 0.6 | Dify is a RAG/agent workflow platform relevant as a comparative reference for RAG pipeline engineering maturity. |
| `neuml/txtai` | 12964 | Python | model_recall | False | 0.6 | txtai is an AI framework with semantic search and LLM orchestration, relevant as a comparative RAG pipeline reference. |
| `pinecone-io/canopy` | 1032 | Python | model_recall | False | 0.5 | Canopy is a RAG framework and context engine, relevant as a secondary comparison point for RAG pipeline design. |
| `weaviate/Verba` | 7706 | Python | model_recall | False | 0.4 | Verba is a RAG chatbot implementation, marginally relevant as an example RAG pipeline but not a core framework for the c |

## rag_generic

- goal: 调研主流 RAG 框架在私有知识库场景中的选型建议
- template: (none)
- ok: True  elapsed_ms: 28653
- count: 6

| repo | stars | lang | by | sel | score | reason |
|---|---:|---|---|---|---:|---|
| `langchain-ai/langchain` | 95000 | Python | github_search | True | 0.98 | 内置 RAG 架构调研候选：LLM/RAG 应用编排生态代表。 |
| `run-llama/llama_index` | 38000 | Python | github_search | True | 0.96 | 内置 RAG 架构调研候选：面向 RAG 数据索引与检索链路。 |
| `deepset-ai/haystack` | 17000 | Python | github_search | True | 0.94 | 内置 RAG 架构调研候选：搜索/检索管道与生产 RAG 场景代表。 |
| `infiniflow/ragflow` | 90981 | Go | model_recall | False | 0.95 | RAGFlow is a dedicated open-source RAG engine, highly relevant to RAG framework selection for private knowledge bases. |
| `zylon-ai/private-gpt` | 57521 | Python | model_recall | False | 0.9 | PrivateGPT is a private/local RAG application stack, directly relevant to private knowledge base RAG scenarios. |
| `weaviate/Verba` | 7706 | Python | model_recall | False | 0.85 | Verba is a RAG chatbot implementation powered by Weaviate, relevant as a RAG application example. |

## cv_detection

- goal: 了解机器学习图像识别领域的前沿开源算法和框架如何实现
- template: (none)
- ok: True  elapsed_ms: 38039
- note: 已过滤 1 个非工程仓
- count: 15

| repo | stars | lang | by | sel | score | reason |
|---|---:|---|---|---|---:|---|
| `ultralytics/ultralytics` | 61775 | Python | github_search | False | 0.95 | Ultralytics YOLO provides state-of-the-art object detection, segmentation, and classification models. |
| `ultralytics/yolov5` | 58047 | Python | model_recall | False | 0.95 | YOLOv5 is a popular real-time object detection framework, directly relevant to image recognition. |
| `huggingface/pytorch-image-models` | 37159 | Python | github_search | False | 0.95 | PyTorch Image Models offers a large collection of image encoders and training scripts, highly relevant. |
| `facebookresearch/detectron2` | 34713 | Python | model_recall | False | 0.95 | Detectron2 is a leading platform for object detection and segmentation, directly relevant to image recognition. |
| `open-mmlab/mmdetection` | 32939 | Python | model_recall | False | 0.95 | MMDetection is a comprehensive object detection toolbox and benchmark, highly relevant to image recognition. |
| `tensorflow/tensorflow` | 200179 | C++ | model_recall | False | 0.9 | TensorFlow is a major open-source ML framework supporting image recognition algorithms and models. |
| `pytorch/pytorch` | 103098 | Python | model_recall | False | 0.9 | PyTorch is a core deep learning framework widely used for image recognition research and implementation. |
| `opencv/opencv` | 90890 | C++ | model_recall | False | 0.9 | OpenCV is a foundational computer vision library used in image recognition implementations. |
| `WZMIAOMIAO/deep-learning-for-image-processing` | 26391 | Python | github_search | False | 0.9 | Deep learning for image processing includes classification and object detection implementations. |
| `matterport/Mask_RCNN` | 25574 | Python | github_search | False | 0.9 | Mask R-CNN implementation for object detection and segmentation, directly relevant. |
| `lucidrains/vit-pytorch` | 25511 | Python | github_search | False | 0.9 | ViT-PyTorch implements Vision Transformer, a key SOTA vision classification algorithm. |
| `microsoft/Swin-Transformer` | 16080 | Python | github_search | False | 0.9 | Official Swin Transformer implementation, a state-of-the-art vision recognition model. |
| `huggingface/transformers` | 166325 | Python | model_recall | False | 0.85 | Transformers library includes state-of-the-art vision models and is relevant to image recognition. |
| `jacobgil/pytorch-grad-cam` | 12978 | Python | github_search | False | 0.85 | Grad-CAM provides explainability for computer vision models, relevant to understanding image recognition. |
| `Fafa-DL/Awesome-Backbones` | 1953 | Python | github_search | False | 0.85 | Awesome-Backbones integrates image classification models and backbone learning tools. |

## chat_agent

- goal: 调研聊天智能体相关框架
- template: (none)
- ok: True  elapsed_ms: 42290
- note: 已过滤 1 个非工程仓
- count: 15

| repo | stars | lang | by | sel | score | reason |
|---|---:|---|---|---|---:|---|
| `RasaHQ/rasa` | 21326 | Python | model_recall | False | 0.95 | Open source ML framework for automating text/voice conversations with NLU and dialogue management, directly relevant to  |
| `botpress/botpress` | 14920 | TypeScript | model_recall | False | 0.95 | Open-source hub to build and deploy GPT/LLM agents, directly relevant to chatbot agent frameworks. |
| `langchain-ai/langchain` | 146653 | Python | model_recall | False | 0.9 | Agent engineering platform widely used for building LLM-based conversational agents. |
| `microsoft/autogen` | 61058 | Python | model_recall | False | 0.9 | Programming framework for agentic AI, relevant to building chat agents. |
| `AstrBotDevs/AstrBot` | 40694 | Python | github_search | False | 0.9 | AI Agent assistant and development framework integrating IM platforms and LLMs, relevant to chat agents. |
| `TEN-framework/ten-framework` | 11137 | Python | github_search | False | 0.9 | Open-source framework for conversational voice AI agents, directly relevant. |
| `microsoft/botframework-sdk` | 7809 | JavaScript | model_recall | False | 0.9 | Bot Framework SDK for building conversation applications, a core chatbot development framework. |
| `deeppavlov/DeepPavlov` | 6992 | Python | model_recall | False | 0.9 | Open source library for deep learning end-to-end dialog systems and chatbots. |
| `deepset-ai/haystack` | 26551 | Python | github_search | False | 0.85 | AI orchestration framework for building LLM applications and agent workflows, relevant to chat agents. |
| `gunthercox/ChatterBot` | 14513 | Python | model_recall | False | 0.85 | Machine learning conversational dialog engine for creating chatbots. |
| `cheshire-cat-ai/core` | 3087 | Python | github_search | False | 0.85 | AI agent microservice framework, relevant to building chat agents. |
| `hexabot-ai/Hexabot` | 1228 | TypeScript | github_search | False | 0.85 | AI workflow automation platform combining agents and conversational channels, relevant to chat agents. |
| `agents-flex/agents-flex` | 1064 | Java | github_search | False | 0.85 | Lightweight Java AI agent development framework, relevant to chat agent frameworks. |
| `just-ai/jaicf-kotlin` | 248 | Kotlin | github_search | False | 0.85 | Kotlin framework for conversational voice assistants and chatbot development. |
| `codefuse-ai/codefuse-chatbot` | 1292 | Python | github_search | False | 0.8 | Intelligent assistant powered by a Multi-Agent Framework, relevant to chat agent frameworks. |

## named_yolo

- goal: 评估 ultralytics/ultralytics 在目标检测中的工程成熟度，并找出同类开源实现
- template: (none)
- ok: True  elapsed_ms: 45586
- count: 15

| repo | stars | lang | by | sel | score | reason |
|---|---:|---|---|---|---:|---|
| `ultralytics/ultralytics` | 61775 | Python | model_recall | False | 1.0 | This is the target repository ultralytics/ultralytics itself, the subject of the engineering maturity assessment. |
| `ultralytics/yolov5` | 58047 | Python | model_recall | False | 0.98 | Ultralytics YOLOv5 is a direct sibling project to ultralytics/ultralytics and a key comparable object detection implemen |
| `facebookresearch/detectron2` | 34713 | Python | model_recall | False | 0.95 | Detectron2 is a widely used object detection and segmentation platform, directly relevant as a comparable open-source im |
| `open-mmlab/mmdetection` | 32939 | Python | model_recall | False | 0.95 | MMDetection is a major open-source object detection toolbox and benchmark, highly relevant for comparison. |
| `PaddlePaddle/PaddleDetection` | 14421 | Python | github_search | False | 0.95 | PaddleDetection is a comprehensive object detection toolkit, directly relevant for comparison. |
| `WongKinYiu/yolov7` | 14150 | Jupyter Notebook | model_recall | False | 0.95 | YOLOv7 is a real-time object detector implementation, directly relevant as a comparable open-source project. |
| `THU-MIG/yolov10` | 11334 | Python | github_search | False | 0.95 | YOLOv10 is a real-time end-to-end object detection implementation, directly comparable. |
| `Megvii-BaseDetection/YOLOX` | 10626 | Python | model_recall | False | 0.95 | YOLOX is a high-performance anchor-free YOLO object detection framework, directly comparable. |
| `ultralytics/yolov3` | 10609 | Python | github_search | False | 0.95 | Ultralytics YOLOv3 is another Ultralytics object detection implementation, directly relevant. |
| `WongKinYiu/yolov9` | 9560 | Python | github_search | False | 0.95 | YOLOv9 is a real-time object detection implementation, directly comparable. |
| `meituan/YOLOv6` | 5894 | Jupyter Notebook | model_recall | False | 0.95 | YOLOv6 is an industrial single-stage object detection framework, directly comparable. |
| `facebookresearch/detr` | 15351 | Python | model_recall | False | 0.9 | DETR is an influential transformer-based object detection implementation, relevant as a comparable approach. |
| `roboflow/rf-detr` | 9528 | Python | github_search | False | 0.9 | RF-DETR is a real-time object detection and segmentation model, relevant as a comparable implementation. |
| `eriklindernoren/PyTorch-YOLOv3` | 7438 | Python | github_search | False | 0.85 | Minimal PyTorch YOLOv3 implementation, relevant as a lightweight comparable object detection project. |
| `tusen-ai/simpledet` | 3085 | Python | github_search | False | 0.85 | SimpleDet is a framework for object detection and instance recognition, relevant as a comparable implementation. |

## rust_async

- goal: 对比 Rust 异步运行时 Tokio 与 async-std 的设计与生态成熟度
- template: (none)
- ok: True  elapsed_ms: 29206
- count: 8

| repo | stars | lang | by | sel | score | reason |
|---|---:|---|---|---|---:|---|
| `tokio-rs/tokio` | 33176 | Rust | model_recall | False | 1.0 | Tokio is the primary Rust async runtime, directly relevant to comparing Tokio and async-std. |
| `async-rs/async-std` | 4063 | Rust | model_recall | False | 1.0 | async-std is the other runtime in the comparison, directly on-topic. |
| `smol-rs/smol` | 5068 | Rust | model_recall | False | 0.6 | smol is another Rust async runtime, useful as ecosystem context for runtime comparison. |
| `tokio-rs/mio` | 7098 | Rust | model_recall | False | 0.5 | mio is Tokio's I/O event notification foundation, relevant to Tokio's design. |
| `rust-lang/futures-rs` | 5925 | Rust | model_recall | False | 0.5 | futures-rs provides core async abstractions used by both Tokio and async-std, relevant ecosystem context. |
| `DataDog/glommio` | 3657 | Rust | model_recall | False | 0.5 | glommio is another Rust async runtime, useful as ecosystem comparison context. |
| `smol-rs/polling` | 765 | Rust | model_recall | False | 0.4 | polling is a low-level I/O polling library used in async runtimes, relevant design context. |
| `smol-rs/async-executor` | 459 | Rust | model_recall | False | 0.4 | async-executor is a component of the smol ecosystem, marginally relevant to runtime design comparison. |

