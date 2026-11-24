import React, { useEffect, useMemo, useRef, useState } from "react";
import {
  ApiError,
  aiAllocateProjectSections,
  apiRequest,
  attachPdfToSectionPaper,
  getProjectBatchStatus,
  getProjectIncorporateOaStatus,
  incorporateProjectOaPdfs,
  materializeProjectSection,
  refreshProjectOaLinks,
  runProjectBatchMatrices,
  uploadProjectBulkFiles,
} from "../api";

const ACCEPTED_EXTS = ".pdf,.xlsx,.csv,.tsv,.ris,.bib,.bibtex";

export default function ThesisIntakeWorkbench({
  project,
  user,
  platformConfig,
  onProjectUpdated,
  onSelectSubtopicSession,
  onUserUpdated,
  onOpenBilling,
  onClose,
}) {
  const fileInputRef = useRef(null);
  const [filesUploading, setFilesUploading] = useState(false);
  const [uploadingCount, setUploadingCount] = useState(0);
  const [dragActive, setDragActive] = useState(false);
  const [isConfidential, setIsConfidential] = useState(false);
  const [enrichMetadata, setEnrichMetadata] = useState(true);
  const [ingestSummary, setIngestSummary] = useState(null);

  // Step 2: AI Section Architect & Allocation
  const [overarchingTopic, setOverarchingTopic] = useState(project?.overarching_topic || "");
  const [targetSections, setTargetSections] = useState("auto");
  const [sectionHintsInput, setSectionHintsInput] = useState("");
  const [allocating, setAllocating] = useState(false);

  // Step 3: Batch Runner & Materialization
  const [allowAbstractFallback, setAllowAbstractFallback] = useState(
    Boolean(platformConfig?.feature_flags?.abstract_fallback_default)
  );
  const [selectedBucketIds, setSelectedBucketIds] = useState([]);
  const [materializingId, setMaterializingId] = useState("");
  const [attachingPaperId, setAttachingPaperId] = useState("");
  const [launchingBatch, setLaunchingBatch] = useState(false);
  const [refreshingOa, setRefreshingOa] = useState(false);
  const [startingOaIngest, setStartingOaIngest] = useState(false);
  const [oaIngestJob, setOaIngestJob] = useState(null);
  const [batchJob, setBatchJob] = useState(project?.batch_job || null);

  const [error, setError] = useState("");
  const [infoMsg, setInfoMsg] = useState("");
  const [creditShortfall, setCreditShortfall] = useState(null);

  useEffect(() => {
    setOverarchingTopic(project?.overarching_topic || "");
    setBatchJob(project?.batch_job || null);
    const subs = Array.isArray(project?.subtopics) ? project.subtopics : [];
    setSelectedBucketIds(subs.map((b) => b.bucket_id || b.id).filter(Boolean));
  }, [project?.id, project?.subtopics?.length]);

  const libraryPapers = project?.library_papers || [];
  const paperMap = useMemo(() => {
    const map = new Map();
    libraryPapers.forEach((p) => map.set(p.id, p));
    return map;
  }, [libraryPapers]);

  const subtopics = Array.isArray(project?.subtopics) ? project.subtopics : [];
  const readiness = project?.readiness_summary || {
    total: libraryPapers.length,
    local_pdf: libraryPapers.filter((p) => p.pdf_status === "local").length,
    oa_pdf: libraryPapers.filter((p) => p.pdf_status === "oa").length,
    needs_pdf: libraryPapers.filter((p) => p.pdf_status === "missing").length,
  };

  // Poll batch status while running
  useEffect(() => {
    if (!project?.id || batchJob?.status !== "running") return undefined;
    let active = true;
    const timer = setInterval(async () => {
      try {
        const res = await getProjectBatchStatus(project.id);
        if (!active) return;
        const job = res?.batch_job;
        if (job) {
          setBatchJob(job);
          if (job.status !== "running") {
            const fresh = await apiRequest(`/api/projects/${encodeURIComponent(project.id)}`);
            if (active && fresh && onProjectUpdated) onProjectUpdated(fresh);
          }
        }
      } catch {
        // ignore transient poll failure
      }
    }, 2500);
    return () => {
      active = false;
      clearInterval(timer);
    };
  }, [project?.id, batchJob?.status]);

  // Poll live OA PDF incorporation progress while running
  useEffect(() => {
    if (!project?.id || oaIngestJob?.status !== "running") return undefined;
    let active = true;
    const timer = setInterval(async () => {
      try {
        const res = await getProjectIncorporateOaStatus(project.id);
        if (!active) return;
        if (res?.project && onProjectUpdated) {
          onProjectUpdated(res.project);
        }
        const job = res?.job;
        if (job) {
          setOaIngestJob(job);
          if (job.status !== "running") {
            const syncNote = job.synced_to_sessions
              ? ` (synced ${job.synced_to_sessions} into existing sections)`
              : "";
            const unavailNote = job.unavailable
              ? ` · ${job.unavailable} embargoed/paywalled moved to Needs PDF.`
              : ".";
            setInfoMsg(
              `Incorporated ${job.incorporated || 0} OA full-text PDFs into your Local Vault${syncNote}${unavailNote}`
            );
          }
        }
      } catch {
        // ignore transient poll failure
      }
    }, 1500);
    return () => {
      active = false;
      clearInterval(timer);
    };
  }, [project?.id, oaIngestJob?.status]);

  const handleBulkFiles = async (fileList) => {
    const files = Array.from(fileList || []);
    if (!files.length || !project?.id || filesUploading) return;
    setError("");
    setInfoMsg("");
    setUploadingCount(files.length);
    setFilesUploading(true);
    try {
      const res = await uploadProjectBulkFiles(project.id, files, {
        isConfidential,
        enrichMetadata,
      });
      setIngestSummary(res);
      if (res?.project && onProjectUpdated) {
        onProjectUpdated(res.project);
      }
      setInfoMsg(
        `Ingested ${res.added_pdfs || 0} PDF(s) + ${res.added_references || 0} reference(s)` +
          (res.matched_pdfs_to_refs ? ` (${res.matched_pdfs_to_refs} PDFs merged into Excel/RIS/Bib rows)` : "") +
          (res.enrichment?.abstracts_filled ? ` · Enriched ${res.enrichment.abstracts_filled} abstracts via OpenAlex.` : ".")
      );
      if (Array.isArray(res?.errors) && res.errors.length > 0) {
        setError(res.errors.join(" · "));
      }
    } catch (err) {
      setError(err.message || "Bulk ingestion failed.");
    } finally {
      setFilesUploading(false);
      setUploadingCount(0);
    }
  };

  const handleRefreshOaLinks = async () => {
    if (!project?.id || refreshingOa) return;
    setError("");
    setInfoMsg("");
    setRefreshingOa(true);
    try {
      const res = await refreshProjectOaLinks(project.id);
      if (res?.project && onProjectUpdated) {
        onProjectUpdated(res.project);
      }
      const r = res?.project?.readiness_summary || {};
      setInfoMsg(
        `Resolved ${r.oa_pdf || 0} Open-Access PDFs / NIH PMC full-text papers · ${r.needs_pdf || 0} still need local PDF upload.`
      );
    } catch (err) {
      setError(err.message || "Failed to resolve Open-Access PDF links.");
    } finally {
      setRefreshingOa(false);
    }
  };

  const handleIncorporateOaPdfs = async () => {
    if (!project?.id || startingOaIngest || oaIngestJob?.status === "running") return;
    setError("");
    setInfoMsg("");
    setStartingOaIngest(true);
    try {
      const res = await incorporateProjectOaPdfs(project.id);
      if (res?.project && onProjectUpdated) {
        onProjectUpdated(res.project);
      }
      if (res?.job) {
        setOaIngestJob(res.job);
        if (res.job.status === "completed" && res.job.total === 0) {
          setInfoMsg("All resolved Open-Access papers are already incorporated into your Local PDF Vault.");
        }
      }
    } catch (err) {
      setError(err.message || "Failed to incorporate Open-Access PDFs.");
    } finally {
      setStartingOaIngest(false);
    }
  };

  const handleDrop = (e) => {
    e.preventDefault();
    e.stopPropagation();
    setDragActive(false);
    if (filesUploading) return;
    const dropped = Array.from(e.dataTransfer?.files || []);
    if (dropped.length > 0) handleBulkFiles(dropped);
  };

  const freeAllocLimit = platformConfig?.quota_limits?.free_ai_allocations_per_project ?? 1;
  const allocUsed = project?.ai_allocations_used ?? 0;
  const reallocCost = platformConfig?.quota_limits?.reallocation_studio_credit_cost ?? 1;
  const isNextAllocFree = user?.role === "admin" || allocUsed < freeAllocLimit;

  const handleAiAllocate = async (e) => {
    e.preventDefault();
    if (!project?.id || allocating) return;
    setError("");
    setInfoMsg("");
    setCreditShortfall(null);
    setAllocating(true);
    try {
      const hints = sectionHintsInput
        .split(/\n|;/)
        .map((s) => s.trim())
        .filter(Boolean);
      const res = await aiAllocateProjectSections(project.id, {
        overarching_topic: overarchingTopic.trim() || project.overarching_topic,
        target_sections: targetSections === "auto" ? null : Number(targetSections),
        user_section_hints: hints.length ? hints : null,
        max_papers_per_section: platformConfig?.quota_limits?.max_papers_full ?? 20,
      });
      if (res?.project && onProjectUpdated) {
        onProjectUpdated(res.project);
      }
      if (res?.studio_credits_remaining !== undefined && user && onUserUpdated) {
        onUserUpdated({ ...user, studio_credits: res.studio_credits_remaining });
      }
      const count = (res?.subtopics || []).length;
      setInfoMsg(
        `AI allocated ${readiness.total} reference(s) across ${count} structured report/thesis sections (<=20 Core Matrix papers per section).`
      );
    } catch (err) {
      if (err instanceof ApiError && err.status === 402 && onOpenBilling) {
        onOpenBilling();
      }
      setError(err.message || "AI section allocation failed.");
    } finally {
      setAllocating(false);
    }
  };

  const handleMovePaperSection = async (paperId, fromBucketIdx, toBucketIdx) => {
    if (fromBucketIdx === toBucketIdx) return;
    const cap = platformConfig?.quota_limits?.max_papers_full ?? 20;
    const next = subtopics.map((b, idx) => {
      const copy = { ...b };
      const core = [...(copy.core_paper_ids || copy.paper_ids || [])];
      const supp = [...(copy.supporting_paper_ids || [])];
      if (idx === fromBucketIdx) {
        copy.core_paper_ids = core.filter((id) => id !== paperId);
        copy.supporting_paper_ids = supp.filter((id) => id !== paperId);
      } else if (idx === toBucketIdx) {
        if (!core.includes(paperId) && !supp.includes(paperId)) {
          if (core.length < cap) core.push(paperId);
          else supp.push(paperId);
        }
        copy.core_paper_ids = core;
        copy.supporting_paper_ids = supp;
      }
      copy.paper_ids = copy.core_paper_ids || [];
      copy.paper_count = (copy.core_paper_ids || []).length;
      return copy;
    });

    try {
      const updated = await apiRequest(`/api/projects/${encodeURIComponent(project.id)}`, {
        method: "PATCH",
        body: JSON.stringify({ subtopics: next }),
      });
      if (updated && onProjectUpdated) onProjectUpdated(updated);
    } catch (err) {
      setError(err.message || "Could not move paper between sections.");
    }
  };

  const handleToggleCoreSupporting = async (bucketIdx, paperId, makeCore) => {
    const cap = platformConfig?.quota_limits?.max_papers_full ?? 20;
    const b = { ...subtopics[bucketIdx] };
    let core = [...(b.core_paper_ids || b.paper_ids || [])];
    let supp = [...(b.supporting_paper_ids || [])];
    if (makeCore) {
      if (core.length >= cap) {
        setError(`Section "${b.subtopic_title}" already has ${cap}/${cap} Core Matrix papers. Demote one first.`);
        return;
      }
      supp = supp.filter((id) => id !== paperId);
      if (!core.includes(paperId)) core.push(paperId);
    } else {
      core = core.filter((id) => id !== paperId);
      if (!supp.includes(paperId)) supp.push(paperId);
    }
    b.core_paper_ids = core;
    b.supporting_paper_ids = supp;
    b.paper_ids = core;
    b.paper_count = core.length;

    const next = subtopics.map((item, idx) => (idx === bucketIdx ? b : item));
    try {
      const updated = await apiRequest(`/api/projects/${encodeURIComponent(project.id)}`, {
        method: "PATCH",
        body: JSON.stringify({ subtopics: next }),
      });
      if (updated && onProjectUpdated) onProjectUpdated(updated);
    } catch (err) {
      setError(err.message || "Could not update paper slot.");
    }
  };

  const handleAttachMissingPdf = async (bucketId, libPaperId, file) => {
    if (!file || !project?.id) return;
    setError("");
    setAttachingPaperId(libPaperId);
    try {
      await attachPdfToSectionPaper(project.id, bucketId, libPaperId, file);
      const fresh = await apiRequest(`/api/projects/${encodeURIComponent(project.id)}`);
      if (fresh && onProjectUpdated) onProjectUpdated(fresh);
      setInfoMsg("Attached PDF to reference slot (upgraded to Tier 2 Full-Text).");
    } catch (err) {
      setError(err.message || "Failed to attach PDF.");
    } finally {
      setAttachingPaperId("");
    }
  };

  const handleMaterializeAndOpen = async (bucket) => {
    const bid = bucket.bucket_id || bucket.id;
    if (!bid || materializingId) return;
    setError("");
    setMaterializingId(bid);
    try {
      const res = await materializeProjectSection(project.id, bid, {
        allow_abstract_fallback: allowAbstractFallback,
        is_confidential: isConfidential,
      });
      if (res?.missing_pdf_papers?.length && !allowAbstractFallback) {
        setInfoMsg(
          `Materialized ${res.total_papers} full-text PDF(s). ${res.missing_pdf_papers.length} paywalled paper(s) stayed out of Matrix slots (drop PDFs on them or toggle Abstract-Only Fallback).`
        );
      }
      if (res?.session && onSelectSubtopicSession) {
        onSelectSubtopicSession(res.session, project, bucket.subtopic_title);
        if (onClose) onClose();
      }
    } catch (err) {
      setError(err.message || "Failed to materialize section session.");
    } finally {
      setMaterializingId("");
    }
  };

  const handleLaunchBatch = async () => {
    if (!project?.id || !selectedBucketIds.length || launchingBatch) return;
    setError("");
    setInfoMsg("");
    setCreditShortfall(null);
    setLaunchingBatch(true);
    try {
      const res = await runProjectBatchMatrices(project.id, {
        bucket_ids: selectedBucketIds,
        allow_abstract_fallback: allowAbstractFallback,
        run_stress_test: true,
        is_confidential: isConfidential,
      });
      if (res?.batch_job) {
        setBatchJob(res.batch_job);
      }
      setInfoMsg(
        `Started sequential batch queue across ${selectedBucketIds.length} section(s) (1 Full Matrix Credit deducted per section as it starts).`
      );
    } catch (err) {
      if (err instanceof ApiError && err.status === 402) {
        const payload = err.payload?.detail || err.payload || {};
        setCreditShortfall(payload);
        setError(payload.message || err.message || "Insufficient Full Matrix Credits.");
      } else {
        setError(err.message || "Batch launch failed.");
      }
    } finally {
      setLaunchingBatch(false);
    }
  };

  const handleRetryIncompleteBatch = async () => {
    const incompleteIds = (batchJob?.items || [])
      .filter((it) => it.status === "partial" || it.status === "error")
      .map((it) => it.bucket_id)
      .filter(Boolean);
    if (!project?.id || !incompleteIds.length || launchingBatch || batchJob?.status === "running") return;
    setError("");
    setInfoMsg("");
    setCreditShortfall(null);
    setLaunchingBatch(true);
    try {
      const res = await runProjectBatchMatrices(project.id, {
        bucket_ids: incompleteIds,
        allow_abstract_fallback: allowAbstractFallback,
        run_stress_test: true,
        is_confidential: isConfidential,
      });
      if (res?.batch_job) {
        setBatchJob(res.batch_job);
      }
      setInfoMsg(
        `Retrying missing papers across ${incompleteIds.length} incomplete section(s) (0 extra credits).`
      );
    } catch (err) {
      setError(err.message || "Batch retry failed.");
    } finally {
      setLaunchingBatch(false);
    }
  };

  const toggleBucketSelection = (bid) => {
    setSelectedBucketIds((prev) =>
      prev.includes(bid) ? prev.filter((x) => x !== bid) : [...prev, bid]
    );
  };

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: "16px" }}>
      {error && <div className="alert-banner error">{error}</div>}
      {infoMsg && <div className="alert-banner success">{infoMsg}</div>}

      {creditShortfall && (
        <div className="alert-banner warning" style={{ flexDirection: "column", alignItems: "flex-start" }}>
          <div style={{ fontWeight: 700 }}>
            Need {creditShortfall.credits_needed} Full Matrix Credits · Wallet has {creditShortfall.credits_available ?? 0}
          </div>
          <div style={{ fontSize: "0.78rem" }}>
            Recommended v3 pass for this project size: <strong>{creditShortfall.recommended_package}</strong> (or add modular ₹29 Matrix Passes).
          </div>
          {onOpenBilling && (
            <button type="button" className="btn-primary" style={{ width: "auto", padding: "6px 14px", fontSize: "0.78rem" }} onClick={onOpenBilling}>
              Get Credits / Bundle Pass →
            </button>
          )}
        </div>
      )}

      {/* STEP 1: ONE-INPUT UNIFIED DROPZONE */}
      <div className="info-card" style={{ display: "flex", flexDirection: "column", gap: "10px" }}>
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: "8px" }}>
          <div>
            <span className="studio-eyebrow">Step 1 · Unified One-Input Research Dropzone</span>
            <h4 style={{ margin: "2px 0 0", fontSize: "0.95rem" }}>
              Drop PDFs + Excel/CSV Reference Sheets + .ris + .bib Together
            </h4>
          </div>
          <div style={{ display: "flex", gap: "6px", flexWrap: "wrap", alignItems: "center" }}>
            <span className="meta-chip">{readiness.total} Unique Papers</span>
            <span className="meta-chip risk-low">{readiness.local_pdf} Local PDFs</span>
            <span className="meta-chip">{readiness.oa_pdf} OA Auto-Fetch</span>
            {readiness.needs_pdf > 0 && (
              <span className="meta-chip risk-medium">{readiness.needs_pdf} Needs PDF</span>
            )}
            {readiness.total > readiness.local_pdf && (
              <button
                type="button"
                className="btn-secondary"
                style={{ padding: "3px 10px", fontSize: "0.72rem" }}
                disabled={refreshingOa || oaIngestJob?.status === "running"}
                onClick={handleRefreshOaLinks}
                title="Clean non-PDF landing links and resolve verified Open-Access PDFs + NIH PMC full-text sources"
              >
                {refreshingOa ? "Resolving OA..." : "🔄 Resolve OA PDFs"}
              </button>
            )}
            {(readiness.oa_pdf > 0 || oaIngestJob?.status === "running") && (
              <button
                type="button"
                className="btn-primary"
                style={{ width: "auto", padding: "4px 12px", fontSize: "0.73rem" }}
                disabled={startingOaIngest || refreshingOa || oaIngestJob?.status === "running"}
                onClick={handleIncorporateOaPdfs}
                title="Download all resolved Open-Access PDFs & NIH PMC full-text papers into your Local PDF Vault and sync them into sections"
              >
                {oaIngestJob?.status === "running"
                  ? `Incorporating ${oaIngestJob.processed || 0}/${oaIngestJob.total || readiness.oa_pdf}...`
                  : `⬇ Incorporate OA PDFs (${readiness.oa_pdf})`}
              </button>
            )}
          </div>
        </div>

        {oaIngestJob?.status === "running" && (
          <div
            style={{
              padding: "8px 12px",
              borderRadius: "8px",
              background: "var(--bg-subtle)",
              border: "1px solid var(--border-light)",
              display: "flex",
              flexDirection: "column",
              gap: "6px",
            }}
          >
            <div style={{ display: "flex", justifyContent: "space-between", fontSize: "0.75rem", gap: "8px" }}>
              <strong>
                Incorporating OA PDFs into Local Vault ({oaIngestJob.processed || 0}/{oaIngestJob.total || 0})
              </strong>
              <span style={{ color: "var(--text-secondary)", fontFamily: "var(--font-mono)" }}>
                {oaIngestJob.incorporated || 0} saved · {oaIngestJob.unavailable || 0} unavailable
              </span>
            </div>
            <div
              style={{
                width: "100%",
                height: "6px",
                borderRadius: "999px",
                background: "var(--border-light)",
                overflow: "hidden",
              }}
            >
              <div
                style={{
                  height: "100%",
                  width: `${oaIngestJob.total ? Math.round(((oaIngestJob.processed || 0) / oaIngestJob.total) * 100) : 0}%`,
                  background: "var(--primary)",
                  transition: "width 0.25s ease",
                }}
              />
            </div>
            {oaIngestJob.current_title && (
              <div style={{ fontSize: "0.71rem", color: "var(--text-muted)", whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis" }}>
                Fetching: {oaIngestJob.current_title}
              </div>
            )}
          </div>
        )}

        <input
          ref={fileInputRef}
          type="file"
          accept={ACCEPTED_EXTS}
          multiple
          style={{ display: "none" }}
          disabled={filesUploading}
          onChange={(e) => {
            const picked = Array.from(e.target.files || []);
            e.target.value = "";
            if (picked.length > 0) handleBulkFiles(picked);
          }}
        />

        <div
          className={`thesis-dropzone ${dragActive ? "drag-active" : ""}`}
          role="button"
          tabIndex={0}
          onClick={() => !filesUploading && fileInputRef.current?.click()}
          onKeyDown={(e) => {
            if ((e.key === "Enter" || e.key === " ") && !filesUploading) {
              e.preventDefault();
              fileInputRef.current?.click();
            }
          }}
          onDragEnter={(e) => {
            e.preventDefault();
            e.stopPropagation();
            setDragActive(true);
          }}
          onDragOver={(e) => {
            e.preventDefault();
            e.stopPropagation();
            if (e.dataTransfer) e.dataTransfer.dropEffect = "copy";
            if (!dragActive) setDragActive(true);
          }}
          onDragLeave={(e) => {
            e.preventDefault();
            e.stopPropagation();
            setDragActive(false);
          }}
          onDrop={handleDrop}
        >
          <div style={{ fontWeight: 700, fontSize: "0.9rem", color: "var(--text-main)" }}>
            {filesUploading
              ? `Uploading & Ingesting ${uploadingCount || ""} File(s)... (Reconciling DOIs & Enriching Abstracts)`
              : "Drag & Drop Any Mix of PDFs, .xlsx / .csv Spreadsheets, .ris, and .bib Files"}
          </div>
          <div style={{ fontSize: "0.75rem", color: "var(--text-muted)", marginTop: "4px" }}>
            Scopus / Web of Science / PubMed Excel columns auto-map · Uploaded PDFs automatically merge onto matching DOI rows
          </div>
          <div style={{ marginTop: "10px" }}>
            <button
              type="button"
              className="btn-secondary"
              style={{ padding: "6px 14px", fontSize: "0.78rem" }}
              disabled={filesUploading}
              onClick={(e) => {
                e.stopPropagation();
                if (!filesUploading) fileInputRef.current?.click();
              }}
            >
              {filesUploading ? "Uploading..." : "Choose Files (PDF / Excel / CSV / RIS / BibTeX)"}
            </button>
          </div>
        </div>

        {libraryPapers.length > 0 && (
          <details className="ingested-preview-details">
            <summary style={{ cursor: "pointer", fontSize: "0.76rem", fontWeight: 600, color: "var(--text-secondary)" }}>
              Uploaded Project Library ({libraryPapers.length} paper{libraryPapers.length === 1 ? "" : "s"} ready for Step 2 AI Allocation)
            </summary>
            <div className="ingested-preview-strip">
              {libraryPapers.slice(0, 60).map((lp) => (
                <div key={lp.id} className="ingested-preview-chip" title={lp.title}>
                  <span className={`pdf-status-pill ${lp.pdf_status}`}>
                    {lp.pdf_status === "local" ? "PDF" : lp.pdf_status === "oa" ? "OA" : "Ref"}
                  </span>
                  <span className="section-paper-title">{lp.title}</span>
                </div>
              ))}
              {libraryPapers.length > 60 && (
                <div style={{ fontSize: "0.72rem", color: "var(--text-muted)" }}>
                  +{libraryPapers.length - 60} more papers
                </div>
              )}
            </div>
          </details>
        )}

        <div style={{ display: "flex", gap: "16px", flexWrap: "wrap", fontSize: "0.76rem", color: "var(--text-secondary)" }}>
          <label style={{ display: "inline-flex", alignItems: "center", gap: "6px", cursor: "pointer" }}>
            <input
              type="checkbox"
              checked={enrichMetadata}
              onChange={(e) => setEnrichMetadata(e.target.checked)}
              disabled={isConfidential}
            />
            <span>Auto-fill missing abstracts &amp; OA PDF links via OpenAlex (₹0)</span>
          </label>
          <label style={{ display: "inline-flex", alignItems: "center", gap: "6px", cursor: "pointer" }}>
            <input
              type="checkbox"
              checked={isConfidential}
              onChange={(e) => setIsConfidential(e.target.checked)}
            />
            <span>Confidential Zone 2 Drafts (disable external lookups &amp; global cache)</span>
          </label>
        </div>

        {ingestSummary?.detected_columns && Object.keys(ingestSummary.detected_columns).length > 0 && (
          <div style={{ fontSize: "0.73rem", color: "var(--text-muted)" }}>
            <strong>Spreadsheet Column Mapping:</strong>{" "}
            {Object.entries(ingestSummary.detected_columns)
              .map(([k, v]) => `${k} ← "${v}"`)
              .join(" · ")}
          </div>
        )}
      </div>

      {/* STEP 2: AI SECTION ARCHITECT & PAPER ALLOCATOR */}
      <form className="info-card form-stack" onSubmit={handleAiAllocate}>
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: "8px" }}>
          <div>
            <span className="studio-eyebrow">Step 2 · Hybrid AI Section Architect</span>
            <h4 style={{ margin: "2px 0 0", fontSize: "0.95rem" }}>
              Generate Report Sections &amp; Allocate &le;20 Core Papers per Section
            </h4>
          </div>
          <span className="pill-badge emerald" style={{ fontSize: "0.72rem" }}>
            {isNextAllocFree ? "✓ Next AI Allocation Free" : `${reallocCost} Studio Credit`}
          </span>
        </div>

        <div className="input-row-grid">
          <div>
            <label className="field-label" htmlFor="alloc-topic">Overarching Thesis / Report Goal</label>
            <input
              id="alloc-topic"
              type="text"
              className="input-field"
              value={overarchingTopic}
              onChange={(e) => setOverarchingTopic(e.target.value)}
              maxLength={480}
            />
          </div>
          <div>
            <label className="field-label" htmlFor="alloc-count">Target Sections (20 Core Papers Max / Section)</label>
            <select
              id="alloc-count"
              className="input-field"
              value={targetSections}
              onChange={(e) => setTargetSections(e.target.value)}
            >
              <option value="auto">Auto (Optimal ~20 papers/section)</option>
              {[2, 3, 4, 5, 6, 8, 10, 12].map((n) => (
                <option key={n} value={String(n)}>
                  {n} Sections (up to {n * 20} Core Matrix slots)
                </option>
              ))}
            </select>
          </div>
        </div>

        <div>
          <label className="field-label" htmlFor="alloc-hints">
            Optional Section Outline Hints (separate by semicolon or new line — leave blank for AI-designed structure)
          </label>
          <input
            id="alloc-hints"
            type="text"
            className="input-field"
            placeholder="e.g., Ionizable Lipid Chemistry; Spleen vs Hepatic Tropism; Blood-Brain Barrier Delivery; Clinical Safety"
            value={sectionHintsInput}
            onChange={(e) => setSectionHintsInput(e.target.value)}
          />
        </div>

        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: "10px", flexWrap: "wrap" }}>
          <button
            type="submit"
            className="btn-primary"
            style={{ width: "auto" }}
            disabled={allocating || readiness.total === 0}
          >
            {allocating ? "Designing Sections & Allocating..." : "✨ Generate Sections & Allocate Papers"}
          </button>

          {subtopics.length > 0 && (
            <div style={{ display: "flex", alignItems: "center", gap: "10px", flexWrap: "wrap" }}>
              <label style={{ display: "inline-flex", alignItems: "center", gap: "6px", fontSize: "0.75rem", cursor: "pointer" }}>
                <input
                  type="checkbox"
                  checked={allowAbstractFallback}
                  onChange={(e) => setAllowAbstractFallback(e.target.checked)}
                />
                <span>Include paywalled rows via Abstract-Only Fallback</span>
              </label>
              <button
                type="button"
                className="btn-secondary"
                style={{ fontWeight: 700, borderColor: "var(--primary)", color: "var(--primary)" }}
                disabled={launchingBatch || selectedBucketIds.length === 0 || batchJob?.status === "running"}
                onClick={handleLaunchBatch}
              >
                {batchJob?.status === "running"
                  ? "Batch Running..."
                  : launchingBatch
                  ? "Starting Queue..."
                  : `▶ Run Selected Sections (${selectedBucketIds.length} × 1 Credit)`}
              </button>
            </div>
          )}
        </div>
      </form>

      {/* LIVE BATCH STATUS BAR */}
      {batchJob && Array.isArray(batchJob.items) && batchJob.items.length > 0 && (
        <div className="info-card" style={{ background: "var(--bg-subtle)" }}>
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: "8px", marginBottom: "8px" }}>
            <strong style={{ fontSize: "0.86rem" }}>
              Batch Multi-Section Queue Status: {String(batchJob.status || "idle").toUpperCase()}
            </strong>
            <div style={{ display: "flex", alignItems: "center", gap: "8px", flexWrap: "wrap" }}>
              {batchJob.status !== "running" &&
                batchJob.items.some((it) => it.status === "partial" || it.status === "error") && (
                  <button
                    type="button"
                    className="btn-secondary"
                    style={{ padding: "4px 10px", fontSize: "0.74rem", fontWeight: 700, borderColor: "var(--primary)", color: "var(--primary)" }}
                    disabled={launchingBatch}
                    onClick={handleRetryIncompleteBatch}
                  >
                    {launchingBatch ? "Starting Retry..." : "↻ Retry Incomplete Sections (0 Credits)"}
                  </button>
                )}
              <span style={{ fontSize: "0.74rem", color: "var(--text-muted)" }}>
                Bounded Sequential Execution (1 section active at a time)
              </span>
            </div>
          </div>
          <div style={{ display: "flex", flexDirection: "column", gap: "6px" }}>
            {batchJob.items.map((it) => (
              <div
                key={it.bucket_id}
                style={{
                  display: "flex",
                  justifyContent: "space-between",
                  alignItems: "center",
                  fontSize: "0.78rem",
                  padding: "6px 10px",
                  borderRadius: "8px",
                  background: "var(--bg-card)",
                  border: "1px solid var(--border-light)",
                }}
              >
                <span>
                  <strong>{it.subtopic_title}</strong>{" "}
                  {typeof it.extracted_count === "number"
                    ? `(${it.extracted_count}/${it.total_papers || it.paper_count} extracted)`
                    : `(${it.paper_count}p)`}
                </span>
                <span className="pill-badge" style={{ fontSize: "0.69rem" }}>
                  {it.status === "processing"
                    ? `Processing ${it.progress_percent || 0}%`
                    : it.status}
                  {it.error ? ` — ${it.error}` : ""}
                </span>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* ALLOCATED SECTION CARDS */}
      {subtopics.length > 0 && (
        <div className="subtopic-grid">
          {subtopics.map((bucket, bIdx) => {
            const bid = bucket.bucket_id || bucket.id || `sec_${bIdx}`;
            const coreIds = bucket.core_paper_ids || bucket.paper_ids || [];
            const suppIds = bucket.supporting_paper_ids || [];
            const isSelected = selectedBucketIds.includes(bid);

            return (
              <div key={bid} className="section-alloc-card">
                <div className="subtopic-card-top">
                  <label style={{ display: "flex", alignItems: "center", gap: "8px", cursor: "pointer", minWidth: 0 }}>
                    <input
                      type="checkbox"
                      checked={isSelected}
                      onChange={() => toggleBucketSelection(bid)}
                    />
                    <h4 style={{ margin: 0 }}>{bucket.subtopic_title || `Section ${bIdx + 1}`}</h4>
                  </label>
                  <span className="pill-badge emerald" style={{ fontSize: "0.69rem", fontFamily: "var(--font-mono)" }}>
                    {coreIds.length}/{bucket.suggested_paper_cap || 20} Core · {suppIds.length} Supp
                  </span>
                </div>

                {(bucket.scope_summary || bucket.rationale) && (
                  <p style={{ fontSize: "0.75rem", color: "var(--text-secondary)", margin: 0 }}>
                    {bucket.scope_summary || bucket.rationale}
                  </p>
                )}

                <div className="section-paper-list">
                  {coreIds.map((pid) => {
                    const lp = paperMap.get(pid);
                    if (!lp) return null;
                    return (
                      <div key={pid} className="section-paper-row">
                        <div style={{ minWidth: 0, flex: 1 }}>
                          <div className="section-paper-title" title={lp.title}>
                            {lp.title}
                          </div>
                          <div style={{ display: "flex", gap: "6px", alignItems: "center", marginTop: "2px", flexWrap: "wrap" }}>
                            <span className={`pdf-status-pill ${lp.pdf_status}`}>
                              {lp.pdf_status === "local"
                                ? "Local PDF"
                                : lp.pdf_status === "oa"
                                ? "OA PDF"
                                : "Needs PDF"}
                            </span>
                            {lp.publication_year && <span style={{ fontSize: "0.68rem", color: "var(--text-muted)" }}>{lp.publication_year}</span>}
                            {lp.pdf_status === "missing" && (
                              <label className="inline-attach-pdf">
                                {attachingPaperId === lp.id ? "Uploading..." : "+ Attach PDF"}
                                <input
                                  type="file"
                                  accept=".pdf,application/pdf"
                                  style={{ display: "none" }}
                                  onChange={(e) => {
                                    const pickedFile = (e.target.files && e.target.files[0]) || null;
                                    e.target.value = "";
                                    if (pickedFile) handleAttachMissingPdf(bid, lp.id, pickedFile);
                                  }}
                                />
                              </label>
                            )}
                          </div>
                        </div>

                        <div style={{ display: "flex", gap: "4px", alignItems: "center" }}>
                          {subtopics.length > 1 && (
                            <select
                              aria-label="Move paper to section"
                              className="mini-select"
                              value={bIdx}
                              onChange={(e) => handleMovePaperSection(pid, bIdx, Number(e.target.value))}
                            >
                              {subtopics.map((sb, sIdx) => (
                                <option key={sb.bucket_id || sIdx} value={sIdx}>
                                  S{sIdx + 1}
                                </option>
                              ))}
                            </select>
                          )}
                          <button
                            type="button"
                            className="icon-mini-btn"
                            title="Demote to Supporting Citation"
                            onClick={() => handleToggleCoreSupporting(bIdx, pid, false)}
                          >
                            ↓
                          </button>
                        </div>
                      </div>
                    );
                  })}

                  {suppIds.length > 0 && (
                    <details style={{ marginTop: "6px", fontSize: "0.73rem" }}>
                      <summary style={{ cursor: "pointer", color: "var(--text-muted)", fontWeight: 600 }}>
                        Supporting Citations ({suppIds.length} in Tier 2/3)
                      </summary>
                      <div style={{ display: "flex", flexDirection: "column", gap: "4px", marginTop: "6px" }}>
                        {suppIds.map((pid) => {
                          const lp = paperMap.get(pid);
                          if (!lp) return null;
                          return (
                            <div key={pid} className="section-paper-row supporting">
                              <span className="section-paper-title" style={{ flex: 1 }} title={lp.title}>
                                {lp.title}
                              </span>
                              <button
                                type="button"
                                className="icon-mini-btn"
                                title="Promote to 20-Col Core Matrix"
                                onClick={() => handleToggleCoreSupporting(bIdx, pid, true)}
                              >
                                ↑
                              </button>
                            </div>
                          );
                        })}
                      </div>
                    </details>
                  )}
                </div>

                <div style={{ marginTop: "auto", paddingTop: "8px", borderTop: "1px solid var(--border-light)", display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                  <span style={{ fontSize: "0.7rem", color: "var(--text-muted)" }}>
                    {bucket.session_id ? "Session linked" : "1 Credit when run"}
                  </span>
                  <button
                    type="button"
                    className="btn-primary"
                    style={{ width: "auto", padding: "6px 12px", fontSize: "0.75rem" }}
                    disabled={Boolean(materializingId)}
                    onClick={() => handleMaterializeAndOpen(bucket)}
                  >
                    {materializingId === bid
                      ? "Materializing..."
                      : "Materialize & Open Matrix →"}
                  </button>
                </div>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
