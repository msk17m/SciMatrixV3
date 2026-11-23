"""Isolated pytest configuration, temporary database/storage setup, and deterministic AI test provider."""

import os
from pathlib import Path
import shutil
import sys
import tempfile
from typing import Any, Dict, List, Optional, Tuple

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

# Configure isolated test environment BEFORE importing backend modules
_TEST_TMP_ROOT = Path(tempfile.mkdtemp(prefix="scimatrix_pytest_"))
os.environ["APP_ENV"] = "test"
os.environ["DATA_DIR"] = str(_TEST_TMP_ROOT)
os.environ["DATABASE_URL"] = f"sqlite:///{(_TEST_TMP_ROOT / 'test_saas.db').as_posix()}"
os.environ["JWT_SECRET_KEY"] = "pytest-strong-secret-key-minimum-32-bytes-long-2026"
os.environ["RAZORPAY_KEY_ID"] = "rzp_test_unit_key"
os.environ["RAZORPAY_KEY_SECRET"] = "rzp_test_unit_secret_hmac_key"
os.environ["RAZORPAY_WEBHOOK_SECRET"] = "rzp_test_webhook_secret_hmac_key"
os.environ["PAYU_ENV"] = "test"
os.environ["PAYU_MERCHANT_KEY"] = "test_payu_key"
os.environ["PAYU_MERCHANT_SALT"] = "test_payu_salt_v1_secret"
os.environ["PAYU_WEBHOOK_SECRET"] = "test_payu_webhook_salt"
os.environ["ADMIN_BOOTSTRAP_EMAIL"] = "owner@scimatrix.in"

import pymupdf  # noqa: E402
import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from backend.database import init_db  # noqa: E402
from backend.main import app  # noqa: E402
from backend.models import (  # noqa: E402
    CrossSynthesis,
    DevilAdvocateCritique,
    HypothesisOutput,
    PaperMatrix,
)
from backend.security import rate_limiter  # noqa: E402
from backend.services.gemini_service import (  # noqa: E402
    AIProviderError,
    AIUsageMetrics,
    BaseAIProvider,
    set_ai_provider,
)
from backend.services.payu_service import (  # noqa: E402
    PayUGatewayClient,
    format_amount_inr,
    set_payu_client,
)
from backend.services.quote_verifier import verify_and_filter_matrix, verify_grounded_claim  # noqa: E402


class DeterministicTestPayUClient(PayUGatewayClient):
    """Deterministic in-memory PayU S2S gateway simulator for automated tests."""

    def __init__(self) -> None:
        super().__init__(
            merchant_key="test_payu_key",
            merchant_salt="test_payu_salt_v1_secret",
            postservice_url="https://test.payu.in/merchant/postservice.php?form=2",
        )
        self.transactions: Dict[str, Dict[str, Any]] = {}
        self.mandates: Dict[str, str] = {}
        self.pre_debit_calls: List[Dict[str, Any]] = []
        self.recurring_debit_calls: List[Dict[str, Any]] = []
        self.revoke_calls: List[str] = []
        self.next_recurring_status: str = "success"
        self.next_recurring_failure_reason: Optional[str] = None
        self.default_verify_status: str = "success"
        self.default_verify_amount_paise: int = 29900
        self.default_mandate_status: str = "active"

    def seed_transaction(
        self,
        txnid: str,
        *,
        status: str = "success",
        mihpayid: str = "403993715527319001",
        amount_paise: int = 29900,
        mode: str = "UPI",
        bank_ref_num: str = "412345678901",
        upi_va: str = "scholar@okaxis",
        error_message: Optional[str] = None,
        mandate_status: str = "active",
    ) -> None:
        self.transactions[txnid] = {
            "verified": True,
            "status": status,
            "txnid": txnid,
            "mihpayid": mihpayid,
            "amount_paise": amount_paise,
            "mode": mode,
            "bank_ref_num": bank_ref_num,
            "upi_va": upi_va,
            "error_message": error_message,
            "raw": {
                "status": 1,
                "transaction_details": {
                    txnid: {
                        "txnid": txnid,
                        "mihpayid": mihpayid,
                        "amt": format_amount_inr(amount_paise),
                        "status": status,
                        "mode": mode,
                        "bank_ref_num": bank_ref_num,
                        "field3": upi_va,
                        "error_Message": error_message or "No Error",
                    }
                },
            },
        }
        if mihpayid:
            self.mandates[mihpayid] = mandate_status

    async def verify_payment(self, txnid: str) -> Dict[str, Any]:
        if txnid in self.transactions:
            return dict(self.transactions[txnid])
        mihpayid = f"payu_{txnid[-10:]}"
        return {
            "verified": True,
            "status": self.default_verify_status,
            "txnid": txnid,
            "mihpayid": mihpayid,
            "amount_paise": self.default_verify_amount_paise,
            "mode": "UPI",
            "bank_ref_num": "499887766554",
            "upi_va": "researcher@okicici",
            "error_message": None if self.default_verify_status == "success" else "Transaction declined by bank",
            "raw": {"status": 1, "txnid": txnid, "mihpayid": mihpayid},
        }

    async def check_mandate_status(self, auth_payu_id: str, request_id: Optional[str] = None) -> Dict[str, Any]:
        m_status = self.mandates.get(str(auth_payu_id), self.default_mandate_status)
        return {
            "mandate_status": m_status,
            "authpayuid": str(auth_payu_id),
            "request_id": request_id or "chk_test_001",
            "raw": {"status": 1, "mandate_status": m_status, "authpayuid": str(auth_payu_id)},
        }

    async def send_pre_debit_notification(
        self,
        *,
        auth_payu_id: str,
        request_id: str,
        amount_paise: int,
        debit_date,
        invoice_display_number: str,
    ) -> Dict[str, Any]:
        call = {
            "auth_payu_id": auth_payu_id,
            "request_id": request_id,
            "amount_paise": amount_paise,
            "debit_date": debit_date.isoformat(),
            "invoice_display_number": invoice_display_number,
        }
        self.pre_debit_calls.append(call)
        return {
            "ok": True,
            "request_id": request_id,
            "message": "Pre-debit notification queued successfully",
            "raw": {"status": 1, "requestId": request_id},
        }

    async def execute_recurring_debit(
        self,
        *,
        auth_payu_id: str,
        txnid: str,
        amount_paise: int,
        invoice_display_number: str,
        phone: str,
        email: str,
    ) -> Dict[str, Any]:
        call = {
            "auth_payu_id": auth_payu_id,
            "txnid": txnid,
            "amount_paise": amount_paise,
            "invoice_display_number": invoice_display_number,
            "phone": phone,
            "email": email,
        }
        self.recurring_debit_calls.append(call)
        mihpayid = f"rec_mih_{txnid[-10:]}"
        status_out = self.next_recurring_status
        reason = self.next_recurring_failure_reason or (
            None if status_out == "success" else "Insufficient funds in customer UPI account"
        )
        return {
            "status": status_out,
            "txnid": txnid,
            "mihpayid": mihpayid if status_out != "failed" else None,
            "bank_ref_num": "411223344556" if status_out == "success" else None,
            "failure_reason": reason,
            "raw": {"status": 1 if status_out == "success" else 0, "txnid": txnid, "mihpayid": mihpayid},
        }

    async def revoke_upi_mandate(self, auth_payu_id: str, request_id: Optional[str] = None) -> Dict[str, Any]:
        self.revoke_calls.append(str(auth_payu_id))
        self.mandates[str(auth_payu_id)] = "revoked"
        return {
            "ok": True,
            "request_id": request_id or "rev_test_001",
            "message": "UPI AutoPay mandate revoked at PayU",
            "raw": {"status": 1, "mandate_status": "revoked"},
        }


class DeterministicTestAIProvider(BaseAIProvider):
    """Test-only AI provider validating real Pydantic schemas and Lock 4 quote verification."""

    def __init__(self, fail_all: bool = False) -> None:
        self.fail_all = fail_all

    def is_configured(self) -> bool:
        return True

    async def extract_matrix(
        self,
        pdf_path: Path,
        filename: str,
        page_texts: Dict[str, str],
        topic: str,
        mode: str = "full",
    ) -> Tuple[Dict[str, Any], AIUsageMetrics]:
        if self.fail_all or "fail_extract" in filename.lower():
            raise AIProviderError(f"Simulated upstream AI failure for {filename}")
        if pdf_path is not None and not pdf_path.is_file():
            raise FileNotFoundError(f"Missing PDF at {pdf_path}")
        if pdf_path is None and not page_texts:
            raise FileNotFoundError(f"Missing PDF and page_texts for {filename}")

        raw_matrix = PaperMatrix(
            is_academic_paper=True,
            paper_title=f"Study on {filename.replace('.pdf', '')}",
            authors=["A. Sharma", "R. Patel", "K. Iyer"],
            venue="Journal of Machine Learning Research",
            doi="10.5555/jmlr.2025.001",
            publication_year=2025,
            study_type="Empirical",
            research_question={
                "value": "Investigates robust multi-modal representation learning under severe domain shift.",
                "source_page": 1,
                "verbatim_quote": "In this study, we investigate the problem of robust multi-modal representation learning under severe domain shift.",
            },
            core_method_or_approach={
                "value": "Variational graph information bottleneck grounded in Bayesian diffusion theory.",
                "source_page": 2,
                "verbatim_quote": "We propose a novel variational graph information bottleneck algorithm grounded in Bayesian diffusion theory.",
            },
            theoretical_framework="Bayesian diffusion & variational information bottleneck",
            visual_architecture_summary="Dual-stream encoder-decoder pipeline with cross-attention gating (Figure 1).",
            dataset_or_domain="MIMIC-IV benchmark dataset (N = 14,500 patient records)",
            evaluation_metrics="F1-score, AUC-ROC, inference latency",
            baselines_compared="ResNet-50 and GraphSAGE",
            key_results_or_findings={
                "value": "Achieves 94.2% F1-score and 0.961 AUC-ROC (p < 0.001).",
                "source_page": 3,
                "verbatim_quote": "our model achieves 94.2% F1-score and 0.961 AUC-ROC, outperforming all prior state-of-the-art baselines (p < 0.001).",
            },
            key_graph_trends="Inference latency scales linearly and Pareto efficiency holds up to batch size 64 (Figure 2).",
            main_claimed_contribution={
                "value": "First zero-leakage spectral regularizer for clinical time-series.",
                "source_page": 3,
                "verbatim_quote": "Our main contribution is the first zero-leakage spectral regularizer for clinical time-series.",
            },
            key_assumptions="Node neighborhoods satisfy local Markov independence under bounded noise.",
            negative_results_or_failures="Model degrades when more than 60% of sensor channels are missing.",
            stated_limitations={
                "value": "Reliance on synchronized timestamp annotations during pre-training.",
                "source_page": 4,
                "verbatim_quote": "A primary limitation of our approach is its reliance on synchronized timestamp annotations during pre-training.",
            },
            methodological_rigor_score={
                "risk_level": "Low",
                "rationale": "Large clinical benchmark (N=14,500) with explicit baseline comparisons and p-values.",
            },
            author_future_work="Extend framework to asynchronous federated learning across hospitals.",
            artifact_urls="https://github.com/example-lab/clinical-gnn",
            relation_to_topic=f"Directly informs {topic} via clinical graph regularization.",
        ).model_dump()

        verified = verify_and_filter_matrix(raw_matrix, page_texts, mode=mode)
        metrics = AIUsageMetrics(
            model_name="test-flash-lite",
            stage="extract_matrix",
            input_tokens=1800,
            output_tokens=620,
            estimated_cost_usd=0.00043,
            latency_ms=42,
        )
        return verified, metrics

    async def refresh_relation_to_topic(
        self,
        cached_matrix: Dict[str, Any],  # noqa: ARG002
        topic: str,
    ) -> Tuple[Optional[str], AIUsageMetrics]:
        if self.fail_all:
            raise AIProviderError("Simulated upstream failure")
        return (
            f"Re-aligned to new topic: {topic}",
            AIUsageMetrics("test-flash-lite", "refresh_topic", 300, 60, 0.00005, 12),
        )

    async def synthesize(
        self,
        matrices: List[Dict[str, Any]],
        topic: str,
    ) -> Tuple[Dict[str, Any], AIUsageMetrics]:
        if self.fail_all:
            raise AIProviderError("Simulated synthesis failure")
        titles = [m.get("paper_title") or f"Paper {i+1}" for i, m in enumerate(matrices)]
        syn = CrossSynthesis(
            clusters=[
                {
                    "cluster_name": "Variational Clinical Graph Architectures",
                    "shared_theme": f"Domain-shift resilience for {topic}",
                    "paper_titles": titles,
                    "description": "Both manuscripts employ spectral or variational graph bottlenecks on ICU EHR streams.",
                }
            ],
            disagreements=[
                {
                    "dimension": "Timestamp Synchronization Requirement",
                    "paper_a": titles[0],
                    "paper_b": titles[-1],
                    "conflict_description": "Papers differ on sensitivity to asynchronous missing sensor channels (>60% dropout).",
                }
            ],
            gaps=[
                {
                    "gap_title": "Asynchronous Federated Clinical Graph Pre-Training",
                    "gap_description": "No study resolves unsynchronized multi-hospital sensor dropout without centralized pre-training.",
                    "supporting_evidence": f"Triangulated from stated limitations and future work in {', '.join(titles)}.",
                    "direction_for_hypothesis": "Design an asynchronous federated spectral regularizer tolerant to >60% sensor missingness.",
                }
            ],
        ).model_dump()
        return syn, AIUsageMetrics("test-flash", "synthesize", 2400, 700, 0.00247, 55)

    async def hypothesize(
        self,
        matrices: List[Dict[str, Any]],  # noqa: ARG002
        synthesis: Dict[str, Any],  # noqa: ARG002
        topic: str,
    ) -> Tuple[Dict[str, Any], AIUsageMetrics]:
        if self.fail_all:
            raise AIProviderError("Simulated hypothesis failure")
        hyp = HypothesisOutput(
            tentative_hypothesis=(
                f"For {topic}, an asynchronous time-encoding spectral graph bottleneck will preserve >=92% F1-score "
                "under 65% missing clinical sensor channels without centralized timestamp alignment."
            ),
            rationale="Bridges the synchronized pre-training limitation and sensor-dropout degradation identified across the matrix.",
            research_objectives=[
                "Objective 1: Formulate a continuous-time positional kernel removing synchronized timestamp assumptions.",
                "Objective 2: Benchmark on MIMIC-IV and eICU under synthetic 20%–80% channel dropout.",
                "Objective 3: Validate federated convergence across 5 simulated hospital nodes.",
            ],
        ).model_dump()
        return hyp, AIUsageMetrics("test-flash", "hypothesize", 1900, 520, 0.00187, 48)

    async def stress_test(
        self,
        matrices: List[Dict[str, Any]],  # noqa: ARG002
        synthesis: Dict[str, Any],  # noqa: ARG002
        hypothesis: Dict[str, Any],  # noqa: ARG002
        topic: str,  # noqa: ARG002
    ) -> Tuple[Dict[str, Any], AIUsageMetrics]:
        if self.fail_all:
            raise AIProviderError("Simulated stress-test failure")
        critique = DevilAdvocateCritique(
            overall_peer_review_verdict="Promising clinical novelty, but vulnerable to non-random missingness (MNAR) confounding.",
            confounding_pitfalls=[
                {
                    "title": "Informative Missingness (MNAR) Bias",
                    "severity": "High",
                    "critique": "ICU sensors are detached selectively in stable patients, confounding missingness with acuity.",
                    "mitigation_strategy": "Stratify evaluation across MAR and clinician-driven MNAR missingness regimes.",
                },
                {
                    "title": "Federated Communication Overhead",
                    "severity": "Moderate",
                    "critique": "Spectral graph updates can incur quadratic gradient exchange costs.",
                    "mitigation_strategy": "Constrain spectral rank to k <= 16 and report wall-clock bandwidth.",
                },
                {
                    "title": "Cross-Hospital Coding Drift",
                    "severity": "Moderate",
                    "critique": "ICD/LOINC harmonization differences across hospitals may mask algorithmic gains.",
                    "mitigation_strategy": "Evaluate zero-shot transfer on an unseen external hospital cohort.",
                },
            ],
            falsification_test="If F1 drops below GraphSAGE under MNAR 65% sensor dropout on eICU, the hypothesis is falsified.",
        ).model_dump()
        return critique, AIUsageMetrics("test-flash", "stress_test", 2100, 610, 0.00215, 50)

    async def expand_search_query(self, query: str) -> Tuple[Dict[str, Any], AIUsageMetrics]:
        if self.fail_all:
            raise AIProviderError("Simulated query expansion failure")
        clean_q = query.strip()
        return {
            "keyword_queries": [clean_q, f"{clean_q} benchmark", f"{clean_q} review"],
            "semantic_query": clean_q,
            "screening_criteria": ["Peer-reviewed or arXiv study", "Empirical evaluation reported"],
        }, AIUsageMetrics("test-flash-lite", "search_expand", 180, 75, 0.00005, 10)

    async def extract_custom_column_batch(
        self,
        query: str,
        paper_snippets: List[Dict[str, Any]],
        paper_page_texts: Dict[int, Dict[str, str]],
    ) -> Tuple[Dict[str, Any], AIUsageMetrics]:
        if self.fail_all:
            raise AIProviderError("Simulated custom column extraction failure")
        q_lower = query.lower()
        rows: List[Dict[str, Any]] = []
        reported_count = 0
        for item in paper_snippets:
            pid = int(item["paper_id"])
            snippets = item.get("snippets") or []
            if "unreported" in q_lower or "quantum mars" in q_lower or not snippets:
                rows.append(
                    {
                        "paper_id": pid,
                        "paper_title": item.get("paper_title"),
                        "publication_year": item.get("publication_year"),
                        "extracted_value": None,
                        "units_or_context": None,
                        "source_page": None,
                        "verbatim_quote": None,
                        "verified": False,
                        "verification_status": None,
                    }
                )
                continue
            top_snip = snippets[0]
            page_num = int(top_snip.get("page") or 1)
            raw_text = str(top_snip.get("text") or "").strip()
            sentences = [s.strip() for s in raw_text.replace("\n", " ").split(".") if len(s.strip()) >= 15]
            quote = (sentences[0] + ".") if sentences else raw_text[:180]
            val = quote[:120]
            if "learning rate" in q_lower and "1e-4" in raw_text:
                val = "1e-4 to 5e-3 (sensitivity reported)"
            elif "f1" in q_lower or "auc" in q_lower:
                val = "94.2% F1-score, 0.961 AUC-ROC"
            elif "batch size" in q_lower:
                val = "Up to batch size 64"
            v_claim = verify_grounded_claim(
                {"value": val, "source_page": page_num, "verbatim_quote": quote},
                paper_page_texts.get(pid, {}),
            )
            if v_claim:
                reported_count += 1
            rows.append(
                {
                    "paper_id": pid,
                    "paper_title": item.get("paper_title"),
                    "publication_year": item.get("publication_year"),
                    "extracted_value": v_claim["value"] if v_claim else None,
                    "units_or_context": f"Extracted from p.{v_claim.get('source_page')}" if v_claim else None,
                    "source_page": v_claim.get("source_page") if v_claim else None,
                    "verbatim_quote": v_claim.get("verbatim_quote") if v_claim else None,
                    "verified": bool(v_claim.get("verified")) if v_claim else False,
                    "verification_status": v_claim.get("verification_status") if v_claim else None,
                }
            )
        return {
            "column_label": query[:48].strip().title(),
            "cross_paper_summary": (
                f"Reported in {reported_count}/{len(paper_snippets)} papers; omitted in {len(paper_snippets) - reported_count} papers "
                f"for query '{query}'."
            ),
            "rows": rows,
        }, AIUsageMetrics("test-flash-lite", "custom_column", 420 * max(1, len(paper_snippets)), 120 * max(1, len(paper_snippets)), 0.00029, 24)

    async def generate_subtopic_blueprint(
        self,
        overarching_topic: str,
        target_buckets: int = 4,
    ) -> Tuple[Dict[str, Any], AIUsageMetrics]:
        if self.fail_all:
            raise AIProviderError("Simulated blueprint generation failure")
        templates = [
            ("Core Architectures & Formulations", f"{overarching_topic} architecture model"),
            ("Datasets, Benchmarks & Pre-Training", f"{overarching_topic} benchmark dataset"),
            ("Empirical Validation & Failure Modes", f"{overarching_topic} clinical validation failure"),
            ("Safety, Ethics & Deployment Efficiency", f"{overarching_topic} deployment latency safety"),
            ("Future Directions & Open Gaps", f"{overarching_topic} open challenges"),
        ]
        count = max(2, min(target_buckets, len(templates)))
        return {
            "overarching_topic": overarching_topic,
            "subtopics": [
                {
                    "subtopic_title": title,
                    "rationale": f"Covers {title.lower()} within {overarching_topic}.",
                    "search_queries": [q, f"{overarching_topic} {title.split()[0].lower()}"],
                    "suggested_paper_cap": 20,
                }
                for title, q in templates[:count]
            ],
        }, AIUsageMetrics("test-flash-lite", "blueprint", 280, 140, 0.00008, 15)

    async def verify_and_rank_citations(
        self,
        sentence: str,  # noqa: ARG002
        candidate_passages: List[Dict[str, Any]],
        page_texts_by_paper: Optional[Dict[str, Dict[str, str]]] = None,
    ) -> Tuple[Dict[str, Any], AIUsageMetrics]:
        if self.fail_all:
            raise AIProviderError("Simulated citation ranking failure")
        recs = []
        for idx, cand in enumerate(candidate_passages[:3]):
            lpid = str(cand.get("library_paper_id"))
            pg = int(cand.get("source_page") or 1)
            raw_txt = str(cand.get("passage_text") or "").strip()
            sents = [s.strip() for s in raw_txt.replace("\n", " ").split(".") if len(s.strip()) >= 15]
            quote = (sents[0] + ".") if sents else raw_txt[:160]
            p_pages = (page_texts_by_paper or {}).get(lpid) or {str(pg): raw_txt}
            v_claim = verify_grounded_claim({"value": "Supporting passage", "source_page": pg, "verbatim_quote": quote}, p_pages)
            recs.append(
                {
                    "library_paper_id": lpid,
                    "cite_key": cand.get("cite_key") or f"ref{idx + 1}",
                    "stance": "supports",
                    "rationale": f"Directly addresses claim via {cand.get('title', 'paper')}.",
                    "source_page": v_claim.get("source_page") if v_claim else pg,
                    "verbatim_quote": v_claim.get("verbatim_quote") if v_claim else quote,
                    "relevance_score": round(0.95 - idx * 0.08, 2),
                    "verified": bool(v_claim.get("verified")) if v_claim else False,
                    "verification_status": v_claim.get("verification_status") if v_claim else "unverified",
                }
            )
        return {"recommendations": recs}, AIUsageMetrics("test-flash-lite", "cite_recommend", 650, 180, 0.00014, 18)

    async def draft_grounded_section(
        self,
        section_title: str,
        topic: str,
        references: List[Dict[str, Any]],
        instructions: str = "",  # noqa: ARG002
    ) -> Tuple[Dict[str, Any], AIUsageMetrics]:
        if self.fail_all:
            raise AIProviderError("Simulated section draft failure")
        used_keys = [str(r.get("cite_key")) for r in references[:3] if r.get("cite_key")]
        cites_str = "; ".join(f"[@{k}]" for k in used_keys) if used_keys else ""
        body = (
            f"## {section_title}\n\n"
            f"Recent advances in {topic} demonstrate strong empirical progress across benchmark evaluations {cites_str}. "
            "However, robustness under missing-data shifts remains an open challenge requiring explicit control ablations."
        )
        return {
            "section_title": section_title,
            "draft_markdown": body,
            "used_cite_keys": used_keys,
        }, AIUsageMetrics("test-flash-lite", "draft_section", 950, 220, 0.00018, 22)

    async def audit_manuscript_citations(
        self,
        cited_sentences: List[Dict[str, Any]],
        paper_evidence_map: Dict[str, Any],
        disagreements: List[Dict[str, Any]],
    ) -> Tuple[Dict[str, Any], AIUsageMetrics]:
        if self.fail_all:
            raise AIProviderError("Simulated citation audit failure")
        verdicts = []
        verified_cnt = 0
        for item in cited_sentences:
            sent = str(item.get("sentence") or "")
            ck = str(item.get("cite_key") or "")
            if ck not in paper_evidence_map:
                verdicts.append(
                    {
                        "sentence": sent,
                        "cite_key": ck,
                        "status": "missing_reference",
                        "explanation": f"Citation key '{ck}' was not found in the linked project library.",
                        "source_page": None,
                        "verbatim_quote": None,
                        "conflicting_paper_title": None,
                    }
                )
            elif "universal" in sent.lower() or "all clinical" in sent.lower():
                verdicts.append(
                    {
                        "sentence": sent,
                        "cite_key": ck,
                        "status": "nuance_warning",
                        "explanation": "Cited study evaluated a specific benchmark subset; soften broad generalization.",
                        "source_page": 2,
                        "verbatim_quote": None,
                        "conflicting_paper_title": None,
                    }
                )
            elif disagreements and ("contradict" in sent.lower() or "never degrades" in sent.lower()):
                verdicts.append(
                    {
                        "sentence": sent,
                        "cite_key": ck,
                        "status": "contradiction_alert",
                        "explanation": disagreements[0].get("conflict_description") or "Conflicting findings exist in session synthesis.",
                        "source_page": 4,
                        "verbatim_quote": None,
                        "conflicting_paper_title": disagreements[0].get("paper_b"),
                    }
                )
            else:
                verified_cnt += 1
                ev = paper_evidence_map[ck]
                verdicts.append(
                    {
                        "sentence": sent,
                        "cite_key": ck,
                        "status": "verified",
                        "explanation": f"Claim aligns with extracted findings in {ev.get('title', ck)}.",
                        "source_page": 3,
                        "verbatim_quote": ev.get("sample_quote"),
                        "conflicting_paper_title": None,
                    }
                )
        score = int(round((verified_cnt / max(1, len(verdicts))) * 100)) if verdicts else 100
        return {
            "overall_integrity_score": score,
            "summary": f"Audited {len(verdicts)} cited claim(s); {verified_cnt} verified cleanly.",
            "verdicts": verdicts,
        }, AIUsageMetrics("test-flash-lite", "audit_citations", 720, 240, 0.00017, 20)

    async def verify_student_id_card(
        self,
        image_bytes: bytes,
        mime_type: str,  # noqa: ARG002
        declared_name: str,
        declared_institution: str,
    ) -> Tuple[Dict[str, Any], AIUsageMetrics]:
        if self.fail_all:
            raise AIProviderError("Simulated ID verification failure")
        is_valid = len(image_bytes) >= 16 and "invalid" not in declared_institution.lower()
        return {
            "is_valid_student_id": is_valid,
            "extracted_name": declared_name or "Test Scholar",
            "institution_name": declared_institution or "IIT Delhi",
            "valid_academic_year": "2026-2027" if is_valid else None,
            "confidence": 0.96 if is_valid else 0.15,
            "reason": "Verified valid student ID card." if is_valid else "Uploaded ID card could not be validated.",
        }, AIUsageMetrics("test-flash-lite", "student_id_verify", 1100, 90, 0.00015, 16)

    async def allocate_papers_into_sections(
        self,
        overarching_topic: str,
        papers_catalog: List[Dict[str, Any]],
        target_sections: Optional[int] = None,
        user_section_hints: Optional[List[str]] = None,
        max_papers_per_section: int = 20,
    ) -> Tuple[Dict[str, Any], AIUsageMetrics]:
        if self.fail_all:
            raise AIProviderError("Simulated section allocation failure")
        from backend.services.gemini_service import GeminiAIProvider

        cap = max(2, min(int(max_papers_per_section or 20), 50))
        n = len(papers_catalog)
        k = target_sections if (target_sections and target_sections >= 1) else max(2, min(8, (n + cap - 1) // cap))
        hints = [h.strip() for h in (user_section_hints or []) if str(h).strip()]
        raw_sections = []
        for si in range(k):
            title = hints[si] if si < len(hints) else f"{overarching_topic[:32]} — Section {si + 1}"
            member_idxs = [i for i in range(n) if i % k == si]
            raw_sections.append({
                "subtopic_title": title,
                "section_order": si + 1,
                "scope_summary": f"Covers thematic focus for {title}.",
                "rationale": f"Grouped {len(member_idxs)} relevant studies.",
                "core_paper_indices": member_idxs[:cap],
                "supporting_paper_indices": member_idxs[cap:],
                "search_queries": [f"{overarching_topic} {title}"],
            })
        validated = GeminiAIProvider._validate_and_cap_section_allocation(
            raw_sections, papers_catalog, overarching_topic, max_papers_per_section=cap
        )
        return validated, AIUsageMetrics("test-flash-lite", "section_allocate", 1400, 420, 0.00031, 25)


def build_academic_pdf_bytes(
    title: str = "Adaptive Clinical Graph Networks",
    year: int = 2025,
    ref_pages: int = 2,
    appendix_pages: int = 0,
) -> bytes:
    """Generates an in-memory multi-page academic PDF with optional References and post-reference Appendices."""
    doc = pymupdf.open()

    p1 = doc.new_page()
    p1.insert_text(
        (50, 60),
        f"{title}\nPublished in {year}\n\n"
        "Abstract\n"
        "In this study, we investigate the problem of robust multi-modal representation learning under severe domain shift.\n"
        "Introduction\n"
        "Recent deep learning architectures struggle when deployed in clinical environments et al. (2024). "
        "Figure 1 illustrates our dual-stream encoder-decoder pipeline with cross-attention gating.",
    )

    p2 = doc.new_page()
    p2.insert_text(
        (50, 60),
        "2. Methodology and Theoretical Framework\n"
        "We propose a novel variational graph information bottleneck algorithm grounded in Bayesian diffusion theory.\n"
        "We assume that node neighborhoods satisfy local Markov independence under bounded noise.\n"
        "3. Experimental Setup and Dataset\n"
        "We evaluate on the MIMIC-IV benchmark dataset comprising N = 14,500 patient records compared to ResNet-50 and GraphSAGE baselines.",
    )

    p3 = doc.new_page()
    p3.insert_text(
        (50, 60),
        "4. Empirical Results and Discussion\n"
        "As shown in Table 1, our model achieves 94.2% F1-score and 0.961 AUC-ROC, outperforming all prior state-of-the-art baselines (p < 0.001).\n"
        "Figure 2 plot demonstrates that inference latency scales linearly and Pareto efficiency holds up to batch size 64.\n"
        "Our main contribution is the first zero-leakage spectral regularizer for clinical time-series.\n"
        "Code and weights are available at https://github.com/example-lab/clinical-gnn",
    )

    p4 = doc.new_page()
    p4.insert_text(
        (50, 60),
        "5. Limitations and Conclusion\n"
        "A primary limitation of our approach is its reliance on synchronized timestamp annotations during pre-training.\n"
        "In error analysis, the model degrades when more than 60% of sensor channels are missing.\n"
        "In future work, we plan to extend this framework to asynchronous federated learning across hospitals.",
    )

    for r in range(ref_pages):
        pr = doc.new_page()
        header = "References\n" if r == 0 else "References (Continued)\n"
        refs = "\n".join(
            [f"[{i}] Author et al., Journal of Machine Learning, 202{i % 5}, doi:10.1000/{i}" for i in range(1, 20)]
        )
        pr.insert_text((50, 60), header + refs)

    for a in range(appendix_pages):
        pa = doc.new_page()
        pa.insert_text(
            (50, 60),
            f"Appendix {chr(65 + a)}\n"
            "Supplementary Theorem Proofs and Hyperparameter Ablation Tables\n"
            "Table A1 reports sensitivity across learning rates 1e-4 to 5e-3.",
        )

    pdf_bytes = doc.tobytes()
    doc.close()
    return pdf_bytes


@pytest.fixture(scope="session", autouse=True)
def _setup_test_suite():
    init_db()
    set_ai_provider(DeterministicTestAIProvider())
    set_payu_client(DeterministicTestPayUClient())
    yield
    shutil.rmtree(_TEST_TMP_ROOT, ignore_errors=True)


@pytest.fixture(autouse=True)
def _reset_rate_limiter_and_provider():
    rate_limiter.reset()
    set_ai_provider(DeterministicTestAIProvider())
    set_payu_client(DeterministicTestPayUClient())
    yield


@pytest.fixture()
def payu_fake() -> DeterministicTestPayUClient:
    fake = DeterministicTestPayUClient()
    set_payu_client(fake)
    return fake


@pytest.fixture()
def client():
    with TestClient(app) as c:
        yield c
