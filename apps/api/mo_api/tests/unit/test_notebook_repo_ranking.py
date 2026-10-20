"""Key-file selection for repo sources: the core algorithm file is read first and deepest."""

from mo_api.services import notebook_repo
from mo_api.services.notebook_repo import RepoMaterial, _key_file_chunks, repo_guide


def _cpp(lines: int, name: str) -> str:
    return "\n".join(f"int {name}_{i}(int x) {{ return x + {i}; }}" for i in range(lines))


def test_large_core_file_ranks_first_and_is_read_past_320_lines():
    files = {
        "hnswlib/visited_list_pool.h": _cpp(78, "pool"),
        "hnswlib/bruteforce.h": _cpp(190, "bf"),
        "hnswlib/hnswalg.h": _cpp(1400, "hnsw"),
    }
    chunks = _key_file_chunks(files, "hnswlib")
    assert chunks[0].meta["path"] == "hnswlib/hnswalg.h"
    core = [c for c in chunks if c.meta["path"] == "hnswlib/hnswalg.h"]
    assert max(c.meta["end_line"] for c in core) >= 1200
    assert {c.meta["path"] for c in chunks} == set(files)


def test_guide_read_first_points_at_core_file():
    files = {"hnswlib/visited_list_pool.h": _cpp(78, "pool"), "hnswlib/hnswalg.h": _cpp(900, "hnsw")}
    material = RepoMaterial(
        title="hnswlib 代码仓库",
        url="https://github.com/nmslib/hnswlib",
        task_id=None,
        chunks=_key_file_chunks(files, "hnswlib"),
        meta={"repo_name": "hnswlib"},
    )
    guide = repo_guide(material)
    assert guide["read_first"][0]["path"] == "hnswlib/hnswalg.h"
    assert notebook_repo.MAX_REPO_CHUNKS >= 1 + 4 + sum(notebook_repo._WINDOWS_BY_RANK)
