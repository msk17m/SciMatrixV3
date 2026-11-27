import React, { useEffect, useState } from "react";
import { ApiError, apiRequest, downloadExportFile, fetchProjectOverview } from "../api";
import MatrixTable from "./MatrixTable";

export default function ProjectOverviewPanel({
  user,
  projects = [],
  activeProjectId = null,
  schemaColumns = [],
  onSelectProject,
  onOpenSubtopicSession,
  onOpenIntakeBoard,
  onOpenOrchestra,
  onOpenBilling,
  onInspectQuote,
  onSelectPaper,
}) {
  const [selectedProjId, setSelectedProjId] = useState(
    activeProjectId || projects[0]?.id || ""
  );
  const [overview, setOverview] = useState(null);
  const [activeTabKey, setActiveTabKey] = useState("all"); // "all" | <session_id>
  const [loading, setLoading] = useState(false);
  const [busyAction, setBusyAction] = useState("");
  const [error, setError] = useState("");
  const [infoMsg, setInfoMsg] = useState("");
  const [exportingFmt, setExportingFmt] = useState("");

  useEffect(() => {
    if (activeProjectId && activeProjectId !== selectedProjId) {
      setSelectedProjId(activeProjectId);
    } else if (!selectedProjId && projects.length > 0) {
      setSelectedProjId(projects[0].id);
    }
  }, [activeProjectId, projects]);

  const loadOverview = async (pid = selectedProjId) => {
    if (!pid) {
      setOverview(null);
      return;
    }
    setLoading(true);
    setError("");
    try {
      const data = await fetchProjectOverview(pid);
      setOverview(data);
      const secs = data?.sections || [];
      if ((data?.combined_matrices || []).length > 0) {
        setActiveTabKey("all");
      } else if (secs.length > 0) {
        setActiveTabKey(secs[0].session_id);
      } else {
        setActiveTabKey("all");
      }
    } catch (err) {
      setError(err.message || "Failed to load Project Overview.");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    if (selectedProjId) {
      loadOverview(selectedProjId);
    }
  }, [selectedProjId]);

  const handleRunMetaSynthesis = async () => {
    if (!overview?.project?.id || busyAction) return;
    setBusyAction("meta-synthesis");
    setError("");
    setInfoMsg("");
    try {
      await apiRequest(
        `/api/projects/${encodeURIComponent(overview.project.id)}/meta-synthesis`,
        { method: "POST", body: JSON.stringify({}) }
      );
      setInfoMsg("Cross-Section Meta-Synthesis updated across all extracted section matrices.");
      await loadOverview(overview.project.id);
    } catch (err) {
      if (err instanceof ApiError && err.status === 402 && onOpenBilling) onOpenBilling();
      setError(err.message || "Meta-synthesis requires at least 2 completed section matrices.");
    } finally {
      setBusyAction("");
    }
  };

  const handleSectionExport = async (sid, fmt) => {
    if (!sid || exportingFmt) return;
    setExportingFmt(`${sid}:${fmt}`);
    setError("");
    try {
      await downloadExportFile(sid, fmt);
    } catch (err) {
      setError(err.message || `Export (${fmt}) failed.`);
    } finally {
      setExportingFmt("");
    }
  };

  if (!projects.length && !selectedProjId) {
    return (
      <div className="upload-dashboard-card" style={{ textAlign: "center", maxWidth: "620px", margin: "28px auto" }}>
        <h2>No Multi-Section Project Yet</h2>
        <p style={{ color: "var(--text-muted)", fontSize: "0.86rem", margin: "8px 0 18px" }}>
          Group 20–200+ papers into thematic sub-sections so you can compare all section matrices in one place and draft a full manuscript in Orchestra.
        </p>
        <div style={{ display: "flex", justifyContent: "center" }}>
          <button
            type="button"
            className="btn-primary"
            style={{ width: "auto", padding: "9px 18px" }}
            onClick={() => onOpenIntakeBoard && onOpenIntakeBoard(null)}
          >
            + Create Multi-Section Project
          </button>
        </div>
      </div>
    );
  }

  const sections = overview?.sections || [];
  const summary = overview?.summary || {};
  const proj = overview?.project || projects.find((p) => p.id === selectedProjId);
  const activeSection = sections.find((s) => s.session_id === activeTabKey) || null;
  const metaSynth = overview?.meta_synthesis || null;

  return (
    <div className="project-overview-wrap">
      {/* Header + Project Switcher + Primary Orchestra CTA */}
      <div className="project-overview-header">
        <div style={{ minWidth: 0, flex: "1 1 280px" }}>
          <div style={{ display: "flex", alignItems: "center", gap: "8px", flexWrap: "wrap" }}>
            <span className="studio-eyebrow">Project Matrix Overview</span>
            {projects.length > 1 && (
              <select
                className="input-field"
                style={{ width: "auto", padding: "4px 10px", fontSize: "0.78rem", fontWeight: 700 }}
                aria-label="Select Research Project"
                value={selectedProjId}
                onChange={(e) => {
                  const nextId = e.target.value;
                  setSelectedProjId(nextId);
                  const found = projects.find((p) => p.id === nextId);
                  if (found && onSelectProject) onSelectProject(found);
                }}
              >
                {projects.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.title}
                  </option>
                ))}
              </select>
            )}
          </div>
          <h2 style={{ fontFamily: "var(--font-heading)", fontSize: "clamp(1.1rem, 1.8vw, 1.38rem)", marginTop: "4px" }}>
            {proj?.title || "Research Project"}
          </h2>
          {proj?.overarching_topic && (
            <p style={{ fontSize: "0.82rem", color: "var(--text-secondary)", marginTop: "3px" }}>
              {proj.overarching_topic}
            </p>
          )}
        </div>

        <div style={{ display: "flex", gap: "8px", flexWrap: "wrap", alignItems: "center" }}>
          <button
            type="button"
            className="btn-secondary"
            onClick={() => loadOverview(selectedProjId)}
            disabled={loading}
          >
            {loading ? "Refreshing..." : "↻ Refresh"}
          </button>
          {onOpenIntakeBoard && (
            <button type="button" className="btn-secondary" onClick={() => onOpenIntakeBoard(proj)}>
              Manage Sections &amp; PDFs
            </button>
          )}
          <button
            type="button"
            className="btn-secondary"
            disabled={Boolean(busyAction) || (summary.completed_sections || 0) < 2}
            onClick={handleRunMetaSynthesis}
            title="Synthesize findings across all completed section matrices"
          >
            {busyAction === "meta-synthesis" ? "Synthesizing..." : "Cross-Section Synthesis"}
          </button>
          {onOpenOrchestra && (
            <button
              type="button"
              className="btn-primary"
              style={{ width: "auto", padding: "8px 15px", fontSize: "0.8rem" }}
              onClick={() => onOpenOrchestra(proj)}
            >
              🎼 Draft Full Paper in Orchestra →
            </button>
          )}
        </div>
      </div>

      {/* Summary KPI Strip */}
      {overview && (
        <div className="project-overview-kpis">
          <div className="overview-kpi-chip">
            <span className="kpi-lbl">Sections Extracted</span>
            <strong className="kpi-val">{summary.completed_sections ?? 0} / {summary.total_sections ?? 0}</strong>
          </div>
          <div className="overview-kpi-chip">
            <span className="kpi-lbl">Matrix Papers</span>
            <strong className="kpi-val">{summary.total_matrix_papers ?? 0}</strong>
          </div>
          <div className="overview-kpi-chip">
            <span className="kpi-lbl">3-Tier Library</span>
            <strong className="kpi-val">
              T1: {summary.tier1_count ?? 0} · T2: {summary.tier2_count ?? 0} · T3: {summary.tier3_count ?? 0}
            </strong>
          </div>
          <div className="overview-kpi-chip">
            <span className="kpi-lbl">Meta-Synthesis</span>
            <strong className="kpi-val" style={{ color: summary.has_meta_synthesis ? "var(--emerald)" : "var(--text-muted)" }}>
              {summary.has_meta_synthesis ? "✓ Ready" : "Not Run"}
            </strong>
          </div>
        </div>
      )}

      {error && (
        <div className="alert-banner error" role="alert">
          <span>{error}</span>
          <button type="button" className="btn-remove" aria-label="Dismiss error" onClick={() => setError("")}>
            ✕
          </button>
        </div>
      )}
      {infoMsg && (
        <div className="alert-banner success" role="status">
          <span>{infoMsg}</span>
          <button type="button" className="btn-remove" aria-label="Dismiss message" onClick={() => setInfoMsg("")}>
            ✕
          </button>
        </div>
      )}

      {loading && !overview ? (
        <div className="info-card" style={{ textAlign: "center", padding: "32px", color: "var(--text-muted)" }}>
          Loading section-wise project matrices...
        </div>
      ) : (
        <>
          {/* Section-Wise Matrix Tabs */}
          <div className="project-section-tabs" role="tablist" aria-label="Section-Wise Study Matrices">
            <button
              type="button"
              role="tab"
              aria-selected={activeTabKey === "all"}
              className={`project-section-tab ${activeTabKey === "all" ? "active" : ""}`}
              onClick={() => setActiveTabKey("all")}
            >
              <span>All Sections Combined</span>
              <span className="canvas-tab-count">{overview?.combined_matrices?.length || 0}</span>
            </button>

            {sections.map((sec) => (
              <button
                key={sec.session_id}
                type="button"
                role="tab"
                aria-selected={activeTabKey === sec.session_id}
                className={`project-section-tab ${activeTabKey === sec.session_id ? "active" : ""}`}
                onClick={() => setActiveTabKey(sec.session_id)}
              >
                <span className={`sec-dot ${sec.extracted_count > 0 ? "done" : "pending"}`} aria-hidden="true" />
                <span>{sec.section_order}. {sec.section_title}</span>
                <span className="canvas-tab-count">
                  {sec.extracted_count}/{sec.paper_count}
                </span>
              </button>
            ))}
          </div>

          {/* Active Matrix Content */}
          {activeTabKey === "all" ? (
            (overview?.combined_matrices || []).length > 0 ? (
              <MatrixTable
                matrices={overview.combined_matrices}
                papers={overview.combined_papers || []}
                schemaColumns={schemaColumns}
                sessionId={sections.find((s) => s.extracted_count > 0)?.session_id || ""}
                sessionMode="full"
                topic={proj?.overarching_topic || proj?.title || "Project Matrix"}
                customColumns={[]}
                studioCredits={user?.studio_credits}
                onOpenBilling={onOpenBilling}
                onInspectQuote={onInspectQuote}
                onSelectPaper={onSelectPaper}
              />
            ) : (
              <div className="info-card" style={{ textAlign: "center", padding: "28px" }}>
                <strong>No section matrices extracted yet</strong>
                <p style={{ fontSize: "0.82rem", color: "var(--text-muted)", marginTop: "6px" }}>
                  Click a section tab above or open the Project Intake Board to extract your section-wise 20-column matrices.
                </p>
              </div>
            )
          ) : activeSection ? (
            <div style={{ display: "flex", flexDirection: "column", gap: "10px" }}>
              {/* Per-Section Sub-Bar: Direct Synthesis/Hypothesis Launch & Exports */}
              <div className="section-subbar">
                <div style={{ display: "flex", alignItems: "center", gap: "8px", flexWrap: "wrap" }}>
                  <strong style={{ fontSize: "0.88rem" }}>
                    Section {activeSection.section_order}: {activeSection.section_title}
                  </strong>
                  <span className={`pill-badge ${activeSection.extracted_count > 0 ? "emerald" : ""}`}>
                    {activeSection.extracted_count}/{activeSection.paper_count} extracted · {activeSection.mode} mode
                  </span>
                </div>
                <div style={{ display: "flex", gap: "6px", flexWrap: "wrap" }}>
                  {activeSection.extracted_count > 0 && (
                    <>
                      <button
                        type="button"
                        className="btn-secondary"
                        disabled={Boolean(exportingFmt)}
                        onClick={() => handleSectionExport(activeSection.session_id, "excel")}
                      >
                        {exportingFmt === `${activeSection.session_id}:excel` ? "..." : "⬇ Excel"}
                      </button>
                      <button
                        type="button"
                        className="btn-secondary"
                        disabled={Boolean(exportingFmt)}
                        onClick={() => handleSectionExport(activeSection.session_id, "docx")}
                      >
                        {exportingFmt === `${activeSection.session_id}:docx` ? "..." : "⬇ Section Word"}
                      </button>
                    </>
                  )}
                  {onOpenSubtopicSession && (
                    <button
                      type="button"
                      className="btn-secondary"
                      onClick={() =>
                        onOpenSubtopicSession(activeSection.session_data, proj, activeSection.section_title)
                      }
                    >
                      Open Section Synthesis &amp; Hypothesis →
                    </button>
                  )}
                </div>
              </div>

              {activeSection.extracted_count > 0 ? (
                <MatrixTable
                  matrices={activeSection.session_data?.matrices || []}
                  papers={activeSection.session_data?.papers || []}
                  schemaColumns={schemaColumns}
                  sessionId={activeSection.session_id}
                  sessionMode={activeSection.mode || "full"}
                  topic={activeSection.section_title}
                  customColumns={activeSection.session_data?.custom_columns || []}
                  customQueriesRemaining={activeSection.session_data?.custom_queries_remaining}
                  studioCredits={user?.studio_credits}
                  onOpenBilling={onOpenBilling}
                  onInspectQuote={onInspectQuote}
                  onSelectPaper={onSelectPaper}
                />
              ) : (
                <div className="info-card" style={{ textAlign: "center", padding: "24px" }}>
                  <p style={{ fontSize: "0.84rem", color: "var(--text-muted)", marginBottom: "12px" }}>
                    Section &ldquo;{activeSection.section_title}&rdquo; has {activeSection.paper_count} paper(s) pending extraction.
                  </p>
                  {onOpenSubtopicSession && (
                    <button
                      type="button"
                      className="btn-primary"
                      style={{ width: "auto", padding: "8px 16px" }}
                      onClick={() =>
                        onOpenSubtopicSession(activeSection.session_data, proj, activeSection.section_title)
                      }
                    >
                      Open Section &amp; Extract Matrix →
                    </button>
                  )}
                </div>
              )}
            </div>
          ) : null}

          {/* Cross-Section Meta-Synthesis Summary */}
          {metaSynth && (
            <div className="hypothesis-hero" style={{ marginTop: "6px" }}>
              <h3>Cross-Section Meta-Synthesis &amp; Research Gaps</h3>
              {Array.isArray(metaSynth.clusters) && metaSynth.clusters.length > 0 && (
                <div style={{ display: "flex", flexWrap: "wrap", gap: "6px", marginBottom: "8px" }}>
                  {metaSynth.clusters.map((c, i) => (
                    <span key={i} className="pill-badge emerald">
                      {c.cluster_name || c.shared_theme} ({(c.paper_titles || []).length}p)
                    </span>
                  ))}
                </div>
              )}
              {Array.isArray(metaSynth.gaps) && metaSynth.gaps.length > 0 && (
                <ul style={{ paddingLeft: "18px", fontSize: "0.8rem", color: "var(--text-secondary)", lineHeight: 1.5 }}>
                  {metaSynth.gaps.map((g, i) => (
                    <li key={i}>
                      <strong>{g.gap_title}:</strong> {g.gap_description}
                    </li>
                  ))}
                </ul>
              )}
            </div>
          )}
        </>
      )}
    </div>
  );
}
