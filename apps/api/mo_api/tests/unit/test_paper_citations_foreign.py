from mo_api.services.mechanism.source import RepoSource
from mo_api.services.papers.repo_citations import extract_repo_citations

DARKNET_README = """# Darknet #
Darknet is an open source neural network framework.

## YOLOv7:

* **paper** - YOLOv7: Trainable bag-of-freebies: https://arxiv.org/abs/2207.02696
* **source code - Pytorch (use to reproduce results):** https://github.com/WongKinYiu/yolov7

## YOLOv4:

* **paper:** https://arxiv.org/abs/2004.10934
* **source code:** https://github.com/AlexeyAB/darknet

## Citation

```
@misc{wang2022,
  url = {https://arxiv.org/abs/2207.02696},
  doi = {10.48550/ARXIV.2207.02696},
  title = {YOLOv7: Trainable bag-of-freebies sets new state-of-the-art},
}
```
"""


def test_paper_whose_code_lives_in_another_repo_is_not_this_repos_own():
    src = RepoSource(source_uri="https://github.com/pjreddie/darknet", snapshot_ref=None,
                     files={"README.md": DARKNET_README})
    cites = extract_repo_citations(src)
    assert cites and not any(c.primary for c in cites)


def test_own_citation_stays_primary():
    readme = "# hnswlib\n\n## Citation\n\n```\n@article{m,\n title={Efficient and robust ANN},\n eprint={1603.09320}\n}\n```\n"
    src = RepoSource(source_uri="https://github.com/nmslib/hnswlib", snapshot_ref=None, files={"README.md": readme})
    assert any(c.primary and c.ids and c.ids.arxiv_id == "1603.09320" for c in extract_repo_citations(src))
