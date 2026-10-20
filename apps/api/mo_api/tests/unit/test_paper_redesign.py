"""Paper-research redesign: query cleaning, anchors, roles, relative cut, identity and attribution."""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from types import SimpleNamespace

from mo_api.adapters.embeddings.paper_embedder import BGE_SMALL, E5_SMALL, download_model, load_paper_embedder
from mo_api.models.evidence import EvidenceItem, paper_meta_of
from mo_api.models.enums import SourceType
from mo_api.models.method_comparison import (
    ComparisonCell,
    ComparisonRow,
    MeasurementConditions,
    MethodComparisonTable,
)
from mo_api.models.paper import (
    CardField,
    KeyNumber,
    NO_GOOD_PAPERS,
    PaperCandidate,
    PaperCard,
    PaperIds,
    PaperPick,
    PaperRecord,
    PaperScoutResult,
)
from mo_api.services.method_comparison_fill import (
    TableFillCell,
    TableFillResponse,
    materialize_table,
    paper_number_gate,
)
from mo_api.services.paper_render import render_papers_markdown
from mo_api.services.papers.evidence import record_paper_evidence
from mo_api.services.papers.quality import classify_role, hard_reject, score_candidates
from mo_api.services.papers.queries import QueryContext, anchor_terms, build_queries, clean_title, domain_terms
from mo_api.services.papers.select import enough_papers
from mo_api.services.slot_report import Slot, check_sentence, decision_rules

REPO = "https://github.com/ultralytics/yolov5"


def _ctx(**kw) -> QueryContext:
    data = dict(
        repo_url="https://github.com/ultralytics/ultralytics",
        repo_name="ultralytics",
        readme_title="🚀 Explore the Ultralytics YOLO survey [![CI](https://x/y.svg)](https://x)",
        goal="compare object detection repos",
        step_terms=["train", "build_dataset"],
        other_repo_name="yolov5",
        org="ultralytics",
    )
    data.update(kw)
    return QueryContext(**data)


# ---------------------------------------------------------------- Part 1
def test_query_cleaning_strips_emoji_badges_and_fluff():
    cleaned = clean_title("🚀 Explore the Ultralytics YOLO survey [![CI](https://x/y.svg)](https://x) <b>now</b>")
    assert cleaned == "Ultralytics YOLO survey now"
    queries = build_queries(_ctx())
    assert queries[0] == '"ultralytics"'  # repo name, not the README headline
    assert not any("🚀" in q or "Explore" in q or "[" in q for q in queries)
    assert not any("train" in q for q in queries)  # step identifiers are not queries


def test_anchors_come_only_from_repo_name_and_metadata():
    anchors = anchor_terms(_ctx(topics=["object-detection"]))
    assert "ultralytics" in anchors and "object-detection" in anchors
    assert not {"explore", "survey", "compare", "object", "detection", "train"} & set(anchors)
    # hnswlib hides the algorithm name hnsw
    assert "hnsw" in anchor_terms(_ctx(repo_name="hnswlib", readme_title=None, org=""))
    # a README title is only used when short and naming the repo
    assert "hnsw" in anchor_terms(_ctx(repo_name="hnswlib", readme_title="HNSW", org=""))
    assert "domain" not in anchor_terms(_ctx(readme_title="Domain adaptation toolkit for everyone"))
    assert "object" in domain_terms(_ctx())  # goal words only feed the survey/benchmark path


def _cand(title="t", abstract="a", origin="keyword_search", protected=False, **rec):
    record = PaperRecord(
        ids=PaperIds(doi="10.1/" + title[:8].replace(" ", "")), title=title, abstract=abstract,
        year=rec.pop("year", 2022), venue="arXiv", venue_type="preprint", cited_by_count=50, **rec,
    )
    return PaperCandidate(record=record, origin=origin, origin_detail="d", repo_url=REPO, protected=protected)


def test_role_classification_rules():
    anchors = ["yolov5", "ultralytics"]
    names = ["yolov5"]
    title_only = _cand("YOLOv5 for solar panel defect detection", "We apply YOLOv5 to detect defects in solar panels.")
    assert classify_role(title_only, names, anchors) == "application"  # name in title is NOT 'original'
    own = _cand("YOLOv5: something", "x", origin="repo_citation", protected=True)
    own.signals["primary"] = 1.0
    assert classify_role(own, names, anchors) == "original"
    assert classify_role(_cand("A survey of YOLO", "yolov5 overview"), names, anchors) == "survey"
    reviewed = _cand("Object detectors", "yolov5", publication_types=["Review"])
    assert classify_role(reviewed, names, anchors) == "survey"
    bench = _cand("YOLO benchmark", "We evaluate yolov5 and others.")
    assert classify_role(bench, names, anchors) == "benchmark"
    assert classify_role(_cand("Unrelated", "nothing"), names, anchors) == "related"


def test_hard_rules_dataset_type_and_predates_repo():
    anchors = ["yolov5"]
    assert hard_reject(_cand("YOLOv5 data", "yolov5", publication_types=["dataset"]), anchors, this_year=2026) == "non_paper"
    assert hard_reject(_cand("YOLOv5 old", "yolov5", year=2010), anchors, this_year=2026, repo_year=2020) == "predates_repo"
    assert hard_reject(_cand("YOLOv5 new", "yolov5", year=2021), anchors, this_year=2026, repo_year=2020) is None
    assert hard_reject(_cand("YOLOv5 x", ""), anchors, this_year=2026) == "no_abstract_no_title"


def test_relative_embedding_cut_ranks_instead_of_absolute_threshold():
    cands = [_cand(f"yolov5 paper {i}", f"yolov5 abstract {i}", year=2022) for i in range(5)]
    for i, c in enumerate(cands):
        c.record.ids = PaperIds(doi=f"10.1/p{i}")
    # all similarities cluster at 0.8-0.9: an absolute cut would keep or drop everything
    sims = [0.90, 0.88, 0.86, 0.84, 0.82]

    def embed(texts):
        out = [[1.0, 0.0]]
        for s in sims:
            out.append([s, (1 - s * s) ** 0.5])
        return out

    scored = score_candidates(cands, ["yolov5"], ["yolov5"], embed=embed, repo_text="r", this_year=2026,
                              min_score=0.0, embed_keep_ratio=0.6)
    dropped = [c.record.title for c in scored if c.rejected == "weak_relevance"]
    assert dropped == ["yolov5 paper 3", "yolov5 paper 4"]
    assert all("cos" in c.signals and "emb_rank" in c.signals for c in scored)  # signals persisted


def test_no_paper_chapter_when_too_few_good_papers():
    tmpl = PaperCard(paper_key="doi:10.1/a", title="a", url="u", fulltext_kind="abstract_only", status="template")
    ok = PaperCard(paper_key="doi:10.1/b", title="b", url="u", fulltext_kind="pdf", status="extracted")
    assert not enough_papers([tmpl], min_good=2)
    assert not enough_papers([ok], min_good=2)
    assert enough_papers([ok, ok.model_copy(update={"paper_key": "doi:10.1/c"})], min_good=2)
    gone = PaperScoutResult(status="skipped", skip_reason=NO_GOOD_PAPERS)
    assert render_papers_markdown(gone, str) is None  # chapter hides cleanly
    empty = PaperScoutResult(status="partial")
    assert render_papers_markdown(empty, str) is None


# ---------------------------------------------------------------- Part 2
def _result_with_cards() -> PaperScoutResult:
    def card(key, kind, model, dataset, role):
        return PaperCard(
            paper_key=key, title=f"Paper {key}", url="u", fulltext_kind=kind, status="extracted",
            problem=CardField(text="问题", quote="q" * 25, section="Intro", verified=True),
            evaluated_model=model, dataset=dataset,
            key_numbers=[KeyNumber(metric="mAP", value="76.2%", setting="自建", quote="mAP 76.2% on ours " * 2,
                                   verified=True, model=model, dataset=dataset)],
        )

    picks = [
        PaperPick(paper_key="doi:10.1/own", role="original", repo_url=REPO, score=1, reason="r", origin="repo_citation"),
        PaperPick(paper_key="doi:10.1/app", role="application", repo_url=REPO, score=.5, reason="r", origin="keyword_search"),
        PaperPick(paper_key="doi:10.1/abs", role="survey", repo_url=REPO, score=.5, reason="r", origin="keyword_search"),
    ]
    cards = [card("doi:10.1/own", "pdf", "YOLOv5x", "COCO", "original"),
             card("doi:10.1/app", "pdf", "YOLOv5x", "自建 5950 张公路图", "application"),
             card("doi:10.1/abs", "abstract_only", "YOLOv5x", "COCO", "survey")]
    return PaperScoutResult(status="ok", picks=picks, cards=cards)


class _Ev:
    def __init__(self):
        self.items: list[EvidenceItem] = []

    def add(self, item):
        self.items.append(item)
        return item.id


def test_evidence_identity_fields_and_abstract_only_numbers():
    ev = _Ev()
    record_paper_evidence(ev, "t", _result_with_cards())
    by_key = {(i.paper_title, i.locator): i for i in ev.items}
    own = by_key[("Paper doi:10.1/own", "card#number-0")]
    assert own.paper_scoped and own.paper_role == "original" and own.repo_url == REPO
    assert own.model == "YOLOv5x" and own.dataset == "COCO" and own.metric == "mAP"
    app = by_key[("Paper doi:10.1/app", "card#number-0")]
    assert app.paper_role == "application" and app.repo_url is None  # repo only for the repo's own paper
    # abstract-only paper: shown (problem field) but no number evidence
    assert ("Paper doi:10.1/abs", "card#problem") in by_key
    assert ("Paper doi:10.1/abs", "card#number-0") not in by_key
    meta = paper_meta_of(app)
    assert meta["paper_scoped"] and paper_meta_of(SimpleNamespace(paper_scoped=False)) is None


def _table(repo_a=REPO, repo_b="https://github.com/ultralytics/ultralytics") -> MethodComparisonTable:
    def row(mid, name, url):
        cols = ["core_idea", "metric_accuracy", "metric_speed"]
        return ComparisonRow(method_id=mid, name=name, repo_url=url,
                             cells=[ComparisonCell(column=c, status="gap", source="model") for c in cols])
    return MethodComparisonTable(columns=["core_idea", "metric_accuracy", "metric_speed"],
                                 rows=[row("yolov5", "yolov5", repo_a), row("ultralytics", "ultralytics", repo_b)])


def _fill(row_index, evidence_refs):
    return TableFillResponse(cells=[TableFillCell(
        row_index=row_index, column="metric_accuracy", value="76.2%", status="filled", evidence_refs=evidence_refs,
        conditions=MeasurementConditions(metric="mAP", unit="%", dataset="x", measured_by="third_party"))])


def test_76_2_percent_never_fills_yolov5_benchmark():
    meta = {
        "e-app": {"paper_scoped": True, "paper_role": "application", "repo_url": None, "model": "YOLOv5x",
                  "dataset": "自建 5950 张", "metric": "mAP", "paper_title": "Highway"},
        "e-own": {"paper_scoped": True, "paper_role": "original", "repo_url": REPO, "model": "YOLOv5x",
                  "dataset": "COCO", "metric": "mAP", "paper_title": "YOLOv5 paper"},
        "e-nods": {"paper_scoped": True, "paper_role": "original", "repo_url": REPO, "model": "YOLOv5x",
                   "dataset": None, "metric": "mAP", "paper_title": "x"},
    }
    text = {k: "YOLOv5x reaches mAP 76.2% here" for k in meta}
    numeric = {("76.2", "%"): set(meta)}
    ref = {"E1": "e-app", "E2": "e-own", "E3": "e-nods"}
    table, issues = materialize_table(_table(), _fill(0, ["E1"]), ref_to_id=ref, numeric=numeric,
                                      evidence_text=text, paper_meta=meta)
    cell = table.rows[0].cell("metric_accuracy")
    assert cell.status == "not_reported" and not cell.value  # application paper: never a main cell
    assert any("application_paper" in i for i in issues)
    table, issues = materialize_table(_table(), _fill(0, ["E3"]), ref_to_id=ref, numeric=numeric,
                                      evidence_text=text, paper_meta=meta)
    assert table.rows[0].cell("metric_accuracy").status == "not_reported"
    assert any("no_dataset" in i for i in issues)
    # the repo's own paper with a dataset may fill ITS repo's row, with variant + dataset in conditions
    table, _ = materialize_table(_table(), _fill(0, ["E2"]), ref_to_id=ref, numeric=numeric,
                                 evidence_text=text, paper_meta=meta)
    cell = table.rows[0].cell("metric_accuracy")
    assert cell.status == "filled" and cell.paper_scoped and cell.paper_title == "YOLOv5 paper"
    assert cell.conditions.model == "YOLOv5x" and cell.conditions.dataset == "x"
    # ...but never another repo's row
    table, issues = materialize_table(_table(), _fill(1, ["E2"]), ref_to_id=ref, numeric=numeric,
                                      evidence_text=text, paper_meta=meta)
    assert table.rows[1].cell("metric_accuracy").status == "not_reported"
    assert any("subject_mismatch" in i for i in issues)
    ok, _used, why = paper_number_gate(_table().rows[0], ["x"], {"x": {"paper_scoped": True, "paper_role": "original",
                                       "repo_url": REPO, "dataset": "COCO", "metric": "mAP"}})
    assert not ok and why == "no_model"


def test_lone_paper_number_does_not_drive_only_x_has_map():
    table = _table()
    cond = MeasurementConditions(metric="mAP", unit="%", dataset="COCO", measured_by="original_authors", model="YOLOv5x")
    paper_cell = ComparisonCell(column="metric_accuracy", value="50.7%", status="filled", source="model",
                                evidence_ids=["e"], conditions=cond, paper_scoped=True, paper_title="YOLOv5 paper")
    table.rows[0].cells = [paper_cell if c.column == "metric_accuracy" else c for c in table.rows[0].cells]
    rules = decision_rules(table)
    rule = next(r for r in rules if r["scenario"].startswith("最看重") and "精度" in r["scenario"])
    assert rule["choice"] == "暂不下结论"
    assert "目前只有 yolov5" not in rule["why"]
    assert "论文《YOLOv5 paper》在 COCO 数据集上报告" in rule["why"]
    assert "不能当作仓库的基准" in rule["why"]


def test_subject_match_for_paper_bound_sentences():
    slot = Slot(slot_id="S1", section_key="research_landscape", kind="fact",
                template="论文《X》在 COCO 数据集上报告 mAP 50.7%。", numbers=["50.7"], paper_scoped=True)
    allowed = {"x", "coco", "map"}
    bad = check_sentence("这正是下面两个仓库要解决的问题，mAP 达到 50.7%。", [slot], kind="fact",
                         allowed_terms=allowed, status="supported")
    assert bad == "paper_overgeneral"
    uncited = check_sentence("yolov5 的 mAP 为 50.7%。", [slot], kind="fact", allowed_terms=allowed | {"yolov5"},
                             status="supported")
    assert uncited == "paper_subject"
    good = check_sentence("论文《X》在 COCO 数据集上报告 mAP 50.7%。", [slot], kind="fact", allowed_terms=allowed,
                          status="supported")
    assert good == ""


def test_card_fallback_text_is_chinese_not_raw_english():
    from mo_api.services.papers.validate import check_field, template_card

    quote = "Recall on the SIFT dataset reaches high accuracy in our experiments today."
    field = check_field({"text": "提升 3 倍", "quote": quote, "section": "Experiments"}, quote)
    assert "Recall" not in field.text and "见原文" not in field.text
    card = template_card(PaperRecord(ids=PaperIds(doi="10.1/z"), title="t", abstract="First sentence is here. Second one too."),
                         "abstract_only", "doi:10.1/z")
    assert card.problem.text == ""
    assert "First sentence" not in card.problem.text


# ---------------------------------------------------------------- local embedding model
def test_embedder_download_uses_mirror_first_then_falls_back(tmp_path):
    seen = []

    def fetch(url):
        seen.append(url)
        if "hf-mirror.com" in url and url.endswith("tokenizer.json"):
            return None  # mirror down for this file
        return b"x" * 2000

    got = download_model(BGE_SMALL, tmp_path / "m", fetch=fetch)
    assert got is not None and (tmp_path / "m" / "model.onnx").exists()
    assert seen[0].startswith("https://hf-mirror.com/Xenova/bge-small-en-v1.5/resolve/main/tokenizer.json")
    assert any(u.startswith("https://huggingface.co/") and u.endswith("tokenizer.json") for u in seen)
    assert any(u.endswith("onnx/model_quantized.onnx") for u in seen)  # int8 preferred
    assert not any(u.endswith("onnx/model.onnx") for u in seen)


def test_embedder_falls_back_to_e5_when_bge_unavailable(tmp_path):
    def fetch(url):
        return None if "bge-small" in url else b"x" * 2000

    embedder = load_paper_embedder(str(tmp_path), fetch=fetch)
    assert embedder is not None and embedder.name == E5_SMALL.name
    assert load_paper_embedder(str(tmp_path / "none"), fetch=lambda url: None) is None


def test_reason_phrases_have_no_raw_search_fragments() -> None:
    from mo_api.services.papers import select

    src = open(select.__file__, encoding="utf-8").read()
    assert "关键词搜索命中" not in src
    assert "标题含 yolov" not in src


def test_domain_application_is_not_benchmark() -> None:
    names = ["yolov5"]
    app = _cand("Vehicle detection with YOLOv5 in traffic", "We evaluate yolov5 for vehicle detection. Comparison of two settings.")
    assert classify_role(app, names, ["yolov5"]) != "benchmark"
    bench = _cand("A benchmark of real-time detectors", "We compare yolov5 and yolov8.")
    assert classify_role(bench, names, ["yolov5"]) == "benchmark"


def test_unavailable_source_hidden_when_its_papers_present() -> None:
    from mo_api.models.paper import PaperCard, PaperScoutResult
    from mo_api.services.paper_render import _summary

    card = PaperCard(paper_key="arxiv:2501.13400", title="T", url="https://arxiv.org/abs/2501.13400", fulltext_kind="abstract_only", status="template")
    result = PaperScoutResult(status="ok", cards=[card], source_status={"arxiv": "unavailable", "crossref": "unavailable"})
    text = _summary(result, lambda x: x)
    assert "arXiv" not in text and "Crossref" in text


def test_paper_numbers_reach_the_table_through_method_aliases():
    hnsw = "https://github.com/nmslib/hnswlib"
    table = MethodComparisonTable(columns=["metric_speed"], rows=[ComparisonRow(
        method_id="hnswlib", name="hnswlib", repo_url=hnsw,
        cells=[ComparisonCell(column="metric_speed", status="gap", source="model")])])
    meta = {
        # own paper, no measurement fields: the number sits next to "HNSW" in the text
        "e1": {"paper_scoped": True, "paper_role": "original", "repo_url": hnsw, "paper_title": "HNSW paper"},
        # own paper, baseline number (Faiss) must not fill the hnswlib row
        "e2": {"paper_scoped": True, "paper_role": "original", "repo_url": hnsw, "model": "Faiss",
               "dataset": "200M SIFT", "metric": "build time", "paper_title": "HNSW paper"},
    }
    text = {"e1": "在200M SIFT子集上，HNSW固定M=16；构建5.6小时、峰值内存64Gb。",
            "e2": "Faiss OPQ64 构建 12 小时（200M SIFT）。"}
    cond = MeasurementConditions(metric="构建时间", unit="hours", dataset="200M SIFT 子集", measured_by="original_authors")
    fill = TableFillResponse(cells=[TableFillCell(row_index=0, column="metric_speed", value="5.6 hours",
                                                  status="filled", evidence_refs=["E1", "E2"], conditions=cond)])
    numeric = {("5.6", "hours"): {"e1"}}
    out, issues = materialize_table(table, fill, ref_to_id={"E1": "e1", "E2": "e2"}, numeric=numeric,
                                    evidence_text=text, paper_meta=meta)
    cell = out.rows[0].cell("metric_speed")
    assert cell.status == "filled" and cell.paper_scoped and cell.evidence_ids == ["e1"]
    assert cell.conditions.model == "hnswlib" and "SIFT" in cell.conditions.dataset
    assert "METHOD_TABLE_PAPER_EVIDENCE_PRUNED" in issues
    from mo_api.services.method_comparison_render import render_comparison_markdown

    md = render_comparison_markdown(out, reader_ref={"e1": "E1"})
    assert "论文报告" in md and "不是 MO 复现实测" in md
    # the baseline alone is rejected
    fill2 = TableFillResponse(cells=[TableFillCell(row_index=0, column="metric_speed", value="12 hours",
                                                   status="filled", evidence_refs=["E2"], conditions=cond)])
    out2, issues2 = materialize_table(table, fill2, ref_to_id={"E2": "e2"}, numeric={("12", "hours"): {"e2"}},
                                      evidence_text=text, paper_meta=meta)
    assert out2.rows[0].cell("metric_speed").status == "not_reported"
    assert any("subject_mismatch" in i for i in issues2)


def test_survey_variant_numbers_map_to_ultralytics_not_darknet():
    from mo_api.services.method_aliases import method_aliases, model_matches

    assert model_matches("YOLOv8x", method_aliases("ultralytics", "https://github.com/ultralytics/ultralytics"))
    darknet = method_aliases("darknet", "https://github.com/pjreddie/darknet")
    assert model_matches("YOLOv3-spp", darknet) and model_matches("YOLO", darknet)
    assert not model_matches("YOLOv7-E6", darknet) and not model_matches("Fast R-CNN", darknet)


def test_model_owns_number_keeps_fast_yolo_and_yolo_rows_apart():
    from mo_api.services.method_aliases import method_aliases, model_owns_number

    text = ("Real-Time Detectors Train mAP FPS\nFast YOLO 2007+2012 52.7 155\n"
            "YOLO 2007+2012 63.4 45\nYOLO VGG-16 2007+2012 66.4 21")
    aliases = method_aliases("darknet", "https://github.com/pjreddie/darknet")
    assert model_owns_number("52.7", text, "Fast YOLO", aliases)
    assert not model_owns_number("63.4", text, "Fast YOLO", aliases)
    assert model_owns_number("63.4", text, "YOLO", aliases)
    assert not model_owns_number("52.7", text, "YOLO", aliases)
    ultra = method_aliases("ultralytics", "https://github.com/ultralytics/ultralytics")
    table = "YOLOv8n 640 37.3 80.4\nYOLOv8x 640 53.9 479.1"
    assert model_owns_number("53.9", table, "YOLOv8x", ultra)
    assert not model_owns_number("37.3", table, "YOLOv8x", ultra)
    hnsw = method_aliases("hnswlib", "https://github.com/nmslib/hnswlib")
    assert model_owns_number("5.6", "the HNSW index for 200M SIFT took 5.6 hours", "Hierarchical NSW", hnsw)


def test_paper_cell_numbers_are_rule_supported_by_the_papers_model_name():
    from mo_api.models.method_comparison import MeasurementConditions as CellConditions
    from mo_api.services.method_comparison_fill import numbers_attributed

    row = SimpleNamespace(name="hnswlib", repo_url="https://github.com/nmslib/hnswlib")
    cell = SimpleNamespace(paper_scoped=True, conditions=CellConditions(
        metric="build time", dataset="200M SIFT", model="Hierarchical NSW", measured_by="original_authors"))
    text = {"e": "构建 200M SIFT 索引耗时 5.6 hours\n> Hierarchical NSW took 5.6 hours to build on 200M SIFT"}
    assert numbers_attributed("5.6 hours", row, ["e"], text, cell=cell)
    assert not numbers_attributed("5.6 hours", row, ["e"], text)  # the repo-name rule alone fails


def test_paper_cell_names_the_model_once():
    from mo_api.models.method_comparison import MeasurementConditions
    from mo_api.services.method_comparison_render import render_comparison_markdown
    from mo_api.models.method_comparison import ComparisonCell, ComparisonRow, MethodComparisonTable

    cell = ComparisonCell(column="metric_accuracy", value="53.9%", status="filled", source="model", evidence_ids=["e"],
                          conditions=MeasurementConditions(metric="AP", dataset="COCO", model="YOLOv8x",
                                                           setting="YOLOv8x，640 像素输入", measured_by="original_authors"))
    cell = cell.model_copy(update={"paper_scoped": True, "paper_title": "Survey"})
    row = ComparisonRow(method_id="u", name="ultralytics", repo_url="https://github.com/ultralytics/ultralytics", cells=[cell])
    table = MethodComparisonTable(rows=[row])
    md = render_comparison_markdown(table, reader_ref={"e": "E01"})
    assert "论文报告：YOLOv8x，COCO，640 像素输入" in md and md.count("YOLOv8x") == 1
