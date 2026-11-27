"""Production 9-table SaaS ORM schema and canonical 20-column Study Matrix Pydantic models."""

from datetime import datetime, timezone
from typing import Any, Dict, List, Literal, Optional
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
)
from sqlalchemy.orm import deferred, relationship

from backend.database import Base


def utcnow() -> datetime:
    """Returns timezone-aware current UTC datetime."""
    return datetime.now(timezone.utc)


# =====================================================================
# Canonical 20-Column Matrix Metadata (Single Source of Truth)
# =====================================================================

CANONICAL_MATRIX_COLUMNS: List[Dict[str, Any]] = [
    {"key": "paper_title", "label": "1. Paper Title", "category": "id", "grounded": False, "quick": True},
    {"key": "publication_year", "label": "2. Year", "category": "id", "grounded": False, "quick": True},
    {"key": "study_type", "label": "3. Study Type", "category": "id", "grounded": False, "quick": False},
    {"key": "research_question", "label": "4. Research Question", "category": "method", "grounded": True, "quick": True},
    {"key": "core_method_or_approach", "label": "5. Core Method / Approach", "category": "method", "grounded": True, "quick": True},
    {"key": "theoretical_framework", "label": "6. Theoretical Framework", "category": "method", "grounded": False, "quick": False},
    {"key": "visual_architecture_summary", "label": "7. Visual Architecture (Diagrams)", "category": "visual", "grounded": False, "quick": False},
    {"key": "dataset_or_domain", "label": "8. Dataset / Sample Size & Domain", "category": "data", "grounded": True, "quick": True},
    {"key": "evaluation_metrics", "label": "9. Evaluation Metrics", "category": "data", "grounded": True, "quick": False},
    {"key": "baselines_compared", "label": "10. Baselines Compared", "category": "data", "grounded": True, "quick": False},
    {"key": "key_results_or_findings", "label": "11. Key Quantitative Results", "category": "data", "grounded": True, "quick": True},
    {"key": "key_graph_trends", "label": "12. Key Graph / Plot Trends", "category": "visual", "grounded": False, "quick": False},
    {"key": "main_claimed_contribution", "label": "13. Main Claimed Contribution", "category": "method", "grounded": True, "quick": False},
    {"key": "key_assumptions", "label": "14. Key Assumptions", "category": "rigor", "grounded": True, "quick": False},
    {"key": "negative_results_or_failures", "label": "15. Negative Results / Failures", "category": "rigor", "grounded": True, "quick": False},
    {"key": "stated_limitations", "label": "16. Stated Limitations", "category": "rigor", "grounded": True, "quick": True},
    {"key": "methodological_rigor_score", "label": "17. Methodological Rigor & Bias", "category": "rigor", "grounded": False, "quick": False},
    {"key": "author_future_work", "label": "18. Author Future Work", "category": "rigor", "grounded": False, "quick": False},
    {"key": "artifact_urls", "label": "19. Artifact URLs (Code/Data)", "category": "id", "grounded": False, "quick": False},
    {"key": "relation_to_topic", "label": "20. Relation to Proposed Topic", "category": "id", "grounded": False, "quick": True},
]

GROUNDED_FIELDS: List[str] = [c["key"] for c in CANONICAL_MATRIX_COLUMNS if c["grounded"]]
QUICK_MODE_ALLOWED_FIELDS = {
    "is_academic_paper",
    "authors",
    "venue",
    "doi",
    *{c["key"] for c in CANONICAL_MATRIX_COLUMNS if c["quick"]},
}


# =====================================================================
# SQLAlchemy ORM Models (9-Table Multi-Tenant SaaS Architecture)
# =====================================================================

class UserModel(Base):
    """Registered SaaS user with authentication state, credit balance, and plan tier."""

    __tablename__ = "users"

    id = Column(String(64), primary_key=True)
    email = Column(String(255), nullable=False, unique=True, index=True)
    password_hash = Column(String(512), nullable=True)  # Nullable for pure Google OAuth accounts
    full_name = Column(String(120), nullable=False, default="")
    phone = Column(String(20), nullable=True)
    role = Column(String(24), nullable=False, default="user")  # user | admin
    email_verified = Column(Boolean, nullable=False, default=True)
    google_sub = Column(String(128), nullable=True, unique=True)
    is_active = Column(Boolean, nullable=False, default=True)

    # Entitlement balances (v1 + v3 5-Counter Wallet & Student Verification)
    free_quick_runs_remaining = Column(Integer, nullable=False, default=1)
    full_review_credits = Column(Integer, nullable=False, default=0)
    search_credits = Column(Integer, nullable=False, default=10)
    studio_credits = Column(Integer, nullable=False, default=5)
    audit_credits = Column(Integer, nullable=False, default=0)
    studio_pass_expires_at = Column(DateTime(timezone=True), nullable=True)
    welcome_pass_used = Column(Boolean, nullable=False, default=False)
    student_verified = Column(Boolean, nullable=False, default=False)
    student_institution = Column(String(200), nullable=True)
    student_id_status = Column(String(32), nullable=False, default="none")  # none | pending | verified | rejected
    student_verified_until = Column(DateTime(timezone=True), nullable=True)
    plan_tier = Column(String(32), nullable=False, default="free")  # free | pro_monthly | pro_yearly

    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)

    tokens = relationship("AuthTokenModel", back_populates="user", cascade="all, delete-orphan")
    subscriptions = relationship("SubscriptionModel", back_populates="user", cascade="all, delete-orphan")
    mandates = relationship("PaymentMandateModel", back_populates="user", cascade="all, delete-orphan")
    orders = relationship("PaymentOrderModel", back_populates="user", cascade="all, delete-orphan")
    projects = relationship("ResearchProjectModel", back_populates="user", cascade="all, delete-orphan")
    library_papers = relationship("LibraryPaperModel", back_populates="user", cascade="all, delete-orphan")
    manuscripts = relationship("ManuscriptModel", back_populates="user", cascade="all, delete-orphan")
    sessions = relationship("SessionModel", back_populates="user", cascade="all, delete-orphan")
    usage_logs = relationship("AIUsageLogModel", back_populates="user", cascade="all, delete-orphan")


class AuthTokenModel(Base):
    """Stores SHA-256 hashed refresh, email-verification, and password-reset tokens."""

    __tablename__ = "auth_tokens"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(String(64), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    token_hash = Column(String(128), nullable=False, unique=True, index=True)
    token_type = Column(String(32), nullable=False)  # refresh | verify_email | reset_password
    expires_at = Column(DateTime(timezone=True), nullable=False)
    revoked_at = Column(DateTime(timezone=True), nullable=True)
    ip_address = Column(String(64), nullable=True)
    user_agent = Column(String(255), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)

    user = relationship("UserModel", back_populates="tokens")


class SubscriptionModel(Base):
    """Recurring Pro subscription lifecycle synced with PayU India UPI AutoPay (and legacy Razorpay)."""

    __tablename__ = "subscriptions"

    id = Column(String(64), primary_key=True)
    user_id = Column(String(64), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    provider = Column(String(32), nullable=False, default="payu")
    provider_subscription_id = Column(String(128), nullable=True, unique=True, index=True)
    plan_code = Column(String(64), nullable=False, default="pro_monthly_299")
    amount_paise = Column(Integer, nullable=False, default=29900)
    currency = Column(String(8), nullable=False, default="INR")
    billing_interval = Column(String(16), nullable=False, default="MONTHLY")  # MONTHLY | YEARLY
    # created | pending_mandate | active | past_due | halted | cancelled | expired
    status = Column(String(32), nullable=False, default="created")
    monthly_quota = Column(Integer, nullable=False, default=15)
    quota_used = Column(Integer, nullable=False, default=0)
    start_date = Column(DateTime(timezone=True), nullable=True)
    current_period_start = Column(DateTime(timezone=True), nullable=True)
    current_period_end = Column(DateTime(timezone=True), nullable=True)
    next_billing_at = Column(DateTime(timezone=True), nullable=True, index=True)
    grace_until = Column(DateTime(timezone=True), nullable=True)
    ended_at = Column(DateTime(timezone=True), nullable=True)
    cancelled_at = Column(DateTime(timezone=True), nullable=True)
    cancel_at_period_end = Column(Boolean, nullable=False, default=False)
    retry_count = Column(Integer, nullable=False, default=0)
    last_retry_at = Column(DateTime(timezone=True), nullable=True)
    locked_until = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)

    user = relationship("UserModel", back_populates="subscriptions")
    mandates = relationship("PaymentMandateModel", back_populates="subscription", cascade="all, delete-orphan")
    transactions = relationship("PaymentTransactionModel", back_populates="subscription")
    invoices = relationship("InvoiceModel", back_populates="subscription")


class PaymentMandateModel(Base):
    """PayU India UPI AutoPay Standing Instruction (SI) mandate registration and lifecycle state."""

    __tablename__ = "payment_mandates"

    id = Column(String(64), primary_key=True)
    user_id = Column(String(64), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    subscription_id = Column(String(64), ForeignKey("subscriptions.id", ondelete="CASCADE"), nullable=False, index=True)
    gateway = Column(String(32), nullable=False, default="payu")
    payu_txnid = Column(String(64), nullable=False, unique=True, index=True)
    payu_mandate_id = Column(String(128), nullable=True, unique=True, index=True)  # PayU mihpayid / authpayuid
    upi_handle_masked = Column(String(128), nullable=True)
    # initiated | active | paused | revoked | cancelled | failed | expired
    status = Column(String(32), nullable=False, default="initiated")
    max_amount_paise = Column(Integer, nullable=False)
    currency = Column(String(8), nullable=False, default="INR")
    billing_cycle = Column(String(16), nullable=False, default="MONTHLY")  # MONTHLY | YEARLY
    billing_interval = Column(Integer, nullable=False, default=1)
    mandate_start_date = Column(String(16), nullable=False)  # YYYY-MM-DD
    mandate_end_date = Column(String(16), nullable=False)  # YYYY-MM-DD
    revoked_at = Column(DateTime(timezone=True), nullable=True)
    last_checked_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)

    user = relationship("UserModel", back_populates="mandates")
    subscription = relationship("SubscriptionModel", back_populates="mandates")
    transactions = relationship("PaymentTransactionModel", back_populates="mandate")


class PaymentTransactionModel(Base):
    """PayU UPI AutoPay consent, initial charge, and recurring debit transaction ledger."""

    __tablename__ = "payment_transactions"

    id = Column(String(64), primary_key=True)
    user_id = Column(String(64), ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    subscription_id = Column(String(64), ForeignKey("subscriptions.id", ondelete="SET NULL"), nullable=True, index=True)
    mandate_id = Column(String(64), ForeignKey("payment_mandates.id", ondelete="SET NULL"), nullable=True, index=True)
    gateway = Column(String(32), nullable=False, default="payu")
    payu_txnid = Column(String(64), nullable=False, unique=True, index=True)
    payu_payment_id = Column(String(128), nullable=True, index=True)  # mihpayid
    bank_ref_num = Column(String(128), nullable=True)
    amount_paise = Column(Integer, nullable=False)
    currency = Column(String(8), nullable=False, default="INR")
    # mandate_consent | initial_charge | recurring_debit | credit_pack
    payment_type = Column(String(32), nullable=False, default="initial_charge")
    # initiated | pending | success | failed | refunded
    status = Column(String(32), nullable=False, default="initiated")
    gateway_response_ref = Column(String(256), nullable=True)
    failure_reason = Column(String(512), nullable=True)
    idempotency_key = Column(String(128), nullable=False, unique=True, index=True)
    pre_debit_request_id = Column(String(128), nullable=True)
    pre_debit_notified_at = Column(DateTime(timezone=True), nullable=True)
    transaction_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)
    verified_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)

    subscription = relationship("SubscriptionModel", back_populates="transactions")
    mandate = relationship("PaymentMandateModel", back_populates="transactions")
    invoice = relationship("InvoiceModel", back_populates="transaction", uselist=False)


class InvoiceModel(Base):
    """Statutory customer invoices for confirmed subscription and recurring payments."""

    __tablename__ = "invoices"

    id = Column(String(64), primary_key=True)
    invoice_number = Column(String(64), nullable=False, unique=True, index=True)
    user_id = Column(String(64), ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    customer_email = Column(String(255), nullable=False)
    customer_name = Column(String(120), nullable=False, default="")
    subscription_id = Column(String(64), ForeignKey("subscriptions.id", ondelete="SET NULL"), nullable=True, index=True)
    transaction_id = Column(String(64), ForeignKey("payment_transactions.id", ondelete="SET NULL"), nullable=True, unique=True)
    plan_code = Column(String(64), nullable=False)
    subtotal_paise = Column(Integer, nullable=False)
    tax_paise = Column(Integer, nullable=False, default=0)
    total_paise = Column(Integer, nullable=False)
    currency = Column(String(8), nullable=False, default="INR")
    tax_details_json = Column(Text, nullable=True)
    status = Column(String(32), nullable=False, default="paid")  # issued | paid | void
    issued_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)
    paid_at = Column(DateTime(timezone=True), nullable=True)

    subscription = relationship("SubscriptionModel", back_populates="invoices")
    transaction = relationship("PaymentTransactionModel", back_populates="invoice")


class PaymentOrderModel(Base):
    """Server-authoritative payment orders, verified receipts, and invoices."""

    __tablename__ = "payment_orders"

    id = Column(String(64), primary_key=True)
    user_id = Column(String(64), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    package_code = Column(String(64), nullable=False)
    amount_paise = Column(Integer, nullable=False)
    currency = Column(String(8), nullable=False, default="INR")
    credits_granted = Column(Integer, nullable=False, default=0)
    provider = Column(String(32), nullable=False, default="razorpay")
    provider_order_id = Column(String(128), nullable=False, unique=True, index=True)
    provider_payment_id = Column(String(128), nullable=True, unique=True)
    provider_signature = Column(String(256), nullable=True)
    status = Column(String(32), nullable=False, default="created")  # created | paid | failed | refunded
    entitlement_applied = Column(Boolean, nullable=False, default=False)
    invoice_number = Column(String(64), nullable=True, unique=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)
    paid_at = Column(DateTime(timezone=True), nullable=True)

    user = relationship("UserModel", back_populates="orders")


class WebhookEventModel(Base):
    """Idempotency ledger preventing duplicate webhook processing / double-crediting."""

    __tablename__ = "webhook_events"

    id = Column(Integer, primary_key=True, autoincrement=True)
    provider = Column(String(32), nullable=False, default="payu")
    event_id = Column(String(128), nullable=False, unique=True, index=True)
    event_type = Column(String(64), nullable=False)
    gateway_reference = Column(String(128), nullable=True, index=True)
    payload_json = Column(Text, nullable=False)
    signature_valid = Column(Boolean, nullable=False, default=True)
    status = Column(String(32), nullable=False, default="processed")
    received_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)
    processed_at = Column(DateTime(timezone=True), nullable=True, default=utcnow)


class ResearchProjectModel(Base):
    """Top-level Thesis/Survey Project grouping 1..N Sub-Topic Matrix sessions, Library, and Manuscripts."""

    __tablename__ = "research_projects"

    id = Column(String(64), primary_key=True)
    user_id = Column(String(64), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    title = Column(String(240), nullable=False)
    overarching_topic = Column(String(500), nullable=False)
    subtopics_json = Column(Text, nullable=True)  # Ordered list of flexible 1..N sub-topic buckets
    meta_synthesis_json = Column(Text, nullable=True)  # Cross-sub-topic chapter synthesis JSON
    prisma_stats_json = Column(Text, nullable=True)  # PRISMA 2020 screening counters
    batch_job_json = Column(Text, nullable=True)  # Multi-section batch execution progress state
    ai_allocations_used = Column(Integer, nullable=False, default=0)  # Tracks 1st-free AI allocation per project
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)

    user = relationship("UserModel", back_populates="projects")
    sessions = relationship("SessionModel", back_populates="project")
    library_papers = relationship("LibraryPaperModel", back_populates="project")
    manuscripts = relationship("ManuscriptModel", back_populates="project")


class SessionModel(Base):
    """User-isolated research session state, progress, synthesis, hypothesis, and telemetry."""

    __tablename__ = "sessions"

    id = Column(String(64), primary_key=True)
    user_id = Column(String(64), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    project_id = Column(String(64), ForeignKey("research_projects.id", ondelete="SET NULL"), nullable=True, index=True)
    subtopic_label = Column(String(160), nullable=True)
    topic = Column(String(300), nullable=False)
    mode = Column(String(16), nullable=False, default="full")  # quick | full
    status = Column(String(32), nullable=False, default="draft")  # draft | processing | done | partial | error
    error_message = Column(Text, nullable=True)
    is_confidential = Column(Boolean, nullable=False, default=False)

    # Quotas & entitlements
    reruns_remaining = Column(Integer, nullable=False, default=2)
    stress_tests_remaining = Column(Integer, nullable=False, default=2)
    custom_queries_remaining = Column(Integer, nullable=False, default=2)
    entitlement_source = Column(String(32), nullable=True)  # free_trial | credit | subscription | admin
    entitlement_consumed = Column(Boolean, nullable=False, default=False)

    # DB-persisted background job progress (replaces ephemeral in-memory dict)
    progress_step = Column(String(32), nullable=False, default="idle")
    progress_percent = Column(Integer, nullable=False, default=0)
    progress_message = Column(String(512), nullable=True)
    synthesis_stale = Column(Boolean, nullable=False, default=False)

    # Session-level synthesis, hypothesis, custom grounded columns & PRISMA outputs
    clusters_json = Column(Text, nullable=True)
    disagreements_json = Column(Text, nullable=True)
    gaps_json = Column(Text, nullable=True)
    hypothesis_json = Column(Text, nullable=True)
    stress_test_json = Column(Text, nullable=True)
    custom_columns_json = Column(Text, nullable=True)
    prisma_stats_json = Column(Text, nullable=True)

    # AI model & token telemetry
    prompt_version = Column(String(32), nullable=True)
    extraction_model = Column(String(128), nullable=True)
    synthesis_model = Column(String(128), nullable=True)
    total_input_tokens = Column(Integer, nullable=False, default=0)
    total_output_tokens = Column(Integer, nullable=False, default=0)
    estimated_cost_usd = Column(Float, nullable=False, default=0.0)

    # Storage retention lifecycle
    pdf_expires_at = Column(DateTime(timezone=True), nullable=True)
    pdfs_purged = Column(Boolean, nullable=False, default=False)

    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)

    user = relationship("UserModel", back_populates="sessions")
    project = relationship("ResearchProjectModel", back_populates="sessions")
    papers = relationship(
        "PaperModel",
        back_populates="session",
        cascade="all, delete-orphan",
        order_by="PaperModel.upload_order",
    )

    __table_args__ = (
        Index("ix_sessions_user_created", "user_id", "created_at"),
    )


class PaperModel(Base):
    """Uploaded/imported paper metadata, relative storage key, SHA-256 hash, and 20-col matrix."""

    __tablename__ = "papers"

    id = Column(Integer, primary_key=True, autoincrement=True)
    session_id = Column(String(64), ForeignKey("sessions.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id = Column(String(64), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    filename = Column(String(255), nullable=False)
    file_sha256 = Column(String(64), nullable=False, index=True)
    storage_key = Column(String(512), nullable=True)  # Relative key (e.g. sessions/<sid>/<uuid>.pdf)
    file_size_bytes = Column(Integer, nullable=False, default=0)
    source_url = Column(String(512), nullable=True)
    is_confidential = Column(Boolean, nullable=False, default=False)

    total_pages = Column(Integer, nullable=False, default=0)
    pages_kept = Column(Integer, nullable=False, default=0)
    pages_trimmed = Column(Integer, nullable=False, default=0)
    appendices_kept = Column(Integer, nullable=False, default=0)
    is_scanned = Column(Boolean, nullable=False, default=False)

    extraction_status = Column(String(24), nullable=False, default="pending")  # pending | done | failed
    extraction_error = Column(Text, nullable=True)
    page_texts_json = deferred(Column(Text, nullable=True))
    visual_assets_json = deferred(Column(Text, nullable=True))  # Detected PDF Figures, Diagrams, Plots & Tables manifest
    matrix_json = Column(Text, nullable=True)
    upload_order = Column(Integer, nullable=False, default=1)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)

    session = relationship("SessionModel", back_populates="papers")

    __table_args__ = (
        Index("ix_papers_user_sha256", "user_id", "file_sha256"),
    )


class LibraryPaperModel(Base):
    """Persistent user-scoped 3-Tier Reference Library supporting 100–500+ papers across projects."""

    __tablename__ = "library_papers"

    id = Column(String(64), primary_key=True)
    user_id = Column(String(64), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    project_id = Column(String(64), ForeignKey("research_projects.id", ondelete="SET NULL"), nullable=True, index=True)
    tier = Column(String(24), nullable=False, default="tier3_metadata")  # tier1_matrix | tier2_fulltext | tier3_metadata
    cite_key = Column(String(96), nullable=False, index=True)
    title = Column(String(500), nullable=False)
    authors_json = Column(Text, nullable=True)
    publication_year = Column(Integer, nullable=True)
    venue = Column(String(300), nullable=True)
    doi = Column(String(160), nullable=True, index=True)
    arxiv_id = Column(String(64), nullable=True)
    openalex_id = Column(String(128), nullable=True)
    pdf_url = Column(String(512), nullable=True)
    abstract = Column(Text, nullable=True)
    tldr = Column(Text, nullable=True)
    file_sha256 = Column(String(64), nullable=True, index=True)
    is_confidential = Column(Boolean, nullable=False, default=False)
    matrix_json = Column(Text, nullable=True)
    visual_assets_json = deferred(Column(Text, nullable=True))
    citation_count = Column(Integer, nullable=True)
    tags_json = Column(Text, nullable=True)
    source_session_id = Column(String(64), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)

    user = relationship("UserModel", back_populates="library_papers")
    project = relationship("ResearchProjectModel", back_populates="library_papers")
    passages = relationship("PaperPassageModel", back_populates="library_paper", cascade="all, delete-orphan")

    __table_args__ = (
        Index("ix_library_user_sha256", "user_id", "file_sha256"),
        Index("ix_library_user_doi", "user_id", "doi"),
        Index("ix_library_user_citekey", "user_id", "cite_key"),
    )


class PaperPassageModel(Base):
    """CPU-chunked (~200-word) page-numbered passages powering zero-LLM Stage 1 retrieval across 500+ papers."""

    __tablename__ = "paper_passages"

    id = Column(Integer, primary_key=True, autoincrement=True)
    library_paper_id = Column(String(64), ForeignKey("library_papers.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id = Column(String(64), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    source_page = Column(Integer, nullable=True)
    chunk_index = Column(Integer, nullable=False, default=0)
    section_hint = Column(String(120), nullable=True)
    passage_text = Column(Text, nullable=False)
    token_count = Column(Integer, nullable=False, default=0)
    embedding_json = Column(Text, nullable=True)

    library_paper = relationship("LibraryPaperModel", back_populates="passages")


class ManuscriptModel(Base):
    """Academic writing studio draft with live citation style, cited paper bindings, and Reviewer #2 audit state."""

    __tablename__ = "manuscripts"

    id = Column(String(64), primary_key=True)
    user_id = Column(String(64), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    project_id = Column(String(64), ForeignKey("research_projects.id", ondelete="SET NULL"), nullable=True, index=True)
    session_id = Column(String(64), ForeignKey("sessions.id", ondelete="SET NULL"), nullable=True, index=True)
    title = Column(String(300), nullable=False)
    citation_style = Column(String(24), nullable=False, default="apa")  # apa | ieee | vancouver | nature | harvard | mla | latex
    content_markdown = Column(Text, nullable=False, default="")
    cited_paper_ids_json = Column(Text, nullable=True)
    last_audit_json = Column(Text, nullable=True)
    orchestra_state_json = Column(Text, nullable=True)
    word_count = Column(Integer, nullable=False, default=0)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)

    user = relationship("UserModel", back_populates="manuscripts")
    project = relationship("ResearchProjectModel", back_populates="manuscripts")


class GlobalMatrixCacheModel(Base):
    """Zone 1 public content-addressed cache storing intrinsic Columns 1–19 (zero PII, zero user topic, zero PDF)."""

    __tablename__ = "global_matrix_cache"

    id = Column(Integer, primary_key=True, autoincrement=True)
    file_sha256 = Column(String(64), nullable=False, unique=True, index=True)
    canonical_doi = Column(String(160), nullable=True, index=True)
    arxiv_id = Column(String(64), nullable=True, index=True)
    prompt_version = Column(String(32), nullable=False, default="3.0.0")
    matrix_core_json = Column(Text, nullable=False)  # Columns 1–19 + bibliographic metadata ONLY
    verified_claims_count = Column(Integer, nullable=False, default=0)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)


class GlobalCustomFactCacheModel(Base):
    """Zone 1 public content-addressed per-paper custom fact cache (keyed by file_sha256 + SHA-256 query_hash; zero plaintext query, zero PII)."""

    __tablename__ = "global_custom_fact_cache"

    id = Column(Integer, primary_key=True, autoincrement=True)
    file_sha256 = Column(String(64), nullable=False, index=True)
    query_hash = Column(String(64), nullable=False, index=True)
    prompt_version = Column(String(32), nullable=False, default="3.0.0")
    fact_json = Column(Text, nullable=False)  # Per-paper intrinsic fact ONLY (zero plaintext query, zero user_id/session_id)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)

    __table_args__ = (
        Index("ix_global_custom_fact_sha_query", "file_sha256", "query_hash", unique=True),
    )


class SearchCacheModel(Base):
    """Layer 2 federated search cache avoiding redundant query expansion and upstream API hits."""

    __tablename__ = "search_cache"

    query_hash = Column(String(64), primary_key=True)
    query_text = Column(String(500), nullable=False)
    results_json = Column(Text, nullable=False)
    expires_at = Column(DateTime(timezone=True), nullable=False, index=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)


class AuditClaimCacheModel(Base):
    """Layer 3 sentence-hash diff cache for Reviewer #2 Claim-Citation Integrity Audits."""

    __tablename__ = "audit_claim_cache"

    claim_hash = Column(String(64), primary_key=True)
    paper_ref_key = Column(String(128), nullable=False, index=True)
    verdict_json = Column(Text, nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)


class AIUsageLogModel(Base):
    """Granular per-call Gemini token, latency, and cost telemetry."""

    __tablename__ = "ai_usage_logs"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(String(64), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    session_id = Column(String(64), ForeignKey("sessions.id", ondelete="SET NULL"), nullable=True, index=True)
    stage = Column(String(32), nullable=False)  # matrix | relation | synthesis | hypothesis | stress_test | resynthesize
    model_name = Column(String(128), nullable=False)
    provider_name = Column(String(64), nullable=True)
    input_tokens = Column(Integer, nullable=False, default=0)
    cached_tokens = Column(Integer, nullable=False, default=0)
    output_tokens = Column(Integer, nullable=False, default=0)
    reasoning_tokens = Column(Integer, nullable=False, default=0)
    estimated_cost_usd = Column(Float, nullable=False, default=0.0)
    latency_ms = Column(Integer, nullable=False, default=0)
    fallbacks_tried = Column(Integer, nullable=False, default=0)
    healing_applied = Column(Boolean, nullable=False, default=False)
    status = Column(String(24), nullable=False, default="ok")
    error_detail = Column(String(512), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)

    user = relationship("UserModel", back_populates="usage_logs")


class AuditLogModel(Base):
    """Immutable security & administrative audit log."""

    __tablename__ = "audit_logs"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(String(64), ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    action = Column(String(64), nullable=False, index=True)
    target_type = Column(String(64), nullable=True)
    target_id = Column(String(128), nullable=True)
    ip_address = Column(String(64), nullable=True)
    metadata_json = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)


# =====================================================================
# Lock 2 & Lock 3: Strict Nullable Pydantic Schemas (20-Col + Citations)
# =====================================================================

class GroundedClaim(BaseModel):
    """Lock 3: Mandatory Evidence Tuple for Click-to-Verify Grounding."""

    value: Optional[str] = Field(
        default=None,
        description="The extracted claim or finding. Must be null if not explicitly in the paper.",
    )
    source_page: Optional[int] = Field(
        default=None,
        description="1-based page number where this claim appears in the PDF.",
    )
    verbatim_quote: Optional[str] = Field(
        default=None,
        description="Exact word-for-word sentence or excerpt from the paper supporting this value.",
    )
    verified: Optional[bool] = Field(
        default=None,
        description="True ONLY when Lock 4 Python Quote Verifier matches digital PDF text.",
    )
    verification_status: Optional[Literal["verified", "unverified", "scanned_visual"]] = Field(
        default=None,
        description="Deterministic verification classification populated by Lock 4.",
    )

    @model_validator(mode="before")
    @classmethod
    def _coerce_legacy_string_or_list(cls, data: Any) -> Any:
        if isinstance(data, str):
            cleaned = data.strip()
            if not cleaned or cleaned.lower() in {"null", "none", "n/a"}:
                return {"value": None, "source_page": None, "verbatim_quote": None}
            return {"value": cleaned, "source_page": None, "verbatim_quote": None}
        if isinstance(data, list):
            joined = ", ".join(str(x).strip() for x in data if x is not None and str(x).strip())
            return {"value": joined or None, "source_page": None, "verbatim_quote": None}
        return data


class MethodologicalRigor(BaseModel):
    """Risk-of-bias and methodological soundness evaluation."""

    risk_level: Optional[Literal["Low", "Medium", "High"]] = Field(
        default=None,
        description="Risk-of-bias concern level based on sample validity, splits, and significance testing.",
    )
    rationale: Optional[str] = Field(
        default=None,
        description="Grounded explanation covering sample size validity, data splits, statistical tests, and compute realism.",
    )


class PaperMatrix(BaseModel):
    """Comprehensive 20-Column Study Matrix + Bibliographic Citation Schema (Zero Hallucination)."""

    is_academic_paper: bool = Field(
        default=True,
        description="True if the document is a genuine academic/scientific paper or technical report; False otherwise.",
    )
    # Bibliographic Citation Fields (for BibTeX / Thesis Reference Exports)
    authors: Optional[List[str]] = Field(
        default=None,
        description="List of author names as printed on the paper (e.g. ['Jane Doe', 'Arjun Rao']), or null if not stated.",
    )
    venue: Optional[str] = Field(
        default=None,
        description="Journal name, conference proceedings, or preprint server explicitly printed on the paper, or null.",
    )
    doi: Optional[str] = Field(
        default=None,
        description="DOI string (e.g. '10.1038/s41586-024-00000-0') if explicitly printed in the paper, or null.",
    )

    # 1. Paper Title
    paper_title: Optional[str] = Field(default=None, description="Official title of the paper, or null if not found.")
    # 2. Publication Year
    publication_year: Optional[int] = Field(default=None, description="4-digit year of publication, or null if not stated.")
    # 3. Study Type
    study_type: Optional[str] = Field(
        default=None,
        description="Empirical, Theoretical, Benchmark, Case Study, Survey, or Meta-Analysis.",
    )
    # 4. Research Question (Grounded Tuple)
    research_question: Optional[GroundedClaim] = Field(
        default=None,
        description="Core research question or problem statement with page number and verbatim quote.",
    )
    # 5. Core Method or Approach (Grounded Tuple)
    core_method_or_approach: Optional[GroundedClaim] = Field(
        default=None,
        description="Primary technical methodology, algorithm, or experimental design with page and verbatim quote.",
    )
    # 6. Theoretical Framework
    theoretical_framework: Optional[str] = Field(
        default=None,
        description="Underlying mathematical, physical, biological, or conceptual theory (or null if not stated).",
    )
    # 7. Visual Architecture Summary
    visual_architecture_summary: Optional[str] = Field(
        default=None,
        description="Summary of system pipeline, flowchart, or mechanism schematic (e.g., Figure 1), or null if no diagram.",
    )
    # 8. Dataset or Domain (Grounded Tuple)
    dataset_or_domain: Optional[GroundedClaim] = Field(
        default=None,
        description="Datasets/cohorts used, sample sizes (N), and application domain with page number and verbatim quote, or null.",
    )
    # 9. Evaluation Metrics (Grounded Tuple)
    evaluation_metrics: Optional[GroundedClaim] = Field(
        default=None,
        description="Quantitative metrics and exact numerical scores reported in tables or text with page number and verbatim quote, or null.",
    )
    # 10. Baselines Compared (Grounded Tuple)
    baselines_compared: Optional[GroundedClaim] = Field(
        default=None,
        description="Prior SOTA models, controls, or baseline methods compared against with page number and verbatim quote, or null.",
    )
    # 11. Key Results or Findings (Grounded Tuple)
    key_results_or_findings: Optional[GroundedClaim] = Field(
        default=None,
        description="Main empirical findings and quantitative outcomes with page number and verbatim quote.",
    )
    # 12. Key Graph Trends
    key_graph_trends: Optional[str] = Field(
        default=None,
        description="Scaling behavior, dose-response, Pareto frontiers, or ablation trajectories read from plots/charts, or null.",
    )
    # 13. Main Claimed Contribution (Grounded Tuple)
    main_claimed_contribution: Optional[GroundedClaim] = Field(
        default=None,
        description="What the authors explicitly claim as their primary novel contribution, with page and verbatim quote.",
    )
    # 14. Key Assumptions (Grounded Tuple)
    key_assumptions: Optional[GroundedClaim] = Field(
        default=None,
        description="Boundary conditions and assumptions required for the method/findings to hold with page number and verbatim quote, or null.",
    )
    # 15. Negative Results or Failures (Grounded Tuple)
    negative_results_or_failures: Optional[GroundedClaim] = Field(
        default=None,
        description="Scenarios, edge cases, toxicities, or ablations where the method degrades or fails with page number and verbatim quote, or null.",
    )
    # 16. Stated Limitations (Grounded Tuple)
    stated_limitations: Optional[GroundedClaim] = Field(
        default=None,
        description="Limitations explicitly acknowledged by the authors with page number and verbatim quote, or null.",
    )
    # 17. Methodological Rigor Score
    methodological_rigor_score: Optional[MethodologicalRigor] = Field(
        default=None,
        description="Risk-of-bias rating (Low/Medium/High) and soundness audit rationale.",
    )
    # 18. Author Future Work
    author_future_work: Optional[str] = Field(
        default=None,
        description="Next steps and open directions explicitly recommended by the authors, or null.",
    )
    # 19. Artifact URLs
    artifact_urls: Optional[str] = Field(
        default=None,
        description="GitHub, HuggingFace, Zenodo, ClinicalTrials, or dataset URLs explicitly printed in the paper, or null.",
    )
    # 20. Relation to Topic
    relation_to_topic: Optional[str] = Field(
        default=None,
        description="How this paper relates to the user's proposed research topic based strictly on the paper's content.",
    )


# =====================================================================
# Cross-Synthesis, Hypothesis & Stress-Test Schemas
# =====================================================================

class Cluster(BaseModel):
    cluster_name: str = Field(description="Concise descriptive name for this cluster.")
    shared_theme: str = Field(description="Shared method, theoretical framework, or domain angle.")
    paper_titles: List[str] = Field(description="List of paper titles belonging to this cluster.")
    description: str = Field(description="Detailed synthesis of how these papers align.")


class Disagreement(BaseModel):
    paper_a: str = Field(description="Title of the first paper in conflict.")
    paper_b: str = Field(description="Title of the second paper (or group of papers) in conflict.")
    dimension: str = Field(description="Dimension of conflict: Methodology, Empirical Findings, Assumptions, or Interpretation.")
    conflict_description: str = Field(description="Precise explanation of the contradiction based on the extracted matrices.")


class Gap(BaseModel):
    gap_title: str = Field(description="Short title of the unanswered research gap.")
    gap_description: str = Field(description="Detailed formulation of the question no uploaded paper answers.")
    supporting_evidence: str = Field(description="Which papers' limitations, assumptions, or future work point to this gap.")
    direction_for_hypothesis: str = Field(description="How this gap directly informs the user's proposed research topic.")


class CrossSynthesis(BaseModel):
    clusters: List[Cluster]
    disagreements: List[Disagreement]
    gaps: List[Gap]


class HypothesisOutput(BaseModel):
    tentative_hypothesis: str = Field(description="Testable, falsifiable research hypothesis grounded in the identified gaps.")
    rationale: str = Field(description="Evidence-backed justification linking specific paper matrices, conflicts, and gaps.")
    research_objectives: List[str] = Field(description="3 to 5 specific, measurable, and actionable research objectives.")


class PitfallItem(BaseModel):
    title: str = Field(description="Name of the confounding variable, methodological flaw, or invalidation risk.")
    severity: Literal["Critical", "High", "Moderate"] = Field(description="Severity of the threat to validity.")
    critique: str = Field(description="Harsh peer-reviewer explanation of how this could invalidate the proposed hypothesis.")
    mitigation_strategy: str = Field(description="Concrete experimental control or design adjustment to defend against this critique.")


class DevilAdvocateCritique(BaseModel):
    overall_peer_review_verdict: str = Field(description="Executive summary of the hypothesis's vulnerability from a skeptical reviewer's lens.")
    confounding_pitfalls: List[PitfallItem] = Field(description="Top 3 confounding variables or experimental pitfalls.")
    falsification_test: str = Field(description="The single decisive experiment that would falsify or prove the hypothesis.")


# =====================================================================
# v3.0 Pydantic Schemas (Custom Columns, Search, Studio & Audit)
# =====================================================================

class CustomFactItemOutput(BaseModel):
    paper_id: int
    paper_title: Optional[str] = None
    extracted_value: Optional[str] = Field(default=None, description="Extracted value for the custom query, or null if not stated.")
    units_or_context: Optional[str] = Field(default=None, description="Experimental context, units, or dataset conditions, or null.")
    source_page: Optional[int] = Field(default=None, description="1-based page number where evidence appears.")
    verbatim_quote: Optional[str] = Field(default=None, description="Exact word-for-word sentence from the paper snippets.")


class CustomFactBatchOutput(BaseModel):
    column_label: str = Field(description="Concise column title (2–6 words) representing the user's custom query.")
    cross_paper_summary: str = Field(description="Executive comparative summary across all session papers (consensus, outliers, coverage count).")
    rows: List[CustomFactItemOutput]


class SubtopicBlueprintItem(BaseModel):
    subtopic_title: str
    rationale: str
    search_queries: List[str]
    suggested_paper_cap: int = 20


class SubtopicBlueprintOutput(BaseModel):
    overarching_topic: str
    subtopics: List[SubtopicBlueprintItem]


class CitationSupportItem(BaseModel):
    library_paper_id: str
    cite_key: str
    stance: Literal["supports", "nuance", "contradicts", "unrelated"]
    rationale: str
    source_page: Optional[int] = None
    verbatim_quote: Optional[str] = None
    relevance_score: float = 0.0


class CitationSupportBatchOutput(BaseModel):
    recommendations: List[CitationSupportItem]


class ClaimAuditVerdictItem(BaseModel):
    sentence: str
    cite_key: str
    status: Literal["verified", "nuance_warning", "contradiction_alert", "missing_reference"]
    explanation: str
    source_page: Optional[int] = None
    verbatim_quote: Optional[str] = None
    conflicting_paper_title: Optional[str] = None


class ManuscriptAuditOutput(BaseModel):
    overall_integrity_score: int = Field(ge=0, le=100)
    summary: str
    verdicts: List[ClaimAuditVerdictItem]


class GroundedSectionDraftOutput(BaseModel):
    section_title: str
    draft_markdown: str
    used_cite_keys: List[str]


class StudentIdVerificationOutput(BaseModel):
    is_valid_student_id: bool
    extracted_name: Optional[str] = None
    institution_name: Optional[str] = None
    valid_academic_year: Optional[str] = None
    confidence: float = 0.0
    reason: str


class ThesisSectionBucketOutput(BaseModel):
    subtopic_title: str
    section_order: int = 1
    scope_summary: str = ""
    rationale: str = ""
    core_paper_indices: List[int] = Field(default_factory=list)
    supporting_paper_indices: List[int] = Field(default_factory=list)
    search_queries: List[str] = Field(default_factory=list)


class ThesisSectionAllocationOutput(BaseModel):
    overarching_topic: str
    sections: List[ThesisSectionBucketOutput]


class BatchPaperAssignmentItem(BaseModel):
    paper_index: int
    section_index: int
    relevance_score: float = 1.0


class BatchPaperAssignmentOutput(BaseModel):
    assignments: List[BatchPaperAssignmentItem]


class OrchestraTablePlanItem(BaseModel):
    table_id: str = "T1"
    section_id: str = "sec_2"
    caption: str = ""
    columns: List[str] = Field(default_factory=list)
    paper_cite_keys: List[str] = Field(default_factory=list)


class OrchestraSectionPlanItem(BaseModel):
    section_id: str
    section_title: str
    section_role: Literal[
        "intro_macro",
        "methodology",
        "thematic_matrix",
        "contradictions_gaps",
        "hypothesis_framework",
        "discussion",
    ] = "thematic_matrix"
    source_section_label: Optional[str] = None
    anti_overlap_directive: str = ""
    target_words: int = 900
    tier1_cite_keys: List[str] = Field(default_factory=list)
    tier2_cite_keys: List[str] = Field(default_factory=list)
    tier3_cite_keys: List[str] = Field(default_factory=list)
    visual_callout_hints: List[str] = Field(default_factory=list)


class OrchestraMasterOutlineOutput(BaseModel):
    proposed_title: str
    paper_genre: str = "hypothesis_research"
    narrative_arc: str = ""
    sections: List[OrchestraSectionPlanItem] = Field(default_factory=list)
    table_plans: List[OrchestraTablePlanItem] = Field(default_factory=list)


class OrchestraSectionDraftOutput(BaseModel):
    section_id: str = ""
    section_title: str
    draft_markdown: str
    rolling_summary: str = ""
    used_cite_keys: List[str] = Field(default_factory=list)


class OrchestraComparativeTableOutput(BaseModel):
    table_id: str = "T1"
    caption: str = ""
    markdown_table: str
    used_cite_keys: List[str] = Field(default_factory=list)


class OrchestraParagraphPatchItem(BaseModel):
    original_excerpt: str
    patched_excerpt: str
    reason: str = ""


class OrchestraSurgicalPatchOutput(BaseModel):
    integrity_score: int = Field(default=92, ge=0, le=100)
    reviewer_summary: str = ""
    patches: List[OrchestraParagraphPatchItem] = Field(default_factory=list)


class OrchestraAbstractConclusionOutput(BaseModel):
    abstract_markdown: str
    keywords: List[str] = Field(default_factory=list)
    conclusion_markdown: str
    used_cite_keys: List[str] = Field(default_factory=list)


class PlatformConfigModel(Base):
    """Dynamic server-authoritative pricing, feature flags, and quota overrides managed by Admins."""

    __tablename__ = "platform_config"

    key = Column(String(96), primary_key=True)
    value_json = Column(Text, nullable=False)
    updated_by = Column(String(64), nullable=True)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)
