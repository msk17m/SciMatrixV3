import React, { useEffect, useState } from "react";

const EXAMPLE_TOPICS = [
  "Ionizable Lipid Nanoparticles for mRNA Delivery",
  "Climate-Resilient Crop Genomics",
  "Clinical Accuracy of Medical LLMs",
];

export default function GuidedStartCanvas({
  user = null,
  platformConfig = null,
  resetKey = 0,
  topic = "",
  onTopicChange,
  matrixMode = "full",
  onMatrixModeChange,
  recentSessions = [],
  userProjects = [],
  onOpenIngestion,
  onOpenAuth,
  onOpenProjects,
  onOpenLibrary,
  onOpenContact,
  onSelectRecentSession,
  onSelectRecentProject,
  onClassicSetup,
}) {
  const [railCollapsed, setRailCollapsed] = useState(false);
  const [step, setStep] = useState("goal"); // "goal" | "options"
  const [workType, setWorkType] = useState("matrix"); // "matrix" | "project"
  const [projectStrategy, setProjectStrategy] = useState("auto"); // "auto" | "outline"

  useEffect(() => {
    setStep("goal");
  }, [resetKey]);

  const contactEmail = platformConfig?.site_profile?.contact_email || "mdsqkhan@gmail.com";

  const handleChooseGoal = (chosenType) => {
    setWorkType(chosenType);
    setStep("options");
  };

  const handleOpenPopup = (preferredTab = "upload") => {
    if (!user) {
      try {
        sessionStorage.setItem(
          "scimatrix_pending_wizard",
          JSON.stringify({
            workType,
            matrixMode,
            projectStrategy,
            topic: (topic || "").trim(),
            preferredTab,
          })
        );
      } catch {
        // ignore storage errors
      }
      if (onOpenAuth) onOpenAuth("register");
      return;
    }
    if (onOpenIngestion) {
      onOpenIngestion({
        workType,
        matrixMode,
        projectStrategy,
        preferredTab,
      });
    }
  };

  const handleRailAction = (action) => {
    if (action === "new") {
      setStep("goal");
      return;
    }
    if (!user) {
      if (action === "search") {
        handleOpenPopup("search");
      } else if (onOpenAuth) {
        onOpenAuth("login");
      }
      return;
    }
    if (action === "library" && onOpenLibrary) onOpenLibrary();
    else if (action === "search") handleOpenPopup("search");
    else if (action === "projects" && onOpenProjects) onOpenProjects();
  };

  return (
    <div className={`guided-shell ${railCollapsed ? "rail-collapsed" : ""}`}>
      {/* Consensus-inspired Slim Left Rail */}
      <aside className="guided-rail" aria-label="Workspace Quick Navigation">
        <div className="guided-rail-top">
          <div className="guided-rail-header">
            {!railCollapsed && <span className="guided-rail-kicker">WORKSPACE</span>}
            <button
              type="button"
              className="topbar-icon-btn"
              onClick={() => setRailCollapsed((p) => !p)}
              aria-label={railCollapsed ? "Expand navigation sidebar" : "Collapse navigation sidebar"}
              title={railCollapsed ? "Expand sidebar" : "Collapse sidebar"}
            >
              <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9" aria-hidden="true">
                <rect x="3" y="3" width="18" height="18" rx="3" />
                <line x1="9" y1="3" x2="9" y2="21" />
              </svg>
            </button>
          </div>

          <nav className="guided-rail-nav" aria-label="Quick Tools">
            <button
              type="button"
              className={`guided-rail-item ${step === "goal" ? "active" : ""}`}
              onClick={() => handleRailAction("new")}
              title="New Start"
            >
              <span aria-hidden="true">＋</span>
              {!railCollapsed && <span>New Start</span>}
            </button>
            <button
              type="button"
              className="guided-rail-item"
              onClick={() => handleRailAction("library")}
              title="My Library"
            >
              <span aria-hidden="true">▤</span>
              {!railCollapsed && <span>My Library</span>}
            </button>
            <button
              type="button"
              className="guided-rail-item"
              onClick={() => handleRailAction("search")}
              title="Paper Search"
            >
              <span aria-hidden="true">⌕</span>
              {!railCollapsed && <span>Paper Search</span>}
            </button>
            <button
              type="button"
              className="guided-rail-item"
              onClick={() => handleRailAction("projects")}
              title="Multi-Section Projects"
            >
              <span aria-hidden="true">◫</span>
              {!railCollapsed && <span>Projects</span>}
            </button>
          </nav>

          {!railCollapsed && (
            <div className="guided-recents">
              <div className="guided-recents-title">RECENTS</div>
              {user && (userProjects.length > 0 || recentSessions.length > 0) ? (
                <div className="guided-recents-list">
                  {userProjects.slice(0, 3).map((p) => (
                    <button
                      key={`rp-${p.id}`}
                      type="button"
                      className="guided-recent-btn"
                      onClick={() => onSelectRecentProject && onSelectRecentProject(p)}
                      title={p.title || p.overarching_topic}
                    >
                      {p.title || p.overarching_topic}
                    </button>
                  ))}
                  {recentSessions.slice(0, 3).map((s) => (
                    <button
                      key={`rs-${s.session_id}`}
                      type="button"
                      className="guided-recent-btn"
                      onClick={() => onSelectRecentSession && onSelectRecentSession(s.session_id)}
                      title={s.topic}
                    >
                      {s.topic}
                    </button>
                  ))}
                </div>
              ) : (
                <div className="guided-recents-empty">
                  {user ? "Your completed tables & projects appear here." : "Sign in to sync your saved tables and library."}
                </div>
              )}
            </div>
          )}
        </div>

        {!railCollapsed && (
          <div className="guided-rail-bottom">
            <button
              type="button"
              className="guided-help-card"
              onClick={() => onOpenContact && onOpenContact("contact")}
              title={`Contact ${contactEmail}`}
            >
              <strong>Need help?</strong>
              <span>{contactEmail}</span>
            </button>
            {user && onClassicSetup && (
              <button
                type="button"
                className="link-btn"
                style={{ fontSize: "0.75rem", textAlign: "left", paddingLeft: "4px" }}
                onClick={onClassicSetup}
              >
                Open Classic Setup View
              </button>
            )}
          </div>
        )}
      </aside>

      {/* Main Centered Minimalist Stage */}
      <div className="guided-stage">
        <div className="guided-stage-top">
          <div className="guided-trust-pill">
            <span className="guided-trust-dot" aria-hidden="true" />
            <span>Every fact verified with exact PDF page quotes</span>
          </div>
        </div>

        {step === "goal" ? (
          <div className="guided-hero-center">
            <div className="guided-hero-head">
              <h1>What are you working on today?</h1>
              <p>
                Pick a path below — we&apos;ll guide you step-by-step from papers or links to a clear comparison table.
              </p>
            </div>

            <div className="guided-step-bar" aria-label="4-Step Workflow">
              <span className="guided-step-chip active">1. Choose Goal</span>
              <span className="guided-step-arrow" aria-hidden="true">→</span>
              <span className="guided-step-chip">2. Quick Options</span>
              <span className="guided-step-arrow" aria-hidden="true">→</span>
              <span className="guided-step-chip">3. Add Papers &amp; Topic</span>
              <span className="guided-step-arrow" aria-hidden="true">→</span>
              <span className="guided-step-chip">4. Result</span>
            </div>

            <div className="guided-intent-grid">
              <button
                type="button"
                className="guided-choice-card blue"
                onClick={() => handleChooseGoal("matrix")}
              >
                <div className="guided-card-top">
                  <span className="guided-card-icon blue" aria-hidden="true">⊞</span>
                  <span className="guided-card-badge blue">2–20 PAPERS</span>
                </div>
                <h2>Single Study Matrix</h2>
                <p>
                  Compare up to 20 papers side-by-side in one clean table with methods, findings, figures, and verified quotes.
                </p>
                <div className="guided-card-foot">
                  <span>For assignments &amp; quick reviews</span>
                  <strong>Select →</strong>
                </div>
              </button>

              <button
                type="button"
                className="guided-choice-card teal"
                onClick={() => handleChooseGoal("project")}
              >
                <div className="guided-card-top">
                  <span className="guided-card-icon teal" aria-hidden="true">◫</span>
                  <span className="guided-card-badge teal">20–200+ PAPERS</span>
                </div>
                <h2>Multi-Section Project</h2>
                <p>
                  Organize a full thesis, literature review, or report into chapters — auto-sort papers, build section matrices, and draft.
                </p>
                <div className="guided-card-foot">
                  <span>For theses, reviews &amp; reports</span>
                  <strong>Select →</strong>
                </div>
              </button>
            </div>

            <div className="guided-shortcut-pills">
              <button type="button" className="guided-pill-btn" onClick={() => handleOpenPopup("search")}>
                Search 250M+ Open Papers
              </button>
              <button type="button" className="guided-pill-btn" onClick={() => handleOpenPopup("links")}>
                Paste Links or DOIs Directly
              </button>
              {user && onOpenProjects ? (
                <button type="button" className="guided-pill-btn" onClick={onOpenProjects}>
                  Open Existing Projects
                </button>
              ) : (
                <a href="#pricing" className="guided-pill-btn">
                  View Pricing &amp; Plans
                </a>
              )}
            </div>
          </div>
        ) : (
          <div className="guided-options-card">
            <div className="guided-options-head">
              <button type="button" className="link-btn" onClick={() => setStep("goal")}>
                ← Back to Goals
              </button>
              <span className="guided-step-kicker">
                STEP 2 OF 4 · {workType === "matrix" ? "SINGLE STUDY MATRIX" : "MULTI-SECTION PROJECT"}
              </span>
            </div>

            {workType === "matrix" ? (
              <>
                <div className="guided-options-title">
                  <h2>How detailed should your comparison table be?</h2>
                  <p>Choose the depth you need. Every cell links back to its exact PDF page.</p>
                </div>

                <div className="guided-suboptions-grid">
                  <button
                    type="button"
                    className={`guided-suboption-card ${matrixMode === "quick" ? "selected" : ""}`}
                    onClick={() => onMatrixModeChange && onMatrixModeChange("quick")}
                  >
                    <span className="guided-sub-tag">FREE TRIAL · 2–3 PAPERS</span>
                    <h3>Quick Overview (8 Columns)</h3>
                    <p>Fast summary of each study&apos;s question, method, results, and relation to your topic.</p>
                  </button>

                  <button
                    type="button"
                    className={`guided-suboption-card ${matrixMode === "full" ? "selected" : ""}`}
                    onClick={() => onMatrixModeChange && onMatrixModeChange("full")}
                  >
                    <span className="guided-sub-tag">RECOMMENDED · UP TO 20 PAPERS</span>
                    <h3>Deep Matrix (20 Columns + Figures)</h3>
                    <p>Full 20-column comparison with datasets, limitations, extracted figures/tables, and verified quotes.</p>
                  </button>
                </div>
              </>
            ) : (
              <>
                <div className="guided-options-title">
                  <h2>How would you like to organize your sections?</h2>
                  <p>Pick your starting approach — you can freely edit, merge, or re-sort chapters anytime.</p>
                </div>

                <div className="guided-suboptions-grid">
                  <button
                    type="button"
                    className={`guided-suboption-card ${projectStrategy === "auto" ? "selected" : ""}`}
                    onClick={() => setProjectStrategy("auto")}
                  >
                    <span className="guided-sub-tag">RECOMMENDED · FILES FIRST</span>
                    <h3>Auto-Group My Papers</h3>
                    <p>Drop your PDFs, BibTeX, RIS, or Excel list and let AI sort them into clean chapters.</p>
                  </button>

                  <button
                    type="button"
                    className={`guided-suboption-card ${projectStrategy === "outline" ? "selected" : ""}`}
                    onClick={() => setProjectStrategy("outline")}
                  >
                    <span className="guided-sub-tag">TOPIC FIRST</span>
                    <h3>Outline Chapters First</h3>
                    <p>Enter your topic so SciMatrix proposes non-overlapping chapter sections right away.</p>
                  </button>
                </div>
              </>
            )}

            <div className="guided-topic-block">
              <label className="field-label" htmlFor="guided-topic-input">
                What is your topic or main question?
              </label>
              <input
                id="guided-topic-input"
                type="text"
                className="input-field"
                value={topic}
                onChange={(e) => onTopicChange && onTopicChange(e.target.value)}
                placeholder="e.g., Ionizable Lipid Nanoparticles for Targeted mRNA Delivery"
                maxLength={300}
              />
              <div className="guided-example-chips">
                <span>Try an example:</span>
                {EXAMPLE_TOPICS.map((ex) => (
                  <button
                    key={ex}
                    type="button"
                    className="guided-example-chip"
                    onClick={() => onTopicChange && onTopicChange(ex)}
                  >
                    {ex}
                  </button>
                ))}
              </div>
            </div>

            <div className="guided-options-foot">
              <span>Next: Drop PDFs, paste DOI links, or search 250M+ open papers</span>
              <button
                type="button"
                className="btn-primary"
                style={{ width: "auto", padding: "11px 22px" }}
                onClick={() => handleOpenPopup("upload")}
              >
                {user ? "Add Papers & Links →" : "Continue to Add Papers →"}
              </button>
            </div>
          </div>
        )}

        <div className="guided-stage-quiet-footer">
          Zero-hallucination evidence tables · Built for clarity · Contact: {contactEmail}
        </div>
      </div>
    </div>
  );
}
