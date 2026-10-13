from mo_api.services.mechanism.bridge import bridge, detect_binding
from mo_api.services.mechanism.symbols import Definition, build_symbol_index
from mo_api.tests.unit.fixtures_mechanism import FAISS_LIKE, HNSW_LIKE, LGBM_LIKE, source_for


def _py(name: str, path: str = "mod.py") -> Definition:
    return Definition(
        name=name,
        qualname=name,
        kind="function",
        path=path,
        start_line=1,
        end_line=1,
        signature=f"def {name}()",
        language="python",
    )


def test_detect_binding_kinds():
    assert detect_binding(source_for(HNSW_LIKE)) == "pybind11"
    assert detect_binding(source_for(FAISS_LIKE)) == "swig"
    assert detect_binding(source_for(LGBM_LIKE)) == "ctypes"
    pure = source_for({"pkg/app.py": "def run():\n    return 1\n"})
    assert detect_binding(pure) == "pure_python"


def test_pybind_maps_add_items_to_addPoint():
    src = source_for(HNSW_LIKE)
    index = build_symbol_index(src)
    hit = bridge(_py("add_items"), src, index, "pybind11")
    assert hit is not None
    assert any(item.qualname.endswith("addPoint") for item in hit.native)
    assert hit.py_args


def test_swig_virtual_gives_multiple_unconfirmed():
    src = source_for(FAISS_LIKE)
    index = build_symbol_index(src)
    hit = bridge(_py("add"), src, index, "swig")
    assert hit is not None
    qualnames = {item.qualname for item in hit.native}
    assert "IndexFlat::add" in qualnames
    assert "IndexIVF::add" in qualnames
    assert hit.confirmed is False


def test_ctypes_maps_to_c_api_then_gbdt():
    src = source_for(LGBM_LIKE)
    index = build_symbol_index(src)
    update = next(item for item in index.definitions if item.qualname.endswith("Booster.update"))
    hit = bridge(update, src, index, "ctypes")
    assert hit is not None
    assert [item.qualname for item in hit.native] == [
        "LGBM_BoosterUpdateOneIter",
        "GBDT::TrainOneIter",
    ]
