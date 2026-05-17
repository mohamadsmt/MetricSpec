from __future__ import annotations

from importlib import resources

from jinja2 import Environment, PackageLoader, select_autoescape

from metricspec.models import MetricCheckResult, MetricStatus, ProjectCheckResult, Severity


def markdown_brief(result: ProjectCheckResult) -> str:
    lines = [
        "# Metric health brief",
        "",
        f"- Run: `{result.run_id}`",
        f"- Metrics checked: {len(result.metrics)}",
        f"- Health score: {result.health_score}/100",
        f"- Metric Debt Score: {result.debt_score.score}/100",
        f"- Passed: {result.passed_count}",
        f"- Warnings: {result.warning_count}",
        f"- Unhealthy: {result.unhealthy_count}",
        "",
    ]
    if result.debt_score.problems:
        lines.extend(["## Metric debt", ""])
        lines.extend(f"- {problem}" for problem in result.debt_score.problems)
        lines.append("")
    recommended = recommended_review(result)
    if recommended:
        lines.extend(["## Recommended review", ""])
        lines.extend(f"- `{metric.metric_id}`: {metric.name}" for metric in recommended)
        lines.append("")
    lines.extend(["## Metric details", ""])
    for metric in result.metrics:
        icon = status_icon(metric.status)
        value = "" if metric.value is None else f" value={metric.value:.4g}"
        lines.append(f"### {icon} {metric.name} (`{metric.metric_id}`){value}")
        if metric.description:
            lines.append(metric.description)
        if metric.owner:
            lines.append(f"Owner: `{metric.owner}`")
        if not metric.issues:
            lines.append("No issues detected.")
        for issue in metric.issues:
            lines.append(f"- **{issue.severity.value}** `{issue.code}`: {issue.message}")
            if issue.remediation:
                lines.append(f"  Remediation: {issue.remediation}")
        lines.append("")
    if result.project_issues:
        lines.extend(["## Project issues", ""])
        for issue in result.project_issues:
            lines.append(f"- **{issue.severity.value}** `{issue.code}`: {issue.message}")
        lines.append("")
    return "\n".join(lines).strip() + "\n"


def html_brief(result: ProjectCheckResult) -> str:
    env = Environment(
        loader=PackageLoader("metricspec", "templates"),
        autoescape=select_autoescape(["html", "xml"]),
    )
    env.filters["status_icon"] = status_icon
    env.globals["inline_css"] = inline_css
    template = env.get_template("brief.html")
    return template.render(result=result, recommended=recommended_review(result))


def recommended_review(result: ProjectCheckResult) -> list[MetricCheckResult]:
    ranked = sorted(
        result.metrics,
        key=lambda metric: (
            metric.status != MetricStatus.UNHEALTHY,
            metric.status != MetricStatus.WARNING,
            not metric.changed_since_last_run,
            metric.metric_id,
        ),
    )
    return [metric for metric in ranked if metric.issues or metric.changed_since_last_run][:10]


def status_icon(status: MetricStatus) -> str:
    if status == MetricStatus.HEALTHY:
        return "[OK]"
    if status == MetricStatus.WARNING:
        return "[WARN]"
    return "[FAIL]"


def severity_rank(severity: Severity) -> int:
    if severity == Severity.ERROR:
        return 0
    if severity == Severity.WARNING:
        return 1
    return 2


def inline_css() -> str:
    return resources.files("metricspec").joinpath("static/style.css").read_text(encoding="utf-8")
