import React, { useEffect, useRef, useState } from "react";
import { apiRequest, uploadProjectBulkFiles } from "../api";
import PaperSearchPanel from "./PaperSearchPanel";

export default function IngestionModal({
  isOpen,
  initialTab = "upload", // "upload" | "links" | "search"
  workType = "matrix", // "matrix" | "project"
  matrixMode = "full",
  projectStrategy = "auto", // "auto" | "outline"
  topic = "",
  onTopicChange,
  isConfidential = false,
  onConfidentialChange,
  user = null,
  sessionId = null,
  papers = [],
  maxPapers = 20,
  isProcessing = false,
  onUploadFiles,
  onImportUrl,
  onDeletePaper,
  onLaunchMatrix,
  onProjectCreated,
  onUserUpdated,
  onOpenBilling,
  onClose,
}) {
  const [activeTab, setActiveTab] = useState(initialTab);
  const [dragging, setDragging] = useState(false);
  const [linkInput, setLinkInput] = useState("");
  const [importingLinks, setImportingLinks] = useState(false);
  const [localError, setLocalError] = useState("");
  const [localInfo, setLocalInfo] = useState("");

  // Multi-Section Project staged items before creation
  const [stagedFiles, setStagedFiles] = useState([]);
  const [stagedLinks, setStagedLinks] = useState([]); // { url, meta }
  const [creatingProject, setCreatingProject] = useState(false);
  const fileInputRef = useRef(null);

  useEffect(() => {
    if (isOpen) {
      setActiveTab(initialTab || "upload");
      setLocalError("");
      setLocalInfo("");
    }
  }, [isOpen, initialTab]);

  useEffect(() => {
    if (!isOpen) return;
    const onKeyDown = (e) => {
      if (e.key === "Escape" && !creatingProject && !importingLinks) onClose();
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [isOpen, creatingProject, importingLinks, onClose]);

  if (!isOpen) return null;

  const isProject = workType === "project";
  const countReady = isProject ? stagedFiles.length + stagedLinks.length : papers.length;

  const handleFilesSelected = async (fileList) => {
    const incoming = Array.from(fileList || []);
    if (!incoming.length) return;
    setLocalError("");
    setLocalInfo("");

    if (!isProject) {
      const pdfs = incoming.filter((f) => f.name.toLowerCase().endsWith(".pdf"));
      if (pdfs.length === 0) {
        setLocalError("Please choose valid .pdf files for a Single Study Matrix.");
        return;
      }
      if (papers.length + pdfs.length > maxPapers) {
        setLocalError(`Current mode supports up to ${maxPapers} papers.`);
        return;
      }
      await onUploadFiles(pdfs);
      return;
    }

    const allowedExts = [".pdf", ".bib", ".ris", ".csv", ".tsv", ".xlsx"];
    const valid = incoming.filter((f) =>
      allowedExts.some((ext) => f.name.toLowerCase().endsWith(ext))
    );
    if (!valid.length) {
      setLocalError("Supported formats: .pdf, .bib, .ris, .csv, or .xlsx");
      return;
    }
    setStagedFiles((prev) => {
      const seen = new Set(prev.map((x) => `${x.name}:${x.size}`));
      const unique = valid.filter((f) => !seen.has(`${f.name}:${f.size}`));
      return [...prev, ...unique];
    });
    setLocalInfo(`Added ${valid.length} file${valid.length === 1 ? "" : "s"} to your project queue.`);
  };

  const handleAddLinks = async (e) => {
    if (e) e.preventDefault();
    const lines = linkInput
      .split(/\r?\n|,/)
      .map((s) => s.trim())
      .filter(Boolean);
    if (!lines.length || importingLinks) return;
    setLocalError("");
    setLocalInfo("");

    if (isProject) {
      setStagedLinks((prev) => {
        const existing = new Set(prev.map((l) => l.url));
        const next = lines.filter((u) => !existing.has(u)).map((u) => ({ url: u, meta: null }));
        return [...prev, ...next];
      });
      setLinkInput("");
      setLocalInfo(`Queued ${lines.length} link(s) / DOI(s) for project ingestion.`);
      return;
    }

    setImportingLinks(true);
    let okCount = 0;
    try {
      for (const rawUrl of lines) {
        if (papers.length + okCount >= maxPapers) {
          setLocalError(`Reached the ${maxPapers}-paper limit for ${matrixMode === "quick" ? "Quick Overview" : "Deep Matrix"}.`);
          break;
        }
        const ok = await onImportUrl(rawUrl);
        if (ok) okCount += 1;
      }
      if (okCount > 0) {
        setLinkInput("");
        setLocalInfo(`Added ${okCount} open-access paper${okCount === 1 ? "" : "s"} into your study.`);
      }
    } finally {
      setImportingLinks(false);
    }
  };

  const handleProjectSearchImport = async (rawUrl, paperMeta) => {
    setLocalError("");
    setStagedLinks((prev) => {
      if (prev.some((l) => l.url === rawUrl)) return prev;
      return [...prev, { url: rawUrl, meta: paperMeta || null }];
    });
    setLocalInfo(`Queued "${paperMeta?.title || rawUrl}" for your project.`);
    return true;
  };

  const handleLaunchAction = async () => {
    setLocalError("");
    if (!isProject) {
      if (papers.length < 2) {
        setLocalError("Add at least 2 papers before generating your comparison matrix.");
        return;
      }
      onClose();
      onLaunchMatrix();
      return;
    }

    const cleanTopic = (topic || "").trim();
    if (cleanTopic.length < 3) {
      setLocalError("Please enter your proposed topic or project question above.");
      return;
    }

    setCreatingProject(true);
    try {
      const createdRes = await apiRequest("/api/projects", {
        method: "POST",
        body: JSON.stringify({
          title: cleanTopic.slice(0, 80),
          overarching_topic: cleanTopic,
        }),
      });
      const proj = createdRes?.project || createdRes;
      const pid = proj?.id;
      if (!pid) throw new Error("Failed to initialize project.");

      if (stagedFiles.length > 0) {
        await uploadProjectBulkFiles(pid, stagedFiles, {
          isConfidential,
          enrichMetadata: !isConfidential,
        });
      }

      if (stagedLinks.length > 0) {
        for (const item of stagedLinks) {
          const isDoi = /^10\.\d{4,9}\//.test(item.url) || item.url.includes("doi.org/");
          const doiVal = item.meta?.doi || (isDoi ? item.url.replace(/^https?:\/\/(?:dx\.)?doi\.org\//i, "").trim() : null);
          await apiRequest("/api/library", {
            method: "POST",
            body: JSON.stringify({
              project_id: pid,
              tier: "tier3_metadata",
              title: item.meta?.title || item.url,
              authors: item.meta?.authors || [],
              publication_year: item.meta?.year || null,
              venue: item.meta?.venue || null,
              doi: doiVal,
              pdf_url: item.url,
              abstract: item.meta?.abstract || null,
              tldr: item.meta?.tldr || null,
              is_confidential: isConfidential,
            }),
          }).catch(() => {});
        }
      }

      if (projectStrategy === "outline") {
        await apiRequest(`/api/projects/${encodeURIComponent(pid)}/blueprint`, {
          method: "POST",
          body: JSON.stringify({ overarching_topic: cleanTopic, target_buckets: 4 }),
        }).catch(() => {});
      }

      const freshProj = await apiRequest(`/api/projects/${encodeURIComponent(pid)}`).catch(() => proj);
      setStagedFiles([]);
      setStagedLinks([]);
      onClose();
      if (onProjectCreated) onProjectCreated(freshProj);
    } catch (err) {
      setLocalError(err.message || "Could not create multi-section project.");
    } finally {
      setCreatingProject(false);
    }
  };

  return (
    <div className="modal-backdrop" onClick={() => !creatingProject && !importingLinks && onClose()}>
      <div
        className="modal-card wide ingest-modal"
        onClick={(e) => e.stopPropagation()}
        role="dialog"
        aria-modal="true"
        aria-label="Add Your Papers and Links"
      >
        {/* Header */}
        <div className="ingest-modal-head">
          <div>
            <h2>Add Your Papers &amp; Links</h2>
            <p>
              {isProject
                ? "Drop PDFs, BibTeX (.bib), RIS, Excel/CSV, paste links/DOIs, or search open literature."
                : "Drop PDFs, paste DOI/arXiv/PMC links, or search 250M+ open-access papers."}
            </p>
          </div>
          <div style={{ display: "flex", alignItems: "center", gap: "10px" }}>
            <span className="ingest-count-pill">
              {isProject ? `${countReady} staged` : `${countReady} / ${maxPapers} ready`}
            </span>
            <button
              type="button"
              className="btn-remove"
              onClick={onClose}
              disabled={creatingProject || importingLinks}
              aria-label="Close paper ingestion dialog"
            >
              ✕
            </button>
          </div>
        </div>

        {/* 3 Clean Segmented Tabs */}
        <div className="ingest-tabs" role="tablist" aria-label="Paper Ingestion Methods">
          <button
            type="button"
            role="tab"
            aria-selected={activeTab === "upload"}
            className={`ingest-tab-btn ${activeTab === "upload" ? "active" : ""}`}
            onClick={() => setActiveTab("upload")}
          >
            {isProject ? "Upload Files (PDF, BibTeX, RIS, Excel)" : "Upload PDFs"}
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={activeTab === "links"}
            className={`ingest-tab-btn ${activeTab === "links" ? "active" : ""}`}
            onClick={() => setActiveTab("links")}
          >
            Paste Links / DOIs
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={activeTab === "search"}
            className={`ingest-tab-btn ${activeTab === "search" ? "active" : ""}`}
            onClick={() => setActiveTab("search")}
          >
            Search 250M+ Papers
          </button>
        </div>

        {localError && (
          <div className="alert-banner error" role="alert">
            <span>{localError}</span>
            <button type="button" className="btn-remove" onClick={() => setLocalError("")} aria-label="Dismiss error">
              ✕
            </button>
          </div>
        )}
        {localInfo && !localError && (
          <div className="alert-banner success">
            <span>{localInfo}</span>
          </div>
        )}

        {/* Tab Bodies */}
        <div className="ingest-body">
          {activeTab === "upload" && (
            <div style={{ display: "flex", flexDirection: "column", gap: "12px" }}>
              <input
                ref={fileInputRef}
                type="file"
                multiple
                accept={isProject ? ".pdf,.bib,.ris,.csv,.tsv,.xlsx" : ".pdf,application/pdf"}
                style={{ display: "none" }}
                onChange={(e) => {
                  handleFilesSelected(e.target.files);
                  e.target.value = "";
                }}
              />
              <div
                className={`ingest-dropzone ${dragging ? "dragging" : ""}`}
                onClick={() => fileInputRef.current?.click()}
                onDragOver={(e) => {
                  e.preventDefault();
                  setDragging(true);
                }}
                onDragLeave={() => setDragging(false)}
                onDrop={(e) => {
                  e.preventDefault();
                  setDragging(false);
                  handleFilesSelected(e.dataTransfer.files);
                }}
                role="button"
                tabIndex={0}
                onKeyDown={(e) => {
                  if (e.key === "Enter" || e.key === " ") {
                    e.preventDefault();
                    fileInputRef.current?.click();
                  }
                }}
              >
                <div className="ingest-drop-icon" aria-hidden="true">↑</div>
                <div className="ingest-drop-title">
                  {isProject
                    ? "Drop PDFs, BibTeX (.bib), RIS, or Excel/CSV here"
                    : "Drop your research PDFs here"}
                </div>
                <div className="ingest-drop-sub">
                  or click to browse from your computer · Automatically trims bibliography pages
                </div>
              </div>

              {/* Quick single-line link strip right below dropzone */}
              <form className="ingest-inline-link-strip" onSubmit={handleAddLinks}>
                <input
                  type="text"
                  className="input-field"
                  placeholder="Or paste a DOI, arXiv, PubMed Central, or PDF link (e.g. 10.1002/adma.202419538)"
                  value={linkInput}
                  onChange={(e) => setLinkInput(e.target.value)}
                  disabled={importingLinks || isProcessing}
                />
                <button
                  type="submit"
                  className="btn-secondary"
                  disabled={!linkInput.trim() || importingLinks || isProcessing}
                  style={{ whiteSpace: "nowrap" }}
                >
                  {importingLinks ? "Adding..." : "+ Add Link"}
                </button>
              </form>
            </div>
          )}

          {activeTab === "links" && (
            <form onSubmit={handleAddLinks} style={{ display: "flex", flexDirection: "column", gap: "10px" }}>
              <label className="field-label" htmlFor="bulk-links-textarea">
                Paste one or more DOIs, arXiv links, PubMed Central URLs, or direct PDF links (one per line)
              </label>
              <textarea
                id="bulk-links-textarea"
                rows={4}
                className="input-field"
                placeholder={"10.1002/adma.202419538\nhttps://arxiv.org/abs/2401.12345\nhttps://pmc.ncbi.nlm.nih.gov/articles/PMC12274843/"}
                value={linkInput}
                onChange={(e) => setLinkInput(e.target.value)}
                disabled={importingLinks || isProcessing}
              />
              <div style={{ display: "flex", justifyContent: "flex-end" }}>
                <button
                  type="submit"
                  className="btn-secondary"
                  disabled={!linkInput.trim() || importingLinks || isProcessing}
                >
                  {importingLinks ? "Fetching Open-Access PDFs..." : "+ Add Link(s) to Queue"}
                </button>
              </div>
            </form>
          )}

          {activeTab === "search" && (
            <div className="ingest-search-wrap">
              <PaperSearchPanel
                user={user}
                sessionId={isProject ? null : sessionId}
                papersCount={countReady}
                maxPapers={isProject ? 200 : maxPapers}
                isProcessing={isProcessing || creatingProject}
                activeProjectId={null}
                initialQuery={topic}
                onImportPdfUrl={isProject ? handleProjectSearchImport : onImportUrl}
                onUserUpdated={onUserUpdated}
                onOpenBilling={onOpenBilling}
              />
            </div>
          )}

          {/* Queued Papers List */}
          {countReady > 0 && (
            <div className="ingest-queue">
              <div className="ingest-queue-head">
                <span>Queued Papers ({countReady})</span>
              </div>
              <div className="ingest-queue-list">
                {!isProject &&
                  papers.map((p) => (
                    <div key={p.id} className="ingest-queue-item">
                      <span className="ingest-q-title">✓ {p.filename}</span>
                      <div style={{ display: "flex", alignItems: "center", gap: "8px" }}>
                        <span className="ingest-q-badge">
                          {p.pages_kept || p.total_pages || "?"}p
                        </span>
                        {onDeletePaper && !isProcessing && (
                          <button
                            type="button"
                            className="btn-remove"
                            onClick={() => onDeletePaper(p.id)}
                            aria-label={`Remove ${p.filename}`}
                          >
                            ✕
                          </button>
                        )}
                      </div>
                    </div>
                  ))}
                {isProject &&
                  stagedFiles.map((f, idx) => (
                    <div key={`${f.name}-${idx}`} className="ingest-queue-item">
                      <span className="ingest-q-title">✓ {f.name}</span>
                      <div style={{ display: "flex", alignItems: "center", gap: "8px" }}>
                        <span className="ingest-q-badge">{f.name.split(".").pop()?.toUpperCase()}</span>
                        <button
                          type="button"
                          className="btn-remove"
                          onClick={() => setStagedFiles((prev) => prev.filter((_, i) => i !== idx))}
                          aria-label={`Remove ${f.name}`}
                        >
                          ✕
                        </button>
                      </div>
                    </div>
                  ))}
                {isProject &&
                  stagedLinks.map((item, idx) => (
                    <div key={`${item.url}-${idx}`} className="ingest-queue-item">
                      <span className="ingest-q-title">✓ {item.meta?.title || item.url}</span>
                      <div style={{ display: "flex", alignItems: "center", gap: "8px" }}>
                        <span className="ingest-q-badge">LINK / DOI</span>
                        <button
                          type="button"
                          className="btn-remove"
                          onClick={() => setStagedLinks((prev) => prev.filter((_, i) => i !== idx))}
                          aria-label={`Remove ${item.url}`}
                        >
                          ✕
                        </button>
                      </div>
                    </div>
                  ))}
              </div>
            </div>
          )}
        </div>

        {/* Sticky Bottom Proposed Topic & Launch Bar */}
        <div className="ingest-modal-foot">
          <div style={{ flex: 1, minWidth: "240px" }}>
            <label className="field-label" htmlFor="ingest-topic-input" style={{ marginBottom: "4px", display: "block" }}>
              PROPOSED TOPIC / QUESTION
            </label>
            <input
              id="ingest-topic-input"
              type="text"
              className="input-field"
              value={topic}
              onChange={(e) => onTopicChange && onTopicChange(e.target.value)}
              placeholder="e.g., Ionizable Lipid Nanoparticles for mRNA Delivery"
              maxLength={300}
            />
          </div>

          <div style={{ display: "flex", alignItems: "center", gap: "12px", flexWrap: "wrap" }}>
            {onConfidentialChange && (
              <label style={{ display: "flex", alignItems: "center", gap: "6px", fontSize: "0.78rem", color: "var(--text-secondary)", cursor: "pointer" }}>
                <input
                  type="checkbox"
                  checked={Boolean(isConfidential)}
                  onChange={(e) => onConfidentialChange(e.target.checked)}
                />
                <span>Private / Unpublished</span>
              </label>
            )}
            <button
              type="button"
              className="btn-primary"
              style={{ width: "auto", padding: "11px 20px", whiteSpace: "nowrap" }}
              disabled={creatingProject || isProcessing || (!isProject && papers.length < 2)}
              onClick={handleLaunchAction}
            >
              {creatingProject
                ? "Creating Project..."
                : isProcessing
                  ? "Uploading..."
                  : isProject
                    ? "Create Project & Organize →"
                    : "Generate Study Matrix →"}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
