import React, { useEffect, useRef, useState } from "react";
import { ApiError, apiRequest } from "../api";

const GENRE_OPTIONS = [
  {
    id: "hypothesis_research",
    title: "Gap & Hypothesis-Driven Paper",
    badge: "Default",
    desc: "Macro context, section-wise empirical matrix comparison, contradictions, testable hypothesis & objectives.",
  },
  {
    id: "systematic_review",
    title: "Systematic Review / Survey",
    badge: "PRISMA",
    desc: "Taxonomic literature synthesis across sections, comparative benchmark tables, critical critique & future agenda.",
  },
  {
    id: "thesis_chapter",
    title: "Thesis / Dissertation Chapter",
    badge: "Deep Narrative",
    desc: "Conceptual progression across literature buckets linking methodology critique directly to theoretical positioning.",
  },
];

const AGENT_PIPELINE_STEPS = [
  { key: "agent_1_consolidate", label: "1. Consolidate Matrices & Tiers" },
  { key: "agent_2_synthesis_hypothesis", label: "2. Cross-Synthesis & Hypothesis" },
  { key: "agent_3_outline", label: "3. Anti-Overlap Master Outline" },
  { key: "agent_4_draft_sections_tables", label: "4. Parallel Sections & Tables" },
  { key: "agent_5_reviewer_patch", label: "5. Reviewer #2 Surgical Patch" },
  { key: "agent_6_abstract_polish", label: "6. Abstract, Conclusion & Polish" },
];

export default function PaperOrchestraPanel({
  user,
  manuscriptId,
  initialTitle = "",
  projectId = null,
  sessionId = null,
  initialState = null,
  tierCounts = { tier1: 0, tier2: 0, tier3: 0 },
  totalLibraryTierCounts = null,
  exportingWord = false,
  onDownloadWord,
  onAppliedManuscript,
  onUserUpdated,
  onOpenBilling,
  onClose,
}) {
  const [orchState, setOrchState] = useState(initialState);
  const [proposedTitle, setProposedTitle] = useState(
    initialState?.proposed_title || initialTitle || ""
  );
  const [paperGenre, setPaperGenre] = useState(
    initialState?.paper_genre || "hypothesis_research"
  );
  const [workflowMode, setWorkflowMode] = useState("checkpoint"); // "checkpoint" | "autopilot"
  const [extraInstructions, setExtraInstructions] = useState("");
  const [forceResynth, setForceResynth] = useState(false);

  // Editable checkpoint drafts
  const [editableHypothesis, setEditableHypothesis] = useState("");
  const [editableSections, setEditableSections] = useState([]);

  const [busyMsg, setBusyMsg] = useState("");
  const [error, setError] = useState("");
  const [regenSectionId, setRegenSectionId] = useState("");
  const pollTimerRef = useRef(null);

  useEffect(() => {
    setOrchState(initialState || null);
    if (initialState?.proposed_title) {
      setProposedTitle(initialState.proposed_title);
    } else if (initialTitle && !proposedTitle) {
      setProposedTitle(initialTitle);
    }
    if (initialState?.paper_genre) {
      setPaperGenre(initialState.paper_genre);
    }
    if (initialState?.hypothesis?.tentative_hypothesis !== undefined) {
      setEditableHypothesis(initialState.hypothesis.tentative_hypothesis || "");
    }
    if (Array.isArray(initialState?.outline?.sections)) {
      setEditableSections(initialState.outline.sections);
    }
  }, [manuscriptId, initialState]);

  useEffect(() => {
    return () => {
      if (pollTimerRef.current) clearTimeout(pollTimerRef.current);
    };
  }, []);

  const syncFromState = (nextSt) => {
    if (!nextSt) return;
    setOrchState(nextSt);
    if (nextSt.hypothesis?.tentative_hypothesis !== undefined) {
      setEditableHypothesis(nextSt.hypothesis.tentative_hypothesis || "");
    }
    if (Array.isArray(nextSt.outline?.sections)) {
      setEditableSections(nextSt.outline.sections);
    }
  };

  const pollUntilDone = async () => {
    if (!manuscriptId) return;
    try {
      const res = await apiRequest(
        `/api/manuscripts/${encodeURIComponent(manuscriptId)}/orchestra/status`
      );
      const st = res?.orchestra_state;
      if (st) {
        syncFromState(st);
        if (st.progress_message) setBusyMsg(st.progress_message);
        if (st.status === "done") {
          setBusyMsg("");
          if (res?.studio_credits_remaining !== undefined && user && onUserUpdated) {
            onUserUpdated({ ...user, studio_credits: res.studio_credits_remaining });
          }
          if (res?.manuscript && onAppliedManuscript) {
            onAppliedManuscript(res.manuscript, st);
          }
          return;
        }
        if (st.status === "error") {
          setBusyMsg("");
          setError(st.progress_message || "Orchestra execution failed.");
          return;
        }
      }
      pollTimerRef.current = setTimeout(pollUntilDone, 1800);
    } catch (err) {
      setBusyMsg("");
      setError(err.message || "Failed polling Orchestra status.");
    }
  };

  const handleRunStep1Plan = async () => {
    if (!manuscriptId || busyMsg) return;
    setError("");
    setBusyMsg("Agents 1–3: Consolidating section matrices, synthesis, hypothesis & outline...");
    try {
      const res = await apiRequest(
        `/api/manuscripts/${encodeURIComponent(manuscriptId)}/orchestra/plan`,
        {
          method: "POST",
          body: JSON.stringify({
            proposed_title: (proposedTitle || "").trim() || undefined,
            paper_genre: paperGenre,
            project_id: projectId || undefined,
            session_id: sessionId || undefined,
            force_resynthesize: forceResynth,
          }),
        }
      );
      syncFromState(res?.orchestra_state);
      if (res?.studio_credits_remaining !== undefined && user && onUserUpdated) {
        onUserUpdated({ ...user, studio_credits: res.studio_credits_remaining });
      }
      setBusyMsg("");
    } catch (err) {
      setBusyMsg("");
      if (err instanceof ApiError && err.status === 402 && onOpenBilling) onOpenBilling();
      setError(err.message || "Failed to build Orchestra outline & synthesis.");
    }
  };

  const handleRunStep2Draft = async () => {
    if (!manuscriptId || busyMsg || !orchState?.outline) return;
    setError("");
    setBusyMsg("Agent 4: Launching parallel section & table writers...");
    try {
      const nextOutline = {
        ...orchState.outline,
        sections: editableSections,
      };
      const nextHypothesis = {
        ...(orchState.hypothesis || {}),
        tentative_hypothesis: editableHypothesis,
      };
      const res = await apiRequest(
        `/api/manuscripts/${encodeURIComponent(manuscriptId)}/orchestra/draft`,
        {
          method: "POST",
          body: JSON.stringify({
            proposed_title: proposedTitle.trim() || undefined,
            outline_override: nextOutline,
            hypothesis_override: nextHypothesis,
            extra_instructions: extraInstructions.trim(),
            async_mode: true,
          }),
        }
      );
      syncFromState(res?.orchestra_state);
      if (res?.status === "processing") {
        pollTimerRef.current = setTimeout(pollUntilDone, 1600);
      } else {
        setBusyMsg("");
        if (res?.studio_credits_remaining !== undefined && user && onUserUpdated) {
          onUserUpdated({ ...user, studio_credits: res.studio_credits_remaining });
        }
        if (res?.manuscript && onAppliedManuscript) {
          onAppliedManuscript(res.manuscript, res.orchestra_state);
        }
      }
    } catch (err) {
      setBusyMsg("");
      if (err instanceof ApiError && err.status === 402 && onOpenBilling) onOpenBilling();
      setError(err.message || "Orchestra drafting failed.");
    }
  };

  const handleRunAutopilot = async () => {
    if (!manuscriptId || busyMsg) return;
    setError("");
    setBusyMsg("Agent 1: Consolidating section-wise matrices & Tier 1/2/3 references...");
    try {
      const res = await apiRequest(
        `/api/manuscripts/${encodeURIComponent(manuscriptId)}/orchestra/run`,
        {
          method: "POST",
          body: JSON.stringify({
            proposed_title: proposedTitle.trim() || undefined,
            paper_genre: paperGenre,
            project_id: projectId || undefined,
            session_id: sessionId || undefined,
            extra_instructions: extraInstructions.trim(),
            force_resynthesize: forceResynth,
            async_mode: true,
          }),
        }
      );
      syncFromState(res?.orchestra_state);
      if (res?.status === "processing") {
        pollTimerRef.current = setTimeout(pollUntilDone, 1600);
      } else {
        setBusyMsg("");
        if (res?.studio_credits_remaining !== undefined && user && onUserUpdated) {
          onUserUpdated({ ...user, studio_credits: res.studio_credits_remaining });
        }
        if (res?.manuscript && onAppliedManuscript) {
          onAppliedManuscript(res.manuscript, res.orchestra_state);
        }
      }
    } catch (err) {
      setBusyMsg("");
      if (err instanceof ApiError && err.status === 402 && onOpenBilling) onOpenBilling();
      setError(err.message || "Auto-pilot orchestration failed.");
    }
  };

  const handleRegenerateSection = async (sectionId) => {
    if (!manuscriptId || busyMsg || regenSectionId) return;
    setError("");
    setRegenSectionId(sectionId);
    try {
      const res = await apiRequest(
        `/api/manuscripts/${encodeURIComponent(manuscriptId)}/orchestra/regenerate-section`,
        {
          method: "POST",
          body: JSON.stringify({
            section_id: sectionId,
            instructions: extraInstructions.trim(),
          }),
        }
      );
      syncFromState(res?.orchestra_state);
      if (res?.studio_credits_remaining !== undefined && user && onUserUpdated) {
        onUserUpdated({ ...user, studio_credits: res.studio_credits_remaining });
      }
      if (res?.manuscript && onAppliedManuscript) {
        onAppliedManuscript(res.manuscript, res.orchestra_state);
      }
    } catch (err) {
      if (err instanceof ApiError && err.status === 402 && onOpenBilling) onOpenBilling();
      setError(err.message || "Failed to regenerate section.");
    } finally {
      setRegenSectionId("");
    }
  };

  const handleMoveSection = (idx, dir) => {
    const target = idx + dir;
    if (target < 0 || target >= editableSections.length) return;
    const copy = [...editableSections];
    const [item] = copy.splice(idx, 1);
    copy.splice(target, 0, item);
    setEditableSections(copy);
  };

  const activeStepIdx = AGENT_PIPELINE_STEPS.findIndex(
    (s) => s.key === orchState?.progress_step
  );

  return (
    <div className="orchestra-panel">
      <div className="orchestra-panel-head">
        <div>
          <div style={{ display: "flex", alignItems: "center", gap: "8px", flexWrap: "wrap" }}>
            <strong style={{ fontFamily: "var(--font-heading)", fontSize: "0.96rem" }}>
              🎼 SciMatrix Orchestra (6-Agent Research Drafting Engine)
            </strong>
            <span className="pill-badge" style={{ fontSize: "0.68rem" }}>
              {projectId ? "Multi-Section Project Scope" : sessionId ? "Session Matrix Scope" : "Reference Library Scope"}
            </span>
          </div>
          <div style={{ fontSize: "0.75rem", color: "var(--text-muted)", marginTop: "2px" }}>
            {projectId ? "Project " : sessionId ? "Session " : ""}Tier-1 Matrices: <strong>{orchState?.evidence_summary?.tier1_count ?? tierCounts.tier1}</strong> · Tier-2 Full-Text OA: <strong>{orchState?.evidence_summary?.tier2_count ?? tierCounts.tier2}</strong> · Tier-3 Abstracts: <strong>{orchState?.evidence_summary?.tier3_count ?? tierCounts.tier3}</strong>
            {totalLibraryTierCounts && totalLibraryTierCounts.tier1 > (orchState?.evidence_summary?.tier1_count ?? tierCounts.tier1) && (
              <span> ({totalLibraryTierCounts.tier1} Tier-1 across full library)</span>
            )}
          </div>
        </div>
        <button type="button" className="btn-remove" onClick={onClose} aria-label="Close Orchestra">
          ✕
        </button>
      </div>

      {/* Proposed Title + Workflow Toggle */}
      <div className="orchestra-controls-grid">
        <div>
          <label className="section-label" style={{ marginBottom: "4px" }}>
            <span>Proposed Research Paper Title</span>
          </label>
          <input
            type="text"
            className="input-field"
            placeholder="e.g., Tissue Targeting, Biodistribution, and Therapeutic Applications of Lipid Nanoparticles"
            value={proposedTitle}
            onChange={(e) => setProposedTitle(e.target.value)}
            disabled={Boolean(busyMsg)}
          />
        </div>

        <div>
          <label className="section-label" style={{ marginBottom: "4px" }}>
            <span>Orchestration Mode</span>
          </label>
          <div className="orchestra-mode-toggle" role="group" aria-label="Orchestration Mode Toggle">
            <button
              type="button"
              className={`tab-btn ${workflowMode === "checkpoint" ? "active" : ""}`}
              onClick={() => setWorkflowMode("checkpoint")}
              disabled={Boolean(busyMsg)}
            >
              2-Step Checkpoint (Review Outline)
            </button>
            <button
              type="button"
              className={`tab-btn ${workflowMode === "autopilot" ? "active" : ""}`}
              onClick={() => setWorkflowMode("autopilot")}
              disabled={Boolean(busyMsg)}
            >
              1-Click Full Auto-Pilot
            </button>
          </div>
        </div>
      </div>

      {/* 3 Paper Genre Templates */}
      <div>
        <div className="section-label" style={{ marginBottom: "6px" }}>
          <span>Select Manuscript Template / Genre</span>
        </div>
        <div className="orchestra-genre-grid">
          {GENRE_OPTIONS.map((g) => (
            <button
              key={g.id}
              type="button"
              className={`orchestra-genre-card ${paperGenre === g.id ? "active" : ""}`}
              onClick={() => setPaperGenre(g.id)}
              disabled={Boolean(busyMsg)}
            >
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: "6px" }}>
                <strong style={{ fontSize: "0.79rem", textAlign: "left" }}>{g.title}</strong>
                <span className="pill-badge" style={{ fontSize: "0.64rem" }}>{g.badge}</span>
              </div>
              <span style={{ fontSize: "0.71rem", color: "var(--text-muted)", textAlign: "left", lineHeight: 1.35 }}>
                {g.desc}
              </span>
            </button>
          ))}
        </div>
      </div>

      {/* Optional Instructions & Re-Synthesis Flag */}
      <div style={{ display: "flex", gap: "10px", alignItems: "center", flexWrap: "wrap" }}>
        <input
          type="text"
          className="input-field"
          style={{ flex: "1 1 260px" }}
          placeholder="Optional editorial focus (e.g., Emphasize clinical Phase II metrics & target Nature style)..."
          value={extraInstructions}
          onChange={(e) => setExtraInstructions(e.target.value)}
          disabled={Boolean(busyMsg)}
        />
        <label style={{ display: "inline-flex", alignItems: "center", gap: "6px", fontSize: "0.75rem", color: "var(--text-secondary)", cursor: "pointer" }}>
          <input
            type="checkbox"
            checked={forceResynth}
            onChange={(e) => setForceResynth(e.target.checked)}
            disabled={Boolean(busyMsg)}
          />
          Refresh Cross-Synthesis &amp; Hypothesis
        </label>
      </div>

      {/* Live 6-Agent Progress Stepper */}
      {(busyMsg || orchState?.status === "processing") && (
        <div className="orchestra-progress-box">
          <div style={{ display: "flex", justifyContent: "space-between", fontSize: "0.78rem", fontWeight: 700 }}>
            <span>{busyMsg || orchState?.progress_message || "Running 6-Agent Orchestra..."}</span>
            <span>{orchState?.progress_percent ?? 20}%</span>
          </div>
          <div className="orchestra-agent-stepper">
            {AGENT_PIPELINE_STEPS.map((st, idx) => {
              const cls =
                orchState?.status === "done" || (activeStepIdx >= 0 && idx < activeStepIdx)
                  ? "done"
                  : idx === activeStepIdx
                  ? "active"
                  : "";
              return (
                <span key={st.key} className={`orchestra-step-pill ${cls}`}>
                  {st.label}
                </span>
              );
            })}
          </div>
        </div>
      )}

      {error && (
        <div className="alert-banner error" role="alert" aria-live="assertive">
          <span>{error}</span>
          <button type="button" className="btn-remove" onClick={() => setError("")} aria-label="Dismiss error">
            ✕
          </button>
        </div>
      )}

      {/* Primary Action Buttons */}
      <div style={{ display: "flex", gap: "8px", flexWrap: "wrap", alignItems: "center" }}>
        {workflowMode === "checkpoint" ? (
          <>
            <button
              type="button"
              className="btn-primary"
              style={{ width: "auto", padding: "9px 16px" }}
              disabled={Boolean(busyMsg)}
              onClick={handleRunStep1Plan}
            >
              {orchState?.outline
                ? "Step 1: Re-Run Cross-Synthesis & Outline (2 Credits)"
                : "Step 1: Generate Synthesis, Hypothesis & Outline (2 Credits)"}
            </button>

            {orchState?.outline && (
              <button
                type="button"
                className="btn-secondary"
                style={{ borderColor: "var(--emerald)", color: "var(--emerald)", fontWeight: 700 }}
                disabled={Boolean(busyMsg) || editableSections.length === 0}
                onClick={handleRunStep2Draft}
              >
                Step 2: Approve &amp; Draft Full Paper (Agents 4–6 · 3 Credits)
              </button>
            )}
          </>
        ) : (
          <button
            type="button"
            className="btn-primary"
            style={{ width: "auto", padding: "9px 18px" }}
            disabled={Boolean(busyMsg)}
            onClick={handleRunAutopilot}
          >
            🚀 Run All 6 Agents Auto-Pilot (5 Studio Credits)
          </button>
        )}
      </div>

      {/* Step-1 Checkpoint Review & Outline Editor */}
      {workflowMode === "checkpoint" && orchState?.outline && orchState?.status !== "processing" && (
        <div className="orchestra-checkpoint-card">
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: "6px" }}>
            <strong style={{ fontSize: "0.84rem" }}>
              Checkpoint Review — Cross-Synthesis Gaps, Hypothesis &amp; Comprehensive Outline
            </strong>
            <div style={{ display: "flex", gap: "6px", flexWrap: "wrap", alignItems: "center" }}>
              {orchState.outline_coverage && (
                <span className="pill-badge emerald" style={{ fontSize: "0.68rem" }}>
                  Tier-1 Assigned: {orchState.outline_coverage.tier1_assigned}/{orchState.outline_coverage.tier1_total} ({orchState.outline_coverage.tier1_assigned_pct}%)
                </span>
              )}
              <span className="pill-badge" style={{ fontSize: "0.68rem" }}>
                {editableSections.length} Body Sections · {orchState.outline?.table_plans?.length || 0} Table(s)
              </span>
            </div>
          </div>

          {orchState.cross_synthesis?.gaps?.length > 0 && (
            <div style={{ fontSize: "0.75rem", color: "var(--text-secondary)", lineHeight: 1.45 }}>
              <strong>Top Identified Research Gaps:</strong>{" "}
              {orchState.cross_synthesis.gaps.map((g) => g.gap_title).join(" · ")}
            </div>
          )}

          <div>
            <div style={{ fontSize: "0.72rem", fontWeight: 700, color: "var(--text-muted)", marginBottom: "4px" }}>
              Unified Tentative Hypothesis (Editable before Step 2):
            </div>
            <textarea
              className="input-field"
              rows={2}
              value={editableHypothesis}
              onChange={(e) => setEditableHypothesis(e.target.value)}
            />
          </div>

          <div style={{ display: "flex", flexDirection: "column", gap: "6px" }}>
            <div style={{ fontSize: "0.72rem", fontWeight: 700, color: "var(--text-muted)" }}>
              Outline Sections (Rename, adjust target words, reorder, or remove):
            </div>
            {editableSections.map((sec, idx) => (
              <div key={sec.section_id} className="orchestra-section-item">
                <input
                  type="text"
                  className="input-field"
                  style={{ flex: "1 1 220px", fontWeight: 600 }}
                  value={sec.section_title}
                  onChange={(e) => {
                    const next = [...editableSections];
                    next[idx] = { ...sec, section_title: e.target.value };
                    setEditableSections(next);
                  }}
                />
                <span className="pill-badge" style={{ fontSize: "0.66rem" }}>
                  T1:{sec.tier1_cite_keys?.length || 0} · T2:{sec.tier2_cite_keys?.length || 0} · T3:{sec.tier3_cite_keys?.length || 0}
                </span>
                <input
                  type="number"
                  className="input-field"
                  style={{ width: "86px" }}
                  min={250}
                  max={2500}
                  step={50}
                  title="Target word count"
                  value={sec.target_words || 800}
                  onChange={(e) => {
                    const next = [...editableSections];
                    next[idx] = { ...sec, target_words: Number(e.target.value) || 800 };
                    setEditableSections(next);
                  }}
                />
                <button type="button" className="btn-remove" onClick={() => handleMoveSection(idx, -1)} title="Move up" aria-label={`Move section ${sec.section_title || idx + 1} up`}>
                  ↑
                </button>
                <button type="button" className="btn-remove" onClick={() => handleMoveSection(idx, 1)} title="Move down" aria-label={`Move section ${sec.section_title || idx + 1} down`}>
                  ↓
                </button>
                {editableSections.length > 1 && (
                  <button
                    type="button"
                    className="btn-remove"
                    onClick={() => setEditableSections((prev) => prev.filter((_, i) => i !== idx))}
                    title="Remove section"
                    aria-label={`Remove section ${sec.section_title || idx + 1}`}
                  >
                    ✕
                  </button>
                )}
              </div>
            ))}
          </div>
        </div>
      )}

      {/* Done Telemetry & Single-Section Re-Draft Strip */}
      {orchState?.status === "done" && orchState?.outline?.sections?.length > 0 && (
        <div className="orchestra-done-strip">
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: "8px" }}>
            <span style={{ fontSize: "0.75rem", fontWeight: 700, color: "var(--emerald)" }}>
              ✓ {orchState.progress_message}
            </span>
            <div style={{ display: "flex", gap: "8px", alignItems: "center", flexWrap: "wrap" }}>
              {orchState.coverage_report && (
                <span className="pill-badge emerald" style={{ fontSize: "0.68rem" }}>
                  Tier-1 Cited: {orchState.coverage_report.tier1_cited}/{orchState.coverage_report.tier1_total} ({orchState.coverage_report.tier1_coverage_pct}%) · Total Cited: {orchState.coverage_report.total_cited}
                </span>
              )}
              {orchState.audit_summary && (
                <span className="pill-badge emerald" style={{ fontSize: "0.68rem" }}>
                  Reviewer #2 Score: {orchState.audit_summary.overall_integrity_score}/100
                </span>
              )}
              {onDownloadWord && (
                <button
                  type="button"
                  className="btn-primary"
                  style={{ width: "auto", padding: "5px 12px", fontSize: "0.74rem" }}
                  disabled={exportingWord}
                  onClick={onDownloadWord}
                >
                  {exportingWord ? "Building Word File..." : "⬇ Download Formatted Word (.docx)"}
                </button>
              )}
            </div>
          </div>
          <div style={{ display: "flex", gap: "6px", flexWrap: "wrap", alignItems: "center" }}>
            <span style={{ fontSize: "0.71rem", color: "var(--text-muted)" }}>Re-orchestrate 1 section (1 Credit):</span>
            {orchState.outline.sections.map((s) => (
              <button
                key={s.section_id}
                type="button"
                className="btn-secondary"
                style={{ padding: "4px 9px", fontSize: "0.7rem" }}
                disabled={Boolean(busyMsg) || Boolean(regenSectionId)}
                onClick={() => handleRegenerateSection(s.section_id)}
              >
                {regenSectionId === s.section_id ? "Updating..." : `↻ ${String(s.section_title || "Section").slice(0, 26)}`}
              </button>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
