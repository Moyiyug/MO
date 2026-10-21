"""One index-expansion approval covers the rest of the selection, not one embed batch."""

from types import SimpleNamespace

from mo_api.workflows.nodes.repo_ingest import _expansion_need


def test_expansion_covers_the_remaining_selection():
    record = SimpleNamespace(selection={"stats": {"estimated_chunks": 8915}})
    grant = SimpleNamespace(reserved_chunks=5369)
    assert _expansion_need(32, record, grant) == 8915 - 5369


def test_batch_is_the_floor_and_missing_stats_fall_back_to_it():
    assert _expansion_need(32, SimpleNamespace(selection={"stats": {"estimated_chunks": 100}}),
                           SimpleNamespace(reserved_chunks=5000)) == 32
    assert _expansion_need(32, SimpleNamespace(selection=None), SimpleNamespace(reserved_chunks=0)) == 32
