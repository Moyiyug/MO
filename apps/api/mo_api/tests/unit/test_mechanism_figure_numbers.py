from types import SimpleNamespace as N

from mo_api.services.mechanism.figure_svg import step_numbers


def test_step_numbers_per_column():
    rows = [
        N(cells=[N(step_id="a1"), N(step_id="b1")]),
        N(cells=[N(step_id="a2"), None]),
        N(cells=[N(step_id="a3"), N(step_id="b2")]),
        N(cells=[None, N(step_id="overflow")]),
    ]
    n = step_numbers(N(rows=rows))
    assert [n["a1"], n["a2"], n["a3"], n["b1"], n["b2"]] == [1, 2, 3, 1, 2]
    assert "overflow" not in n
