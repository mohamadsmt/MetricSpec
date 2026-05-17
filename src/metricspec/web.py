from __future__ import annotations

from pathlib import Path

import yaml
from fastapi import FastAPI, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from fastapi.templating import Jinja2Templates
from pydantic import ValidationError

from metricspec.brief import html_brief, inline_css, markdown_brief, recommended_review
from metricspec.checker import run_check
from metricspec.config import resolve_project_context
from metricspec.diff import diff_metrics
from metricspec.exporter import render_html_catalog
from metricspec.models import MetricSpec
from metricspec.parser import load_metrics
from metricspec.state import StateStore
from metricspec.text import slugify

PACKAGE_DIR = Path(__file__).resolve().parent


def create_app(metrics_dir: Path | str | None = None) -> FastAPI:
    context = resolve_project_context(metrics_dir)
    app = FastAPI(title="MetricSpec")
    templates = Jinja2Templates(directory=str(PACKAGE_DIR / "templates"))
    templates.env.globals["inline_css"] = inline_css
    templates.env.globals["recommended_review"] = recommended_review
    app.state.context = context
    app.state.metrics_dir = context.metrics_dir

    @app.get("/", response_class=HTMLResponse)
    def overview(request: Request) -> HTMLResponse:
        result = run_check(app.state.metrics_dir, persist=False)
        runs = StateStore(app.state.context.project_root, app.state.context.state_dir).recent_runs(limit=6)
        return templates.TemplateResponse(
            request,
            "overview.html",
            {"result": result, "recommended": recommended_review(result), "runs": runs},
        )

    @app.post("/check")
    def trigger_check() -> RedirectResponse:
        run_check(app.state.metrics_dir, persist=True)
        return RedirectResponse("/", status_code=303)

    @app.get("/metrics", response_class=HTMLResponse)
    def metrics(request: Request) -> HTMLResponse:
        result = run_check(app.state.metrics_dir, persist=False)
        return templates.TemplateResponse(request, "metrics.html", {"result": result})

    @app.get("/metrics/{metric_id}", response_class=HTMLResponse)
    def metric_detail(request: Request, metric_id: str) -> HTMLResponse:
        result = run_check(app.state.metrics_dir, persist=False)
        metric = next((item for item in result.metrics if item.metric_id == metric_id), None)
        if metric is None:
            return HTMLResponse("Metric not found", status_code=404)
        history = StateStore(app.state.context.project_root, app.state.context.state_dir).metric_history(
            metric_id,
            limit=10,
        )
        return templates.TemplateResponse(request, "metric_detail.html", {"metric": metric, "history": history})

    @app.get("/metrics/{metric_id}/edit", response_class=HTMLResponse)
    def edit_metric(request: Request, metric_id: str) -> HTMLResponse:
        loaded, _errors = load_metrics(app.state.metrics_dir)
        item = next((entry for entry in loaded if entry.metric.id == metric_id), None)
        if item is None:
            return HTMLResponse("Metric not found", status_code=404)
        return templates.TemplateResponse(
            request,
            "new_metric.html",
            {
                "existing_id": metric_id,
                "metric_id": metric_id,
                "yaml_text": item.raw_yaml,
                "preview": None,
                "message": None,
            },
        )

    @app.post("/metrics/{metric_id}/edit", response_class=HTMLResponse)
    def save_existing_metric(
        request: Request,
        metric_id: str,
        yaml_text: str = Form(...),
        action: str = Form("preview"),
    ) -> HTMLResponse:
        return _handle_metric_form(
            request=request,
            templates=templates,
            metrics_dir=app.state.metrics_dir,
            metric_id=metric_id,
            yaml_text=yaml_text,
            action=action,
            existing_id=metric_id,
        )

    @app.get("/new", response_class=HTMLResponse)
    def new_metric(request: Request) -> HTMLResponse:
        yaml_text = _default_metric_yaml("new_metric", "New Metric")
        return templates.TemplateResponse(
            request,
            "new_metric.html",
            {
                "existing_id": None,
                "metric_id": "new_metric",
                "yaml_text": yaml_text,
                "preview": None,
                "message": None,
            },
        )

    @app.post("/new", response_class=HTMLResponse)
    def create_metric(
        request: Request,
        metric_id: str = Form(...),
        yaml_text: str = Form(...),
        action: str = Form("preview"),
    ) -> HTMLResponse:
        return _handle_metric_form(
            request=request,
            templates=templates,
            metrics_dir=app.state.metrics_dir,
            metric_id=metric_id,
            yaml_text=yaml_text,
            action=action,
            existing_id=None,
        )

    @app.get("/diff", response_class=HTMLResponse)
    def diff_page(request: Request) -> HTMLResponse:
        diffs = diff_metrics(app.state.metrics_dir)
        return templates.TemplateResponse(request, "diff.html", {"diffs": diffs})

    @app.get("/history", response_class=HTMLResponse)
    def history_page(request: Request) -> HTMLResponse:
        rows = StateStore(app.state.context.project_root, app.state.context.state_dir).recent_runs(limit=30)
        return templates.TemplateResponse(request, "history.html", {"runs": rows})

    @app.get("/brief", response_class=HTMLResponse)
    def brief_page() -> HTMLResponse:
        result = run_check(app.state.metrics_dir, persist=False)
        return HTMLResponse(html_brief(result))

    @app.get("/brief/download")
    def brief_download() -> Response:
        result = run_check(app.state.metrics_dir, persist=False)
        return Response(
            markdown_brief(result),
            media_type="text/markdown; charset=utf-8",
            headers={"Content-Disposition": "attachment; filename=metricspec-brief.md"},
        )

    @app.get("/catalog/download")
    def catalog_download() -> Response:
        result = run_check(app.state.metrics_dir, persist=False)
        return Response(
            render_html_catalog(result),
            media_type="text/html; charset=utf-8",
            headers={"Content-Disposition": "attachment; filename=metricspec-catalog.html"},
        )

    return app


def _handle_metric_form(
    request: Request,
    templates: Jinja2Templates,
    metrics_dir: Path,
    metric_id: str,
    yaml_text: str,
    action: str,
    existing_id: str | None,
) -> HTMLResponse:
    preview = _preview_metric_yaml(yaml_text)
    message = None
    if action == "save" and preview["valid"]:
        metric = preview["metric"]
        if existing_id and metric.id != existing_id:
            preview = {"valid": False, "error": "Metric ID cannot be changed while editing."}
        else:
            metrics_dir.mkdir(parents=True, exist_ok=True)
            path = metrics_dir / f"{metric.id}.yaml"
            if not existing_id and path.exists():
                preview = {"valid": False, "error": f"Metric already exists: {path.name}"}
            else:
                path.write_text(yaml_text, encoding="utf-8")
                message = f"Saved {path.name}."
    return templates.TemplateResponse(
        request,
        "new_metric.html",
        {
            "existing_id": existing_id,
            "metric_id": metric_id,
            "yaml_text": yaml_text,
            "preview": preview,
            "message": message,
        },
    )


def _preview_metric_yaml(yaml_text: str) -> dict[str, object]:
    try:
        payload = yaml.safe_load(yaml_text) or {}
        metric = MetricSpec.model_validate(payload)
    except yaml.YAMLError as exc:
        return {"valid": False, "error": str(exc), "errors": [{"field": "yaml", "message": str(exc)}]}
    except ValidationError as exc:
        return {
            "valid": False,
            "error": str(exc),
            "errors": [
                {"field": ".".join(str(part) for part in error["loc"]), "message": error["msg"]}
                for error in exc.errors()
            ],
        }
    except ValueError as exc:
        return {"valid": False, "error": str(exc), "errors": [{"field": "metric", "message": str(exc)}]}
    return {"valid": True, "name": metric.name, "metric": metric}


def _default_metric_yaml(metric_id: str, name: str) -> str:
    slug = slugify(metric_id)
    return (
        f"id: {slug}\n"
        f"name: {name}\n"
        "owner: product\n"
        "description: Describe what this metric means and how it should be used.\n"
        "entity: user\n"
        "grain: daily\n"
        "criticality: medium\n"
        "source:\n"
        "  type: csv\n"
        "  path: data/example.csv\n"
        "calculation:\n"
        "  numerator: numerator\n"
        "  denominator: denominator\n"
        "  formula: numerator / denominator\n"
        "quality_checks:\n"
        "  - type: freshness\n"
        "    max_age_hours: 24\n"
        "  - type: denominator_not_zero\n"
        "segments: []\n"
        "target:\n"
        "  value: 0.5\n"
        "  direction: increase\n"
    )
