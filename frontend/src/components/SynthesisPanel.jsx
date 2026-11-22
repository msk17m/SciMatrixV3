import React from "react";

export default function SynthesisPanel({
  synthesis,
  synthesisStale,
  isProcessing = false,
  onResynthesize,
}) {
  const clusters = synthesis?.clusters || [];
  const disagreements = synthesis?.disagreements || [];
  const gaps = synthesis?.gaps || [];
  const totalInsights = clusters.length + disagreements.length + gaps.length;

  return (
    <div className="synthesis-root" style={{ display: "flex", flexDirection: "column", gap: "22px" }}>
      {synthesisStale && (
        <div className="alert-banner warning">
          <span>
            Papers in this session were modified after synthesis ran. Click &ldquo;Refresh Cross-Synthesis &amp; Hypothesis&rdquo; to update clusters, conflicts, and gaps.
          </span>
          {onResynthesize && (
            <button
              type="button"
              className="btn-secondary"
              disabled={isProcessing}
              onClick={onResynthesize}
            >
              {isProcessing ? "Synthesizing..." : "Refresh Synthesis"}
            </button>
          )}
        </div>
      )}

      {/* Top Synthesis Telemetry & Quick Refresh Bar */}
      <div className="synthesis-summary-bar">
        <div className="synthesis-kpi-group">
          <div className="synthesis-kpi-pill cluster">
            <span className="kpi-num">{clusters.length}</span>
            <span className="kpi-lbl">Thematic Clusters</span>
          </div>
          <div className="synthesis-kpi-pill conflict">
            <span className="kpi-num">{disagreements.length}</span>
            <span className="kpi-lbl">Empirical Disagreements</span>
          </div>
          <div className="synthesis-kpi-pill gap">
            <span className="kpi-num">{gaps.length}</span>
            <span className="kpi-lbl">Triangulated Research Gaps</span>
          </div>
        </div>

        {onResynthesize && (
          <button
            type="button"
            className="btn-secondary"
            disabled={isProcessing}
            onClick={onResynthesize}
          >
            {isProcessing
              ? "Synthesizing Corpus..."
              : totalInsights === 0
              ? "⚡ Generate Cross-Synthesis & Hypothesis Now"
              : "↻ Re-Synthesize Corpus"}
          </button>
        )}
      </div>

      {totalInsights === 0 && (
        <article className="info-card" style={{ textAlign: "center", padding: "28px 24px" }}>
          <h4 style={{ fontSize: "1.05rem", marginBottom: "8px" }}>
            Cross-Synthesis Ready to Generate
          </h4>
          <p style={{ maxWidth: "560px", margin: "0 auto 16px" }}>
            Your paper matrices are extracted and verified. Click below to synthesize thematic clusters, empirical contradictions, and triangulated research gaps across all extracted papers.
          </p>
          {onResynthesize && (
            <button
              type="button"
              className="btn-primary"
              style={{ width: "auto", margin: "0 auto" }}
              disabled={isProcessing}
              onClick={onResynthesize}
            >
              {isProcessing ? "Synthesizing..." : "⚡ Generate Cross-Synthesis & Hypothesis"}
            </button>
          )}
        </article>
      )}

      {/* 1. Thematic & Methodological Clusters */}
      <section className="deferred-section">
        <div className="section-label">
          <span>1 · Thematic &amp; Methodological Clusters ({clusters.length})</span>
          <span>Grouped by shared paradigm, delivery mechanism &amp; domain</span>
        </div>
        <div className="cards-grid subgrid-cards">
          {clusters.map((c, i) => (
            <article key={i} className="info-card cluster-card">
              <header className="card-header-block">
                <span className="pill-badge" style={{ marginBottom: "6px" }}>
                  Cluster {i + 1} · {(c.paper_titles || []).length} Papers
                </span>
                <h4>{c.cluster_name}</h4>
                <div className="card-theme-subtitle">
                  Shared Theme: {c.shared_theme}
                </div>
              </header>
              <p className="card-body-copy">{c.description}</p>
              <footer className="card-footer-tags">
                {(c.paper_titles || []).map((pt, pIdx) => (
                  <span key={pIdx} className="paper-tag-chip" title={pt}>
                    {pt.length > 58 ? `${pt.slice(0, 56)}…` : pt}
                  </span>
                ))}
              </footer>
            </article>
          ))}
        </div>
      </section>

      {/* 2. Cross-Paper Disagreements & Contradictions */}
      <section className="deferred-section">
        <div className="section-label">
          <span>2 · Cross-Paper Disagreements &amp; Empirical Contradictions ({disagreements.length})</span>
          <span>Methodological tensions &amp; conflicting findings</span>
        </div>
        {disagreements.length === 0 ? (
          <article className="info-card">
            <p>No direct empirical contradictions were identified across the uploaded manuscripts.</p>
          </article>
        ) : (
          <div className="cards-grid subgrid-cards">
            {disagreements.map((d, i) => (
              <article key={i} className="info-card conflict-card">
                <header className="card-header-block">
                  <span className="pill-badge" style={{ background: "var(--danger-soft)", color: "var(--danger)", marginBottom: "6px" }}>
                    ⚡ Empirical / Methodological Conflict {i + 1}
                  </span>
                  <h4>{d.dimension}</h4>
                  <div className="conflict-vs-pill">
                    <span>{d.paper_a}</span>
                    <strong className="vs-badge">VS</strong>
                    <span>{d.paper_b}</span>
                  </div>
                </header>
                <p className="card-body-copy">{d.conflict_description}</p>
              </article>
            ))}
          </div>
        )}
      </section>

      {/* 3. Triangulated Research Gaps */}
      <section className="deferred-section">
        <div className="section-label">
          <span>3 · Triangulated Research Gaps ({gaps.length})</span>
          <span>Derived from stated limitations, negative results &amp; future work</span>
        </div>
        <div className="cards-grid subgrid-cards">
          {gaps.map((g, i) => (
            <article key={i} className="info-card gap-card">
              <header className="card-header-block">
                <span className="pill-badge emerald" style={{ marginBottom: "6px" }}>
                  Research Gap {i + 1}
                </span>
                <h4>{g.gap_title}</h4>
              </header>
              <div>
                <p className="card-body-copy" style={{ marginBottom: "10px" }}>{g.gap_description}</p>
                <div className="gap-evidence-box">
                  <strong>Grounded Evidence:</strong> {g.supporting_evidence}
                </div>
              </div>
              <footer className="gap-direction-box">
                <strong>Hypothesis Direction:</strong> {g.direction_for_hypothesis}
              </footer>
            </article>
          ))}
        </div>
      </section>
    </div>
  );
}
