from __future__ import annotations

import pytest
from app.models import AuditEvent, Case, Lesson, Visit, now
from app.store import SQLiteRepo


def test_sqlite_repo_crud(tmp_path):
    db_file = tmp_path / "test.db"
    repo = SQLiteRepo(db_file)

    # 1. Case
    case = Case(
        id="c1",
        lender_id="lender1",
        borrower_name="Anita Sharma",
        borrower_phone="9876543210",
        loan_ref="HL-100",
        current_stage="S0",
    )
    repo.save_case(case)
    loaded_case = repo.get_case("c1")
    assert loaded_case is not None
    assert loaded_case.borrower_name == "Anita Sharma"
    assert len(repo.list_cases("lender1")) == 1

    # 2. Visit
    visit = Visit(
        id="v1",
        case_id="c1",
        lender_id="lender1",
        token="tok123",
        token_expires_at=now(),
        challenge_code="731",
        required_stage="S1",
        instalment=1,
    )
    repo.save_visit(visit)
    assert repo.get_visit("v1") is not None
    assert repo.get_visit_by_token("tok123") is not None
    assert len(repo.list_visits_for_case("c1")) == 1

    # 3. Events
    event = AuditEvent(
        id="e1",
        case_id="c1",
        visit_id="v1",
        actor="system",
        type="link_created",
    )
    repo.save_event(event)
    assert len(repo.list_events_for_case("c1")) == 1

    # 4. Lessons
    lesson = Lesson(
        id="les1",
        lender_id="lender1",
        visit_id="v1",
        required_stage="S1",
        engineer_outcome="release",
        note="Ensure footing starter bars are clearly captured",
    )
    repo.add_lesson(lesson)
    assert len(repo.recent_lessons("lender1")) == 1

    # 5. Embeddings & match_frames
    vec_anchor = [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0]]
    repo.save_embeddings("v1", "c1", vec_anchor)
    assert len(repo.get_embeddings_for_visit("v1")) == 2

    # Set v1 as anchor
    case.anchor_visit_id = "v1"
    repo.save_case(case)

    # Match identical query
    query = [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0]]
    match = repo.match_frames("c1", query, exclude_visit_id="v2", distance_m=15.0)
    assert match.anchor_similarity == 1.0
    assert match.max_previous_similarity == 1.0
    assert match.distance_m == 15.0

    # Match different length vector is skipped
    diff_len_query = [[1.0, 0.0]]
    match_diff = repo.match_frames("c1", diff_len_query)
    assert match_diff.anchor_similarity is None
