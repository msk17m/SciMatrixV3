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
  onAnalyze,
  onOpenWorkspace,
  onOpenBilling,
  onUserUpdated,
}) {
  const [dragActive, setDragActive] = useState(false);
  const [urlInput, setUrlInput] = useState("");
  const [importingUrl, setImportingUrl] = useState(false);
  const [showSemanticSearch, setShowSemanticSearch] = useState(true);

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
  const fullPassRegInr = Math.round(matrixPassPkg?.regular_inr ?? 59);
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

  return (
    <div className="upload-dashboard-card">
      <div className="dashboard-hero">
        <h1>Centralized Research Upload &amp; Discovery Dashboard</h1>
        <p>
          Organize multi-sub-topic thesis projects, search 250M+ academic works via AI Semantic Search, or upload
          2 to 20 PDFs for 20-column grounded extraction and Lock 4 verbatim page-quote verification.
        </p>
      </div>

      {/* SECTION 1 (TOP): Dedicated Multi-Sub-Topic Project Organizer + AI Semantic Search Header Cards */}
      <div className="top-feature-sections-grid">
        {/* 1A: Multi-Sub-Topic Project & One-Input Thesis Orchestrator */}
        <div className="dedicated-top-card project-top-card">
          <div className="dedicated-card-head">
            <div>
              <span className="studio-eyebrow">One-Input PDF + Excel + RIS + BibTeX</span>
              <h3>Multi-Section Thesis &amp; Report Orchestrator</h3>
            </div>
            {activeProject && (
              <span className="meta-chip risk-low">Attached</span>
            )}
          </div>
          <p className="dedicated-card-desc">
            Drop multiple PDFs, Excel/CSV reference sheets, <code>.ris</code>, and <code>.bib</code> files in one place. AI designs report sections and allocates &le;{maxFull} papers per section matrix.
          </p>
          {activeProject ? (
            <div className="attached-project-box">
              <div>
                <div style={{ fontSize: "0.72rem", color: "var(--text-muted)", fontWeight: 600 }}>Active Project</div>
                <div style={{ fontWeight: 700, fontSize: "0.88rem", color: "var(--text-main)" }}>
                  {activeProject.title}
                  {activeSubtopic ? ` · Section: ${activeSubtopic}` : ""}
                </div>
              </div>
              <div style={{ display: "flex", gap: "6px" }}>
                {onOpenProjects && (
                  <button type="button" className="btn-secondary" onClick={onOpenProjects}>
                    Open Intake Board
                  </button>
                )}
                {onClearProjectAttachment && (
                  <button
                    type="button"
                    className="btn-secondary"
                    onClick={onClearProjectAttachment}
                    title="Detach session from project"
                  >
                    Detach
                  </button>
                )}
              </div>
            </div>
          ) : (
            <button
              type="button"
              className="btn-secondary"
              style={{ width: "100%", justifyContent: "center", padding: "10px 14px", fontWeight: 700 }}
              onClick={onOpenProjects}
            >
              + Open One-Input Multi-Section Intake Hub →
            </button>
          )}
        </div>

        {/* 1B: AI Semantic Search Quick-Launch Section */}
        <div className="dedicated-top-card search-top-card">
          <div className="dedicated-card-head">
            <div>
              <span className="studio-eyebrow">OpenAlex · Semantic Scholar · arXiv · Crossref</span>
              <h3>AI Semantic Paper Discovery (250M+ Works)</h3>
            </div>
            <span className="meta-chip">
              Search Credits: <strong>{user?.search_credits ?? 0}</strong>
            </span>
          </div>
          <p className="dedicated-card-desc">
            Search 250M+ peer-reviewed papers with AI relevance screening, save directly to your Reference Library, or import open-access PDFs into this session.
          </p>
          <button
            type="button"
            className={showSemanticSearch ? "btn-primary" : "btn-secondary"}
            style={{ width: "100%", justifyContent: "center", padding: "10px 14px" }}
            onClick={() => setShowSemanticSearch((prev) => !prev)}
          >
            {showSemanticSearch ? "▾ AI Semantic Search Panel Active Below" : "🔍 Open AI Semantic Search Panel"}
          </button>
        </div>
      </div>

      {/* Dedicated Expanded AI Semantic Search Section right above Tier/Upload */}
      {showSemanticSearch && (
        <div className="dedicated-semantic-section">
          <div className="section-label">
            <span>AI Semantic Literature Search (250M+ Papers)</span>
            <button
              type="button"
              className="link-btn"
              onClick={() => setShowSemanticSearch(false)}
            >
              Minimize Search ▲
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

      {/* SECTION 2: Select Literature Review Tier */}
      <div>
        <div className="section-label">
          <span>1. Select Literature Review Tier</span>
          {sessionId && (
            <button
              type="button"
              onClick={onStartFresh}
              style={{
                background: "transparent",
                border: "none",
                color: "var(--primary)",
                cursor: "pointer",
                fontSize: "0.73rem",
                fontWeight: 700,
              }}
            >
              + Start Fresh Session
            </button>
          )}
        </div>

        <div className="mode-grid">
          <div
            className={`mode-card ${mode === "full" ? "active" : ""}`}
            onClick={() => onModeSwitch("full")}
            role="button"
            tabIndex={0}
            onKeyDown={(e) => e.key === "Enter" && onModeSwitch("full")}
          >
            <div>
              <div className="mode-card-title">
                <span>Full Literature Review</span>
                <div className="price-tag-group">
                  <span className="price-promo">₹{fullPassInr}</span>
                  {fullPassRegInr > fullPassInr && (
                    <span className="price-strike">₹{fullPassRegInr}</span>
                  )}
                </div>
              </div>
              <div className="mode-card-desc">
                Up to <strong>20 papers</strong> · All <strong>20 columns</strong> + Custom Columns · Multimodal Diagrams &amp; Plots ·
                Verbatim Quotes · Devil&apos;s Advocate + <strong>2 Free Re-Runs</strong>.
              </div>
            </div>
            <div className="chai-note-banner">
              <div>
                {hasFullEntitlement ? (
                  <strong>
                    Ready:{" "}
                    {user?.role === "admin"
                      ? "Admin Unlimited"
                      : user?.subscription
                      ? `Pro Quota (${user.subscription.monthly_quota - user.subscription.quota_used} left)`
                      : `${user.full_review_credits} Full Credit(s) available`}
                  </strong>
                ) : (
                  <>
                    <strong>1 Full Credit (₹29) or Bundle required.</strong>{" "}
                    <button
                      type="button"
                      className="link-btn"
                      style={{ color: "#9a3412", fontWeight: 700 }}
                      onClick={(e) => {
                        e.stopPropagation();
                        onOpenBilling();
                      }}
                    >
                      Add Credits / Passes →
                    </button>
                  </>
                )}
              </div>
            </div>
          </div>

          <div
            className={`mode-card ${mode === "quick" ? "active" : ""}`}
            onClick={() => onModeSwitch("quick")}
            role="button"
            tabIndex={0}
            onKeyDown={(e) => e.key === "Enter" && onModeSwitch("quick")}
          >
            <div>
              <div className="mode-card-title">
                <span>Quick Teaser Mode</span>
                <span style={{ color: "var(--emerald)", fontSize: "0.76rem", fontWeight: 700 }}>
                  {user?.subscription ? "UNLIMITED (PRO)" : `${user?.free_quick_runs_remaining || 0} FREE LEFT`}
                </span>
              </div>
              <div className="mode-card-desc">
                Up to <strong>3 papers</strong> (min 2) · <strong>8 core columns</strong> + Custom Fact Queries · Fast cross-synthesis &amp;
                hypothesis preview.
              </div>
            </div>
          </div>
        </div>
      </div>

      {/* SECTION 3: Research Topic & Confidentiality */}
      <div style={{ display: "flex", flexDirection: "column", gap: "10px" }}>
        <div>
          <label className="section-label" htmlFor="topic-input">
            <span>2. Proposed Research Topic / Research Question</span>
            <span>Min 3 chars</span>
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
              Keeps these PDFs strictly isolated to your account and excludes them from the anonymized Zone 1 Global Matrix Cache.
            </div>
          </div>
        </label>
      </div>

      {/* SECTION 4: Upload Local PDFs or Import URL */}
      <div>
        <div className="section-label">
          <span>3. Upload Local PDFs or Import Direct URL (2 to {maxPapers} Papers)</span>
          <span style={{ color: "var(--primary)", fontWeight: 700 }}>
            {papers.length} / {maxPapers} In Session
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
            <svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
              <path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4" />
              <polyline points="17 8 12 3 7 8" />
              <line x1="12" y1="3" x2="12" y2="15" />
            </svg>
          </div>
          <div style={{ fontWeight: 700, fontSize: "0.95rem", fontFamily: "var(--font-heading)", color: "var(--text-main)" }}>
            Drag &amp; Drop Research PDFs Here, or Click to Browse
          </div>
          <div style={{ fontSize: "0.78rem", color: "var(--text-muted)", marginTop: "4px" }}>
            Strips Reference pages while preserving post-reference Appendices (max 50 MB / 80 pages per PDF)
          </div>
        </label>

        <form className="url-import-bar" onSubmit={handleUrlSubmit} style={{ marginTop: "10px" }}>
          <input
            type="text"
            className="input-field"
            placeholder="Or import arXiv ID / open-access PDF URL (e.g., 2310.06825 or https://arxiv.org/pdf/...)"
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

      {/* Action Buttons */}
      <div style={{ display: "flex", flexDirection: "column", gap: "10px" }}>
        {mode === "full" && !hasFullEntitlement && !results?.matrices?.length ? (
          <button type="button" className="btn-primary" onClick={onOpenBilling}>
            Unlock Full 20-Column Review (₹29 Pass or Bundle)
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
            Open Full-Screen Study Matrix ({results.matrices.length} Papers Ready) →
          </button>
        )}
      </div>

      {papers.length === 1 && (
        <div style={{ fontSize: "0.76rem", color: "var(--amber)", textAlign: "center" }}>
          Upload at least 1 more paper (minimum 2 papers required for cross-synthesis).
        </div>
      )}

      {errorMsg && <div className="alert-banner error">{errorMsg}</div>}
    </div>
  );
}
