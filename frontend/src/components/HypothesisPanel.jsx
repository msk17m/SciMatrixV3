import React from "react";

export default function HypothesisPanel({
  hypothesis,
  stressTest,
  sessionMode,
  topic,
  rerunsRemaining,
  stressTestsRemaining,
  isProcessing,
  onTopicChange,
  onResynthesize,
  onRefreshStressTest,
}) {
  if (!hypothesis) {
    return (
      <article className="info-card" style={{ textAlign: "center", padding: "32px 24px" }}>
        <h4 style={{ fontSize: "1.05rem", marginBottom: "8px" }}>
          No Tentative Hypothesis Generated Yet
        </h4>
        <p style={{ maxWidth: "520px", margin: "0 auto 16px" }}>
          Generate a grounded Tentative Hypothesis, Rationale, and Measurable Research Objectives from your extracted Study Matrices.
        </p>
        {onResynthesize && (
          <button
            type="button"
            className="btn-primary"
            style={{ width: "auto", margin: "0 auto" }}
            disabled={isProcessing}
            onClick={onResynthesize}
          >
            {isProcessing ? "Formulating Hypothesis..." : "⚡ Formulate Hypothesis & Stress-Test Now"}
          </button>
        )}
      </article>
    );
  }

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: "20px" }}>
      <article className="hypothesis-hero">
        <div
          style={{
            display: "flex",
            justifyContent: "space-between",
            alignItems: "center",
            marginBottom: "12px",
            flexWrap: "wrap",
            gap: "10px",
          }}
        >
          <div style={{ display: "flex", alignItems: "center", gap: "10px", flexWrap: "wrap" }}>
            <span className="pill-badge emerald">Stage 3 · Falsifiable Research Formulation</span>
            <h3>Proposed Tentative Hypothesis</h3>
          </div>
          <span className="pill-badge">
            {(hypothesis.research_objectives || []).length} Measurable Objectives
          </span>
        </div>

        {sessionMode === "full" && (
          <div style={{ display: "flex", gap: "10px", flexWrap: "wrap", marginBottom: "16px" }}>
            <input
              type="text"
              className="input-field"
              style={{ flex: "1 1 280px" }}
              value={topic}
              onChange={(e) => onTopicChange(e.target.value)}
              placeholder="Refine research angle before re-synthesizing..."
              disabled={isProcessing}
              aria-label="Refine Research Topic for Re-Synthesis"
            />
            <button
              type="button"
              className="btn-secondary"
              disabled={isProcessing || !topic.trim()}
              onClick={onResynthesize}
            >
              {isProcessing
                ? "Re-Synthesizing..."
                : `↻ Re-Synthesize on Cached Matrices (${rerunsRemaining} Free Left)`}
            </button>
          </div>
        )}

        <div className="hypothesis-statement">{hypothesis.tentative_hypothesis}</div>
        <p style={{ fontSize: "0.88rem", color: "var(--text-secondary)", lineHeight: 1.65 }}>
          <strong>Grounded Rationale:</strong> {hypothesis.rationale}
        </p>
      </article>

      <article className="info-card">
        <div className="section-label">
          <span>Measurable Research Objectives</span>
          <span>Actionable experimental &amp; analytical aims</span>
        </div>
        <div style={{ display: "flex", flexDirection: "column", gap: "10px", marginTop: "6px" }}>
          {(hypothesis.research_objectives || []).map((obj, i) => (
            <div key={i} className="objective-row-card">
              <span className="objective-index-badge">Aim {i + 1}</span>
              <span style={{ flex: 1 }}>{obj}</span>
            </div>
          ))}
        </div>
      </article>

      {sessionMode === "full" && (
        <article className="stress-card">
          <div
            style={{
              display: "flex",
              justifyContent: "space-between",
              alignItems: "center",
              marginBottom: "14px",
              flexWrap: "wrap",
              gap: "10px",
            }}
          >
            <div>
              <span className="pill-badge" style={{ background: "var(--danger-soft)", color: "var(--danger)", marginBottom: "6px" }}>
                Adversarial Peer Review Simulation
              </span>
              <h4 style={{ color: "var(--danger)", fontSize: "1.05rem", fontFamily: "var(--font-heading)" }}>
                &ldquo;Devil&apos;s Advocate&rdquo; Peer-Review Stress-Test
              </h4>
              <div style={{ fontSize: "0.77rem", color: "var(--text-muted)" }}>
                Audits your hypothesis for confounding variables, methodological flaws, and falsifiability
              </div>
            </div>
            <button
              type="button"
              className="btn-secondary"
              onClick={onRefreshStressTest}
              disabled={isProcessing || (stressTestsRemaining ?? 0) <= 0}
            >
              {isProcessing ? "Auditing..." : `↻ Refresh Peer Critique (${stressTestsRemaining ?? 0} Left)`}
            </button>
          </div>

          {stressTest ? (
            <>
              <div className="stress-verdict-banner">
                <strong>Overall Reviewer #2 Verdict:</strong> {stressTest.overall_peer_review_verdict}
              </div>
              <div style={{ display: "flex", flexDirection: "column", gap: "10px" }}>
                {(stressTest.confounding_pitfalls || []).map((pit, idx) => (
                  <div key={idx} className="pitfall-item">
                    <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: "8px", flexWrap: "wrap", marginBottom: "6px" }}>
                      <div style={{ fontWeight: 700, fontSize: "0.88rem", color: "var(--danger)" }}>
                        Pitfall {idx + 1}: {pit.title}
                      </div>
                      <span className={`badge ${pit.severity === "Critical" ? "badge-red" : "badge-amber"}`}>
                        {pit.severity} Risk
                      </span>
                    </div>
                    <div style={{ fontSize: "0.82rem", color: "var(--text-secondary)", marginBottom: "8px", lineHeight: 1.55 }}>
                      <strong>Reviewer Critique:</strong> {pit.critique}
                    </div>
                    <div style={{ fontSize: "0.82rem", color: "var(--emerald)", fontWeight: 600, lineHeight: 1.5 }}>
                      <strong>Defense / Mitigation Strategy:</strong> {pit.mitigation_strategy}
                    </div>
                  </div>
                ))}
              </div>
              <div className="falsification-box">
                <strong>Decisive Falsification Experiment:</strong> {stressTest.falsification_test}
              </div>
            </>
          ) : (
            <p style={{ fontSize: "0.84rem", color: "var(--text-muted)" }}>
              No peer critique attached to the current hypothesis yet. Click &ldquo;Refresh Peer Critique&rdquo; above.
            </p>
          )}
        </article>
      )}
    </div>
  );
}
