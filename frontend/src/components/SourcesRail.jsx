import React, { useMemo, useState } from "react";

const CLUSTER_COLORS = ["#2563eb", "#0d9488", "#7c3aed", "#d97706", "#db2777", "#0891b2"];

const GROUNDED_KEYS = [
  "research_question",
  "core_method_or_approach",
  "dataset_or_domain",
  "evaluation_metrics",
  "baselines_compared",
  "key_results_or_findings",
  "main_claimed_contribution",
  "key_assumptions",
  "negative_results_or_failures",
  "stated_limitations",
];

function getFirstAuthor(matrix, fallbackName) {
  if (Array.isArray(matrix?.authors) && matrix.authors.length > 0) {
    const first = String(matrix.authors[0] || "").trim();
    const last = first.split(/\s+/).slice(-1)[0];
    return matrix.authors.length > 1 ? `${last} et al.` : last;
  }
  return fallbackName ? String(fallbackName).replace(/\.pdf$/i, "").slice(0, 22) : "Source";
}

function getVerifiedCount(matrix) {
  if (!matrix) return 0;
  return GROUNDED_KEYS.reduce((acc, k) => acc + (matrix[k]?.verified ? 1 : 0), 0);
}

export default function SourcesRail({
  papers = [],
  matrices = [],
  maxPapers = 20,
  selectedPaperIdx = 0,
  onSelectPaper,
  onOpenUpload,
  onOpenProjects,
  onOpenLibrary,
  onOpenHistory,
  onOpenPrismaSnowball,
  onOpenFaq,
  activeProject = null,
  activeSubtopic = "",
  viewMode = "workspace",
  activeTab = "matrix",
  onCloseMobile,
}) {
  const [query, setQuery] = useState("");
  const [riskFilter, setRiskFilter] = useState("all"); // "all" | "Low" | "Medium" | "High"

  const sourceItems = useMemo(() => {
    const count = Math.max(matrices.length, papers.length);
    const items = [];
    for (let idx = 0; idx < count; idx += 1) {
      const m = matrices[idx] || null;
      const p = papers[idx] || null;
      const title = m?.paper_title || p?.filename || `Paper ${idx + 1}`;
      const author = getFirstAuthor(m, p?.filename);
      const year = m?.publication_year || "n.d.";
      const risk = m?.methodological_rigor_score?.risk_level || "Medium";
      const verifiedCount = getVerifiedCount(m);
      const studyType = m?.study_type || (m ? "Empirical" : "Uploaded PDF");
      items.push({
        idx,
        title,
        author,
        year,
        risk,
        verifiedCount,
        studyType,
        hasMatrix: Boolean(m),
        accent: CLUSTER_COLORS[idx % CLUSTER_COLORS.length],
        pages: p?.page_count || null,
      });
    }
    return items;
  }, [matrices, papers]);

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    return sourceItems.filter((item) => {
      if (riskFilter !== "all" && item.risk !== riskFilter) return false;
      if (!q) return true;
      return (
        item.title.toLowerCase().includes(q) ||
        item.author.toLowerCase().includes(q) ||
        String(item.year).includes(q) ||
        item.studyType.toLowerCase().includes(q) ||
        `p${item.idx + 1}` === q
      );
    });
  }, [sourceItems, query, riskFilter]);

  const handleSelect = (idx) => {
    if (onSelectPaper) onSelectPaper(idx);
    if (onCloseMobile) onCloseMobile();
  };

  return (
    <aside className="sources-rail" aria-label="Research Sources & Collections">
      {/* Header */}
      <div className="rail-header">
        <div className="rail-header-title">
          <span>Sources</span>
          <span className="rail-count-chip">
            {sourceItems.length}/{maxPapers}
          </span>
        </div>
        <div style={{ display: "flex", alignItems: "center", gap: "6px" }}>
          <button
            type="button"
            className={`rail-add-btn ${viewMode === "upload" ? "active" : ""}`}
            onClick={() => {
              onOpenUpload && onOpenUpload();
              onCloseMobile && onCloseMobile();
            }}
          >
            <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.4" aria-hidden="true">
              <path d="M12 5v14M5 12h14" />
            </svg>
            Add
          </button>
          {onCloseMobile && (
            <button
              type="button"
              className="btn-remove"
              onClick={onCloseMobile}
              aria-label="Close Sources drawer"
              title="Close Sources drawer"
            >
              ✕
            </button>
          )}
        </div>
      </div>

      {/* Active Project Context Pill */}
      {activeProject && (
        <button
          type="button"
          className="rail-project-banner"
          onClick={onOpenProjects}
          title="Open Multi-Sub-Topic Project Board"
        >
          <span className="rail-project-kicker">Project</span>
          <span className="rail-project-name">
            {activeProject.title}
            {activeSubtopic ? ` · ${activeSubtopic}` : ""}
          </span>
        </button>
      )}

      {/* Quick Filter Search */}
      <div className="rail-search-wrap">
        <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
          <circle cx="11" cy="11" r="8" />
          <path d="m21 21-4.3-4.3" />
        </svg>
        <input
          type="search"
          className="rail-search-input"
          placeholder="Filter papers, author, P1..."
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          aria-label="Filter loaded sources"
        />
      </div>

      {/* Rigor Filter Segmented Strip */}
      {matrices.length > 0 && (
        <div className="rail-filter-strip" role="group" aria-label="Filter sources by rigor risk">
          {[
            { id: "all", label: "All" },
            { id: "Low", label: "Low Risk" },
            { id: "Medium", label: "Med" },
            { id: "High", label: "High" },
          ].map((f) => (
            <button
              key={f.id}
              type="button"
              className={`rail-filter-chip ${riskFilter === f.id ? "active" : ""}`}
              onClick={() => setRiskFilter(f.id)}
            >
              {f.label}
            </button>
          ))}
        </div>
      )}

      {/* Paper Source List */}
      <div className="rail-sources-list">
        {sourceItems.length === 0 ? (
          <div className="rail-empty-state">
            <div className="rail-empty-icon" aria-hidden="true">
              <svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6">
                <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" />
                <path d="M14 2v6h6M12 18v-6M9 15h6" />
              </svg>
            </div>
            <div className="rail-empty-title">No papers loaded yet</div>
            <p className="rail-empty-desc">
              Upload 2–20 PDFs, search 250M+ works, or import from your Reference Library.
            </p>
            <button type="button" className="btn-primary" style={{ padding: "8px 14px", fontSize: "0.78rem" }} onClick={onOpenUpload}>
              + Add Research Sources
            </button>
          </div>
        ) : filtered.length === 0 ? (
          <div className="rail-empty-state">
            <div className="rail-empty-title">No matching sources</div>
            <button
              type="button"
              className="studio-ghost-btn"
              onClick={() => {
                setQuery("");
                setRiskFilter("all");
              }}
            >
              Reset filter
            </button>
          </div>
        ) : (
          filtered.map((item) => {
            const isSelected = item.idx === selectedPaperIdx;
            const riskDotClass =
              item.risk === "Low" ? "emerald" : item.risk === "High" ? "red" : "amber";
            return (
              <button
                key={item.idx}
                type="button"
                className={`source-card-item ${isSelected ? "selected" : ""}`}
                onClick={() => handleSelect(item.idx)}
                title={item.title}
              >
                <span className="source-accent-bar" style={{ background: item.accent }} aria-hidden="true" />
                <div className="source-card-body">
                  <div className="source-card-top">
                    <span className="source-idx-badge">P{item.idx + 1}</span>
                    <span className="source-meta-inline">
                      {item.author} · {item.year}
                    </span>
                    {item.hasMatrix && (
                      <span
                        className={`risk-dot ${riskDotClass}`}
                        title={`Methodological Rigor Risk: ${item.risk}`}
                      />
                    )}
                  </div>
                  <div className="source-card-title">{item.title}</div>
                  <div className="source-card-foot">
                    <span>{item.studyType}</span>
                    {item.hasMatrix ? (
                      <span className="source-verified-mini">✓ {item.verifiedCount} Lock-4</span>
                    ) : item.pages ? (
                      <span>{item.pages}p</span>
                    ) : null}
                  </div>
                </div>
              </button>
            );
          })
        )}
      </div>

      {/* Collections & Tools Footer */}
      <nav className="rail-collections-nav" aria-label="Workspace Collections">
        <div className="rail-section-kicker">Collections &amp; Tools</div>
        <button type="button" className="rail-nav-link" onClick={onOpenProjects}>
          <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
            <path d="M3 7a2 2 0 0 1 2-2h5l2 2h7a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z" />
          </svg>
          <span>Projects &amp; Sub-Topics</span>
        </button>
        <button type="button" className="rail-nav-link" onClick={onOpenLibrary}>
          <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
            <path d="M4 19.5A2.5 2.5 0 0 1 6.5 17H20" />
            <path d="M6.5 2H20v20H6.5A2.5 2.5 0 0 1 4 19.5v-15A2.5 2.5 0 0 1 6.5 2z" />
          </svg>
          <span>Reference Library</span>
        </button>
        <button type="button" className="rail-nav-link" onClick={onOpenHistory}>
          <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
            <circle cx="12" cy="12" r="10" />
            <path d="M12 6v6l4 2" />
          </svg>
          <span>Session History</span>
        </button>
        <button type="button" className="rail-nav-link" onClick={onOpenPrismaSnowball}>
          <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
            <path d="M6 3v12" />
            <circle cx="18" cy="6" r="3" />
            <circle cx="6" cy="18" r="3" />
            <path d="M18 9a9 9 0 0 1-9 9" />
          </svg>
          <span>PRISMA &amp; Snowball</span>
        </button>
        <button
          type="button"
          className={`rail-nav-link ${viewMode === "workspace" && activeTab === "faq" ? "active" : ""}`}
          onClick={() => {
            onOpenFaq && onOpenFaq();
            onCloseMobile && onCloseMobile();
          }}
        >
          <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
            <circle cx="12" cy="12" r="10" />
            <path d="M9.09 9a3 3 0 0 1 5.83 1c0 2-3 3-3 3" />
            <path d="M12 17h.01" />
          </svg>
          <span>FAQ &amp; Researcher Guide</span>
        </button>
      </nav>
    </aside>
  );
}
