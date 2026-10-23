from types import SimpleNamespace as NS

from mo_api.services import slot_report as sr


def _slot(key, n, kind="fact", refs=("E1",)):
    return NS(kind=kind, refs=list(refs), section_key=key, slot_id=f"S{sr.CHAPTER_NO[key]}-{n}", field="body")


def _plan(thin_key):
    chapters, catalogs = {}, {}
    for key in sr.SECTION_ORDER:
        body = [_slot(key, 1)] if key == thin_key else [_slot(key, 1), _slot(key, 2, refs=("E2",))]
        chapters[key] = NS(body=body, lists=[], key_takeaway="kt")
        catalogs[key] = {"E1": {"uri": f"{key}-1"}, "E2": {"uri": f"{key}-2"}}
    return NS(chapters=chapters, catalogs=catalogs, hidden=[])


def test_thin_chapter_is_hidden_and_its_fact_moves_to_host_with_catalog_row():
    thin = next(k for k in sr.SECTION_ORDER
                if k not in {"conclusion", "method_comparison", "limitations_and_references"})
    plan = _plan(thin)
    host = sr._HOST.get(thin, "method_comparison")
    before = len(plan.chapters[host].body)

    hidden = sr.fold_thin_chapters(plan)

    assert hidden == [thin] and plan.hidden == [thin]
    assert plan.chapters[thin].body == [] and plan.chapters[thin].key_takeaway is None
    moved = plan.chapters[host].body[-1]
    assert len(plan.chapters[host].body) == before + 1
    assert moved.section_key == host and moved.slot_id.startswith(f"S{sr.CHAPTER_NO[host]}-")
    assert plan.catalogs[host][moved.refs[0]] == {"uri": f"{thin}-1"}


def test_chapters_with_two_cited_facts_stay_visible():
    plan = _plan(None)
    plan.chapters["limitations_and_references"].lists.append(NS(field="limitations"))
    assert sr.fold_thin_chapters(plan) == []
