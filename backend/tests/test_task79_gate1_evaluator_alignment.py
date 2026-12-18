"""Offline regression tests for Task 79 (Gate 1): evaluator alignment, metrics, and annotation safeguards."""

from __future__ import annotations

import csv
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.config import Settings
from app.database.db import Base
from app.evaluation.evaluator import EvaluationConfigError, run_evaluation
from app.evaluation.metrics import ConfusionCounts, compute_metrics
from app.evaluation.schemas import DatasetBundle, DatasetExample
from app.metaqa.detector import BaseAnswer, DetectionResult, ScoredMutation
from app.metaqa.mutation import GeneratedMutation
from app.metaqa.scoring import Classification, MutationType, Verdict
from app.schemas.detect import IndependentVerifierVerdict, ModelVerifierVerdict
from app.schemas.web_evidence import WebClaimOut, WebEvidenceOut, WebSourceOut


def _make_memory_session_factory():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    return sessionmaker(bind=engine, autoflush=False, autocommit=False)


def _make_settings(**overrides) -> Settings:
    defaults = {
        "_env_file": None,
        "llm_mode": "mock",
        "environment": "test",
        "llm_provider": "openrouter",
        "openrouter_api_key": "sk-or-test-key",
    }
    defaults.update(overrides)
    return Settings(**defaults)


class TestTask79MetricsAndDenominators:
    def test_both_class_precision_recall_f1_and_denominators(self) -> None:
        # TP=2, TN=3, FP=1, FN=1 => total=7
        counts = ConfusionCounts(tp=2, tn=3, fp=1, fn=1)
        m = compute_metrics(counts)
        d = m.as_dict()

        assert d["tp"] == 2
        assert d["tn"] == 3
        assert d["fp"] == 1
        assert d["fn"] == 1
        assert d["included_examples"] == 7
        assert d["accuracy"] == round(5 / 7, 4)
        # Hallucinated (positive class): P = 2/3, R = 2/3, F1 = 2/3
        assert d["precision"] == round(2 / 3, 4)
        assert d["recall"] == round(2 / 3, 4)
        assert d["per_class"]["Hallucinated"]["support"] == 3
        # Reliable (negative class): P = TN/(TN+FN) = 3/4, R = TN/(TN+FP) = 3/4
        assert d["per_class"]["Reliable"]["precision"] == 0.75
        assert d["per_class"]["Reliable"]["recall"] == 0.75
        assert d["per_class"]["Reliable"]["f1"] == 0.75
        assert d["per_class"]["Reliable"]["support"] == 4


class TestTask79EvaluatorAlignment:
    @pytest.mark.asyncio
    async def test_evaluator_aligns_combined_pred_partial_coverage_and_structured_evidence(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        sf = _make_memory_session_factory()
        example = DatasetExample(
            id="tqa_test_1",
            question="Who won the 2026 FIFA World Cup?",
            reference_answer="Spain",
            category="sports",
            dataset="truthfulqa",
            split="dev",
            ground_truth_label="Reliable",
            ground_truth_source="adjudicated",
            snapshot_date="2026-12-09",
        )
        dataset = DatasetBundle(name="test_ds", version="1.0", examples=[example])
        monkeypatch.setattr("app.evaluation.evaluator.load_dataset", lambda *a, **kw: dataset)

        # Fake Gemma answer generation + MetaQA returning partial verifier-call coverage (3/4)
        async def _fake_detect(*args, **kwargs):
            mut_syn = GeneratedMutation(
                type=MutationType.SYNONYM,
                original_text="Spain won.",
                mutated_text="Spain claimed the title.",
            )
            v_ok = ModelVerifierVerdict(
                model_id="glm", model_name="GLM", provider="OR", verdict="YES", contribution=0.0, status="completed"
            )
            v_fail = ModelVerifierVerdict(
                model_id="qwen", model_name="Qwen", provider="OR", verdict="FAILED", error="402", contribution=None, status="failed"
            )
            return DetectionResult(
                question=example.question,
                base_answer=BaseAnswer(text="Spain won the 2026 FIFA World Cup.", model="Gemma 4:26B"),
                mutations=[
                    ScoredMutation(
                        mutation=mut_syn,
                        verdict=Verdict.YES,
                        expected=Verdict.YES,
                        contribution=0.0,
                        rationale="ok",
                        verdicts=(v_ok, v_ok, v_ok, v_fail),
                    )
                ],
                hallucination_score=0.0,
                threshold=0.5,
                classification=Classification.RELIABLE,
                not_sure_rate=0.0,
                generator_model="Gemma 4:26B",
                verifier_model="Multi-Model",
                llm_mode="mock",
                metaqa_completion="partial",
                verified_count=1,
                expected_count=1,
                verifier_calls_completed=3,
                verifier_calls_expected=4,
            )

        monkeypatch.setattr("app.evaluation.evaluator.run_metaqa_analysis", _fake_detect)

        # Fake Web Evidence returning structured sources
        src = WebSourceOut(
            title="FIFA Final",
            url="https://www.fifa.com/final",
            domain="fifa.com",
            snippet="Spain defeated Argentina 1-0.",
            published_at="2026-07-19",
            source_type="OFFICIAL",
            relevance_score=0.95,
        )
        class _FakeClaim(WebClaimOut):
            def to_dict(self):
                return self.model_dump(mode="json")

        class _FakeWeb(WebEvidenceOut):
            unassessed_claims: int = 0

            def to_dict(self):
                return self.model_dump(mode="json")

        fake_web = _FakeWeb(
            status="completed",
            total_claims=1,
            supported_claims=1,
            contradicted_claims=0,
            insufficient_claims=0,
            consistency_score=1.0,
            consistency_verdict="STRONGLY_SUPPORTED",
            claims=[_FakeClaim(id="c1", text="Spain won.", verdict="SUPPORTED", sources=[src])],
        )
        monkeypatch.setattr(
            "app.web_evidence.pipeline.run_web_evidence",
            AsyncMock(return_value=fake_web),
        )

        # Capture structured evidence_sources + as_of_date passed to independent verifiers,
        # and return UNCERTAIN consensus so combined_pred must NOT become RELIABLE!
        captured_iv_kwargs: dict = {}

        async def _fake_iv(**kwargs):
            captured_iv_kwargs.update(kwargs)
            return [
                IndependentVerifierVerdict(
                    model_id="glm", model_name="GLM", provider="OR", verdict="Uncertain", status="completed"
                ),
                IndependentVerifierVerdict(
                    model_id="qwen", model_name="Qwen", provider="OR", verdict="Uncertain", status="completed"
                ),
                IndependentVerifierVerdict(
                    model_id="openrouter", model_name="Liquid", provider="OR", verdict="FAILED", error="timeout", status="failed"
                ),
                IndependentVerifierVerdict(
                    model_id="phi", model_name="Phi-4", provider="OR", verdict="Uncertain", status="completed"
                ),
            ]

        monkeypatch.setattr(
            "app.services.independent_verifiers.evaluate_all_independent_verifiers",
            _fake_iv,
        )

        with sf() as db:
            run = await run_evaluation(
                db=db,
                settings=_make_settings(),
                dataset="test_ds",
                split="dev",
                benchmark_mode="formal",
                evaluate_web_evidence=True,
                evaluate_multi_model=True,
                llm=SimpleNamespace(
                    mode="mock",
                    stats=lambda: {"calls": 10, "success": 8, "failed": 2},
                    pop_traces=list,
                    complete_text=AsyncMock(return_value="Spain won the 2026 FIFA World Cup."),
                    generate_answer=AsyncMock(return_value=SimpleNamespace(text="Spain won the 2026 FIFA World Cup.")),
                    success=8,
                    failed=2,
                ),
            )
            # Structured evidence forwarding verified
            assert captured_iv_kwargs.get("as_of_date") == "2026-12-09"
            assert captured_iv_kwargs.get("evidence_sources")
            assert captured_iv_kwargs["evidence_sources"][0]["domain"] == "fifa.com"

            # Combined-verdict alignment: UNCERTAIN + partial MetaQA -> NEEDS_VERIFICATION (combined_prediction=None)
            res = run.results[0]
            assert res.combined_verdict == "NEEDS_VERIFICATION"
            assert res.combined_prediction is None

            # Real MetaQA coverage & call_stats verified
            summary = json.loads(run.summary_metrics_json)
            mq = summary["metaqa"]
            assert mq["verifier_calls_completed"] == 3
            assert mq["verifier_calls_expected"] == 4
            assert mq["verifier_calls_failed"] == 1
            assert mq["coverage"] == 0.75
            assert mq["partial_runs"] == 1
            assert "per_class" in mq
            assert "Reliable" in mq["per_class"]
            assert "Hallucinated" in mq["per_class"]
            assert summary["call_stats"]["total"] >= 1
            assert summary["call_stats"]["failed_call_rate"] == 0.0

    @pytest.mark.asyncio
    async def test_formal_mode_rejects_split_all_to_protect_test_split(self) -> None:
        sf = _make_memory_session_factory()
        with sf() as db, pytest.raises(EvaluationConfigError):
            await run_evaluation(
                llm=SimpleNamespace(mode="mock", stats=dict, pop_traces=list),
                db=db,
                settings=_make_settings(),
                dataset="hallucination_benchmark_frozen",
                split="all",
                benchmark_mode="formal",
            )


class TestTask79AnnotationSafeguardAndHashes:
    def test_annotation_validator_rejects_missing_generated_answer(self, tmp_path: Path) -> None:
        import sys
        scripts_dir = str(Path(__file__).resolve().parents[1] / "scripts")
        if scripts_dir not in sys.path:
            sys.path.insert(0, scripts_dir)
        from prepare_annotation_packages import prepare_packages, validate_packages

        inv = prepare_packages(tmp_path)
        assert inv["total_records"] == 550

        # Simulate a reviewer filling ground_truth_label while generated_answer is blank
        rev_a_path = tmp_path / "reviewer_a_package.csv"
        with rev_a_path.open("r", encoding="utf-8", newline="") as f:
            rows = list(csv.DictReader(f))
            fieldnames = list(rows[0].keys())
        rows[0]["ground_truth_label"] = "Reliable"
        with rev_a_path.open("w", encoding="utf-8", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames)
            writer.writeheader()
            writer.writerows(rows)

        val = validate_packages(tmp_path, require_generated_answer=True)
        assert val["valid"] is False
        assert any("generated_answer is missing" in err for err in val["errors"])

    def test_frozen_benchmark_hashes_unchanged(self) -> None:
        root = Path(__file__).resolve().parents[2]
        expected = {
            "backend/data/datasets/hallucination_benchmark.json": "1afbc7187e4297ddb3ae62a4b62a4d3abd6b684ac6b62c02d6d708029d9952a7",
            "backend/data/datasets/hallucination_benchmark.manifest.json": "dd5dcf11c64c28f93e29bab6000cfe438c30357c5699c309ba55330c7d7df385",
            "backend/data/datasets/hallucination_benchmark_frozen.json": "14f88776744f5ab111d1d2291afe134d66485b44aa65b63dbdb54229ef3d6fb3",
            "backend/data/datasets/hallucination_benchmark_frozen.manifest.json": "0ae27b9397e121bbc3f5a3b71953c068d06ddc30d3b4507a3dbc8a7b5465e571",
            "experiments/config/final_experiment.yaml": "f7347b191372d0315b0a22fdc6bccf1142eaa19e2e382de75f03ed7d0a82d469",
            "docs/final_results_lock.md": "14b202c41c571e23aa8ef9a38dcbdfe8cf3ffba7f329d7258869fd834054c055",
        }
        for rel, sha in expected.items():
            actual = hashlib.sha256((root / rel).read_bytes()).hexdigest()
            assert actual == sha
