"""Hand-written mini repos for the mechanism explainer. Not real project source."""
from __future__ import annotations

from mo_api.models.repo import RepoDigest
from mo_api.services.mechanism.source import RepoSource, from_digest

HNSW_LIKE: dict[str, str] = {
    "README.md": """# hnswlib

```python
p.add_items(data)
labels, distances = p.knn_query(q, k=10)
```
""",
    "python_bindings/bindings.cpp": """
PYBIND11_MODULE(hnswlib, m) {
    py::class_<Index<float>>(m, "Index")
        .def("add_items", &Index<float>::addItems, py::arg("data"))
        .def("knn_query", &Index<float>::knnQuery, py::arg("query"));
}
template<typename T>
class Index {
public:
    HierarchicalNSW<T>* appr_alg;
    void addItems(const void* data) {
        appr_alg->addPoint(data, 0);
    }
    void knnQuery(const void* query_data, int k) {
        appr_alg->searchKnn(query_data, k);
    }
};
""",
    "hnswlib/hnswalg.h": """
template<typename T>
class HierarchicalNSW {
public:
    void addPoint(const void* data_point, int label) {
        searchBaseLayer(data_point, 0);
    }
    void searchKnn(const void* query_data, int k) {
        searchBaseLayer(query_data, k);
    }
    int getRandomLevel(double reverse_size) {
        return 1;
    }
    void searchBaseLayer(const void* data_point, int level) {}
};
""",
    "hnswlib/hnswlib.h": """
#pragma once
#include "hnswalg.h"
""",
    "python_bindings/bindings.h": """
#pragma once
class IndexBase {};
""",
}

FAISS_LIKE: dict[str, str] = {
    "README.md": """# faiss

```python
index.add(data)
index.search(queries, 4)
```
""",
    "faiss/python/swigfaiss.swig": """
%module swigfaiss
%include "faiss/Index.h"
""",
    "faiss/Index.h": """
struct Index {
    virtual void add(int n, const float* x) = 0;
    virtual void search(int n, const float* x, int k, float* distances, int* labels) = 0;
};
""",
    "faiss/IndexFlat.cpp": """
void IndexFlat::add(int n, const float* x) {}
void IndexFlat::search(int n, const float* x, int k, float* distances, int* labels) {}
""",
    "faiss/IndexIVF.cpp": """
void IndexIVF::add(int n, const float* x) {}
void IndexIVF::search(int n, const float* x, int k, float* distances, int* labels) {}
""",
    "faiss/index_factory.cpp": """
Index* index_factory(int d, const char* description) { return 0; }
""",
}

LGBM_LIKE: dict[str, str] = {
    "README.md": """# lightgbm

```python
booster.update()
```
""",
    "python-package/lightgbm/__init__.py": """
from .basic import Booster
__all__ = ["Booster"]
""",
    "python-package/lightgbm/basic.py": """
class Booster:
    def update(self):
        _LIB.LGBM_BoosterUpdateOneIter(self.handle)
""",
    "src/c_api.cpp": """
int LGBM_BoosterUpdateOneIter(void* handle) {
    booster->TrainOneIter();
}
""",
    "src/boosting/gbdt.cpp": """
bool GBDT::TrainOneIter() {
    int kept = 0;
    kept = kept + 1;
    kept = kept + 1;
    kept = kept + 1;
    kept = kept + 1;
    kept = kept + 1;
    kept = kept + 1;
    kept = kept + 1;
    kept = kept + 1;
    kept = kept + 1;
    kept = kept + 1;
    kept = kept + 1;
    kept = kept + 1;
    kept = kept + 1;
    kept = kept + 1;
    return kept == kept;
}
""",
    "include/LightGBM/c_api.h": """
int LGBM_BoosterUpdateOneIter(void* handle);
""",
}


def source_for(files: dict[str, str], uri: str = "https://example.com/repo") -> RepoSource:
    return from_digest(RepoDigest(summary="s", tree="t", content=files, source_uri=uri), "ref")
