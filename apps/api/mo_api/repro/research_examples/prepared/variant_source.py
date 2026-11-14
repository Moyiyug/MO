"""Render one reviewable candidate using checked parameters and vetted source templates."""

from __future__ import annotations

from pathlib import Path
from textwrap import indent


VARIANT_FILE = "variant.py"
_TEMPLATE_DIR = Path(__file__).with_name("templates")
_TEMPLATES = {
    "bandit": {
        "cumulative_epsilon": ("bandit_delegate.py.tmpl", ("epsilon",)),
        "fixed_window": ("fixed_window.py.tmpl", ("epsilon", "window")),
        "adaptive_window": ("adaptive_window.py.tmpl", ("epsilon", "window", "short_window", "drift_threshold")),
        "mabwiser_epsilon": ("bandit_delegate.py.tmpl", ("epsilon",)),
    },
    "coverage": {
        "normal_interval": ("normal_interval.py.tmpl", ("confidence",)),
        "percentile_bootstrap": ("percentile_bootstrap.py.tmpl", ("confidence", "bootstrap_resamples")),
    },
}
VARIANT_SOURCE_FILES = ("variant_source.py", *dict.fromkeys(
    f"templates/{template}" for methods in _TEMPLATES.values() for template, _ in methods.values()
))


def method_settings(domain: str, method: str, settings: dict) -> dict:
    return {name: settings[name] for name in _TEMPLATES[domain][method][1]}


def render_variant(domain: str, method: str, settings: dict) -> str:
    """The caller uses check_settings before rendering, and only numeric literals become code."""
    template, _ = _TEMPLATES[domain][method]
    params = method_settings(domain, method, settings)
    if any(type(value) not in (int, float) for value in params.values()):
        raise ValueError("candidate parameters must be numeric")
    source = (_TEMPLATE_DIR / template).read_text(encoding="utf-8")
    # Both domain and method are fixed registry keys, and all remaining replacements are numbers.
    parameters = "".join(indent(f'"{key}": {params[key]!r},\n', "    ") for key in sorted(params))
    return source.format(domain=domain, method=method, parameters=parameters, **params)
