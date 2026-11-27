import React, { useEffect, useState } from "react";
import { ApiError, apiRequest } from "../api";
import ThesisIntakeWorkbench from "./ThesisIntakeWorkbench";

function parseMaybeJson(val, fallback) {
  if (val === null || val === undefined) return fallback;
  if (typeof val === "string") {
    try {
      return JSON.parse(val);
    } catch {
      return fallback;
    }
  }
  return val;
}

export default function ProjectSubtopicBoard({
  activeProjectId = null,
  user = null,
  platformConfig = null,
  onSelectSubtopicSession,
  onSearchSubtopicQuery,
  onOpenPaperOrchestra,
  onOpenLibrary,
  onOpenBilling,
  onUserUpdated,
  onClose,
}) {
  const [projects, setProjects] = useState([]);
  const [selectedId, setSelectedId] = useState(activeProjectId || "");
  const [boardView, setBoardView] = useState("intake"); // "intake" | "blueprint"
  const [loading, setLoading] = useState(true);
  const [busyAction, setBusyAction] = useState("");
  const [error, setError] = useState("");
  const [infoMsg, setInfoMsg] = useState("");

  // Create Project Form
  const [showCreateForm, setShowCreateForm] = useState(false);
  const [newTitle, setNewTitle] = useState("");
  const [newTopic, setNewTopic] = useState("");

  // Custom Sub-Topic Adder
  const [newSubtopicTitle, setNewSubtopicTitle] = useState("");
  const [targetBuckets, setTargetBuckets] = useState(4);

  const loadProjects = async (preferredId = "") => {
    setLoading(true);
    setError("");
    try {
      const data = await apiRequest("/api/projects");
      const list = Array.isArray(data?.projects) ? data.projects : Array.isArray(data) ? data : [];
      setProjects(list);
      const keepId = preferredId || selectedId || activeProjectId;
      if (keepId && list.some((p) => p.id === keepId)) {
        setSelectedId(keepId);
      } else if (list.length > 0) {
        setSelectedId(list[0].id);
      } else {
        setSelectedId("");
        setShowCreateForm(true);
      }
    } catch (err) {
      setError(err.message || "Failed to load research projects.");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadProjects(activeProjectId || "");
  }, []);

  useEffect(() => {
    if (!selectedId) return;
    const current = projects.find((p) => p.id === selectedId);
    if (current && Array.isArray(current.sessions) && Array.isArray(current.library_papers)) return;
    let cancelled = false;
    apiRequest(`/api/projects/${encodeURIComponent(selectedId)}`)
      .then((detail) => {
        if (!cancelled && detail?.id) {
          setProjects((prev) => prev.map((p) => (p.id === detail.id ? detail : p)));
        }
      })
      .catch(() => { });
    return () => {
      cancelled = true;
    };
  }, [selectedId]);

  const selectedProject = projects.find((p) => p.id === selectedId) || null;
  const subtopics = parseMaybeJson(
    selectedProject?.subtopics ?? selectedProject?.subtopics_json,
    []
  );
  const metaSynthesis = parseMaybeJson(
    selectedProject?.meta_synthesis ?? selectedProject?.meta_synthesis_json,
    null
  );
  const projectSessions = selectedProject?.sessions || [];

  const upsertProjectInState = (proj) => {
    if (!proj?.id) return;
    setProjects((prev) => {
      const exists = prev.some((p) => p.id === proj.id);
      return exists ? prev.map((p) => (p.id === proj.id ? proj : p)) : [proj, ...prev];
    });
    setSelectedId(proj.id);
  };

  const handleCreateProject = async (e) => {
    e.preventDefault();
    if (!newTopic.trim() || busyAction) return;
    setError("");
    setInfoMsg("");
    setBusyAction("create");
    try {
      const cleanTopic = newTopic.trim();
      const cleanTitle = newTitle.trim() || cleanTopic.slice(0, 80);
      const res = await apiRequest("/api/projects", {
        method: "POST",
        body: JSON.stringify({
          title: cleanTitle,
          overarching_topic: cleanTopic,
        }),
      });
      const created = res?.project || res;
      upsertProjectInState(created);
      setNewTitle("");
      setNewTopic("");
      setShowCreateForm(false);
      setInfoMsg("Created multi-sub-topic research project.");
    } catch (err) {
      setError(err.message || "Could not create research project.");
    } finally {
      setBusyAction("");
    }
  };

  const handleGenerateBlueprint = async () => {
    if (!selectedProject || busyAction) return;
    setError("");
    setInfoMsg("");
    setBusyAction("blueprint");
    try {
      const res = await apiRequest(`/api/projects/${encodeURIComponent(selectedProject.id)}/blueprint`, {
        method: "POST",
        body: JSON.stringify({
          overarching_topic: selectedProject.overarching_topic,
          target_buckets: Number(targetBuckets) || 4,
        }),
      });
      const updated = res?.project || {
        ...selectedProject,
        subtopics: res?.subtopics || [],
      };
      upsertProjectInState(updated);
      setInfoMsg("AI Sub-Topic Blueprint generated. Customize buckets or open any sub-topic session below.");
    } catch (err) {
      if (err instanceof ApiError && err.status === 402 && onOpenBilling) onOpenBilling();
      setError(err.message || "Failed to generate sub-topic blueprint.");
    } finally {
      setBusyAction("");
    }
  };

  const handleAutoCluster = async () => {
    if (!selectedProject || busyAction) return;
    setError("");
    setInfoMsg("");
    setBusyAction("auto-cluster");
    try {
      const res = await apiRequest(`/api/projects/${encodeURIComponent(selectedProject.id)}/auto-cluster`, {
        method: "POST",
        body: JSON.stringify({ max_bucket_size: 20 }),
      });
      const updated = res?.project || {
        ...selectedProject,
        subtopics: res?.subtopics || [],
      };
      upsertProjectInState(updated);
      setInfoMsg(`Auto-clustered ${res?.total_papers_clustered ?? "library"} paper(s) into <=20-paper sub-topic buckets.`);
    } catch (err) {
      if (err instanceof ApiError && err.status === 402 && onOpenBilling) onOpenBilling();
      setError(err.message || "Failed to auto-cluster project library papers.");
    } finally {
      setBusyAction("");
    }
  };

  const handleAddCustomBucket = async (e) => {
    e.preventDefault();
    if (!selectedProject || !newSubtopicTitle.trim() || busyAction) return;
    setError("");
    setBusyAction("save-buckets");
    try {
      const nextSubtopics = [
        ...subtopics,
        {
          id: `sub_${Date.now()}`,
          subtopic_title: newSubtopicTitle.trim(),
          rationale: "Custom researcher-defined sub-topic bucket",
          search_queries: [newSubtopicTitle.trim()],
          suggested_paper_cap: 20,
          paper_ids: [],
          papers: [],
        },
      ];
      const res = await apiRequest(`/api/projects/${encodeURIComponent(selectedProject.id)}`, {
        method: "PATCH",
        body: JSON.stringify({ subtopics: nextSubtopics }),
      });
      const updated = res?.project || { ...selectedProject, subtopics: nextSubtopics };
      upsertProjectInState(updated);
      setNewSubtopicTitle("");
    } catch (err) {
      setError(err.message || "Could not add sub-topic bucket.");
    } finally {
      setBusyAction("");
    }
  };

  const handleRemoveBucket = async (idx) => {
    if (!selectedProject || busyAction) return;
    setError("");
    setBusyAction("save-buckets");
    try {
      const nextSubtopics = subtopics.filter((_, i) => i !== idx);
      const res = await apiRequest(`/api/projects/${encodeURIComponent(selectedProject.id)}`, {
        method: "PATCH",
        body: JSON.stringify({ subtopics: nextSubtopics }),
      });
      const updated = res?.project || { ...selectedProject, subtopics: nextSubtopics };
      upsertProjectInState(updated);
    } catch (err) {
      setError(err.message || "Could not remove sub-topic bucket.");
    } finally {
      setBusyAction("");
    }
  };

  const handleRunMetaSynthesis = async () => {
    if (!selectedProject || busyAction) return;
    setError("");
    setInfoMsg("");
    setBusyAction("meta-synthesis");
    try {
      const res = await apiRequest(`/api/projects/${encodeURIComponent(selectedProject.id)}/meta-synthesis`, {
        method: "POST",
        body: JSON.stringify({}),
      });
      const updated = res?.project || {
        ...selectedProject,
        meta_synthesis: res?.meta_synthesis || res,
      };
      upsertProjectInState(updated);
      setInfoMsg("Cross-Sub-Topic Meta-Synthesis completed on cached bucket matrices.");
    } catch (err) {
      if (err instanceof ApiError && err.status === 402 && onOpenBilling) onOpenBilling();
      setError(err.message || "Meta-synthesis failed. Ensure at least 2 sub-topic sessions have completed matrices.");
    } finally {
      setBusyAction("");
    }
  };

  const handleDeleteProject = async (projId) => {
    if (!projId || busyAction) return;
    setError("");
    setBusyAction("delete");
    try {
      await apiRequest(`/api/projects/${encodeURIComponent(projId)}`, { method: "DELETE" });
      const remaining = projects.filter((p) => p.id !== projId);
      setProjects(remaining);
      setSelectedId(remaining[0]?.id || "");
      setInfoMsg("Project deleted.");
    } catch (err) {
      setError(err.message || "Unable to delete project.");
    } finally {
      setBusyAction("");
    }
  };

  const handleOpenOrCreateBucketSession = async (bucket) => {
    if (!selectedProject || busyAction) return;
    const subTitle = bucket.subtopic_title || bucket.title || "Sub-Topic Matrix";
    setError("");
    setBusyAction(`open-${subTitle}`);
    try {
      const linkedSid =
        bucket.session_id ||
        projectSessions.find((s) => s.subtopic_label === subTitle || s.topic === subTitle)?.session_id;

      if (linkedSid) {
        const sessData = await apiRequest(`/api/sessions/${encodeURIComponent(linkedSid)}`);
        if (onSelectSubtopicSession) {
          onSelectSubtopicSession(sessData, selectedProject, subTitle);
        }
        onClose();
        return;
      }

      const created = await apiRequest("/api/sessions", {
        method: "POST",
        body: JSON.stringify({
          topic: subTitle,
          mode: "full",
          project_id: selectedProject.id,
          subtopic_label: subTitle,
        }),
      });
      const sessData = await apiRequest(`/api/sessions/${encodeURIComponent(created.session_id)}`);
      if (onSelectSubtopicSession) {
        onSelectSubtopicSession(sessData, selectedProject, subTitle);
      }
      onClose();
    } catch (err) {
      setError(err.message || "Failed to open or create sub-topic matrix session.");
    } finally {
      setBusyAction("");
    }
  };

  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div
        className="modal-card wide"
        style={{ width: "min(1040px, 96vw)" }}
        onClick={(e) => e.stopPropagation()}
        role="dialog"
        aria-modal="true"
      >
        <div className="modal-header">
          <div>
            <h2>Flexible 1..N Sub-Topic Research Projects</h2>
            <div style={{ fontSize: "0.76rem", color: "var(--text-muted)", marginTop: "2px" }}>
              Organize large surveys &amp; thesis chapters into focused &le;20-paper Matrix buckets + Cross-Sub-Topic Meta-Synthesis.
            </div>
          </div>
          <div style={{ display: "flex", gap: "8px", alignItems: "center" }}>
            <button
              type="button"
              className="btn-secondary"
              onClick={() => setShowCreateForm((v) => !v)}
            >
              {showCreateForm ? "Cancel" : "+ New Project"}
            </button>
            <button type="button" className="btn-remove" onClick={onClose} aria-label="Close">
              ✕
            </button>
          </div>
        </div>

        {error && <div className="alert-banner error" role="alert" aria-live="assertive">{error}</div>}
        {infoMsg && <div className="alert-banner success" role="status" aria-live="polite">{infoMsg}</div>}

        {showCreateForm && (
          <form className="info-card form-stack" onSubmit={handleCreateProject}>
            <div style={{ fontWeight: 700, fontSize: "0.9rem", fontFamily: "var(--font-heading)" }}>
              Create New Thesis / Survey Project
            </div>
            <div className="input-row-grid">
              <div>
                <label className="field-label" htmlFor="proj-title">Project Title (Optional)</label>
                <input
                  id="proj-title"
                  type="text"
                  className="input-field"
                  placeholder="e.g., PhD Literature Review — Chapter 2"
                  value={newTitle}
                  onChange={(e) => setNewTitle(e.target.value)}
                  maxLength={240}
                />
              </div>
              <div>
                <label className="field-label" htmlFor="proj-topic">Overarching Topic *</label>
                <input
                  id="proj-topic"
                  type="text"
                  className="input-field"
                  placeholder="e.g., Multimodal Foundation Models for Clinical Triage"
                  value={newTopic}
                  onChange={(e) => setNewTopic(e.target.value)}
                  required
                  minLength={3}
                  maxLength={480}
                />
              </div>
            </div>
            <div style={{ display: "flex", gap: "8px" }}>
              <button
                type="submit"
                className="btn-primary"
                style={{ width: "auto" }}
                disabled={busyAction === "create" || newTopic.trim().length < 3}
              >
                {busyAction === "create" ? "Creating..." : "Create Research Project"}
              </button>
            </div>
          </form>
        )}

        {/* Project Switcher Tabs */}
        {loading ? (
          <div style={{ padding: "24px", textAlign: "center", color: "var(--text-muted)", fontSize: "0.85rem" }}>
            Loading research projects...
          </div>
        ) : projects.length > 0 ? (
          <>
            <div className="project-pills-strip">
              {projects.map((p) => (
                <button
                  key={p.id}
                  type="button"
                  className={`filter-pill ${selectedProject?.id === p.id ? "active" : ""}`}
                  onClick={() => setSelectedId(p.id)}
                >
                  {p.title}
                </button>
              ))}
            </div>

            {selectedProject && (
              <div style={{ display: "flex", flexDirection: "column", gap: "14px" }}>
                <div className="info-card" style={{ background: "var(--bg-subtle)" }}>
                  <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start", gap: "12px", flexWrap: "wrap" }}>
                    <div>
                      <h3 style={{ fontFamily: "var(--font-heading)", fontSize: "1.02rem", color: "var(--text-main)" }}>
                        {selectedProject.title}
                      </h3>
                      <div style={{ fontSize: "0.82rem", color: "var(--text-secondary)", marginTop: "3px" }}>
                        <strong>Overarching Topic:</strong> {selectedProject.overarching_topic}
                      </div>
                      <div style={{ display: "flex", gap: "8px", flexWrap: "wrap", marginTop: "8px" }}>
                        <span className="pill-badge">Sub-Topics: {subtopics.length}</span>
                        <span className="pill-badge">
                          Matrix Sessions: {selectedProject.counts?.sessions ?? projectSessions.length}
                        </span>
                        {(selectedProject.counts?.library_papers ?? selectedProject.library_count) !== undefined && (
                          <span className="pill-badge">
                            Library Papers: {selectedProject.counts?.library_papers ?? selectedProject.library_count}
                          </span>
                        )}
                      </div>
                    </div>

                    <div style={{ display: "flex", gap: "8px", flexWrap: "wrap", alignItems: "center" }}>
                      {onOpenPaperOrchestra && (
                        <button
                          type="button"
                          className="btn-primary"
                          style={{ width: "auto", padding: "7px 12px", fontSize: "0.77rem" }}
                          disabled={Boolean(busyAction)}
                          onClick={() => onOpenPaperOrchestra(selectedProject)}
                        >
                          🎼 Draft Full Paper
                        </button>
                      )}
                      {onOpenLibrary && (
                        <button type="button" className="btn-secondary" onClick={onOpenLibrary}>
                          Open Library
                        </button>
                      )}
                      <button
                        type="button"
                        className="btn-secondary"
                        style={{ color: "var(--danger)", borderColor: "#fecaca" }}
                        disabled={Boolean(busyAction)}
                        onClick={() => handleDeleteProject(selectedProject.id)}
                      >
                        Delete Project
                      </button>
                    </div>
                  </div>

                  {/* Sub-View Tabs + AI Workflow Actions */}
                  <div className="project-actions-toolbar" style={{ marginBottom: "8px" }}>
                    <div className="rail-segmented-tabs" style={{ width: "auto" }}>
                      <button
                        type="button"
                        className={`rail-seg-btn ${boardView === "intake" ? "active" : ""}`}
                        onClick={() => setBoardView("intake")}
                      >
                        ✦ One-Input Intake &amp; AI Allocator
                      </button>
                      <button
                        type="button"
                        className={`rail-seg-btn ${boardView === "blueprint" ? "active" : ""}`}
                        onClick={() => setBoardView("blueprint")}
                      >
                        Chapters &amp; Meta-Synthesis
                      </button>
                    </div>
                  </div>
                </div>

                {boardView === "intake" && (
                  <ThesisIntakeWorkbench
                    project={selectedProject}
                    user={user}
                    platformConfig={platformConfig}
                    onProjectUpdated={upsertProjectInState}
                    onSelectSubtopicSession={onSelectSubtopicSession}
                    onUserUpdated={onUserUpdated}
                    onOpenBilling={onOpenBilling}
                    onClose={onClose}
                  />
                )}

                {boardView === "blueprint" && (
                  <>
                    {/* AI Workflow Actions */}
                    <div className="project-actions-toolbar" style={{ paddingTop: 0, borderTop: "none" }}>
                      <div style={{ display: "flex", gap: "6px", alignItems: "center" }}>
                        <label style={{ fontSize: "0.73rem", color: "var(--text-muted)", fontWeight: 600 }}>
                          Buckets:
                          <input
                            type="number"
                            min="2"
                            max="12"
                            value={targetBuckets}
                            onChange={(e) => setTargetBuckets(e.target.value)}
                            className="input-field"
                            style={{ width: "58px", padding: "5px 8px", marginLeft: "6px", display: "inline-block" }}
                          />
                        </label>
                        <button
                          type="button"
                          className="btn-primary"
                          style={{ width: "auto", padding: "8px 14px", fontSize: "0.78rem" }}
                          disabled={Boolean(busyAction)}
                          onClick={handleGenerateBlueprint}
                        >
                          {busyAction === "blueprint" ? "Designing Blueprint..." : "✨ AI Sub-Topic Blueprint"}
                        </button>
                      </div>

                      <button
                        type="button"
                        className="btn-secondary"
                        disabled={Boolean(busyAction)}
                        onClick={handleAutoCluster}
                      >
                        {busyAction === "auto-cluster"
                          ? "Clustering Library..."
                          : "Auto-Cluster Library Papers (<=20/bucket)"}
                      </button>

                      <button
                        type="button"
                        className="btn-secondary"
                        style={{ borderColor: "#bfdbfe", color: "var(--primary)" }}
                        disabled={Boolean(busyAction)}
                        onClick={handleRunMetaSynthesis}
                      >
                        {busyAction === "meta-synthesis"
                          ? "Running Meta-Synthesis..."
                          : "Run Cross-Sub-Topic Meta-Synthesis"}
                      </button>

                      {onOpenPaperOrchestra && (
                        <button
                          type="button"
                          className="btn-primary"
                          style={{ width: "auto", padding: "8px 14px", fontSize: "0.78rem" }}
                          disabled={Boolean(busyAction)}
                          onClick={() => onOpenPaperOrchestra(selectedProject)}
                        >
                          🎼 Draft Full Paper in Orchestra →
                        </button>
                      )}
                    </div>

                    {/* Add Custom Sub-Topic Row */}
                    <form style={{ display: "flex", gap: "8px" }} onSubmit={handleAddCustomBucket}>
                      <input
                        type="text"
                        className="input-field"
                        placeholder="Add a custom sub-topic bucket (e.g., Benchmark Datasets & Evaluation)..."
                        value={newSubtopicTitle}
                        onChange={(e) => setNewSubtopicTitle(e.target.value)}
                        maxLength={160}
                      />
                      <button
                        type="submit"
                        className="btn-secondary"
                        style={{ whiteSpace: "nowrap" }}
                        disabled={Boolean(busyAction) || !newSubtopicTitle.trim()}
                      >
                        + Add Sub-Topic
                      </button>
                    </form>

                    {/* Sub-Topic Cards Grid */}
                    {subtopics.length === 0 ? (
                      <div className="info-card" style={{ textAlign: "center", padding: "22px" }}>
                        <p style={{ color: "var(--text-muted)" }}>
                          No sub-topic buckets yet. Click <strong>AI Sub-Topic Blueprint</strong> to plan top-down chapters,{" "}
                          <strong>Auto-Cluster Library Papers</strong> for bottom-up bucketing, or add a custom bucket above.
                        </p>
                      </div>
                    ) : (
                      <div className="subtopic-grid">
                        {subtopics.map((bucket, idx) => {
                          const title = bucket.subtopic_title || bucket.title || `Sub-Topic ${idx + 1}`;
                          const cap = bucket.suggested_paper_cap || bucket.cap || 20;
                          const assignedCount =
                            bucket.paper_count ??
                            bucket.papers?.length ??
                            bucket.paper_ids?.length ??
                            0;
                          const linkedSession =
                            projectSessions.find(
                              (s) => s.session_id === bucket.session_id || s.subtopic_label === title
                            ) || null;
                          const queries = bucket.search_queries || [];

                          return (
                            <div key={bucket.id || `${title}-${idx}`} className="subtopic-card">
                              <div className="subtopic-card-top">
                                <h4>{title}</h4>
                                <div style={{ display: "flex", gap: "6px", alignItems: "center" }}>
                                  <span
                                    className={`pill-badge ${assignedCount >= cap ? "chai" : assignedCount > 0 ? "emerald" : ""
                                      }`}
                                    style={{ fontSize: "0.7rem", fontFamily: "var(--font-mono)" }}
                                  >
                                    {assignedCount}/{cap}
                                  </span>
                                  <button
                                    type="button"
                                    className="btn-remove"
                                    title="Remove sub-topic bucket"
                                    aria-label={`Remove sub-topic bucket ${title}`}
                                    onClick={() => handleRemoveBucket(idx)}
                                  >
                                    ✕
                                  </button>
                                </div>
                              </div>

                              {bucket.rationale && (
                                <p style={{ fontSize: "0.78rem", color: "var(--text-secondary)", lineHeight: 1.45 }}>
                                  {bucket.rationale}
                                </p>
                              )}

                              {queries.length > 0 && (
                                <div style={{ display: "flex", gap: "5px", flexWrap: "wrap" }}>
                                  {queries.map((q, qIdx) => (
                                    <button
                                      key={qIdx}
                                      type="button"
                                      className="filter-pill"
                                      style={{ fontSize: "0.69rem", padding: "3px 8px" }}
                                      title="Search 250M+ papers with this query"
                                      onClick={() => {
                                        if (onSearchSubtopicQuery) {
                                          onSearchSubtopicQuery(q, selectedProject, title);
                                          onClose();
                                        }
                                      }}
                                    >
                                      🔍 {q}
                                    </button>
                                  ))}
                                </div>
                              )}

                              {Array.isArray(bucket.papers) && bucket.papers.length > 0 && (
                                <div style={{ fontSize: "0.73rem", color: "var(--text-muted)", maxHeight: "84px", overflowY: "auto" }}>
                                  {bucket.papers.slice(0, 5).map((bp, bIdx) => (
                                    <div key={bIdx} style={{ whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis" }}>
                                      • {bp.title || bp}
                                    </div>
                                  ))}
                                  {bucket.papers.length > 5 && <div>+{bucket.papers.length - 5} more papers</div>}
                                </div>
                              )}

                              <div style={{ marginTop: "auto", display: "flex", justifyContent: "space-between", alignItems: "center", gap: "8px", paddingTop: "8px", borderTop: "1px solid var(--border-light)" }}>
                                {linkedSession ? (
                                  <span className="pill-badge emerald" style={{ fontSize: "0.68rem" }}>
                                    Session: {linkedSession.status} ({linkedSession.paper_count || 0}p)
                                  </span>
                                ) : (
                                  <span style={{ fontSize: "0.71rem", color: "var(--text-muted)" }}>
                                    Ready for 20-Col Matrix
                                  </span>
                                )}
                                <button
                                  type="button"
                                  className="btn-primary"
                                  style={{ width: "auto", padding: "6px 12px", fontSize: "0.75rem" }}
                                  disabled={Boolean(busyAction)}
                                  onClick={() => handleOpenOrCreateBucketSession(bucket)}
                                >
                                  {busyAction === `open-${title}`
                                    ? "Opening..."
                                    : linkedSession
                                      ? "Open Matrix Session →"
                                      : "Open / Create Matrix Session"}
                                </button>
                              </div>
                            </div>
                          );
                        })}
                      </div>
                    )}

                    {/* Cross-Sub-Topic Meta-Synthesis Card */}
                    {metaSynthesis && (
                      <div className="hypothesis-hero" style={{ marginTop: "4px" }}>
                        <h3>Cross-Sub-Topic Project Meta-Synthesis</h3>
                        {metaSynthesis.executive_summary && (
                          <p style={{ fontSize: "0.86rem", color: "var(--text-main)", lineHeight: 1.55, marginBottom: "10px" }}>
                            {metaSynthesis.executive_summary}
                          </p>
                        )}
                        {metaSynthesis.synthesis_narrative && (
                          <p style={{ fontSize: "0.85rem", color: "var(--text-secondary)", lineHeight: 1.55, marginBottom: "10px" }}>
                            {metaSynthesis.synthesis_narrative}
                          </p>
                        )}
                        {Array.isArray(metaSynthesis.clusters) && metaSynthesis.clusters.length > 0 && (
                          <div style={{ display: "flex", flexWrap: "wrap", gap: "6px", marginBottom: "8px" }}>
                            {metaSynthesis.clusters.map((c, i) => (
                              <span key={i} className="pill-badge emerald">
                                {c.cluster_name || c.shared_theme} ({(c.paper_titles || []).length}p)
                              </span>
                            ))}
                          </div>
                        )}
                        {Array.isArray(metaSynthesis.cross_chapter_themes) && metaSynthesis.cross_chapter_themes.length > 0 && (
                          <div style={{ display: "flex", flexWrap: "wrap", gap: "6px", marginBottom: "8px" }}>
                            {metaSynthesis.cross_chapter_themes.map((t, i) => (
                              <span key={i} className="pill-badge emerald">
                                {typeof t === "string" ? t : t.theme || t.title}
                              </span>
                            ))}
                          </div>
                        )}
                        {Array.isArray(metaSynthesis.gaps) && metaSynthesis.gaps.length > 0 && (
                          <div style={{ fontSize: "0.8rem", color: "var(--text-secondary)", marginTop: "6px" }}>
                            <strong>Cross-Chapter Research Gaps ({metaSynthesis.gaps.length}):</strong>
                            <ul style={{ paddingLeft: "18px", marginTop: "4px" }}>
                              {metaSynthesis.gaps.map((g, i) => (
                                <li key={i}>
                                  <strong>{g.gap_title}:</strong> {g.gap_description}
                                </li>
                              ))}
                            </ul>
                          </div>
                        )}
                        {Array.isArray(metaSynthesis.master_gaps) && metaSynthesis.master_gaps.length > 0 && (
                          <div style={{ fontSize: "0.8rem", color: "var(--text-secondary)" }}>
                            <strong>Master Thesis Gaps:</strong>
                            <ul style={{ paddingLeft: "18px", marginTop: "4px" }}>
                              {metaSynthesis.master_gaps.map((g, i) => (
                                <li key={i}>{typeof g === "string" ? g : g.gap_title || g.description}</li>
                              ))}
                            </ul>
                          </div>
                        )}
                      </div>
                    )}
                  </>
                )}
              </div>
            )}
          </>
        ) : null}
      </div>
    </div>
  );
}
