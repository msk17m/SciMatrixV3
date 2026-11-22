import React, { useMemo, useState } from "react";

const FAQ_CATEGORIES = [
  { id: "all", label: "All Topics" },
  { id: "verification", label: "Lock-4 & Accuracy" },
  { id: "workflow", label: "20-Paper & Sub-Topics" },
  { id: "custom", label: "Custom Verified Facts" },
  { id: "privacy", label: "Privacy & Anti-Scoop" },
  { id: "pricing", label: "Pricing & Credits" },
  { id: "exports", label: "Exports & Citations" },
];

const FAQ_ITEMS = [
  {
    id: "lock-4-how",
    category: "verification",
    question: "How does SciMatrix prevent AI hallucinations compared to general chat tools?",
    answer:
      "SciMatrix enforces a 4-Lock Zero-Hallucination pipeline: (1) Deterministic decoding at temperature=0.0 with strict XML document boundaries; (2) Nullable 20-column schema that outputs explicit nulls rather than fabricating missing statistics; (3) Click-to-Verify evidence tuples pairing every key claim with a PDF page number and exact verbatim sentence; and (4) A deterministic Python substring verifier (Lock 4) that checks every quote directly against the PyMuPDF text layer.",
  },
  {
    id: "scanned-pdfs",
    category: "verification",
    question: "What happens if I upload scanned PDFs or figure-heavy manuscripts?",
    answer:
      "SciMatrix never falsely labels OCR-less extractions as Verified. Pure scanned PDFs without an embedded text layer are processed multimodally and transparently tagged as 'Visual Extraction' so you know to inspect the cited page directly. In Full Review mode, SciMatrix also extracts structured trends from diagrams, plots, and tables while preserving post-reference Appendices.",
  },
  {
    id: "quick-vs-full",
    category: "workflow",
    question: "What is the difference between Quick Teaser Mode and Full Literature Review Mode?",
    answer:
      "Quick Teaser Mode analyzes 2–3 papers across 8 core matrix columns with verbatim quotes, custom fact queries, and a synthesis preview — ideal for testing a topic quickly (1 complimentary run is unlocked upon email verification). Full Literature Review Mode analyzes 2–20 papers across all 20 canonical columns, multimodal diagram/plot extraction, cross-paper thematic clusters & empirical conflict graphs, Devil's Advocate peer stress-testing, 2 free re-synthesis runs, and all 4 thesis export formats.",
  },
  {
    id: "more-than-20-papers",
    category: "workflow",
    question: "My thesis has 60+ papers. How do I organize beyond the 20-paper per-session cap?",
    answer:
      "Use Multi-Sub-Topic Projects (accessible from the Projects board in the left rail). Split your thesis into focused sub-topic sessions — for example, 20 papers on Model Architecture, 20 on Datasets, and 20 on Clinical Validation — attach each session to the same Project, and manage all references centrally in your Reference Library and Manuscript Studio.",
  },
  {
    id: "custom-facts",
    category: "custom",
    question: "What is the On-Demand Custom Verified Fact / Column Generator?",
    answer:
      "If you need a specialized parameter not covered in the fixed 20 columns (such as 'learning rate & batch size', 'LNP molar lipid ratios', or 'patient inclusion criteria'), ask it in the Custom Fact Explorer. SciMatrix extracts that parameter across every paper in your session, runs Lock-4 verbatim quote verification on each value, writes a comparative executive summary, and lets you pin it permanently as Column 21+ in your Study Matrix and exports.",
  },
  {
    id: "custom-fact-cache",
    category: "custom",
    question: "How does the Custom Fact Cache work without leaking my unpublished query?",
    answer:
      "For non-confidential public papers, SciMatrix caches per-paper custom fact extractions under a one-way cryptographic blind key (file_sha256 + SHA-256 hash of the normalized query) without ever storing your plaintext prompt in the global cache table. Because SHA-256 is one-way, nobody can browse or reverse-engineer what bespoke parameters you queried. Confidential Vault sessions bypass the global cache completely.",
  },
  {
    id: "privacy-shredding",
    category: "privacy",
    question: "How is my session data isolated, and can I delete raw PDFs immediately?",
    answer:
      "Your Zone 2 drafts, topics, and confidential uploads stay isolated to your account scope and are excluded from the global matrix cache. After your Study Matrix finishes, click 'Shred Raw PDFs Now' in the Studio panel or Export menu to permanently erase the raw .pdf binaries from storage while keeping your structured matrix, verified quotes, and citations intact.",
  },
  {
    id: "pricing-credits",
    category: "pricing",
    question: "How do credits, Pay-As-You-Go features, and refunds work?",
    answer:
      "SciMatrix separates entitlements into a transparent wallet (Matrix Credits, Search Credits, Studio Credits, and Audit Credits) so you can pay only for what you use (Single Full Review from ₹19 / ₹29) or choose a Fortnight Pass or Pro Monthly UPI AutoPay plan. If an upstream AI provider fails during analysis, your credit is automatically refunded — you are never charged for a failed run.",
  },
  {
    id: "exports-citations",
    category: "exports",
    question: "Can I export my Study Matrix and citations into Excel, Word, Markdown, or BibTeX?",
    answer:
      "Yes. Every completed session exports cleanly to Excel (.xlsx) with formatted columns and custom pinned facts, Microsoft Word (.docx) thesis tables, Markdown (.md), and standard BibTeX (.bib) reference files for LaTeX and reference managers. You can also copy individual APA or BibTeX citations in one click from the Right Reference Inspector.",
  },
  {
    id: "conflict-graph",
    category: "workflow",
    question: "How does the Signed Knowledge & Empirical Conflict Graph detect contradictions?",
    answer:
      "During Cross-Synthesis, SciMatrix identifies both shared thematic clusters (solid colored arcs) and direct empirical disagreements or methodological rigor asymmetries between papers (foreground dashed red arcs with ⚡ badges). Clicking any node or ⚡ conflict badge highlights its connected papers and lets you inspect the underlying source claims.",
  },
];

export default function FaqSection({ compact = false, onOpenAuth, onOpenBilling }) {
  const [search, setSearch] = useState("");
  const [category, setCategory] = useState("all");
  const [openIds, setOpenIds] = useState(() => new Set(["lock-4-how", "quick-vs-full"]));

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();
    return FAQ_ITEMS.filter((item) => {
      const catOk = category === "all" || item.category === category;
      if (!catOk) return false;
      if (!q) return true;
      return (
        item.question.toLowerCase().includes(q) ||
        item.answer.toLowerCase().includes(q)
      );
    });
  }, [search, category]);

  const toggleItem = (id) => {
    setOpenIds((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  };

  const expandAll = () => setOpenIds(new Set(filtered.map((i) => i.id)));
  const collapseAll = () => setOpenIds(new Set());

  return (
    <section id="faq" className={`faq-section ${compact ? "compact" : ""}`} aria-labelledby="faq-heading">
      <div className="faq-header-row">
        <div>
          <span className="studio-eyebrow">Researcher Knowledge Base</span>
          <h2 id="faq-heading" className="faq-title">
            Frequently Asked Questions
          </h2>
          <p className="faq-subtitle">
            Everything you need to know about Lock-4 quote verification, 20-column study matrices, anti-scoop privacy, and thesis exports.
          </p>
        </div>

        <div className="faq-header-actions">
          <button type="button" className="studio-ghost-btn" onClick={expandAll}>
            Expand all
          </button>
          <button type="button" className="studio-ghost-btn" onClick={collapseAll}>
            Collapse all
          </button>
        </div>
      </div>

      <div className="faq-controls-bar">
        <div className="faq-search-wrap">
          <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
            <circle cx="11" cy="11" r="8" />
            <path d="m21 21-4.3-4.3" />
          </svg>
          <input
            type="search"
            className="faq-search-input"
            placeholder="Search questions (e.g., Lock 4, scanned PDF, BibTeX, credits, privacy)..."
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            aria-label="Search frequently asked questions"
          />
          {search && (
            <button
              type="button"
              className="faq-clear-btn"
              onClick={() => setSearch("")}
              aria-label="Clear FAQ search"
            >
              ✕
            </button>
          )}
        </div>

        <div className="faq-category-row" role="tablist" aria-label="FAQ categories">
          {FAQ_CATEGORIES.map((cat) => (
            <button
              key={cat.id}
              type="button"
              role="tab"
              aria-selected={category === cat.id}
              className={`faq-cat-chip ${category === cat.id ? "active" : ""}`}
              onClick={() => setCategory(cat.id)}
            >
              {cat.label}
            </button>
          ))}
        </div>
      </div>

      {filtered.length === 0 ? (
        <div className="faq-empty">
          No matching questions found for &ldquo;{search}&rdquo;. Try clearing the search filter or switching to All Topics.
        </div>
      ) : (
        <div className="faq-accordion-list">
          {filtered.map((item) => {
            const isOpen = openIds.has(item.id);
            const catMeta = FAQ_CATEGORIES.find((c) => c.id === item.category);
            return (
              <div key={item.id} className={`faq-item ${isOpen ? "open" : ""}`}>
                <button
                  type="button"
                  className="faq-trigger"
                  aria-expanded={isOpen}
                  aria-controls={`faq-panel-${item.id}`}
                  onClick={() => toggleItem(item.id)}
                >
                  <div className="faq-trigger-text">
                    {catMeta && <span className="faq-topic-tag">{catMeta.label}</span>}
                    <span className="faq-question">{item.question}</span>
                  </div>
                  <span className="faq-chevron" aria-hidden="true">
                    <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2">
                      <path d="m6 9 6 6 6-6" />
                    </svg>
                  </span>
                </button>
                {isOpen && (
                  <div id={`faq-panel-${item.id}`} className="faq-answer-panel">
                    <p>{item.answer}</p>
                  </div>
                )}
              </div>
            );
          })}
        </div>
      )}

      {(onOpenAuth || onOpenBilling) && (
        <div className="faq-cta-strip">
          <div>
            <strong>Still have questions about your literature review workflow?</strong>
            <div className="faq-cta-sub">
              Start with 1 complimentary Quick Review after email verification or inspect flexible modular credit packs.
            </div>
          </div>
          <div style={{ display: "flex", gap: "8px", flexWrap: "wrap" }}>
            {onOpenAuth && (
              <button type="button" className="btn-primary" style={{ width: "auto" }} onClick={() => onOpenAuth("register")}>
                Start Free Trial
              </button>
            )}
            {onOpenBilling && (
              <button type="button" className="btn-secondary" onClick={onOpenBilling}>
                View Plans &amp; Credits
              </button>
            )}
          </div>
        </div>
      )}
    </section>
  );
}
