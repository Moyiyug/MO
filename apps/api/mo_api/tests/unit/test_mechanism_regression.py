"""Offline explain_repo regression. The gateway replays recorded JSON. No model, no network."""

from __future__ import annotations

import json
import os
import xml.etree.ElementTree as ET
from pathlib import Path
from types import SimpleNamespace

import pytest

from mo_api.adapters.model_gateway.structured import StructuredReply
from mo_api.models.mechanism import MechanismExplainer
from mo_api.services.mechanism import run as run_module
from mo_api.services.mechanism.align import align_phases
from mo_api.services.mechanism.figure_layout import build_figures
from mo_api.services.mechanism.run import explain_repo
from mo_api.services.mechanism.source import verify_location
from mo_api.services.mechanism.validate import template_share
from mo_api.tests.unit.fixtures_mechanism import FAISS_LIKE, HNSW_LIKE, LGBM_LIKE, source_for

_FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "mechanism"
_FIGURES = _FIXTURES / "figures"
_WEB_FIXTURE = (
    Path(__file__).resolve().parents[5] / "apps" / "web" / "src" / "test" / "fixtures" / "mechanism.ts"
)
_NAMES = ("hnsw_like", "faiss_like", "lgbm_like")
_CASES = {
    "hnsw_like": ("https://example.com/hnswlib", "hnsw", HNSW_LIKE),
    "faiss_like": ("https://example.com/faiss", "faiss", FAISS_LIKE),
    "lgbm_like": ("https://example.com/lightgbm", "lightgbm", LGBM_LIKE),
}


class ReplayGateway:
    """Return the recorded JSON for this recipe and step id."""

    def __init__(self, replay: dict) -> None:
        self.replay = replay
        self.calls: list[str] = []

    async def complete_recipe_structured(self, recipe, messages, tool_name, schema):
        self.calls.append(recipe)
        user = json.loads(messages[1]["content"])
        if recipe == "mechanism.summarize":
            body = self.replay["summarize"]
        elif recipe == "mechanism.explain_path":
            body = {
                "analogy": self.replay["analogy"],
                "steps": [self.replay["steps"][step["step_id"]] for step in user["steps"]],
            }
        else:
            raise AssertionError(recipe)
        return StructuredReply(
            text=json.dumps(body, ensure_ascii=False),
            finish_reason="stop",
            mode="json_object",
        )


class _Store:
    async def query_repo(self, source_uri, text, n=5):
        return []


class _Evidence:
    def __init__(self) -> None:
        self._n = 0

    def add(self, item):
        self._n += 1
        return f"ev-{self._n}"


def _settings():
    return SimpleNamespace(
        mechanism_explainer=True,
        mechanism_max_repos=2,
        mechanism_max_paths=2,
        mechanism_max_files=18,
        mechanism_max_functions=10,
        mechanism_max_steps_per_path=8,
        mechanism_trace_depth=4,
        mechanism_max_calls=6,
        mechanism_signature_map_tokens=2000,
        mechanism_snippet_chars=2400,
        mechanism_entry_overrides={},
    )


def _load_json(name: str, kind: str) -> dict:
    return json.loads((_FIXTURES / f"{name}.{kind}.json").read_text(encoding="utf-8"))


def _steps(repo):
    return [step for path in repo.paths for step in path.steps]


def _locations(repo):
    found = []
    for path in repo.paths:
        found.append(path.entry)
        found.extend(loc for step in path.steps for loc in step.locations)
        found.extend(item.hint for item in path.uncovered if item.hint is not None)
    found.extend(loc for card in repo.params for loc in card.locations)
    return found


async def run_repo(name: str, kind: str):
    url, topic, files = _CASES[name]
    gateway = ReplayGateway(_load_json(name, "replay")[kind])
    previous = run_module.load_source

    def _load(task_id, plan_version, loaded_url, files=files, url=url):
        assert loaded_url == url
        return source_for(files, uri=url)

    run_module.load_source = _load
    try:
        repo = await explain_repo(
            task_id="task",
            plan_version=1,
            url=url,
            topic=topic,
            gateway=gateway,
            store=_Store(),
            evidence_service=_Evidence(),
            settings=_settings(),
        )
    finally:
        run_module.load_source = previous
    return repo, gateway


def _assert_structure(repo, summary: dict, source) -> None:
    steps = _steps(repo)
    assert [path.phase for path in repo.paths] == summary["paths"]
    assert len(steps) >= summary["min_steps"]
    assert repo.coverage.llm_calls <= summary["max_calls"]
    assert repo.status == summary["status"]
    located = {loc.path for step in steps for loc in step.locations}
    for required in summary["must_locate"]:
        assert required in located
    unconfirmed = sum(1 for step in steps if step.status == "unconfirmed")
    assert unconfirmed >= summary["unconfirmed_min"]
    for loc in _locations(repo):
        assert verify_location(source, loc)


def svg_blob(repo) -> str:
    explainer = MechanismExplainer(repos=[repo], alignments=align_phases([repo]))
    return "\n".join(figure.svg for figure in build_figures(explainer))


def _figure_steps(svg: str) -> list[ET.Element]:
    root = ET.fromstring(svg)
    return [node for node in root.iter() if node.attrib.get("class") == "mo-fig-step"]


async def pair_snapshot() -> dict:
    hnsw, _gateway = await run_repo("hnsw_like", "good")
    faiss, _gateway = await run_repo("faiss_like", "good")
    repos = [hnsw, faiss]
    explainer = MechanismExplainer(repos=repos, alignments=align_phases(repos))
    figures = build_figures(explainer)
    return {
        "explainer": explainer.model_dump(mode="json"),
        "mechanism_figures": [figure.model_dump(mode="json") for figure in figures],
    }


def _load_frontend() -> dict:
    text = _WEB_FIXTURE.read_text(encoding="utf-8")
    marker = "export const mechanismFixture = "
    start = text.index(marker) + len(marker)
    end = text.index(" satisfies ", start)
    return json.loads(text[start:end])


@pytest.mark.parametrize("name", _NAMES)
async def test_good_replay(name: str):
    summary = _load_json(name, "summary")
    url, _topic, files = _CASES[name]
    repo, gateway = await run_repo(name, "good")
    assert template_share(repo.paths) == 0
    assert template_share(repo.paths) <= summary["template_share_max"]
    assert gateway.calls
    assert set(gateway.calls) <= {"mechanism.explain_path", "mechanism.summarize"}
    _assert_structure(repo, summary, source_for(files, uri=url))


@pytest.mark.parametrize("name", _NAMES)
async def test_bad_replay(name: str):
    # LightGBM's train chain is three functions, each shorter than the merge
    # limit, so explain_repo emits one step. Both defects are on that step.
    summary = _load_json(name, "summary")
    expected = 2 if name != "lgbm_like" else 1
    assert summary["bad_template_steps"] == expected
    url, _topic, files = _CASES[name]
    good, _good_gateway = await run_repo(name, "good")
    bad, gateway = await run_repo(name, "bad")
    replay = _load_json(name, "replay")["bad"]["steps"]
    poisoned = summary["poisoned_step_ids"]
    bad_steps = _steps(bad)
    templated = [step for step in bad_steps if step.status == "template"]
    assert [step.step_id for step in templated] == poisoned
    assert len(templated) == expected
    assert [step.step_id for step in bad_steps] == [step.step_id for step in _steps(good)]
    good_by_id = {step.step_id: step for step in _steps(good)}
    for step in bad_steps:
        previous = good_by_id[step.step_id]
        assert [loc.model_dump() for loc in step.locations] == [
            loc.model_dump() for loc in previous.locations
        ]
        if step.step_id not in poisoned:
            assert step.model_dump(exclude={"evidence_ids"}) == previous.model_dump(
                exclude={"evidence_ids"}
            )
    if name == "lgbm_like":
        text = replay[poisoned[0]]["what"]
        assert "`NotARealSymbol`" in text
        assert "99999" in text
    else:
        assert "`NotARealSymbol`" in replay[poisoned[0]]["what"]
        assert "99999" in replay[poisoned[1]]["what"]
    assert [path.phase for path in bad.paths] == summary["paths"]
    assert len(bad_steps) >= summary["min_steps"]
    assert bad.coverage.llm_calls <= summary["max_calls"]
    located = {loc.path for step in bad_steps for loc in step.locations}
    for required in summary["must_locate"]:
        assert required in located
    source = source_for(files, uri=url)
    for loc in _locations(bad):
        assert verify_location(source, loc)
    assert "mechanism.explain_path" in gateway.calls
    figures = build_figures(
        MechanismExplainer(repos=[bad], alignments=align_phases([bad]))
    )
    seen = {
        node.attrib.get("data-step-id"): node.attrib.get("data-status")
        for figure in figures
        for node in _figure_steps(figure.svg)
    }
    for step_id in poisoned:
        assert seen[step_id] == "template"
    assert all("mermaid" not in figure.svg for figure in figures)


@pytest.mark.parametrize("name", _NAMES)
async def test_svg_golden(name: str):
    url, _topic, files = _CASES[name]
    repo, _gateway = await run_repo(name, "good")
    source = source_for(files, uri=url)
    explainer = MechanismExplainer(repos=[repo], alignments=align_phases([repo]))
    figures = build_figures(explainer)
    drawn = [path for path in repo.paths if path.steps]
    assert len(figures) == len(drawn)
    for figure, path in zip(figures, drawn):
        root = ET.fromstring(figure.svg)
        assert root.tag == "{http://www.w3.org/2000/svg}svg"
        assert len(_figure_steps(figure.svg)) == min(16, len(path.steps))
        assert "mermaid" not in figure.svg
    for loc in _locations(repo):
        assert verify_location(source, loc)
    blob = "\n".join(figure.svg for figure in figures)
    path = _FIGURES / f"e2e_{name}.svg"
    if os.environ.get("MO_UPDATE_FIGURE_SNAPSHOTS") == "1":
        path.write_bytes(blob.encode("utf-8"))
    assert path.read_bytes().replace(b"\r\n", b"\n").decode("utf-8") == blob


async def test_frontend_fixture_matches_backend_golden():
    saved = _load_frontend()
    assert saved == await pair_snapshot()
    repos = saved["explainer"]["repos"]
    assert [repo["repo_name"] for repo in repos] == ["hnswlib", "faiss"]
    assert saved["explainer"]["schema_version"] == "mechanism-v1"
    assert saved["mechanism_figures"]
    assert all("mermaid" not in figure["svg"] for figure in saved["mechanism_figures"])
