import React, { useEffect, useState } from "react";
import PaperSearchPanel from "./PaperSearchPanel";

export default function SetupPanel({
  user,
  platformConfig = null,
  mode,
  topic,
  sessionId,
  papers,
  results,
  isProcessing,
  progressPercent,
  errorMsg,
  isConfidential = false,
  onConfidentialChange,
  activeProject = null,
  activeSubtopic = "",
  initialSearchQuery = "",
  onOpenProjects,
  onClearProjectAttachment,
  onTopicChange,
  onModeSwitch,
  onStartFresh,
  onUploadFiles,
  onImportUrl,
  onDeletePaper,
  onClearAll,
  onDismissError,
  onAnalyze,
  onOpenWorkspace,
  onOpenBilling,
  onUserUpdated,
}) {
  const [dragActive, setDragActive] = useState(false);
  const [urlInput, setUrlInput] = useState("");
  const [importingUrl, setImportingUrl] = useState(false);
  const [showSemanticSearch, setShowSemanticSearch] = useState(Boolean(initialSearchQuery));
  const [showAdvancedSourceOpts, setShowAdvancedSourceOpts] = useState(false);
  const [hideChecklist, setHideChecklist] = useState(() => {
    try {
      return localStorage.getItem("scimatrix_hide_checklist") === "1";
    } catch {
      return false;
    }
  });

  useEffect(() => {
    if (initialSearchQuery) {
      setShowSemanticSearch(true);
    }
  }, [initialSearchQuery]);

  const maxFull = platformConfig?.quota_limits?.max_papers_full ?? 20;
  const maxQuick = platformConfig?.quota_limits?.max_papers_quick ?? 3;
  const maxPapers = mode === "full" ? maxFull : maxQuick;
  const matrixPassPkg = (platformConfig?.modular_packages || []).find((p) => p.code === "mod_matrix_29");
  const fullPassInr = Math.round(matrixPassPkg?.amount_inr ?? 29);
  const hasFullEntitlement =
    user?.role === "admin" ||
    (user?.full_review_credits || 0) > 0 ||
    (user?.subscription && user.subscription.quota_used < user.subscription.monthly_quota);
  const hasQuickEntitlement =
    user?.role === "admin" ||
    Boolean(user?.subscription) ||
    (user?.free_quick_runs_remaining || 0) > 0 ||
    (user?.full_review_credits || 0) > 0;

  const handleFileChange = (e) => {
    const files = Array.from(e.target.files || []);
    e.target.value = "";
    if (files.length > 0) {
      onUploadFiles(files);
    }
  };

  const handleDrop = (e) => {
    e.preventDefault();
    e.stopPropagation();
    setDragActive(false);
    if (isProcessing || papers.length >= maxPapers) return;
    const dropped = Array.from(e.dataTransfer?.files || []).filter(
      (f) => f.name.toLowerCase().endsWith(".pdf") || f.type === "application/pdf"
    );
    if (dropped.length > 0) {
      onUploadFiles(dropped);
    }
  };

  const canClearAll = Boolean(papers.length > 0 || (topic || "").trim() || urlInput.trim());

  const handleClearAll = async () => {
    if (isProcessing || importingUrl || !onClearAll) return;
    const ok = await onClearAll();
    if (ok) setUrlInput("");
  };

  const handleUrlSubmit = async (e) => {
    e.preventDefault();
    if (!urlInput.trim() || isProcessing || importingUrl || papers.length >= maxPapers) return;
    setImportingUrl(true);
    try {
      const ok = await onImportUrl(urlInput.trim());
      if (ok) setUrlInput("");
    } finally {
      setImportingUrl(false);
    }
  };

  const handleDismissChecklist = () => {
    setHideChecklist(true);
    try {
      localStorage.setItem("scimatrix_hide_checklist", "1");
    } catch {
      // ignore storage errors
    }
  };

  const checklistSteps = [
    { label: "1. Add 2–20 Sources", done: papers.length >= 2 || Boolean(results?.matrices?.length) },
    { label: "2. Extract Matrix", done: Boolean(results?.matrices?.length) },
    { label: "3. Gaps & Hypothesis", done: Boolean(results?.hypothesis?.tentative_hypothesis) },
    { label: "4. Draft Full Paper", done: false },
  ];

  return (
    <div className="upload-dashboard-card">
      <div className="dashboard-hero">
        <h1>Research Synthesis &amp; Paper Workspace</h1>
        <p>
          Upload 2–{maxFull} PDFs for a grounded 20-column Study Matrix, or organize 20–200+ works into multi-section thesis drafts.
        </p>
      </div>

      {/* Dismissible 4-Step Workflow Checklist */}
      {!hideChecklist && (
        <div className="workflow-checklist-bar" aria-label="Research Workflow Progress">
          <div className="workflow-checklist-items">
            {checklistSteps.map((st) => (
              <span key={st.label} className={`workflow-check-item ${st.done ? "done" : ""}`}>
                <span aria-hidden="true">{st.done ? "✓" : "○"}</span>
                <span>{st.label}</span>
              </span>
            ))}
          </div>
          <button
            type="button"
            className="btn-remove"
            onClick={handleDismissChecklist}
            aria-label="Hide workflow checklist"
            title="Dismiss checklist"
          >
            ✕
          </button>
        </div>
      )}

      {/* Focused Intent & Mode Bar (80/20 primary flows, progressive discovery & project launch) */}
      <div className="setup-intent-strip">
        <div className="setup-intent-left">
          <div className="tier-segmented-control" role="group" aria-label="Extraction Mode">
            <button
              type="button"
              className={`tier-seg-btn ${mode === "full" ? "active" : ""}`}
              onClick={() => onModeSwitch("full")}
              disabled={isProcessing}
              title="Up to 20 papers · All 20 columns + Verbatim Quotes + Devil's Advocate"
            >
              Full · 20-Col ({user?.role === "admin" ? "Unlimited" : `₹${fullPassInr}`})
            </button>
            <button
              type="button"
              className={`tier-seg-btn ${mode === "quick" ? "active" : ""}`}
              onClick={() => onModeSwitch("quick")}
              disabled={isProcessing}
              title="Up to 3 papers · 8 core columns · Free preview"
            >
              Quick · 8-Col ({user?.subscription ? "Pro" : `${user?.free_quick_runs_remaining || 0} Free`})
            </button>
          </div>

          {mode === "full" && !hasFullEntitlement && (
            <button type="button" className="link-btn" style={{ fontSize: "0.74rem", fontWeight: 700 }} onClick={onOpenBilling}>
              Unlock Credits →
            </button>
          )}
        </div>

        <div className="setup-intent-actions">
          <button
            type="button"
            className={`btn-secondary ${showSemanticSearch ? "active-intent" : ""}`}
            onClick={() => setShowSemanticSearch((prev) => !prev)}
          >
            {showSemanticSearch ? "▾ Hide Paper Search" : `🔍 Search 250M+ Works (${user?.search_credits ?? 0})`}
          </button>

          {onOpenProjects && (
            <button type="button" className="btn-secondary" onClick={onOpenProjects}>
              {activeProject ? `📂 ${activeProject.title.slice(0, 22)}` : "📂 Multi-Section Project (20–200+)"}
            </button>
          )}

          {sessionId && (
            <button
              type="button"
              className="link-btn"
              style={{ fontSize: "0.73rem", fontWeight: 700 }}
              onClick={onStartFresh}
              disabled={isProcessing}
            >
              + New Session
            </button>
          )}
        </div>
      </div>

      {/* Attached Project Context Chip (only shown when attached) */}
      {activeProject && (
        <div className="attached-project-box">
          <div>
            <div style={{ fontSize: "0.71rem", color: "var(--text-muted)", fontWeight: 600 }}>Attached Multi-Section Project</div>
            <div style={{ fontWeight: 700, fontSize: "0.86rem", color: "var(--text-main)" }}>
              {activeProject.title}
              {activeSubtopic ? ` · Section: ${activeSubtopic}` : ""}
            </div>
          </div>
          <div style={{ display: "flex", gap: "6px" }}>
            {onOpenProjects && (
              <button type="button" className="btn-secondary" onClick={onOpenProjects}>
                Intake Board
              </button>
            )}
            {onClearProjectAttachment && (
              <button type="button" className="btn-secondary" onClick={onClearProjectAttachment}>
                Detach
              </button>
            )}
          </div>
        </div>
      )}

      {/* On-Demand AI Semantic Search Drawer */}
      {showSemanticSearch && (
        <div className="dedicated-semantic-section">
          <div className="section-label">
            <span>AI Semantic Literature Search (250M+ Papers)</span>
            <button type="button" className="link-btn" onClick={() => setShowSemanticSearch(false)}>
              Minimize ▲
            </button>
          </div>
          <PaperSearchPanel
            user={user}
            sessionId={sessionId}
            papersCount={papers.length}
            maxPapers={maxPapers}
            isProcessing={isProcessing}
            activeProjectId={activeProject?.id || null}
            initialQuery={initialSearchQuery}
            onImportPdfUrl={onImportUrl}
            onUserUpdated={onUserUpdated}
            onOpenBilling={onOpenBilling}
          />
        </div>
      )}

      {/* Primary Step 1: Research Topic */}
      <div>
        <label className="section-label" htmlFor="topic-input">
          <span>1. Proposed Research Topic / Title</span>
          <span style={{ color: "var(--text-muted)" }}>Anchors Column 20 &amp; Hypothesis</span>
        </label>
        <input
          id="topic-input"
          type="text"
          className="input-field"
          placeholder="e.g., mRNA-LNP delivery across Gaucher disease subtypes"
          value={topic}
          onChange={(e) => onTopicChange(e.target.value)}
          maxLength={300}
        />
      </div>

      {/* Primary Step 2: Upload Local PDFs */}
      <div>
        <div className="section-label">
          <span>2. Research Papers (2 to {maxPapers} PDFs)</span>
          <span className="section-label-actions">
            {isConfidential && (
              <span className="pill-badge emerald" style={{ fontSize: "0.68rem", padding: "2px 8px" }}>
                🔒 Zone 2 Private
              </span>
            )}
            <span style={{ color: "var(--primary)", fontWeight: 700 }}>
              {papers.length} / {maxPapers} In Session
            </span>
            {canClearAll && onClearAll && (
              <button
                type="button"
                className="btn-clear-all"
                onClick={handleClearAll}
                disabled={isProcessing || importingUrl}
                title={
                  results?.matrices?.length
                    ? "Start a blank workspace. Your analyzed session stays in Session History."
                    : "Remove all uploaded PDFs, the URL field, and the research topic in one go"
                }
              >
                🗑 Clear PDFs &amp; Topic
              </button>
            )}
          </span>
        </div>

        <label
          className={`upload-dropzone ${dragActive ? "drag-active" : ""}`}
          onDragEnter={(e) => {
            e.preventDefault();
            e.stopPropagation();
            if (!isProcessing && papers.length < maxPapers) setDragActive(true);
          }}
          onDragOver={(e) => {
            e.preventDefault();
            e.stopPropagation();
          }}
          onDragLeave={(e) => {
            e.preventDefault();
            e.stopPropagation();
            setDragActive(false);
          }}
          onDrop={handleDrop}
        >
          <input
            type="file"
            accept=".pdf,application/pdf"
            multiple
            style={{ display: "none" }}
            onChange={handleFileChange}
            disabled={isProcessing || papers.length >= maxPapers}
          />
          <div className="dropzone-icon-wrap">
            <svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
              <path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4" />
              <polyline points="17 8 12 3 7 8" />
              <line x1="12" y1="3" x2="12" y2="15" />
            </svg>
          </div>
          <div style={{ fontWeight: 700, fontSize: "0.95rem", fontFamily: "var(--font-heading)", color: "var(--text-main)" }}>
            Drag &amp; Drop Research PDFs Here, or Click to Browse
          </div>
          <div style={{ fontSize: "0.76rem", color: "var(--text-muted)", marginTop: "4px" }}>
            Auto-strips Reference pages while keeping Appendices (max 50 MB / 80 pages per PDF)
          </div>
        </label>

        {/* Progressive Disclosure: Secondary URL/arXiv Import & Zone 2 Confidentiality */}
        <div style={{ marginTop: "10px" }}>
          <button
            type="button"
            className="setup-advanced-toggle"
            onClick={() => setShowAdvancedSourceOpts((v) => !v)}
            aria-expanded={showAdvancedSourceOpts}
          >
            <span>{showAdvancedSourceOpts ? "▾" : "▸"} Import URL / arXiv &amp; Privacy Options</span>
          </button>

          {showAdvancedSourceOpts && (
            <div className="setup-advanced-drawer">
              <form className="url-import-bar" onSubmit={handleUrlSubmit}>
                <input
                  type="text"
                  className="input-field"
                  aria-label="arXiv ID or open-access PDF URL"
                  placeholder="arXiv ID or open-access PDF URL (e.g., 2310.06825 or https://arxiv.org/pdf/...)"
                  value={urlInput}
                  onChange={(e) => setUrlInput(e.target.value)}
                  disabled={isProcessing || importingUrl || papers.length >= maxPapers}
                />
                <button
                  type="submit"
                  className="btn-secondary"
                  style={{ whiteSpace: "nowrap", padding: "9px 14px" }}
                  disabled={!urlInput.trim() || isProcessing || importingUrl || papers.length >= maxPapers}
                >
                  {importingUrl ? "Importing..." : "Import URL / arXiv"}
                </button>
              </form>

              <label className="confidential-toggle-card">
                <input
                  type="checkbox"
                  checked={Boolean(isConfidential)}
                  onChange={(e) => onConfidentialChange && onConfidentialChange(e.target.checked)}
                  disabled={isProcessing}
                />
                <div>
                  <div style={{ fontWeight: 700, fontSize: "0.8rem", color: "var(--text-main)" }}>
                    Unpublished / Confidential Draft (Zone 2 Private Vault)
                  </div>
                  <div style={{ fontSize: "0.73rem", color: "var(--text-muted)", marginTop: "2px" }}>
                    Keeps PDFs strictly isolated to your account and excludes them from the anonymized Zone 1 Global Cache.
                  </div>
                </div>
              </label>
            </div>
          )}
        </div>

        {papers.length > 0 && (
          <div className="paper-chips-grid">
            {papers.map((p) => (
              <div key={p.id} className="paper-item" title={p.extraction_error || p.filename}>
                <span className="paper-name">{p.filename}</span>
                <div className="paper-meta">
                  <span className="trim-badge" title="Pages kept / Reference pages trimmed / Appendices preserved">
                    {p.pages_kept}p{p.pages_trimmed > 0 ? ` (-${p.pages_trimmed})` : ""}
                    {p.appendices_kept > 0 ? ` +${p.appendices_kept}app` : ""}
                  </span>
                  {p.is_scanned && (
                    <span className="pill-badge" style={{ padding: "1px 5px", fontSize: "0.65rem" }} title="Scanned PDF without text layer — Visual Extraction mode">
                      Scan
                    </span>
                  )}
                  <button
                    type="button"
                    className="btn-remove"
                    onClick={() => onDeletePaper(p.id)}
                    title="Remove paper"
                    aria-label={`Remove ${p.filename}`}
                    disabled={isProcessing}
                  >
                    ✕
                  </button>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* Primary Action Button */}
      <div style={{ display: "flex", flexDirection: "column", gap: "10px" }}>
        {mode === "full" && !hasFullEntitlement && !results?.matrices?.length ? (
          <button type="button" className="btn-primary" onClick={onOpenBilling}>
            Unlock Full 20-Column Review (₹{fullPassInr} Pass or Bundle)
          </button>
        ) : (
          <button
            type="button"
            className="btn-primary"
            disabled={isProcessing || papers.length < 2 || (mode === "quick" && !hasQuickEntitlement && !results?.matrices?.length)}
            onClick={onAnalyze}
          >
            {isProcessing
              ? `Processing Papers (${progressPercent}%)...`
              : `Generate ${mode === "full" ? "20-Column" : "8-Column"} Study Matrix & Hypothesis`}
          </button>
        )}

        {results && results.matrices && results.matrices.length > 0 && (
          <button
            type="button"
            className="btn-secondary"
            style={{ justifyContent: "center", padding: "10px" }}
            onClick={onOpenWorkspace}
          >
            Open Study Matrix ({results.matrices.length} Papers Ready) →
          </button>
        )}
      </div>

      {papers.length === 1 && (
        <div style={{ fontSize: "0.76rem", color: "var(--amber)", textAlign: "center" }}>
          Add at least 1 more paper (minimum 2 papers required for cross-synthesis).
        </div>
      )}

      {errorMsg && (
        <div className="alert-banner error" role="alert">
          <span>{errorMsg}</span>
          {onDismissError && (
            <button type="button" className="btn-remove" onClick={onDismissError} aria-label="Dismiss error" title="Dismiss">
              ✕
            </button>
          )}
        </div>
      )}
    </div>
  );
}
