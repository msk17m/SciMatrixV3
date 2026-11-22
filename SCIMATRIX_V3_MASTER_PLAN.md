# SciMatrix Version 3.0 — One-Stop Research Operating System Master Plan

**Document Status:** Approved Product, Technical Architecture, Privacy & Commercial Blueprint  
**Target Version:** SciMatrix v3.0 *(supersedes and extends v2 planning)*  
**Scope:** End-to-End Academic Discovery, Flexible Multi-Sub-Topic Matrix Synthesis, On-Demand Verified Custom Fact/Column Generator (Quick & Full Mode), 100–500+ Paper Reference Management, In-Line Citation Writing Studio, Four Defensible Moats, 5-Layer Max Caching, Dual-Zone Privacy Wall & Modular + Bundled Pricing (INR)

---

## 1. Executive Summary & 4-Pillar Strategic Vision

**SciMatrix v1** established a strong zero-hallucination core: converting `2–20` uploaded academic PDFs into a page-grounded **20-Column Literature Review Matrix** verified deterministically by Lock 4 (`backend/services/quote_verifier.py`), followed by Cross-Synthesis, Tentative Hypothesis generation, and a "Devil's Advocate" Peer-Review Stress-Test.

However, a researcher's daily workflow remains fragmented across **four separate tools**:
1. **Discovery (Outside SciMatrix):** Searching Google Scholar, Semantic Scholar, arXiv, or PubMed and manually downloading PDFs.
2. **Deep Reading & Synthesis (Inside SciMatrix v1):** Tabulating `2–20` PDFs inside isolated sessions.
3. **Reference Management (Outside SciMatrix):** Maintaining `100–300+` papers in Zotero, Mendeley, or raw `.bib` files across thesis chapters.
4. **Manuscript Writing & Pre-Submission Audit (Outside SciMatrix):** Drafting in Word/Overleaf/Google Docs, manually hunting for supporting citations, formatting APA/IEEE/Vancouver references, and worrying about mis-citing papers or getting rejected by Reviewer #2.

**SciMatrix v3.0** unifies all four stages into a **one-stop, unit-economics-positive Research Operating System**—from initial natural-language question to submission-ready manuscript with Lock-4-verified in-line citations, a PRISMA 2020 flow diagram, and lifetime account history.

### Baseline vs. SciMatrix v3.0 Comparison

| Capability Dimension | SciMatrix v1 (Baseline) | SciMatrix v3.0 (Target Research OS) |
|---|---|---|
| **Paper Discovery** | Manual PDF upload or direct allowlisted URL/arXiv ID (`url_import_service.py`) | **Federated Semantic Paper Search** across OpenAlex (250M+ works), Semantic Scholar, arXiv & Europe PMC with AI query expansion & abstract triage |
| **Matrix Schema & Custom Queries** | Fixed `8` core columns (Quick) or `20` fixed columns (Full); no ad-hoc cross-paper queries | **On-Demand Grounded Custom Fact / Column Generator (Quick + Full Mode)** — extracts any user-specified parameter into a comparative summary + Lock-4-verified table + optional pinned Matrix Column `21+` / `9+` |
| **Scale & Sub-Topics** | Isolated `SessionModel` capped at `2–20` papers (`MAX_PAPERS_FULL = 20`) | **Hierarchical `ResearchProject`** supporting **flexible `1..N` Sub-Topic Matrix Buckets** + **Persistent 3-Tier Reference Library (100–500+ papers)** |
| **Writing & In-Line Citations** | Static export only (`.xlsx`, `.docx`, `.md`, `.bib`) via `export_service.py` | **Manuscript & Citations Studio** with `@cite` autocomplete, **2-Stage "Find Supporting Paper"** (`<1.5s`), and zero-LLM APA/IEEE/Vancouver/Nature/BibTeX switching |
| **Pre-Submission Moats** | Single-session Devil's Advocate stress-test | **Reviewer #2 Claim-Citation Integrity Auditor (`🟢/🟡/🔴`)**, **Citation Snowballing Blind-Spot Detector**, and **1-Click PRISMA 2020 SVG** |
| **Caching & AI Cost** | Same-user `file_sha256` lookup (`analysis.py`) | **5-Layer Max-Caching Architecture** (Global Public DOI/SHA-256 Matrix Cache + Metadata Cache + Sentence-Hash Audit Diffs + CPU Passage Index + Prompt Prefix Cache) |
| **Data Retention & Privacy** | 30-day retention wording in UI; clears `page_texts_json` at 30 days (`storage_service.py`) | **Lifetime Account History** (matrices, manuscripts & gzipped `page_texts_json` kept until user deletes) + **30-Day Raw `.pdf` Binary Purge** + **Dual-Zone Anti-Scoop Wall** |
| **Commercial Pricing** | Only full-session credits & recurring subscriptions (`config.py`) | **Modular Pay-As-You-Go Feature Passes (`₹29–₹69`) + All-In-One Bundles (`₹199–₹899`) + 30% Student ID Discount + 5-Counter Entitlement Wallet** |

---

## 2. Baseline v1 System & AI Key Governance Audit

SciMatrix v3.0 builds directly onto the existing hardened v1 SaaS codebase without disrupting authentication, PayU/Razorpay billing, or Lock 1–4 reliability:

* **Backend (`backend/`):** FastAPI (`main.py`), SQLAlchemy ORM (`database.py`, `models.py`), PyMuPDF (`services/pdf_service.py`), `openpyxl` & `python-docx` (`services/export_service.py`), `httpx`, and `google-genai` (`services/gemini_service.py`).
* **Zero-Hallucination 4-Lock Architecture (`models.py`, `quote_verifier.py`):**
  * *Lock 1:* Deterministic decoding (`temperature=0.0`).
  * *Lock 2:* Strict nullable 20-column + bibliographic (`authors`, `venue`, `doi`) Pydantic schema (`PaperMatrix`).
  * *Lock 3:* Mandatory `GroundedClaim` tuples (`value`, `source_page`, `verbatim_quote`) on the 5 grounded columns (`GROUNDED_FIELDS`: `research_question`, `core_method_or_approach`, `key_results_or_findings`, `main_claimed_contribution`, `stated_limitations`).
  * *Lock 4:* Deterministic Python substring & token-overlap verifier (`verify_grounded_claim`) with honest `scanned_visual` classification when no digital text layer exists (`total_extracted_chars < 200`).
* **PDF Gate & Trimmer (`pdf_service.py`):** `process_and_trim_pdf_bytes()` validates 2–80 pages, runs the academic marker check, strips trailing `References` / `Bibliography` pages while preserving post-reference `Appendices`, computes `file_sha256`, and outputs 1-based `page_texts`.
* **Frontend (`frontend/src/`):** React 18 (`^18.3.1`) + Vite (`^5.4.0`), lazy-loaded workspace tabs (`MatrixTable.jsx`, `SynthesisPanel.jsx`, `HypothesisPanel.jsx`, `AnalyticsPanel.jsx`) and billing/admin UI (`BillingModal.jsx`, `AdminConsole.jsx`).

### Mandatory Pre-Launch Infrastructure Fix: AI Key Governance
Inspection of `backend/config.py` and `backend/services/gemini_service.py` revealed a critical production risk:
* `backend/config.py` embeds fallback Free-Tier Groq API keys (`_DEFAULT_GROQ_B64`) targeting `openai/gpt-oss-120b`, `openai/gpt-oss-20b`, and `qwen/qwen3.8-27b`.
* Whenever `GEMINI_API_KEY` is missing or hits a **Free-Tier Google AI Studio 15 RPM limit**, `extract_matrix()` silently fails over to Groq via `_compact_pages_for_groq(..., max_chars=13500)`, truncating papers to ~3 pages and losing multimodal diagram/plot reading (Columns 7 & 12).
* **Critical Privacy Risk on Free-Tier Gemini:** Google's Free-Tier AI Studio terms allow prompts and uploaded PDFs to be used for model improvement and human review, whereas **Paid Tier 1 (Pay-As-You-Go)** carries **contractual Zero AI Model Training** and **2,000–4,000 RPM**.
* **Mandatory Action Item:** Link Cloud Billing to the production Google AI Studio key (`Plan: Pay-as-you-go`, `₹0/mo` fixed cost, billing budget alerts enabled) before launching v3 features or displaying the **Anti-Scoop & Zero-Training Guarantee**.

---

## 3. Pillar 1: Federated Semantic Paper Search & Triage-Before-Extract

Researchers start inside SciMatrix instead of managing dozens of Google Scholar tabs. Rather than building an expensive proprietary 200M-paper vector store, SciMatrix v3 uses **Federated Academic Retrieval + Neural Reranking**.

### 3.1 Retrieval & Triage Pipeline

```mermaid
flowchart LR
    Q["Researcher Query / Research Question\n+ Year, Citation & OA Filters"] --> QE["Query Decomposition\n(gemini-3.5-flash-lite: ~150 tokens)"]
    QE --> OA["OpenAlex API\n(250M+ works, citations, OA PDFs)"]
    QE --> S2["Semantic Scholar API\n(SPECTER2 semantic search + TLDRs)"]
    QE --> AX["arXiv & Europe PMC APIs\n(Preprints & Biomedical OA)"]
    OA & S2 & AX --> DEDUP["Deduplication & Metadata Merge\n(DOI / arXiv ID / Normalized Title)"]
    DEDUP --> RANK["Hybrid Reranker\n(Semantic Relevance + Citation Velocity + OA PDF Flag)"]
    RANK --> TRIAGE["Interactive Abstract Triage Table\n(Relevance Snippet, OA Badge, 1-Click Add to Bucket/Library)"]
```

### 3.2 Key Features & Cost Guardrails
1. **Natural-Language Query Expansion:** A `gemini-3.5-flash-lite` call (`~150–300 tokens`, `~₹0.01–₹0.03`) converts a conversational question into 3 boolean/keyword queries (OpenAlex/arXiv/Europe PMC), 1 dense semantic query (Semantic Scholar), and 2–3 screening criteria.
2. **Concurrent Multi-Source Aggregator (`backend/services/paper_search_service.py`):** Queries **OpenAlex**, **Semantic Scholar**, **arXiv**, and **Europe PMC** concurrently via `httpx.AsyncClient` with graceful partial fallback if any single source throttles, then resolves OA PDFs via OpenAlex `best_oa_location`, Unpaywall DOI lookup, PMC, and arXiv `/pdf/`.
3. **SSRF-Safe Expanded Importer (`backend/services/url_import_service.py`):** Expands `ALLOWED_ACADEMIC_DOMAINS` to include verified OpenAlex/Unpaywall OA repositories (`aclweb.org`, `neurips.cc`, `icml.cc`, `openaccess.thecvf.com`, `zenodo.org`, `hal.science`, `europepmc.org`, `bmj.com`, `thelancet.com`, `oup.com`, `cambridge.org`) while keeping strict DNS/private-IP SSRF blocking intact.
4. **"Triage-Before-Extract" UX:** Full 20-column PDF extraction costs `~15k–30k` tokens/paper; screening abstracts costs `~0–250` tokens/paper. Users review abstracts, citation counts, TLDRs, and AI relevance rationales before choosing:
   * **Save to Reference Library (`₹0` AI Cost):** Adds metadata + abstract + BibTeX key (Tier 3).
   * **Fetch OA PDF & Add to Matrix Bucket:** Downloads and runs `process_and_trim_pdf_bytes()` into a chosen Sub-Topic bucket.
   * **Paywalled Journal Slot:** Saves Tier 3 Reference Card with an inline *"Drop Institutional PDF Here"* slot.

---

## 4. Pillar 2: Guided `1..N` Sub-Topic Projects, 3-Tier Reference Pyramid (100–500+ Papers) & Manuscript Studio

### 4.1 Flexible Multi-Sub-Topic Architecture (`ResearchProject`)
While each individual 20-Column Matrix run stays capped at `<= 20` papers (`<= 25` on Thesis Pass) to preserve Stage 2 Cross-Synthesis precision, a journal survey or PhD thesis requires **many sub-topics** (`1–2` for a workshop paper, `4–6` for a survey, `8–15+` for a PhD thesis).

SciMatrix v3 introduces a parent **`ResearchProjectModel`** holding **flexible `1..N` Sub-Topic Matrix Sessions**, a unified **Project Reference Library (100–500+ papers)**, and **Manuscripts**, guided by two workflows:
* **Workflow A — Top-Down AI Blueprint (Starting from a Topic):** Entering an overarching thesis topic triggers an optional 1-click **"Suggest Sub-Topic Blueprint"** (`gemini-3.5-flash-lite`, `~300 tokens`, `~₹0.01`) that proposes `3–6` customizable Sub-Topic buckets (e.g., *1. Fusion Architectures*, *2. Benchmark Datasets*, *3. Clinical Validation*), each pre-seeded with tailored semantic search queries. Users can freely add, rename, split, merge, reorder, or delete buckets.
* **Workflow B — Bottom-Up Auto-Clustering Board (Starting from 50–200+ Imported Papers):** Bulk-imported papers (from Search, `.bib`/`.ris`, or bulk PDFs) undergo fast abstract-level clustering (`CPU TF-IDF / lightweight embeddings` capped at `<= 20` papers per bucket, `₹0.00–₹0.02`) onto a **Visual Kanban Bucket Board**. Users drag-and-drop papers across buckets (`0/20` capacity pills) and run 20-Column Matrix extraction only on core buckets while keeping supporting papers in Tier 2/3.
* **Cross-Sub-Topic Meta-Synthesis:** Once `2+` Sub-Topic Matrix sessions finish inside a Project, **"Project Meta-Synthesis"** synthesizes across their already-cached JSON matrices (`~₹0.15` total) without re-parsing any PDFs.

### 4.2 The 3-Tier Evidence Pyramid (Scaling to 100–500+ Papers at `₹0` LLM Indexing Cost)

To support `100–500+` citations in a paper or thesis without running expensive 20-column extraction on every background PDF, every library paper lives in one of **3 Evidence Tiers**:

| Tier | Typical Scale | Ingestion & Parsing Mechanism | Indexed Data Available to Studio | Marginal AI Cost |
|---|---|---|---|---|
| **Tier 1: Core Matrix Papers** | **20–80+ papers** *(across `1..N` sub-topic buckets)* | Full multimodal Gemini 20-column extraction + Lock 4 verification | All 20 columns + 5 Lock 4 `GroundedClaim` tuples + gzipped `page_texts` | Standard Full Review Credit (`₹1.80–₹7.30` per ≤20p bucket) |
| **Tier 2: Supporting Full-Text PDFs** | **50–200+ papers** *(bulk uploaded or auto-fetched OA)* | **Server CPU PyMuPDF extraction** (`process_and_trim_pdf_bytes()` in `~40ms/PDF`) + Crossref/OpenAlex metadata | Page-numbered `~200`-word text chunks (`PaperPassageModel`) + bibliographic metadata | **`₹0.00` LLM cost** |
| **Tier 3: Background `.bib` / Bookmarks** | **50–300+ papers** *(BibTeX/RIS imports or search saves)* | Free OpenAlex / Semantic Scholar / Crossref API enrichment | Title, Authors, Year, Venue, DOI, Full Abstract, Semantic Scholar TLDR | **`₹0.00` LLM cost** |

*(Any Tier 2 or Tier 3 paper can be promoted to a Tier 1 Matrix bucket in 1 click.)*

### 4.3 2-Stage "Find Supporting Paper" In-Line Citation Recommender (`< 1.5s`, `~₹0.03`)

```mermaid
sequenceDiagram
    participant U as Researcher (Manuscript Studio)
    participant S1 as Stage 1: Hybrid Passage Retrieval (CPU / Vector)
    participant S2 as Stage 2: Micro-LLM Verifier (Gemini Flash-Lite)
    participant L4 as Lock 4 Verifier (quote_verifier.py)

    U->>S1: Highlights draft sentence & clicks "Find Supporting Paper"
    Note over S1: Searches ~4,000 passages across 100–500+ Tier 1/2/3 papers<br/>using BM25 + Cosine Similarity (<40ms, ₹0.00)
    S1->>S2: Sends ONLY Top 8 candidate passages (~1,500–1,800 tokens)
    Note over S2: Classifies Supports / Nuance / Contradicts<br/>& extracts exact supporting quote (~₹0.03)
    S2->>L4: Verifies quote against stored passage / page text
    L4-->>U: Returns Top 3 Verified Citations with Page # & Verbatim Quote
```

* **Zero-Match External Fallback:** If no paper in the researcher's library supports the sentence, a 1-click **"Search 250M+ Papers for This Claim"** button queries OpenAlex/Semantic Scholar, imports the matching paper to Tier 2/3, and inserts the citation.

### 4.4 Manuscript & In-Line Citations Studio (`ManuscriptStudio.jsx`)
* **5th Primary Workspace Tab** (plus Project-level entry):
  1. **Smart `@` / `/cite` Command Palette:** Search across 100–500+ library papers by **Author, Year, Title, Tag, or Extracted Matrix Claim/Finding**.
  2. **Matrix-to-Prose Split Screen:** Browse 20-column Matrix cells, Clusters, Disagreements, and Lock 4 quotes side-by-side and insert grounded claims + live citation pills at the cursor.
  3. **Zero-LLM Deterministic Citation Formatter (`citation_service.py`):** Instant switching between **APA 7th**, **IEEE** (auto-renumbered `[1], [2]` by appearance), **Vancouver / Nature**, **Harvard**, **MLA 9th**, and **LaTeX (`\cite{key}` + `.bib`)**, maintaining a live auto-sorted Bibliography section.
  4. **Manuscript Exports:** Export the finished draft + formatted references to `.docx`, `.md`, or `.tex` + `.bib` / `.ris`.

### 4.5 On-Demand Grounded Custom Fact / Column & Comparative Table Generator (Quick & Full Mode)
* **The Limitation Solved:** Even a comprehensive 20-column matrix (`8` columns in Quick Mode) cannot cover every specialized experimental parameter a researcher cares about (e.g., *"Calcination temperature and cooling rate"*, *"LNP molar ratio, particle size, and zeta potential"*, *"Learning rate, batch size, and GPU hours"*, or *"Cohort exclusion criteria and dropout rate"*).
* **Availability in Both Modes:** Accessible directly inside `MatrixTable.jsx` (`+ Ask Custom Fact / Generate Column`) in **both Quick Mode (`2–3` papers)** and **Full Literature Review Mode (`2–20` papers)**.
* **2-Stage Page-Snippet Retrieval + Lock 4 Pipeline (95% Cheaper Than Re-Reading PDFs):**

```mermaid
sequenceDiagram
    participant U as Researcher (Quick or Full Mode)
    participant S1 as Stage 1: CPU Page-Snippet Filter (₹0.00)
    participant S2 as Stage 2: Single Batched Gemini Call (₹0.025–₹0.12)
    participant L4 as Lock 4 Verifier (quote_verifier.py)

    U->>S1: Enters custom parameter/question (e.g., "LNP molar ratio & zeta potential")
    Note over S1: Scans stored PyMuPDF page_texts_json across all session papers (<15ms)<br/>Selects ONLY Top 2–3 relevant snippets/paper (~350 tokens/paper vs ~15k full PDF)
    S1->>S2: Sends single batched prompt across 2–20 papers to gemini-3.5-flash-lite
    Note over S2: Generates (1) Cross-Paper Comparative Summary<br/>& (2) Per-Paper Value + Units + source_page + verbatim_quote (strict null if absent)
    S2->>L4: Runs verify_grounded_claim() on every paper's verbatim_quote
    L4-->>U: Renders Comparative Summary Card + Verified Table + "Pin as Matrix Column"
```

* **Outputs Produced on Every Query:**
  1. **Cross-Paper Comparative Summary Card:** Synthesizes the consensus value range, notable outliers, methodological differences, and explicit coverage count (e.g., *"Reported in 14/20 papers; omitted in 6 papers"*).
  2. **Grounded Per-Paper Comparative Table:** Lists `{ paper_title, year, extracted_value, units_or_context, source_page, verbatim_quote }` with clickable Lock 4 **`✓ Verified · p.X`** (or `Visual Extraction` / `⚠ Unverified`) badges and strict `null` / `"Not Stated"` when absent (Lock 2). *(For pure image-only scanned PDFs where `is_scanned == True`, falls back to stored `matrix_json` or targeted multimodal inspection).*
  3. **1-Click "Pin as Custom Column":** Persists the generated column in `SessionModel.custom_columns_json` as **Column 21+** (Full Mode) or **Column 9+** (Quick Mode), immediately visible in `MatrixTable.jsx` and exported into `.xlsx`, `.docx`, and `.md`.
* **Cryptographic Blind-Key Global Per-Paper Cache (`GlobalCustomFactCacheModel`):**
  * For public papers (`session.is_confidential == False` and `paper.is_confidential == False`), each paper's extracted fact is cached in Zone 1 keyed strictly by `(file_sha256, sha256(normalized_query), prompt_version)`.
  * **Zero Anti-Scoop Leakage:** Only the irreversible one-way SHA-256 `query_hash` and paper-intrinsic fact tuple (`extracted_value`, `units_or_context`, `source_page`, `verbatim_quote`, `verified`) are stored—**zero plaintext `query`, zero `user_id`, zero `session_id`, zero `cross_paper_summary`**, and no query-enumeration API exists. A global cache hit only occurs if another scholar independently asks the exact same normalized parameter on the exact same public PDF (saving 100% of per-paper extraction LLM calls), while confidential sessions bypass Zone 1 completely (neither reading nor writing).

---

## 5. Pillar 3: Four Uncopyable Moat Game-Changers

1. **Moat 1 — "Reviewer #2 Shield" (Claim-Citation Integrity Auditor):**
   * Parses every sentence containing an in-line citation (`[@cite_key]` or `(Author, Year)`) in the Manuscript Studio or an uploaded `.docx`/`.tex` draft and checks it against the cited paper's Tier 1 matrix, Tier 2 passages, and Tier 3 abstract:
     * 🟢 **Verified & Grounded:** Sentence matches cited page/claim (`Lock 4 Verified`).
     * 🟡 **Scope / Nuance Warning:** Cited paper only demonstrated this on narrow datasets/conditions (Col 8/14), whereas draft states a general rule.
     * 🔴 **Contradiction Alert:** Another paper in the user's project matrix explicitly refutes this finding (Synthesis Disagreement)—prompts citing both to preempt Reviewer #2.
2. **Moat 2 — Citation Snowballing & Missing Foundational Paper Detector (`₹0` LLM Cost):**
   * Queries OpenAlex/Semantic Scholar `referenced_works` (backward) and `cited_by` (forward) across a session/project and runs pure-Python co-citation intersection math to surface:
     * **Blind-Spot Alert:** *"60% of papers in this bucket cite [Paper X (2022)], which is missing from your review. [1-Click Import]"*
     * **Fresh SOTA / Contradiction Alert:** Recent 2025–2026 papers citing `2+` papers in the session.
3. **Moat 3 — Automated PRISMA 2020 Flow Diagram & Protocol Pack (`₹0` LLM Cost):**
   * Automatically tracks *Identified → Deduplicated → Screened → Excluded at Triage → Included in Full-Text Synthesis* in `prisma_stats_json` and exports a **journal-ready PRISMA 2020 SVG/PNG diagram** and Search Appendix table.
4. **Moat 4 — Global Cross-User Content-Addressed Matrix Dataset (`file_sha256` & `DOI`):**
   * Builds a permanently compounding proprietary dataset of Lock-4-verified 19-column paper extractions across publicly published scientific literature, creating unmatched speed and unit-economics superiority.

---

## 6. Pillar 4: Final Locked-In Modular + Bundled Pricing Catalog (INR)

### 6.1 Commercial Strategy: À La Carte Passes + Discounted All-In-One Bundles
Researchers enter at different stages (some only need paper search, some need a 20-col matrix, others have written a draft and only want the Reviewer #2 Citation Audit). Offering **Standalone Pay-As-You-Go Passes (`₹29–₹69`)** alongside **All-In-One Bundles (`₹199–₹899`)** eliminates checkout friction while anchoring the high value of bundles (45%–65% savings).

### 6.2 Tier 0, Tier A & Tier B — Onboarding & Pay-As-You-Go Passes

| Tier / Package Code | Price (INR) | Anchor | Exact Entitlements Granted | Typical Margin *(With 5-Layer Cache)* |
|---|---|---|---|---|
| **Tier 0: Free Verified Scholar**<br>(`free_trial`) | **`₹0`**<br>*(After Email Verify)* | — | • `1` Quick Review (`2–3` papers, `8` core cols)<br>• **`2` Custom Verified Fact/Column Queries** (in Quick Mode)<br>• `10` Semantic Paper Searches / day<br>• `25` Library slots + `.bib` export<br>• Basic `@cite` autocomplete preview | Lead Magnet (`~₹0.70` CAC) |
| **Tier A: First-Time Welcome Pass**<br>(`welcome_full_29`) | **`₹29`**<br>*(Strictly 1x / Account)* | ~~`₹59`~~ | • `1` Full 20-Col Matrix (**up to 20 papers**, all `20` cols, Synthesis, Hypothesis, `1` Rerun, `1` Stress-Test)<br>• **`5` Custom Verified Fact/Column Queries**<br>• `+20` AI Semantic Paper Searches<br>• `1` PRISMA 2020 Flow Diagram export | **74% – 84%** |
| **Tier B1: Discovery & PRISMA Pass**<br>(`mod_discovery_29`) | **`₹29`**<br>*(7 Days)* | ~~`₹59`~~ | • `100` AI Semantic Paper Searches<br>• `3` Sub-Topic Auto-Cluster Boards<br>• **Unlimited** Citation Snowballing & PRISMA 2020 SVG exports | **`92%`** (`+₹26.10`) |
| **Tier B2: Single 20-Col Matrix Pass**<br>(`mod_matrix_29`) | **`₹29`**<br>*(Per Run)* | ~~`₹59`~~ | • `1` Full 20-Col Matrix (`2–20` papers, all `20` cols)<br>• **`5` Custom Verified Fact/Column Queries** (pinnable as Col `21+`)<br>• Cross-Synthesis + Hypothesis + `2` Reruns + `2` Stress-Tests<br>• All `4` exports (`.xlsx`, `.docx`, `.md`, `.bib`) | **`80% – 88%`** (`+₹23.00`) |
| **Tier B3: "Reviewer #2 Shield" Audit**<br>(`mod_audit_49`) | **`₹49`**<br>*(Non-expiring)* | ~~`₹99`~~ | • `3` Full Manuscript Claim-Citation Integrity Audits (`🟢/🟡/🔴`)<br>• `3` Devil's Advocate Peer Stress-Tests<br>• `100` Reference Library Paper slots | **`96%`** (`+₹46.60`) |
| **Tier B4: Manuscript & Studio Pass**<br>(`mod_studio_69`) | **`₹69`**<br>*(14 Days)* | ~~`₹149`~~ | • `300-Paper` Reference Library (Tier 1/2/3)<br>• **Unlimited** `@cite` + APA/IEEE/Vancouver/Nature/BibTeX switching<br>• `40` Studio AI credits (*"Find Supporting Paper"* OR extra Custom Fact/Column Queries)<br>• `10` AI Grounded Section Drafts | **`95%`** (`+₹64.80`) |

### 6.3 Tier C — All-In-One Bundles (With **30% Verified Student ID Discount**)
**2-Path Instant Student Verification:**
1. **Path 1 (Instant Email Domain, `₹0`):** Auto-unlocks 30% Tier C scholarship for verified `.ac.in`, `.edu`, `.edu.in`, `.res.in`, or `.org.in` addresses.
2. **Path 2 (2-Second AI ID Card Verification for `@gmail.com` Scholars, `~₹0.02`):** User uploads College ID Card / Fee Receipt; multimodal `gemini-3.5-flash-lite` verifies name match, valid institution, and active year (with `AdminConsole.jsx` review override).

| Tier C Bundle (`package_code`) | Standard Price | **30% Student ID Price** | Complete Bundle Entitlements | Typical Margin *(Cached)* | Extreme Stress Margin *(Student, 0% Cache)* |
|---|---|---|---|---|---|
| **C1. Scholar 5-Review + Studio**<br>(`pack_5_199`) | **`₹199`** | **`₹139`** | • **`5` Full 20-Col Matrix Runs** (non-expiring, up to 20p/ea)<br>• **`10` Custom Verified Columns / session** (+ `studio_credits` overflow)<br>• **30 Days** Manuscript & `@cite` Studio + `300` Library Papers<br>• **Unlimited** Search, Snowballing & PRISMA<br>• `15` Reviewer #2 Audits/Drafts + `75` Citation Checks | **`84% – 89%`** | **`70%`** (`+₹94`) |
| **C2. Fortnight Thesis Sprint**<br>(`fortnight_249`) | **`₹249`** *(14d)* | **`₹174`** | • **`8` Full 20-Col Matrix Runs** + **Unlimited** Quick Reviews<br>• **`10` Custom Verified Columns / session** (Quick + Full)<br>• `500` Library Papers + **Unlimited** Search, `@cite` Studio, Snowballing & PRISMA<br>• `25` Audits/Drafts + `100` Citation Checks | **`82% – 88%`** | **`63%`** (`+₹107`) |
| **C3. Pro Researcher Monthly**<br>(`pro_monthly_349`) | **`₹349 / mo`** *(AutoPay)* | **`₹244 / mo`** | • **`15` Full 20-Col Matrix Runs / mo** + **Unlimited** Quick Reviews<br>• **`15` Custom Verified Columns / session** (+ `studio_credits` overflow)<br>• **Unlimited** Multi-Sub-Topic Blueprints (`1..N` buckets)<br>• `1,000` Library Papers + **Unlimited** Search, `@cite` Studio, PRISMA & Snowballing<br>• `50` Audits/Drafts + `150` Citation Checks / mo | **`84% – 90%`** | **`49% – 52%`** (`+₹118`) |
| **C4. PhD Thesis / Lab 90-Day Pass**<br>(`thesis_pass_899`) | **`₹899`** *(90d)* | **`₹629`** | • **`40` Full 20-Col Matrix Runs** (up to 25 papers/bucket)<br>• **`20` Custom Verified Columns / session** + **Unlimited** Cross-Sub-Topic Meta-Synthesis<br>• `2,500` Library Papers + **Unlimited** Search, `@cite` Studio, PRISMA, Snowballing, AI Drafts & Audits *(fair-use: 300/90d)* | **`83% – 89%`** | **`51%`** (`+₹314`) |

### 6.4 Pro Researcher Monthly & Custom Fact/Column Unit Economics
*Anchored to `gemini-3.5-flash-lite` (`$0.10/1M` in, `$0.40/1M` out), `1 USD = ₹86`, and ~`2.3%` PayU fee:*

| Usage Profile (`pro_monthly_349`) | Monthly AI Cost | Profit @ Standard (`₹349` / net `₹341`) | Profit @ Student (`₹244` / net `₹238.40`) |
|---|---|---|---|
| **Scenario A — Typical Subscriber** *(8 of 15 reviews used, avg 11p, 40% cache)* | **`₹27.50`** | **`+₹313.50` (`92%` margin)** | **`+₹210.90` (`88%` margin)** |
| **Scenario B — Realistic Power User** *(15 reviews used, avg 12p, 35% cache + 30 custom cols)* | **`₹55.50`** | **`+₹285.50` (`84%` margin)** | **`+₹182.90` (`77%` margin)** |
| **Scenario C — Extreme Stress Case** *(15 × 20 uncached PDFs = 300 PDFs + 50 Audits + 60 custom cols)* | **`₹118–₹128`** | **`+₹213–₹223` (`62%–65%` margin)** | **`+₹110–₹120` (`46%–50%` margin)** |

**Custom Verified Fact/Column Per-Query Cost (2-Stage Snippet Retrieval vs. Naive Full-PDF):**

| Query Mode & Paper Count | Naive Approach *(Re-send Full PDFs)* | SciMatrix 2-Stage *(PyMuPDF Top Snippets + 1 Batched Call + Lock 4)* | Cost Reduction |
|---|---|---|---|
| **Quick Mode (`3` papers)** | `~₹0.40` *(~45k in / 1.5k out)* | **`₹0.025`** *(~1.4k in / 450 out — 2.5 paise)* | **~94% saved** |
| **Full Mode (`10` papers)** | `~₹1.35` *(~150k in / 3k out)* | **`₹0.07`** *(~4.5k in / 1.2k out — 7 paise)* | **~95% saved** |
| **Full Mode (`20` papers)** | `~₹2.70` *(~300k in / 5k out)* | **`₹0.12`** *(~9k in / 2.2k out — 12 paise)* | **~95% saved** |

---

## 7. The 5-Layer "Max Caching" Architecture

By caching aggressively across every layer, the average AI cost of a 20-paper Full Review drops from `~₹6.65` (cold) to **`~₹1.80 – ₹2.60` (warm)**:

| Cache Layer | Cache Key | What Is Cached & Reused | AI Cost Reduction |
|---|---|---|---|
| **Layer 1: Global Public Paper Matrix & Custom Fact Cache** | `(file_sha256, prompt_version)`, `(doi / arxiv_id, prompt_version)` & blind-key `(file_sha256, query_hash, prompt_version)` | Columns `1–19` + `authors`/`venue`/`doi` + Lock 4 verified quotes (`GlobalMatrixCacheModel`) AND blind-key per-paper Custom Fact tuples (`GlobalCustomFactCacheModel` — zero plaintext query, zero PII); new users only run `refresh_relation_to_topic()` (`~300 tokens = ₹0.005`) or synthesize cached custom facts | **`~95%–100%` saved** on hit papers & repeated public custom fact queries |
| **Layer 2: Federated Search & Metadata Cache** | `sha256(normalized_query + filters)` & `doi / openalex_id` | Search result lists, abstracts, TLDRs, OA URLs, and citation graphs cached for 14–30 days (`< 30ms` response) | **`100%` saved** on repeat/overlapping queries |
| **Layer 3: Sentence-Hash Audit Diff Cache** | `sha256(normalized_sentence + cited_paper_id)` | Verified claim-citation verdicts (`🟢/🟡/🔴`); clicking **"Re-Audit"** after fixing 3 sentences sends only those 3 modified sentences to Gemini | **`~85%` saved** on manuscript re-audits |
| **Layer 4: Zero-LLM CPU Passage Index & Query Cache** | `(project_id / session_id, normalized_query_hash)` | PyMuPDF + BM25 indexes Tier 2/3 passages and custom-fact snippets at `₹0.00`; Stage-2 citation recommendations and custom-column outputs (`custom_columns_json`) are cached per normalized query hash | **`~80%–100%` saved** on Studio edits & repeated custom queries |
| **Layer 5: Gemini Prompt Prefix Context Caching** | Static `<extracted_matrices_json>` prefix | Identical static matrix JSON block placed at the start of Synthesis, Hypothesis, Stress-Test, and Section Draft prompts | **`50% – 75%`** input token discount on Paid Tier 1 |

---

## 8. Storage Footprint, Lifetime Account History & "Dual-Zone Privacy Wall"

### 8.1 Exact Storage Footprint: Lifetime History Without Disk Bloat
Inspecting `backend/services/storage_service.py` shows that extracted `matrix_json` and synthesis are tiny, whereas raw `.pdf` binaries (`~2.5 MB/paper`) drive 98.5% of storage consumption:

| Storage Layer | Per 1 Paper | Per 1,000 Full Sessions *(20,000 Papers)* | Retention Policy in SciMatrix v3 |
|---|---|---|---|
| **20-Col `matrix_json` + Synthesis + Hypothesis + Manuscripts** | `~8–10 KB` | **`~180 MB`** | **Kept forever** until user explicitly deletes session/account |
| **Gzip-Compressed `page_texts_json` / Passages** | `~9 KB` *(from ~30 KB raw)* | **`~180 MB`** | **Kept forever** *(replaces line 247 `None` wipe in `storage_service.py`)* so Studio citations & audits work indefinitely |
| **Raw `.pdf` Binary** (`storage_key`) | `~2,500 KB` (`2.5 MB`) | **`~50,000 MB` (`50 GB`)** | **Auto-deleted after 30 days** *(plus 1-click **"Shred Raw PDF Now"** button)*; original PDF remains reachable via stored DOI / arXiv / OpenAlex link |

**Result:** `1,000` complete 20-paper sessions of lifetime history require only **`~360 MB`** in PostgreSQL—easily fitting thousands of researchers on standard cloud database storage while keeping raw PDF storage strictly bounded to a rolling 30-day window.

### 8.2 The "Dual-Zone Privacy Wall" (Anti-Scoop & IP Protection)

```mermaid
flowchart TB
    subgraph Zone1 ["ZONE 1: Public Published Literature (Global Cache Eligible)"]
        PUB["Verified Public DOI / arXiv / OpenAlex Paper\n(User did NOT mark Confidential)"] --> GMC["GlobalMatrixCacheModel + GlobalCustomFactCacheModel\n• Stores ONLY objective Cols 1–19 & blind (file_sha256, query_hash) facts\n• ZERO user_id, ZERO topic, ZERO plaintext custom query, ZERO raw PDF\n• Survives user session deletion to grow moat"]
    end

    subgraph Zone2 ["ZONE 2: Private Author Vault (Strictly Isolated to user_id)"]
        PRIV["• User Research Topic & Column 20 (relation_to_topic)\n• Synthesis, Disagreements, Gaps & Hypothesis\n• Manuscript Studio Drafts & Citation Audits\n• Unpublished / Confidential PDFs (No public DOI or toggled Confidential)"] --> USR["User-Scoped Database Tables\n• Never shared across accounts\n• Paid Gemini API = Zero AI Model Training\n• Raw PDF purged at 30d (or instant 1-click Shred)\n• 100% hard-deleted on user Delete"]
    end
```

* **UI Trust Signals:** Update the `App.jsx` footer from `"Privacy & 30-Day Retention"` to `"Privacy & Data Control"`, add an **`[✓] Unpublished / Confidential Draft`** checkbox on `SetupPanel.jsx`, add a **"Shred Raw PDF Binary Now (Keep Matrix & Citations)"** action per session, and display the **🔒 Anti-Scoop & Zero-Training Guarantee** badge above uploads and Manuscript Studio.

---

## 9. Database Schema, API Routers & Phased Rollout Roadmap

### 9.1 New & Updated Database Models (`backend/models.py`)
1. **`UserModel` 5-Counter Entitlement Wallet:**
   * Keep `full_review_credits` (Matrix Buckets) & `free_quick_runs_remaining`, and add `search_credits`, `studio_credits`, `audit_credits`, `studio_pass_expires_at`, plus `student_verified`, `student_verified_until`, and `student_institution`.
   * Any PayU/Razorpay verified checkout in `subscription_service.py` atomically increments the relevant counters—meaning standalone passes (`mod_*`) and all-in-one bundles (`pack_*`, `pro_*`, `thesis_*`) share one unified checkout/webhook pipeline.
2. **`ResearchProjectModel` (`research_projects`):** `id`, `user_id`, `title`, `overarching_topic`, `subtopics_json`, `meta_synthesis_json`, `prisma_stats_json`, `created_at`, `updated_at`. Add nullable `project_id`, `subtopic_label`, `custom_columns_json` (persisting custom comparative summaries, Lock 4 verified table rows, and pinned column metadata), and `custom_queries_remaining` to `SessionModel`.
3. **`LibraryPaperModel` (`library_papers`):** `id`, `user_id`, `project_id`, `tier` (`tier1_matrix` | `tier2_fulltext` | `tier3_metadata`), `cite_key`, `title`, `authors_json`, `publication_year`, `venue`, `doi`, `arxiv_id`, `openalex_id`, `pdf_url`, `abstract`, `tldr`, `file_sha256`, `is_confidential`, `matrix_json`, `tags_json`, `source_session_id`, `created_at`.
4. **`PaperPassageModel` (`paper_passages`):** `id`, `library_paper_id`, `user_id`, `source_page`, `chunk_index`, `section_hint`, `passage_text`, `token_count`, `embedding_json`.
5. **`ManuscriptModel` (`manuscripts`):** `id`, `user_id`, `project_id`, `session_id`, `title`, `citation_style`, `content_markdown`, `cited_paper_ids_json`, `last_audit_json`, `word_count`, `created_at`, `updated_at`.
6. **`GlobalMatrixCacheModel` (`global_matrix_cache`) & `GlobalCustomFactCacheModel` (`global_custom_fact_cache`):** Zone 1 content-addressed public caches storing Columns 1–19 (`file_sha256`, `canonical_doi`, `arxiv_id`, `prompt_version`, `matrix_core_json`, `verified_claims_count`) and blind-key per-paper custom facts (`file_sha256`, one-way SHA-256 `query_hash`, `prompt_version`, `fact_json` with zero plaintext query and zero user/session identifiers).
7. **`SearchCacheModel` & `AuditClaimCacheModel`:** Backs Caching Layers 2 and 3.

### 9.2 New Backend Routers & Services + Frontend Components

* **New Backend Services (`backend/services/`):**
  * `paper_search_service.py` (OpenAlex, Semantic Scholar, arXiv, Europe PMC + Unpaywall OA + Snowballing graph math)
  * `retrieval_index_service.py` (CPU PyMuPDF passage chunking + BM25/cosine ranking for Studio & Custom Fact/Column snippet retrieval + abstract auto-clustering)
  * `citation_service.py` (Deterministic APA 7th, IEEE, Vancouver/Nature, Harvard, MLA, BibTeX/RIS formatter + sentence citation parser)
  * `prisma_service.py` (Deterministic PRISMA 2020 SVG & protocol table generator)
  * Updates to `gemini_service.py` (`extract_custom_column_batch()` returning cross-paper summary + Lock-4-verified comparative rows) & `export_service.py` (including pinned Custom Columns in `.xlsx`, `.docx`, and `.md`)
* **New Backend Routers (`backend/routers/`):**
  * `search.py` (`/api/search/papers`, `/api/search/triage`, `/api/search/snowball`)
  * `projects.py` (`/api/projects`, `/blueprint`, `/auto-cluster`, `/meta-synthesis`, `/prisma`)
  * `library.py` (`/api/library`, `/import-bib`, `/bulk-pdf`, `/promote`)
  * `manuscripts.py` (`/api/manuscripts`, `/recommend-citation`, `/draft-section`, `/audit-citations`, `/export`)
  * Updates to `analysis.py` (`POST /api/sessions/{session_id}/custom-column` & `POST /api/sessions/{session_id}/custom-column/{col_id}/pin` across Quick & Full modes) and `users.py` / `billing.py` for 2-path Student ID Verification and 5-counter wallet display.
* **New Frontend Components (`frontend/src/components/`):**
  * `PaperSearchPanel.jsx` (Semantic Search + Abstract Triage inside `SetupPanel.jsx`)
  * `ProjectSubtopicBoard.jsx` (Flexible `1..N` Sub-Topic Kanban & Blueprint Manager)
  * `CustomFactExplorer.jsx` + `MatrixTable.jsx` toolbar (`+ Ask Custom Fact / Generate Column` in Quick & Full modes with Summary Card, Lock 4 Comparative Table & 1-click Pin to Matrix)
  * `ReferenceLibraryDrawer.jsx` (Cross-session 100–500+ paper Tier 1/2/3 manager + `.bib`/`.ris`/bulk PDF import)
  * `ManuscriptStudio.jsx` (5th Workspace Tab: Academic Editor + `@cite` palette + Matrix Split Screen + "Find Supporting Paper" + Reviewer #2 Audit panel)
  * `PrismaAndSnowballPanel.jsx` (PRISMA 2020 SVG exporter + Missing Seminal Paper detector)
  * Updates to `BillingModal.jsx` (Tier A/B/C modular + bundle tabs & Student ID Verification flow) and `App.jsx` (Lifetime history + Privacy & Data Control modal).

### 9.3 4-Phase Engineering Rollout Sequence

| Phase | Deliverables | Key Milestone & Impact |
|---|---|---|
| **Phase 1: AI Governance, 5-Layer Cache Foundation & Federated Search** | • Upgrade `GEMINI_API_KEY` to Paid Tier 1 + disable lossy fallback truncation<br>• `GlobalMatrixCacheModel` (Zone 1/2 Dual-Zone Privacy Wall) + `SearchCacheModel`<br>• `paper_search_service.py` + expanded `url_import_service.py` + `PaperSearchPanel.jsx`<br>• Update `storage_service.py` (keep compressed `page_texts_json` forever; shred `.pdf` binary at 30d or 1-click) | Immediate user acquisition via Search; `~95%` cost reduction on cached public papers; lifetime account history |
| **Phase 2: Flexible `1..N` Sub-Topics & 3-Tier Reference Library** | • `ResearchProjectModel`, `LibraryPaperModel`, `PaperPassageModel`<br>• `projects.py` & `library.py` (Top-Down Blueprint, Bottom-Up Auto-Clustering, CPU PyMuPDF Tier 2 & `.bib`/`.ris` Tier 3)<br>• `ProjectSubtopicBoard.jsx` + `ReferenceLibraryDrawer.jsx` | Enables full thesis & large-survey workflows (`100–500+` papers across `1..N` sub-topics at `₹0` LLM indexing cost) |
| **Phase 3: Manuscript Studio & Custom Verified Fact/Column Generator** | • `ManuscriptModel`, `citation_service.py`, `retrieval_index_service.py`, `manuscripts.py`<br>• `ManuscriptStudio.jsx` (`@cite` palette, 2-Stage "Find Supporting Paper", live APA/IEEE/Vancouver/BibTeX, `.docx`/`.tex` export)<br>• **Custom Fact/Column Generator** (`custom-column` endpoint, `CustomFactExplorer.jsx`, Lock 4 verification & dynamic `export_service.py` columns in Quick + Full Mode) | Converts SciMatrix into a daily writing workspace (`< 1.5s` citation lookup) + breaks the fixed 8/20 column boundary at `₹0.025–₹0.12`/query |
| **Phase 4: Moat Shield, Student Verification & Modular/Bundled Billing** | • Reviewer #2 Claim-Citation Integrity Auditor + Layer 3 Sentence-Hash Diff Cache<br>• Citation Snowballing + `prisma_service.py` (`PrismaAndSnowballPanel.jsx`)<br>• 5-Counter Entitlement Wallet, Tier A/B/C `BILLING_PACKAGES`, 2-Path Student Verification & `BillingModal.jsx` | Completes all 4 moats + launches flexible Pay-As-You-Go & Bundle monetization at `71%–96%` margins |

---

## 10. Verification & Acceptance Strategy

1. **Automated Backend Verification (`pytest`):**
   * Unit tests for Dual-Zone Cache isolation (verifying confidential/unpublished PDFs and `user_id`/`topic` never touch `GlobalMatrixCacheModel`).
   * Unit tests for `storage_service.py` (verifying 30-day binary deletion preserves compressed `page_texts_json` and `matrix_json`).
   * Unit tests for `paper_search_service.py`, `citation_service.py` (APA/IEEE/Vancouver/BibTeX deterministic output), and `retrieval_index_service.py` (150-paper CPU chunking + Stage 1/2 verification).
   * Unit & integration tests for the **Custom Verified Fact/Column Generator** (2-stage `page_texts_json` snippet retrieval, strict `null` when absent, Lock 4 quote verification, Quick + Full Mode availability, quota tracking, and dynamic `.xlsx`/`.docx`/`.md` exports).
   * Billing & Entitlement Wallet tests covering Tier A/B/C packages, 1-time `welcome_full_29` guard, and 30% Student ID discount enforcement.
2. **Frontend & End-to-End Flow Verification (`npm run build`):**
   * Query -> Abstract Triage -> Sub-Topic Auto-Cluster -> 20-Col Matrix (`GlobalMatrixCache` hit vs. miss) -> Custom Verified Fact/Column Query & Pin -> Manuscript Studio (`@cite` + "Find Supporting Paper" + Reviewer #2 Audit + PRISMA SVG) -> `.docx` & `.bib` export.
