"""Read only tools for Ask Gemini, the lender's portfolio assistant.

Every tool is bound to one lender, so the model can only ever see that lender's own loans. Gemini calls them
through automatic function calling, and it reads the docstrings and type hints to choose a tool, so keep them precise.
"""
from __future__ import annotations

from typing import Any

from app.insights import effective_outcome, ledger, risk
from app.skills import LenderSkill
from app.store import Repo


def _portfolio(repo: Repo, lender_id: str, skill: LenderSkill) -> list[dict[str, Any]]:
    rows = []
    for c in repo.list_cases(lender_id):
        visits = repo.list_visits_for_case(c.id)
        rows.append({"case": c, "visits": visits, "ledger": ledger(c, visits, skill), "risk": risk(c, visits, skill)})
    return rows


def build_tools(repo: Repo, lender_id: str, skill: LenderSkill) -> list:
    def portfolio_summary() -> dict:
        """Totals for the whole construction loan portfolio: number of loans, amounts sanctioned and released,
        visits waiting for an engineer, and loans at high risk."""
        pf = _portfolio(repo, lender_id, skill)
        sanctioned = sum(p["case"].sanctioned_amount or 0 for p in pf)
        released = sum(p["ledger"]["released_amount"] or 0 for p in pf)
        return {
            "loans": len(pf),
            "sanctioned_amount": sanctioned,
            "released_amount": released,
            "released_pct": round(100 * released / sanctioned, 1) if sanctioned else 0,
            "needs_review": sum(
                1 for p in pf for v in p["visits"]
                if v.status == "decided" and v.decision and v.decision.outcome == "review"
            ),
            "high_risk": sum(1 for p in pf if p["risk"]["level"] == "high"),
        }

    def portfolio_risk() -> list[dict]:
        """Loans with risk signals, highest risk first. Each has a 0 to 100 score and plain language flags such as
        stalled construction, failed fraud checks, recording away from the plot, or building beyond the approved plan."""
        rows = [
            {
                "borrower": p["case"].borrower_name,
                "loan_ref": p["case"].loan_ref,
                "score": p["risk"]["score"],
                "level": p["risk"]["level"],
                "flags": p["risk"]["flags"],
                "stage": p["case"].current_stage,
            }
            for p in _portfolio(repo, lender_id, skill)
            if p["risk"]["score"] > 0
        ]
        return sorted(rows, key=lambda r: -r["score"])

    def visits_needing_review() -> list[dict]:
        """Site visits the system could not decide on its own and that are waiting for an engineer, with the reason."""
        out = []
        for p in _portfolio(repo, lender_id, skill):
            for v in p["visits"]:
                if v.status == "decided" and v.decision and v.decision.outcome == "review":
                    out.append({
                        "borrower": p["case"].borrower_name,
                        "loan_ref": p["case"].loan_ref,
                        "required_stage": v.required_stage,
                        "reason": "; ".join(v.decision.reasons[:2]),
                    })
        return out

    def loan_details(loan_ref: str) -> dict:
        """Everything about one loan, looked up by its loan reference such as HL-KOL-0042: borrower, stage reached,
        disbursement ledger, risk and the latest site visit outcome."""
        for c in repo.list_cases(lender_id):
            if c.loan_ref.strip().lower() != loan_ref.strip().lower():
                continue
            visits = sorted(repo.list_visits_for_case(c.id), key=lambda v: v.created_at, reverse=True)
            lg, rk = ledger(c, visits, skill), risk(c, visits, skill)
            latest = visits[0] if visits else None
            return {
                "borrower": c.borrower_name,
                "loan_ref": c.loan_ref,
                "address": c.address,
                "stage_reached": f"{c.current_stage} {skill.label(c.current_stage)}" if c.current_stage else None,
                "sanctioned_amount": c.sanctioned_amount,
                "released_amount": lg["released_amount"] or 0,
                "released_pct": lg["released_pct"],
                "risk": {"score": rk["score"], "level": rk["level"], "flags": rk["flags"]},
                "latest_visit": (
                    {"required_stage": latest.required_stage, "status": latest.status,
                     "outcome": effective_outcome(latest)} if latest else None
                ),
                "approved_floors": c.plan_facts.floors_approved if c.plan_facts else None,
            }
        return {"error": f"No loan with reference {loan_ref}"}

    return [portfolio_summary, portfolio_risk, visits_needing_review, loan_details]


def copilot_system(lender_id: str) -> str:
    return (
        "You are Ask Gemini, the Nirmaan assistant for a home loan lender's credit and site engineering team. "
        f"You answer only about lender {lender_id}'s own construction loans, using the snapshot below and your tools. "
        "Never invent loans, numbers or borrowers. If the data does not answer the question, say so. "
        "Amounts are Indian rupees, write them like ₹12,00,000. Keep answers short: a sentence or two, "
        "or a short list. You can explain decisions, but you never release money: engineers do that in the dashboard."
    )
