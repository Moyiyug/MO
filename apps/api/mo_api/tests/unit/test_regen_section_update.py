from types import SimpleNamespace

from mo_api.services import agent_research_facade as facade


class _Repo:
    def __init__(self, session):
        self.snaps = session

    def get_latest(self, task_id):
        return self.snaps[-1]

    def get_version(self, task_id, version):
        return next((s for s in self.snaps if s.version == version), None)


def _snap(version, text):
    return SimpleNamespace(version=version, sections=[{"key": "research_landscape", "markdown": text}])


def test_section_update_reports_rewritten_prose(monkeypatch):
    monkeypatch.setattr(facade, "ReportSnapshotRepository", _Repo)
    snaps = [_snap(1, "旧正文"), _snap(2, "新正文，吸收了论文证据")]
    data = facade._with_section_update(snaps, "t", "research_landscape", 1, {"artifact": {}})
    update = data["report_update"]
    assert update["snapshot_version"] == 2
    assert update["section_prose_rewritten"] is True
    assert "新正文" in update["section_markdown_excerpt"]
    assert "不要声称正文没有改写" in update["note"]


def test_section_update_reports_unchanged_prose(monkeypatch):
    monkeypatch.setattr(facade, "ReportSnapshotRepository", _Repo)
    snaps = [_snap(1, "同样的正文"), _snap(2, "同样的正文")]
    data = facade._with_section_update(snaps, "t", "research_landscape", 1, {"artifact": {}})
    assert data["report_update"]["section_prose_rewritten"] is False
