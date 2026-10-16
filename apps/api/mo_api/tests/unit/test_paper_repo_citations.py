"""P5-06 repository citation extraction. In-memory RepoSource only."""

from pathlib import Path

from mo_api.services.mechanism.source import RepoSource
from mo_api.services.papers.repo_citations import extract_repo_citations


def _src(files: dict[str, str]) -> RepoSource:
    return RepoSource(source_uri="https://example.com/hnswlib", snapshot_ref="snap", files=files)


def test_arxiv_link_and_bare_id_with_context():
    src = _src(
        {
            "README.md": (
                "Paper: https://arxiv.org/pdf/1603.09320v2.pdf\n"
                "See also arxiv 1706.03762 for the transformer.\n"
            ),
            "src/version.py": "ARXIV = 'https://arxiv.org/abs/9999.00001'\n",
        }
    )
    found = extract_repo_citations(src)
    keys = [item.ids.key for item in found if item.ids]
    assert keys == ["arxiv:1603.09320", "arxiv:1706.03762"]
    assert "9999.00001" not in " ".join(keys)


def test_bare_number_without_arxiv_context_ignored():
    src = _src({"README.md": "The 2023.1234 release notes are in the changelog.\n"})
    assert extract_repo_citations(src) == []


def test_doi_trailing_punct_and_datacite_arxiv():
    src = _src(
        {
            "README.md": (
                "DOI: https://doi.org/10.1109/TPAMI.2018.2889473.\n"
                "Preprint DOI 10.48550/arxiv.1706.03762.\n"
            )
        }
    )
    found = extract_repo_citations(src)
    by_key = {item.ids.key: item for item in found if item.ids}
    assert "doi:10.1109/tpami.2018.2889473" in by_key
    assert "arxiv:1706.03762" in by_key
    assert by_key["doi:10.1109/tpami.2018.2889473"].ids.doi == "10.1109/tpami.2018.2889473"


def test_bibtex_block_primary():
    src = _src(
        {
            "README.md": """
@article{malkov2018efficient,
  title={Efficient and robust approximate nearest neighbor search using {HNSW}},
  author={Malkov, Yu A and Yashunin, D A},
  journal={IEEE TPAMI},
  year={2018},
  eprint={1603.09320},
  doi={10.1109/TPAMI.2018.2889473}
}
"""
        }
    )
    found = extract_repo_citations(src)
    assert len(found) == 1
    item = found[0]
    assert item.primary is True
    assert item.ids is not None
    assert item.ids.arxiv_id == "1603.09320"
    assert item.ids.doi == "10.1109/tpami.2018.2889473"
    assert "HNSW" in (item.title or "")
    assert "Efficient and robust" in (item.title or "")


def test_citation_cff_preferred_vs_references():
    src = _src(
        {
            "CITATION.cff": """
cff-version: 1.2.0
title: hnswlib
preferred-citation:
  type: article
  title: "HNSW paper"
  doi: 10.1109/TPAMI.2018.2889473
  url: "https://arxiv.org/abs/1603.09320v4"
references:
  - title: "A survey of graph search"
    doi: 10.1145/111111
"""
        }
    )
    found = extract_repo_citations(src)
    by_key = {item.ids.key: item for item in found if item.ids}
    preferred = by_key["arxiv:1603.09320"]
    survey = by_key["doi:10.1145/111111"]
    assert preferred.primary is True
    assert preferred.title == "HNSW paper"
    assert preferred.ids.doi == "10.1109/tpami.2018.2889473"
    assert survey.primary is False
    assert survey.title == "A survey of graph search"


def test_cite_heading_section_marks_primary():
    src = _src(
        {
            "docs/guide.md": """
# About
Background uses https://doi.org/10.1000/1111.

## Citation
Please cite https://doi.org/10.1000/2222 in the paper.

# License
See https://doi.org/10.1000/3333.
"""
        }
    )
    found = extract_repo_citations(src)
    flags = {item.ids.doi: item.primary for item in found if item.ids}
    assert flags == {
        "10.1000/1111": False,
        "10.1000/2222": True,
        "10.1000/3333": False,
    }


def test_zenodo_doi_skipped():
    src = _src(
        {
            "README.md": (
                "[![DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.123456.svg)]"
                "(https://doi.org/10.5281/zenodo.123456)\n"
                "Paper https://doi.org/10.1145/1234567.\n"
            )
        }
    )
    found = extract_repo_citations(src)
    keys = [item.ids.key for item in found if item.ids]
    assert keys == ["doi:10.1145/1234567"]
    assert all("zenodo" not in key for key in keys)


def test_dedupe_and_cap():
    files = {
        "README.md": "The arxiv preprint 1603.09320 is ours.\n",
        "docs/cite.md": "## Citation\nhttps://arxiv.org/abs/1603.09320\n",
    }
    for index in range(14):
        files[f"docs/p{index:02d}.md"] = f"see https://doi.org/10.1000/{index:04d}\n"
    found = extract_repo_citations(_src(files), max_seeds=12)
    assert len(found) == 12
    first = found[0]
    assert first.primary is True
    assert first.ids is not None and first.ids.arxiv_id == "1603.09320"
    assert first.path == "README.md"
    assert sum(1 for item in found if item.ids and item.ids.arxiv_id == "1603.09320") == 1


def test_line_numbers():
    text = "line1\nline2\nsee https://arxiv.org/abs/1603.09320 here\n"
    src = _src({"README.md": text})
    found = extract_repo_citations(src)
    offset = text.index("https://arxiv.org/abs/1603.09320")
    assert len(found) == 1
    assert found[0].line == src.line_of("README.md", offset) == 3


def test_module_does_not_import_httpx():
    source = Path(__file__).resolve().parents[2] / "services" / "papers" / "repo_citations.py"
    text = source.read_text(encoding="utf-8")
    assert "httpx" not in text
    assert "requests" not in text
