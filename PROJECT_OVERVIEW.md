# Project Overview — SciMatrix SaaS

## 1. Product Purpose

**SciMatrix** transforms dense collections of academic manuscripts (`2` to `20` PDFs per session) into a page-grounded **20-Column Literature Review Matrix**, **Cross-Paper Synthesis** (Thematic Clusters, Empirical Disagreements, and Triangulated Research Gaps), **Tentative Hypothesis & Measurable Objectives**, and a **"Devil's Advocate" Peer-Review Stress-Test**.

## 2. Core Problem Solved

Graduate students, PhD scholars, postdoctoral researchers, and faculty spend 15–30 hours manually reading, tabulating, and cross-checking literature for thesis chapters, systematic reviews, and grant proposals. Generic chat LLMs hallucinate citations, fabricate missing metrics, waste context tokens on trailing bibliography pages, and cannot produce structured, auditable multi-paper comparison matrices.

SciMatrix solves this with:
- Deterministic PDF pre-filtering that removes `References` / `Bibliography` bloat while preserving post-reference `Appendices`.
- Strict nullable 20-column structured extraction where absent facts return explicit `null`.
- Verbatim page-attributed evidence tuples verified deterministically against extracted PDF page text (`Lock 4`), with honest labeling (`Visual Extraction`) for pure scanned PDFs.
- Zero-fake-fallback reliability: missing or failing AI credentials return clear errors and automatically refund reserved user credits.

## 3. Target Users

- **Primary:** Master's/PhD scholars, medical/biomedical fellows, CS/ML researchers, and university faculty in India and globally.
- **Secondary:** Institutional research labs and R&D teams preparing technical literature audits.

## 4. Commercial SaaS Model (INR)

| Plan / Package | Code | Price (INR) | Entitlements |
|---|---|---|---|
| **Complimentary Quick Trial** | `free_trial` | `₹0` | `1` run unlocked after email verification (`2–3` papers, `8` core columns, synthesis & hypothesis preview) |
| **Single Full Review** | `single_full_19` | `₹19` (promo, reg `₹49`) | `1` Full Review credit (`2–20` papers, all `20` columns, `2` free Re-Synthesize runs, `2` Stress-Test critiques, all `4` exports) |
| **Scholar 5-Review Pack** | `pack_5_99` | `₹99` (promo, reg `₹199`) | `5` non-expiring Full Review credits |
| **Pro Researcher Monthly** | `pro_monthly_299` | `₹299 / month` | `15` Full Reviews/month + **Unlimited** Quick Reviews + all `4` exports |

## 5. Primary User Workflows

1. **Onboarding & Trial Activation:** Register -> Verify email via cryptographic link -> Receive `1` free Quick Review run.
2. **Manuscript Ingestion:** Select Quick (`2–3` papers) or Full (`2–20` papers) mode -> Enter proposed research topic -> Drag-and-drop PDFs or import open-access arXiv/repository URLs.
3. **3-Stage Parallel Analysis:** Engine reserves entitlement -> Extracts 20-column matrices in parallel (reusing same-user SHA-256 content cache when applicable) -> Synthesizes clusters, conflicts, and gaps -> Formulates hypothesis & peer critique (while user optionally plays the `Chai & Citations Runner` mini-game).
4. **Verification & Iteration:** Click any quote badge in the sticky 20-column table to inspect verbatim PDF excerpts -> Refine research angle and run up to `2` free Re-Synthesize passes on cached matrices -> Refresh peer-review stress-test.
5. **Thesis Export & History:** Download `.xlsx`, `.docx`, `.md`, or `.bib` reports; revisit or delete past sessions from the History drawer at any time.

