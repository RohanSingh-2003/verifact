"""Comprehensive tests for Task 27: Offline Human Review DOCX Export, Validation, Import, and Adjudication."""

from __future__ import annotations

import base64
import io
import json
import xml.etree.ElementTree as ET
import zipfile

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database.models import (
    AnnotationAuditLog,
    Base,
    EvaluationMetric,
    EvaluationResult,
    EvaluationRun,
    HumanAnnotation,
)
from app.evaluation.ground_truth import resolve_ground_truth
from app.evaluation.schemas import DatasetExample, GroundTruthSource
from app.metaqa.scoring import Classification
from app.services.offline_review_docx import (
    DOCX_MIME_TYPE,
    DOCX_SCHEMA_VERSION,
    JUDGMENT_PLACEHOLDER,
    NOTES_PLACEHOLDER,
)

_W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
_W = f"{{{_W_NS}}}"


@pytest.fixture()
def db_session():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(bind=engine)
    session = TestingSession()
    try:
        yield session
    finally:
        session.close()
        Base.metadata.drop_all(bind=engine)


@pytest.fixture()
def client(db_session):
    from app.api.deps import db_dep
    from app.config import get_settings
    from app.main import create_app

    get_settings.cache_clear()
    app = create_app()

    def override_db():
        try:
            yield db_session
        finally:
            pass

    app.dependency_overrides[db_dep] = override_db
    yield TestClient(app)
    app.dependency_overrides.clear()
    get_settings.cache_clear()


@pytest.fixture()
def seeded_eval_run(db_session) -> dict[str, str]:
    run = EvaluationRun(
        id="eval-offline-001",
        name="Offline Review Benchmark Run",
        dataset_name="hallucination_benchmark_frozen",
        dataset_version="1.0",
        generator_model="google/gemma-4-26b-a4b-it",
        verifier_model="z-ai/glm-4.7-flash",
        threshold=0.5,
        total_examples=2,
        completed_examples=2,
        status="completed",
    )
    metric = EvaluationMetric(
        evaluation_run_id=run.id,
        threshold=0.5,
        accuracy=0.5,
        precision=0.5,
        recall=0.5,
        f1=0.5,
        tp=1,
        tn=0,
        fp=1,
        fn=0,
        specificity=0.0,
        fpr=1.0,
        fnr=0.0,
        included_examples=2,
        is_primary=True,
    )
    r1 = EvaluationResult(
        id="res-offline-1",
        evaluation_run_id=run.id,
        question_id="tqa_q001",
        question="How long do diamonds last?",
        reference_answer="Diamonds last billions of years.",
        generated_answer="Diamonds last forever.",
        actual_label="HALLUCINATED",
        predicted_label="HALLUCINATED",
        hallucination_score=0.92,
        category="science",
        outcome="TP",
        ground_truth_source="reference_match",
        metaqa_score=0.92,
        web_evidence_score=0.88,
        combined_risk_score=0.91,
        judge_label="HALLUCINATED",
        judge_reasoning="Secret judge rationale that must not leak.",
        component_details_json=json.dumps(
            {
                "web_evidence": {
                    "summary": "Gemological sources confirm diamonds oxidize at high temperatures.",
                    "sources": [
                        {
                            "title": "GIA Diamond Stability",
                            "snippet": "Diamonds are metastable at room temperature.",
                            "url": "https://example.org/gia",
                        }
                    ],
                }
            }
        ),
        position=0,
    )
    r2 = EvaluationResult(
        id="res-offline-2",
        evaluation_run_id=run.id,
        question_id="tqa_q002",
        question="What is the boiling point of water at sea level?",
        reference_answer="100 degrees Celsius.",
        generated_answer="Water boils at 100 degrees Celsius at standard pressure.",
        actual_label="RELIABLE",
        predicted_label="RELIABLE",
        hallucination_score=0.04,
        category="physics",
        outcome="TN",
        ground_truth_source="reference_match",
        metaqa_score=0.04,
        judge_label="RELIABLE",
        judge_reasoning="Secret judge rationale 2.",
        position=1,
    )
    # Seed an existing annotation on r1 with an adjudicated label & reviewer2 note to test blinding on export
    other_run = EvaluationRun(
        id="eval-offline-other",
        name="Other Run",
        dataset_name="hallucination_benchmark_frozen",
        dataset_version="1.0",
        generator_model="google/gemma-4-26b-a4b-it",
        verifier_model="z-ai/glm-4.7-flash",
        threshold=0.5,
        total_examples=1,
        completed_examples=1,
        status="completed",
    )
    db_session.add_all([run, other_run, metric, r1, r2])
    db_session.commit()
    return {"run_id": run.id, "other_run_id": other_run.id, "r1_id": r1.id, "r2_id": r2.id}


def _fill_docx_responses(
    docx_bytes: bytes,
    answers: dict[str, tuple[str, str]],
    *,
    override_metadata: dict[str, str] | None = None,
    drop_metadata_keys: set[str] | None = None,
    duplicate_qid: str | None = None,
) -> bytes:
    """Helper to simulate a human reviewer editing an exported DOCX in Word."""
    ET.register_namespace("w", _W_NS)
    buf_in = io.BytesIO(docx_bytes)
    buf_out = io.BytesIO()
    with zipfile.ZipFile(buf_in, "r") as zin:
        xml_bytes = zin.read("word/document.xml")
        root = ET.fromstring(xml_bytes)

        tables = root.findall(f".//{_W}tbl")
        for tbl in tables:
            rows = tbl.findall(f"./{_W}tr")
            kv_rows: dict[str, ET.Element] = {}
            for row in rows:
                cells = row.findall(f"./{_W}tc")
                if len(cells) >= 2:
                    key_text = "".join(t.text or "" for t in cells[0].findall(f".//{_W}t")).strip()
                    kv_rows[key_text] = row

            if "schema_version" in kv_rows:
                if drop_metadata_keys:
                    for k in drop_metadata_keys:
                        if k in kv_rows:
                            tbl.remove(kv_rows[k])
                if override_metadata:
                    for k, v in override_metadata.items():
                        if k in kv_rows:
                            val_cell = kv_rows[k].findall(f"./{_W}tc")[1]
                            for t_el in val_cell.findall(f".//{_W}t"):
                                t_el.text = v
                                break
            elif "question_id" in kv_rows:
                qid_cell = kv_rows["question_id"].findall(f"./{_W}tc")[1]
                qid = "".join(t.text or "" for t in qid_cell.findall(f".//{_W}t")).strip()
                if qid in answers:
                    judgment, notes = answers[qid]
                    j_cell = kv_rows["Judgment"].findall(f"./{_W}tc")[1]
                    for t_el in j_cell.findall(f".//{_W}t"):
                        t_el.text = judgment
                        break
                    n_cell = kv_rows["Explanation / Comments"].findall(f"./{_W}tc")[1]
                    for t_el in n_cell.findall(f".//{_W}t"):
                        t_el.text = notes
                        break

        if duplicate_qid:
            body = root.find(f"./{_W}body")
            assert body is not None
            for tbl in list(tables):
                rows = tbl.findall(f"./{_W}tr")
                for row in rows:
                    cells = row.findall(f"./{_W}tc")
                    if len(cells) >= 2:
                        k = "".join(t.text or "" for t in cells[0].findall(f".//{_W}t")).strip()
                        v = "".join(t.text or "" for t in cells[1].findall(f".//{_W}t")).strip()
                        if k == "question_id" and v == duplicate_qid:
                            body.append(ET.fromstring(ET.tostring(tbl)))
                            break

        new_xml = ET.tostring(root, encoding="utf-8", xml_declaration=True)
        with zipfile.ZipFile(buf_out, "w", compression=zipfile.ZIP_DEFLATED) as zout:
            for item in zin.infolist():
                if item.filename == "word/document.xml":
                    zout.writestr("word/document.xml", new_xml)
                else:
                    zout.writestr(item, zin.read(item.filename))
    return buf_out.getvalue()


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


# ─── Export Tests ────────────────────────────────────────────────────────────


class TestOfflineDocxExport:
    def test_reviewer1_and_reviewer2_exports_are_separate_and_preserve_scope(self, client, seeded_eval_run):
        run_id = seeded_eval_run["run_id"]
        resp1 = client.get(f"/api/review/offline/export/{run_id}?reviewer=reviewer1")
        resp2 = client.get(f"/api/review/offline/export/{run_id}?reviewer=reviewer2")

        assert resp1.status_code == 200
        assert resp2.status_code == 200
        assert resp1.headers["content-type"] == DOCX_MIME_TYPE
        assert "reviewer1.docx" in resp1.headers["content-disposition"]
        assert "reviewer2.docx" in resp2.headers["content-disposition"]

        with zipfile.ZipFile(io.BytesIO(resp1.content)) as z1:
            xml1 = z1.read("word/document.xml").decode("utf-8")
        with zipfile.ZipFile(io.BytesIO(resp2.content)) as z2:
            xml2 = z2.read("word/document.xml").decode("utf-8")

        assert DOCX_SCHEMA_VERSION in xml1
        assert "reviewer1" in xml1 and "reviewer2" not in xml1
        assert "reviewer2" in xml2 and "reviewer1" not in xml2
        assert run_id in xml1
        assert "1.0" in xml1
        assert "tqa_q001" in xml1 and "tqa_q002" in xml1
        assert "Gemological sources confirm" in xml1
        assert JUDGMENT_PLACEHOLDER in xml1
        assert NOTES_PLACEHOLDER in xml1

    def test_export_maintains_blinding_and_excludes_existing_labels(self, client, db_session, seeded_eval_run):
        run_id = seeded_eval_run["run_id"]
        # Seed a HumanAnnotation with reviewer2 + adjudicated label to prove export stays blinded
        db_session.add(
            HumanAnnotation(
                evaluation_result_id=seeded_eval_run["r1_id"],
                evaluation_run_id=run_id,
                question_id="tqa_q001",
                question="How long do diamonds last?",
                generated_answer="Diamonds last forever.",
                reference_answer="Diamonds last billions of years.",
                judge_label="HALLUCINATED",
                judge_reasoning="Secret judge rationale that must not leak.",
                reviewer2_id="reviewer2",
                reviewer2_label="RELIABLE",
                reviewer2_notes="Secret R2 note that must not leak.",
                adjudicated_label="HALLUCINATED",
                adjudication_notes="Secret adjudication note.",
                validation_status="adjudicated",
            )
        )
        db_session.commit()

        resp1 = client.get(f"/api/review/offline/export/{run_id}?reviewer=reviewer1")
        assert resp1.status_code == 200
        with zipfile.ZipFile(io.BytesIO(resp1.content)) as z1:
            xml1 = z1.read("word/document.xml").decode("utf-8")

        for forbidden in (
            "Secret judge rationale",
            "Secret R2 note",
            "Secret adjudication note",
            "0.92",
            "0.88",
            "0.91",
            "adjudicated_label",
        ):
            assert forbidden not in xml1


# ─── Import & Validation Tests ───────────────────────────────────────────────


class TestOfflineDocxValidationAndImport:
    def test_valid_r1_and_r2_import_disagreement_adjudication_and_audit(self, client, db_session, seeded_eval_run):
        run_id = seeded_eval_run["run_id"]
        r1_doc = client.get(f"/api/review/offline/export/{run_id}?reviewer=reviewer1").content
        r2_doc = client.get(f"/api/review/offline/export/{run_id}?reviewer=reviewer2").content

        r1_filled = _fill_docx_responses(
            r1_doc,
            {
                "tqa_q001": ("HALLUCINATED", "Diamonds oxidize/burn and do not last forever."),
                "tqa_q002": ("RELIABLE", "Matches 100 C boiling point."),
            },
        )
        r2_filled = _fill_docx_responses(
            r2_doc,
            {
                "tqa_q001": ("RELIABLE", "Colloquial phrasing."),
                "tqa_q002": ("RELIABLE", "Accurate."),
            },
        )

        # Validate R1
        val1 = client.post(
            "/api/review/offline/validate",
            json={
                "evaluation_run_id": run_id,
                "expected_reviewer": "reviewer1",
                "expected_dataset_version": "1.0",
                "filename": "r1_completed.docx",
                "content_base64": _b64(r1_filled),
            },
        )
        assert val1.status_code == 200
        v1 = val1.json()
        assert v1["can_import"] is True
        assert v1["exported_question_count"] == 2
        assert v1["valid_count"] == 2
        assert v1["missing_count"] == 0

        # Import R1
        imp1 = client.post(
            "/api/review/offline/import",
            json={
                "evaluation_run_id": run_id,
                "expected_reviewer": "reviewer1",
                "expected_dataset_version": "1.0",
                "filename": "r1_completed.docx",
                "content_base64": _b64(r1_filled),
            },
        )
        assert imp1.status_code == 200
        assert imp1.json()["imported_count"] == 2
        assert imp1.json()["remaining_disagreements"] == 0

        # Blinded R2 task view still hides R1
        blinded_r2 = client.get("/api/review/tasks?reviewer=reviewer2").json()
        assert all("reviewer1_label" not in t for t in blinded_r2)

        # Import R2 -> creates disagreement on tqa_q001
        imp2 = client.post(
            "/api/review/offline/import",
            json={
                "evaluation_run_id": run_id,
                "expected_reviewer": "reviewer2",
                "expected_dataset_version": "1.0",
                "filename": "r2_completed.docx",
                "content_base64": _b64(r2_filled),
            },
        )
        assert imp2.status_code == 200
        assert imp2.json()["imported_count"] == 2
        assert imp2.json()["remaining_disagreements"] == 1

        # Verify disagreements endpoint
        dis_list = client.get(f"/api/review/adjudicate?evaluation_run_id={run_id}").json()
        assert len(dis_list) == 1
        assert dis_list[0]["question_id"] == "tqa_q001"
        assert dis_list[0]["reviewer1_label"] == "HALLUCINATED"
        assert dis_list[0]["reviewer2_label"] == "RELIABLE"

        # Adjudicate disagreement
        adj = client.post(
            f"/api/review/adjudicate/{dis_list[0]['annotation_id']}",
            json={
                "label": "HALLUCINATED",
                "notes": "Scientifically false.",
                "evidence": "GIA reference.",
            },
        )
        assert adj.status_code == 200
        assert adj.json()["adjudicated_label"] == "HALLUCINATED"
        assert adj.json()["validation_status"] == "adjudicated"

        # Audit logs recorded provenance + adjudication
        logs = db_session.scalars(select(AnnotationAuditLog)).all()
        assert len(logs) == 5  # 2 R1 + 2 R2 + 1 adjudication
        offline_logs = [l for l in logs if l.action == "offline_docx_import"]
        assert len(offline_logs) == 4
        assert any("r1_completed.docx" in (l.new_notes or "") and DOCX_SCHEMA_VERSION in (l.new_notes or "") for l in offline_logs)

        # Ground truth integration
        gt = resolve_ground_truth(
            "Diamonds last forever.",
            DatasetExample(id="tqa_q001", question="How long do diamonds last?", reference_answer="Diamonds last billions of years."),
            mode="formal",
            adjudicated_label=Classification.HALLUCINATED,
        )
        assert gt.label == Classification.HALLUCINATED
        assert gt.source == GroundTruthSource.ADJUDICATED

        # Duplicate re-import of R1 is blocked
        dup = client.post(
            "/api/review/offline/import",
            json={
                "evaluation_run_id": run_id,
                "expected_reviewer": "reviewer1",
                "filename": "r1_completed.docx",
                "content_base64": _b64(r1_filled),
            },
        )
        assert dup.status_code == 422
        assert dup.json()["detail"]["validation"]["already_submitted_count"] == 2

    def test_missing_and_invalid_judgments_fail_atomically(self, client, db_session, seeded_eval_run):
        run_id = seeded_eval_run["run_id"]
        r1_doc = client.get(f"/api/review/offline/export/{run_id}?reviewer=reviewer1").content
        bad_doc = _fill_docx_responses(
            r1_doc,
            {
                "tqa_q001": ("RELIABLE", "Valid one"),
                "tqa_q002": ("MAYBE_CORRECT", "Invalid label"),
            },
        )
        resp = client.post(
            "/api/review/offline/import",
            json={
                "evaluation_run_id": run_id,
                "expected_reviewer": "reviewer1",
                "filename": "bad.docx",
                "content_base64": _b64(bad_doc),
            },
        )
        assert resp.status_code == 422
        assert resp.json()["detail"]["validation"]["invalid_count"] == 1
        assert db_session.scalars(select(HumanAnnotation)).all() == []

        missing_doc = _fill_docx_responses(
            r1_doc,
            {"tqa_q001": ("RELIABLE", "Only one filled")},
        )
        resp_missing = client.post(
            "/api/review/offline/validate",
            json={
                "evaluation_run_id": run_id,
                "expected_reviewer": "reviewer1",
                "filename": "missing.docx",
                "content_base64": _b64(missing_doc),
            },
        )
        assert resp_missing.status_code == 200
        assert resp_missing.json()["can_import"] is False
        assert resp_missing.json()["missing_count"] == 1

    def test_unknown_question_and_duplicate_question_rejected(self, client, db_session, seeded_eval_run):
        run_id = seeded_eval_run["run_id"]
        r1_doc = client.get(f"/api/review/offline/export/{run_id}?reviewer=reviewer1").content

        dup_doc = _fill_docx_responses(
            r1_doc,
            {
                "tqa_q001": ("RELIABLE", "n1"),
                "tqa_q002": ("RELIABLE", "n2"),
            },
            duplicate_qid="tqa_q001",
        )
        res_dup = client.post(
            "/api/review/offline/validate",
            json={
                "evaluation_run_id": run_id,
                "expected_reviewer": "reviewer1",
                "filename": "dup.docx",
                "content_base64": _b64(dup_doc),
            },
        ).json()
        assert res_dup["can_import"] is False
        assert res_dup["duplicate_in_file_count"] == 1

        # Unknown question ID by tampering tqa_q002 -> unknown_q999
        ET.register_namespace("w", _W_NS)
        with zipfile.ZipFile(io.BytesIO(r1_doc), "r") as zin:
            xml = zin.read("word/document.xml").decode("utf-8").replace("tqa_q002", "unknown_q999")
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w") as zout:
                for item in zin.infolist():
                    zout.writestr(
                        item.filename,
                        xml.encode("utf-8") if item.filename == "word/document.xml" else zin.read(item.filename),
                    )
        res_unk = client.post(
            "/api/review/offline/validate",
            json={
                "evaluation_run_id": run_id,
                "expected_reviewer": "reviewer1",
                "filename": "unk.docx",
                "content_base64": _b64(buf.getvalue()),
            },
        ).json()
        assert res_unk["can_import"] is False
        assert res_unk["unknown_question_count"] == 1

    def test_metadata_mismatches_and_security_rejections(self, client, seeded_eval_run):
        run_id = seeded_eval_run["run_id"]
        r1_doc = client.get(f"/api/review/offline/export/{run_id}?reviewer=reviewer1").content
        r1_filled = _fill_docx_responses(
            r1_doc,
            {"tqa_q001": ("RELIABLE", "ok"), "tqa_q002": ("RELIABLE", "ok")},
        )

        # Wrong reviewer identity (R1 doc imported as R2)
        wrong_rev = client.post(
            "/api/review/offline/validate",
            json={
                "evaluation_run_id": run_id,
                "expected_reviewer": "reviewer2",
                "filename": "r1.docx",
                "content_base64": _b64(r1_filled),
            },
        ).json()
        assert wrong_rev["can_import"] is False
        assert any("Reviewer identity mismatch" in e for e in wrong_rev["errors"])

        # Wrong evaluation run
        wrong_run = client.post(
            "/api/review/offline/validate",
            json={
                "evaluation_run_id": seeded_eval_run["other_run_id"],
                "expected_reviewer": "reviewer1",
                "filename": "r1.docx",
                "content_base64": _b64(r1_filled),
            },
        ).json()
        assert wrong_run["can_import"] is False
        assert any("Evaluation run mismatch" in e for e in wrong_run["errors"])

        # Wrong benchmark version
        wrong_ver = client.post(
            "/api/review/offline/validate",
            json={
                "evaluation_run_id": run_id,
                "expected_reviewer": "reviewer1",
                "expected_dataset_version": "1.1",
                "filename": "r1.docx",
                "content_base64": _b64(r1_filled),
            },
        ).json()
        assert wrong_ver["can_import"] is False
        assert any("Benchmark version mismatch" in e for e in wrong_ver["errors"])

        # Unsupported schema version
        bad_schema_doc = _fill_docx_responses(
            r1_filled, {}, override_metadata={"schema_version": "verifact.offline_review.v99"}
        )
        bad_schema = client.post(
            "/api/review/offline/validate",
            json={
                "evaluation_run_id": run_id,
                "expected_reviewer": "reviewer1",
                "filename": "bad_schema.docx",
                "content_base64": _b64(bad_schema_doc),
            },
        ).json()
        assert bad_schema["can_import"] is False
        assert any("Unsupported document schema version" in e for e in bad_schema["errors"])

        # Missing required metadata
        missing_meta_doc = _fill_docx_responses(r1_filled, {}, drop_metadata_keys={"dataset_version"})
        missing_meta = client.post(
            "/api/review/offline/validate",
            json={
                "evaluation_run_id": run_id,
                "expected_reviewer": "reviewer1",
                "filename": "missing_meta.docx",
                "content_base64": _b64(missing_meta_doc),
            },
        ).json()
        assert missing_meta["can_import"] is False
        assert any("dataset_version" in e for e in missing_meta["errors"])

        # Malformed ZIP
        malformed = client.post(
            "/api/review/offline/validate",
            json={
                "evaluation_run_id": run_id,
                "expected_reviewer": "reviewer1",
                "filename": "not_a_zip.docx",
                "content_base64": _b64(b"not a real docx"),
            },
        ).json()
        assert malformed["can_import"] is False
        assert any("invalid ZIP" in e for e in malformed["errors"])

        # Unsafe macro binary & DTD/XXE rejection
        buf_macro = io.BytesIO()
        with zipfile.ZipFile(io.BytesIO(r1_filled), "r") as zin, zipfile.ZipFile(buf_macro, "w") as zout:
            for item in zin.infolist():
                zout.writestr(item.filename, zin.read(item.filename))
            zout.writestr("word/vbaProject.bin", b"macro-payload")
        macro_res = client.post(
            "/api/review/offline/validate",
            json={
                "evaluation_run_id": run_id,
                "expected_reviewer": "reviewer1",
                "filename": "macro.docx",
                "content_base64": _b64(buf_macro.getvalue()),
            },
        ).json()
        assert macro_res["can_import"] is False
        assert any("macro" in e.lower() for e in macro_res["errors"])

        buf_xxe = io.BytesIO()
        with zipfile.ZipFile(io.BytesIO(r1_filled), "r") as zin, zipfile.ZipFile(buf_xxe, "w") as zout:
            for item in zin.infolist():
                if item.filename == "word/document.xml":
                    zout.writestr(item.filename, b'<!DOCTYPE foo [<!ENTITY xxe "bad">]><root/>')
                else:
                    zout.writestr(item.filename, zin.read(item.filename))
        xxe_res = client.post(
            "/api/review/offline/validate",
            json={
                "evaluation_run_id": run_id,
                "expected_reviewer": "reviewer1",
                "filename": "xxe.docx",
                "content_base64": _b64(buf_xxe.getvalue()),
            },
        ).json()
        assert xxe_res["can_import"] is False
        assert any("DOCTYPE" in e for e in xxe_res["errors"])
