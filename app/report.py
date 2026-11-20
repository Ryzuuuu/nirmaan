"""A printable audit report for one site visit: what was decided, why, and the evidence behind it."""
from __future__ import annotations

from html import escape
from typing import Any

from app.models import AuditEvent, Case
from app.skills import LenderSkill

OUTCOMES = {"release": "Release instalment", "hold": "Hold instalment", "review": "Engineer review"}
COLOURS = {"release": "#188038", "hold": "#b06000", "review": "#1a73e8"}


def _e(v: Any) -> str:
    return escape(str(v if v is not None else ""))


def render_report(case: Case, v: dict, skill: LenderSkill, events: list[AuditEvent]) -> str:
    d = v.get("decision") or {}
    outcome = OUTCOMES.get(d.get("outcome"), "Pending")
    colour = COLOURS.get(d.get("outcome"), "#5f6b7a")
    checks = "".join(
        f"<tr><td>{_e(c['name'])}</td><td class='{_e(c['status'])}'>{_e(c['status']).upper()}</td>"
        f"<td>{_e(c['detail'])}</td></tr>"
        for c in d.get("checks", [])
    )
    evidence = "".join(
        f"<figure><img src='{_e(e.get('annotated_url') or e.get('url'))}' alt='{_e(e['element'])}'>"
        f"<figcaption><b>{_e(e['timestamp'])}</b> {_e(e['element'])}. {_e(e['note'])}</figcaption></figure>"
        for e in v.get("evidence", []) if e.get("url")
    )
    trail = "".join(
        f"<tr><td>{_e(x.at.strftime('%d %b %Y %H:%M'))} UTC</td><td>{_e(x.type.replace('_', ' '))}</td>"
        f"<td>{_e(x.actor)}</td></tr>"
        for x in events if x.visit_id in (None, v["id"])
    )
    rev = v.get("review")
    plan = case.plan_facts
    geo = v.get("geo")
    match = v.get("match") or {}
    quality = v.get("quality") or {}
    models = ", ".join((v.get("usage") or {}).get("models", {}).keys())
    reasons = "".join(f"<li>{_e(r)}</li>" for r in d.get("reasons", []))
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Site visit report {_e(case.loan_ref)}</title>
<style>
:root{{color-scheme:light}} body{{background:#fff;font-family:"Segoe UI",system-ui,"Noto Sans Devanagari",sans-serif;color:#1d2433;max-width:900px;margin:30px auto;padding:0 16px}}
header{{display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap;border-bottom:3px solid #0e1a2b;padding-bottom:12px}}
.brand{{font-weight:700;letter-spacing:.14em}} h1{{font-size:22px;margin:18px 0 4px}} .muted{{color:#5f6b7a}}
.verdict{{border-left:6px solid {colour};background:#f7f7f5;padding:14px 18px;margin:18px 0;border-radius:8px}}
.verdict b{{color:{colour};font-size:20px}} table{{width:100%;border-collapse:collapse;margin:8px 0 18px;font-size:14px}}
td,th{{border-bottom:1px solid #e3e6eb;padding:7px 8px;text-align:left;vertical-align:top}}
.pass{{color:#188038;font-weight:700}} .warn{{color:#b06000;font-weight:700}} .fail{{color:#c5221f;font-weight:700}}
.grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(260px,1fr));gap:12px}} figure{{margin:0}} img{{width:100%;border-radius:6px}}
figcaption{{font-size:12.5px;margin-top:4px}} h2{{font-size:16px;margin:22px 0 6px}}
.print{{position:fixed;top:16px;right:16px;padding:9px 16px;border-radius:99px;border:0;background:#0e1a2b;color:#fff;cursor:pointer;font:inherit}}
@media print{{.print{{display:none}} body{{margin:0}}}}
</style></head><body>
<button class="print" onclick="print()">Print or save as PDF</button>
<header><span class="brand">NIRMAAN</span><span class="muted">Site visit report · visit {_e(v['id'])}</span></header>
<h1>{_e(case.borrower_name)} · {_e(case.loan_ref)}</h1>
<div class="muted">{_e(case.address)} · instalment {_e(v.get('instalment') or '')} · needed {_e(v['required_stage'])} {_e(skill.label(v['required_stage']))}</div>
<div class="verdict"><b>{outcome}</b><br>Stage seen: {_e(d.get('stage'))} {_e(skill.label(d.get('stage') or ''))} ·
confidence {round((d.get('confidence') or 0) * 100)}% · decided by {_e(d.get('decided_by'))}
<ul>{reasons}</ul></div>
<h2>Checks</h2><table><tr><th>Check</th><th>Result</th><th>Detail</th></tr>{checks}</table>
<h2>Evidence</h2><div class="grid">{evidence or '<p class="muted">No evidence frames.</p>'}</div>
{f"<h2>Approved plan</h2><p>{_e(plan.floors_approved)} floors approved · {_e(plan.footprint_shape)} · {_e(plan.notes)}</p>" if plan else ""}
{f"<h2>Engineer review</h2><p>{_e(rev['reviewer'])}: {_e(rev['outcome'])}. {_e(rev.get('note'))}</p>" if rev else ""}
<h2>Capture</h2><table>
<tr><td>Recorded location</td><td>{_e(f"{geo['lat']:.5f}, {geo['lng']:.5f}" if geo else 'Not shared')}</td></tr>
<tr><td>Distance to plot</td><td>{_e(f"{round(match['distance_m'])} m" if match.get('distance_m') is not None else 'Unknown')}</td></tr>
<tr><td>Video length</td><td>{_e(quality.get('duration_s'))} s</td></tr>
<tr><td>Models used</td><td>{_e(models or 'None')}</td></tr></table>
<h2>Audit trail</h2><table>{trail}</table>
<p class="muted" style="font-size:12px">AI verifies the construction stage and that the capture is genuine. It does not assess
structural safety, materials or compliance beyond the floors shown on the approved plan. An engineer has the final word.</p>
</body></html>"""
