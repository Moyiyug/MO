"""A keyword hit on the bare repo name is off-topic when it shares none of the goal's topic words."""

from mo_api.models.paper import PaperCandidate
from mo_api.services.papers.quality import _homonym_only


def _cand(title, abstract, origin="keyword_search"):
    return PaperCandidate.model_validate({
        "record": {"ids": {"doi": "10.1/x"}, "title": title, "abstract": abstract},
        "origin": origin, "repo_url": "https://github.com/pjreddie/darknet", "origin_detail": "q",
    })


def test_cyber_darknet_survey_is_off_topic_for_a_yolo_goal():
    anchors = ["darknet"]
    cyber = _cand("Darknet as a Source of Cyber Intelligence", "passive monitoring of unused address space")
    assert _homonym_only(cyber, {"anchors_hit": ["darknet"]}, anchors, ["darknet", "yolo"])
    yolo = _cand("Darknet on OpenCL", "runs YOLO object detection on many platforms")
    assert not _homonym_only(yolo, {"anchors_hit": ["darknet"]}, anchors, ["darknet", "yolo"])
    # no topic words besides the repo name: nothing to check against
    assert not _homonym_only(cyber, {"anchors_hit": ["darknet"]}, anchors, ["darknet"])
    # the repo's own citations are never filtered here
    assert not _homonym_only(_cand("x", "y", origin="repo_citation"), {"anchors_hit": ["darknet"]}, anchors, ["yolo"])
