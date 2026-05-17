from __future__ import annotations

from pathlib import Path

from jinja2 import Environment, PackageLoader, select_autoescape

from metricspec.brief import inline_css, recommended_review, status_icon
from metricspec.models import ProjectCheckResult


def export_html_catalog(result: ProjectCheckResult, out_dir: Path) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    html = render_html_catalog(result)
    index_path = out_dir / "index.html"
    index_path.write_text(html, encoding="utf-8")
    return index_path


def render_html_catalog(result: ProjectCheckResult) -> str:
    env = Environment(
        loader=PackageLoader("metricspec", "templates"),
        autoescape=select_autoescape(["html", "xml"]),
    )
    env.filters["status_icon"] = status_icon
    env.globals["inline_css"] = inline_css
    template = env.get_template("catalog.html")
    return template.render(result=result, recommended=recommended_review(result))
