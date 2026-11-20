from __future__ import annotations

import json
import sqlite3
import threading
from pathlib import Path
from typing import Any, Protocol

from app.decision import cosine, set_similarity
from app.models import (
    AuditEvent,
    Case,
    Lesson,
    MatchResult,
    Visit,
)


class Repo(Protocol):
    def save_case(self, case: Case) -> None: ...
    def get_case(self, case_id: str) -> Case | None: ...
    def list_cases(self, lender_id: str | None = None) -> list[Case]: ...

    def save_visit(self, visit: Visit) -> None: ...
    def get_visit(self, visit_id: str) -> Visit | None: ...
    def get_visit_by_token(self, token: str) -> Visit | None: ...
    def list_visits_for_case(self, case_id: str) -> list[Visit]: ...
    def list_visits(self, lender_id: str | None = None) -> list[Visit]: ...

    def save_event(self, event: AuditEvent) -> None: ...
    def list_events_for_case(self, case_id: str) -> list[AuditEvent]: ...
    def list_events_for_visit(self, visit_id: str) -> list[AuditEvent]: ...

    def add_lesson(self, lesson: Lesson) -> None: ...
    def recent_lessons(self, lender_id: str | None = None, limit: int = 5) -> list[Lesson]: ...
    def save_lesson(self, lesson: Lesson) -> None: ...
    def list_lessons(self, lender_id: str | None = None, limit: int = 5) -> list[Lesson]: ...

    def save_embeddings(
        self, visit_id: str, case_id: str, embeddings: list[list[float]]
    ) -> None: ...
    def get_embeddings_for_visit(self, visit_id: str) -> list[list[float]]: ...
    def match_frames(
        self,
        case_id: str,
        query_embeddings: list[list[float]],
        exclude_visit_id: str | None = None,
        distance_m: float | None = None,
    ) -> MatchResult: ...


class SQLiteRepo:
    """Thread-safe SQLite storage using JSON documents adhering to the Nirmaan data contract."""

    def __init__(self, db_path: Path | str = "data/nirmaan.db") -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self._init_db()

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def _init_db(self) -> None:
        with self._lock, self._conn:
            cur = self._conn.cursor()
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS cases (
                    id TEXT PRIMARY KEY,
                    lender_id TEXT,
                    data TEXT
                )
                """
            )
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS visits (
                    id TEXT PRIMARY KEY,
                    case_id TEXT,
                    lender_id TEXT,
                    token TEXT UNIQUE,
                    data TEXT
                )
                """
            )
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS events (
                    id TEXT PRIMARY KEY,
                    case_id TEXT,
                    visit_id TEXT,
                    at TEXT,
                    type TEXT,
                    data TEXT
                )
                """
            )
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS lessons (
                    id TEXT PRIMARY KEY,
                    lender_id TEXT,
                    visit_id TEXT,
                    at TEXT,
                    data TEXT
                )
                """
            )
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS embeddings (
                    id TEXT PRIMARY KEY,
                    visit_id TEXT,
                    case_id TEXT,
                    frame_index INTEGER,
                    vector TEXT
                )
                """
            )
            cur.execute("CREATE INDEX IF NOT EXISTS idx_visits_case ON visits(case_id)")
            cur.execute("CREATE INDEX IF NOT EXISTS idx_visits_token ON visits(token)")
            cur.execute("CREATE INDEX IF NOT EXISTS idx_events_case ON events(case_id)")
            cur.execute("CREATE INDEX IF NOT EXISTS idx_events_visit ON events(visit_id)")
            cur.execute("CREATE INDEX IF NOT EXISTS idx_lessons_lender ON lessons(lender_id)")
            cur.execute("CREATE INDEX IF NOT EXISTS idx_embeddings_visit ON embeddings(visit_id)")
            cur.execute("CREATE INDEX IF NOT EXISTS idx_embeddings_case ON embeddings(case_id)")

    def save_case(self, case: Case) -> None:
        with self._lock, self._conn:
            cur = self._conn.cursor()
            cur.execute(
                "INSERT OR REPLACE INTO cases (id, lender_id, data) VALUES (?, ?, ?)",
                (case.id, case.lender_id, case.model_dump_json()),
            )

    def get_case(self, case_id: str) -> Case | None:
        with self._lock:
            cur = self._conn.cursor()
            cur.execute("SELECT data FROM cases WHERE id = ?", (case_id,))
            row = cur.fetchone()
            if not row:
                return None
            return Case.model_validate_json(row[0])

    def list_cases(self, lender_id: str | None = None) -> list[Case]:
        with self._lock:
            cur = self._conn.cursor()
            if lender_id:
                cur.execute("SELECT data FROM cases WHERE lender_id = ?", (lender_id,))
            else:
                cur.execute("SELECT data FROM cases")
            rows = cur.fetchall()
            return [Case.model_validate_json(r[0]) for r in rows]

    def save_visit(self, visit: Visit) -> None:
        with self._lock, self._conn:
            cur = self._conn.cursor()
            cur.execute(
                "INSERT OR REPLACE INTO visits (id, case_id, lender_id, token, data) VALUES (?, ?, ?, ?, ?)",
                (visit.id, visit.case_id, visit.lender_id, visit.token, visit.model_dump_json()),
            )

    def get_visit(self, visit_id: str) -> Visit | None:
        with self._lock:
            cur = self._conn.cursor()
            cur.execute("SELECT data FROM visits WHERE id = ?", (visit_id,))
            row = cur.fetchone()
            if not row:
                return None
            return Visit.model_validate_json(row[0])

    def get_visit_by_token(self, token: str) -> Visit | None:
        with self._lock:
            cur = self._conn.cursor()
            cur.execute("SELECT data FROM visits WHERE token = ?", (token,))
            row = cur.fetchone()
            if not row:
                return None
            return Visit.model_validate_json(row[0])

    def list_visits_for_case(self, case_id: str) -> list[Visit]:
        with self._lock:
            cur = self._conn.cursor()
            cur.execute("SELECT data FROM visits WHERE case_id = ?", (case_id,))
            rows = cur.fetchall()
            return [Visit.model_validate_json(r[0]) for r in rows]

    def list_visits(self, lender_id: str | None = None) -> list[Visit]:
        with self._lock:
            cur = self._conn.cursor()
            if lender_id:
                cur.execute("SELECT data FROM visits WHERE lender_id = ?", (lender_id,))
            else:
                cur.execute("SELECT data FROM visits")
            rows = cur.fetchall()
            return [Visit.model_validate_json(r[0]) for r in rows]

    def save_event(self, event: AuditEvent) -> None:
        with self._lock, self._conn:
            cur = self._conn.cursor()
            at_iso = event.at.isoformat()
            cur.execute(
                "INSERT OR REPLACE INTO events (id, case_id, visit_id, at, type, data) VALUES (?, ?, ?, ?, ?, ?)",
                (event.id, event.case_id, event.visit_id, at_iso, event.type, event.model_dump_json()),
            )

    def list_events_for_case(self, case_id: str) -> list[AuditEvent]:
        with self._lock:
            cur = self._conn.cursor()
            cur.execute("SELECT data FROM events WHERE case_id = ? ORDER BY at ASC", (case_id,))
            rows = cur.fetchall()
            return [AuditEvent.model_validate_json(r[0]) for r in rows]

    def list_events_for_visit(self, visit_id: str) -> list[AuditEvent]:
        with self._lock:
            cur = self._conn.cursor()
            cur.execute("SELECT data FROM events WHERE visit_id = ? ORDER BY at ASC", (visit_id,))
            rows = cur.fetchall()
            return [AuditEvent.model_validate_json(r[0]) for r in rows]

    def add_lesson(self, lesson: Lesson) -> None:
        with self._lock, self._conn:
            cur = self._conn.cursor()
            at_iso = lesson.at.isoformat()
            cur.execute(
                "INSERT OR REPLACE INTO lessons (id, lender_id, visit_id, at, data) VALUES (?, ?, ?, ?, ?)",
                (lesson.id, lesson.lender_id, lesson.visit_id, at_iso, lesson.model_dump_json()),
            )

    def save_lesson(self, lesson: Lesson) -> None:
        self.add_lesson(lesson)

    def recent_lessons(self, lender_id: str | None = None, limit: int = 5) -> list[Lesson]:
        with self._lock:
            cur = self._conn.cursor()
            if lender_id:
                cur.execute(
                    "SELECT data FROM lessons WHERE lender_id = ? ORDER BY at DESC LIMIT ?",
                    (lender_id, limit),
                )
            else:
                cur.execute("SELECT data FROM lessons ORDER BY at DESC LIMIT ?", (limit,))
            rows = cur.fetchall()
            return [Lesson.model_validate_json(r[0]) for r in rows]

    def list_lessons(self, lender_id: str | None = None, limit: int = 5) -> list[Lesson]:
        return self.recent_lessons(lender_id, limit)

    def save_embeddings(
        self, visit_id: str, case_id: str, embeddings: list[list[float]]
    ) -> None:
        with self._lock, self._conn:
            cur = self._conn.cursor()
            for idx, vec in enumerate(embeddings):
                emb_id = f"{visit_id}_{idx}"
                cur.execute(
                    "INSERT OR REPLACE INTO embeddings (id, visit_id, case_id, frame_index, vector) VALUES (?, ?, ?, ?, ?)",
                    (emb_id, visit_id, case_id, idx, json.dumps(vec)),
                )

    def get_embeddings_for_visit(self, visit_id: str) -> list[list[float]]:
        with self._lock:
            cur = self._conn.cursor()
            cur.execute(
                "SELECT vector FROM embeddings WHERE visit_id = ? ORDER BY frame_index ASC",
                (visit_id,),
            )
            rows = cur.fetchall()
            return [json.loads(r[0]) for r in rows]

    def match_frames(
        self,
        case_id: str,
        query_embeddings: list[list[float]],
        exclude_visit_id: str | None = None,
        distance_m: float | None = None,
    ) -> MatchResult:
        if not query_embeddings:
            return MatchResult(distance_m=distance_m)

        case = self.get_case(case_id)
        anchor_visit_id = case.anchor_visit_id if case else None
        visits = self.list_visits_for_case(case_id)

        anchor_similarity: float | None = None
        max_previous_similarity: float | None = None
        previous_visit_id: str | None = None

        for v in visits:
            if exclude_visit_id and v.id == exclude_visit_id:
                continue

            target_vectors = self.get_embeddings_for_visit(v.id)
            if not target_vectors or len(target_vectors[0]) != len(query_embeddings[0]):
                continue

            avg_sim = set_similarity(query_embeddings, target_vectors)
            if avg_sim <= 0.0:
                continue

            if anchor_visit_id and v.id == anchor_visit_id:
                anchor_similarity = avg_sim

            if max_previous_similarity is None or avg_sim > max_previous_similarity:
                max_previous_similarity = avg_sim
                previous_visit_id = v.id

        return MatchResult(
            anchor_similarity=round(anchor_similarity, 3) if anchor_similarity is not None else None,
            max_previous_similarity=round(max_previous_similarity, 3) if max_previous_similarity is not None else None,
            previous_visit_id=previous_visit_id,
            distance_m=round(distance_m, 1) if distance_m is not None else None,
        )


class FirestoreRepo:
    """Firestore repository for Plan A cloud deployment."""

    def __init__(self, project: str | None = None) -> None:
        self.project = project
        self._client: Any = None

    def _get_client(self) -> Any:
        if self._client is None:
            from google.cloud import firestore

            self._client = firestore.Client(project=self.project)
        return self._client

    def save_case(self, case: Case) -> None:
        db = self._get_client()
        db.collection("cases").document(case.id).set(case.model_dump())

    def get_case(self, case_id: str) -> Case | None:
        db = self._get_client()
        doc = db.collection("cases").document(case_id).get()
        if not doc.exists:
            return None
        return Case(**doc.to_dict())

    def list_cases(self, lender_id: str | None = None) -> list[Case]:
        db = self._get_client()
        col = db.collection("cases")
        query = (
            col.where("lender_id", "==", lender_id).order_by("created_at", direction="DESCENDING")
            if lender_id
            else col.order_by("created_at", direction="DESCENDING")
        )
        return [Case(**d.to_dict()) for d in query.stream()]

    def save_visit(self, visit: Visit) -> None:
        db = self._get_client()
        db.collection("visits").document(visit.id).set(visit.model_dump())

    def get_visit(self, visit_id: str) -> Visit | None:
        db = self._get_client()
        doc = db.collection("visits").document(visit_id).get()
        if not doc.exists:
            return None
        return Visit(**doc.to_dict())

    def get_visit_by_token(self, token: str) -> Visit | None:
        db = self._get_client()
        docs = list(db.collection("visits").where("token", "==", token).limit(1).stream())
        if not docs:
            return None
        return Visit(**docs[0].to_dict())

    def list_visits_for_case(self, case_id: str) -> list[Visit]:
        db = self._get_client()
        docs = (
            db.collection("visits")
            .where("case_id", "==", case_id)
            .order_by("created_at", direction="DESCENDING")
            .stream()
        )
        return [Visit(**d.to_dict()) for d in docs]

    def list_visits(self, lender_id: str | None = None) -> list[Visit]:
        db = self._get_client()
        col = db.collection("visits")
        query = (
            col.where("lender_id", "==", lender_id).order_by("created_at", direction="DESCENDING")
            if lender_id
            else col.order_by("created_at", direction="DESCENDING")
        )
        return [Visit(**d.to_dict()) for d in query.stream()]

    def save_event(self, event: AuditEvent) -> None:
        db = self._get_client()
        db.collection("events").document(event.id).set(event.model_dump())

    def list_events_for_case(self, case_id: str) -> list[AuditEvent]:
        db = self._get_client()
        docs = (
            db.collection("events")
            .where("case_id", "==", case_id)
            .order_by("at", direction="DESCENDING")
            .stream()
        )
        events = [AuditEvent(**d.to_dict()) for d in docs]
        events.sort(key=lambda e: e.at)
        return events

    def list_events_for_visit(self, visit_id: str) -> list[AuditEvent]:
        db = self._get_client()
        docs = db.collection("events").where("visit_id", "==", visit_id).stream()
        events = [AuditEvent(**d.to_dict()) for d in docs]
        events.sort(key=lambda e: e.at)
        return events

    def add_lesson(self, lesson: Lesson) -> None:
        db = self._get_client()
        db.collection("lessons").document(lesson.id).set(lesson.model_dump())

    def save_lesson(self, lesson: Lesson) -> None:
        self.add_lesson(lesson)

    def recent_lessons(self, lender_id: str | None = None, limit: int = 5) -> list[Lesson]:
        db = self._get_client()
        col = db.collection("lessons")
        query = (
            col.where("lender_id", "==", lender_id).order_by("at", direction="DESCENDING").limit(limit)
            if lender_id
            else col.order_by("at", direction="DESCENDING").limit(limit)
        )
        return [Lesson(**d.to_dict()) for d in query.stream()]

    def list_lessons(self, lender_id: str | None = None, limit: int = 5) -> list[Lesson]:
        return self.recent_lessons(lender_id, limit)

    def save_embeddings(
        self, visit_id: str, case_id: str, embeddings: list[list[float]]
    ) -> None:
        db = self._get_client()
        from google.cloud.firestore_v1.vector import Vector

        batch = db.batch()
        for idx, vec in enumerate(embeddings):
            doc_id = f"{visit_id}_{idx}"
            ref = db.collection("frame_embeddings").document(doc_id)
            batch.set(
                ref,
                {
                    "id": doc_id,
                    "visit_id": visit_id,
                    "case_id": case_id,
                    "i": idx,
                    "embedding": Vector(vec),
                },
            )
        batch.commit()

    def get_embeddings_for_visit(self, visit_id: str) -> list[list[float]]:
        db = self._get_client()
        docs = (
            db.collection("frame_embeddings")
            .where("visit_id", "==", visit_id)
            .order_by("i")
            .stream()
        )
        return [list(d.to_dict()["embedding"]) for d in docs]

    def match_frames(
        self,
        case_id: str,
        query_embeddings: list[list[float]],
        exclude_visit_id: str | None = None,
        distance_m: float | None = None,
    ) -> MatchResult:
        if not query_embeddings:
            return MatchResult(distance_m=distance_m)

        db = self._get_client()
        from google.cloud.firestore_v1.base_vector_query import DistanceMeasure
        from google.cloud.firestore_v1.vector import Vector

        case = self.get_case(case_id)
        anchor_visit_id = case.anchor_visit_id if case else None

        col = db.collection("frame_embeddings")
        base_query = col.where("case_id", "==", case_id)

        visit_scores: dict[str, list[float]] = {}

        for q in query_embeddings:
            vector_query = base_query.find_nearest(
                vector_field="embedding",
                query_vector=Vector(q),
                distance_measure=DistanceMeasure.COSINE,
                limit=30,
            )
            results = vector_query.get()
            seen_for_q: dict[str, float] = {}
            for doc in results:
                data = doc.to_dict()
                v_id = data.get("visit_id")
                if not v_id or (exclude_visit_id and v_id == exclude_visit_id):
                    continue
                raw_emb = data.get("embedding")
                if raw_emb is None:
                    continue
                vec = list(raw_emb)
                if len(vec) != len(q):
                    continue
                sim = cosine(q, vec)
                if v_id not in seen_for_q or sim > seen_for_q[v_id]:
                    seen_for_q[v_id] = sim

            for v_id, s in seen_for_q.items():
                visit_scores.setdefault(v_id, []).append(s)

        anchor_similarity: float | None = None
        max_previous_similarity: float | None = None
        previous_visit_id: str | None = None

        for v_id, scores in visit_scores.items():
            if not scores:
                continue
            avg_sim = sum(scores) / len(scores)
            if anchor_visit_id and v_id == anchor_visit_id:
                anchor_similarity = avg_sim

            if max_previous_similarity is None or avg_sim > max_previous_similarity:
                max_previous_similarity = avg_sim
                previous_visit_id = v_id

        if anchor_visit_id and anchor_visit_id != exclude_visit_id and anchor_similarity is None:
            anchor_vecs = self.get_embeddings_for_visit(anchor_visit_id)
            if anchor_vecs and len(anchor_vecs[0]) == len(query_embeddings[0]):
                anchor_similarity = set_similarity(query_embeddings, anchor_vecs)

        return MatchResult(
            anchor_similarity=round(anchor_similarity, 3) if anchor_similarity is not None else None,
            max_previous_similarity=round(max_previous_similarity, 3) if max_previous_similarity is not None else None,
            previous_visit_id=previous_visit_id,
            distance_m=round(distance_m, 1) if distance_m is not None else None,
        )
