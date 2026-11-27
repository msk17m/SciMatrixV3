import React, { useEffect, useMemo, useState } from "react";
import { apiRequest, uploadLibraryBulkPdfs } from "../api";

const TIER_META = {
  tier1_matrix: { label: "Tier 1 · Matrix", badgeClass: "emerald" },
  tier2_fulltext: { label: "Tier 2 · Full-Text PDF", badgeClass: "primary" },
  tier3_metadata: { label: "Tier 3 · Metadata / BibTeX", badgeClass: "slate" },
};

function parseListField(val) {
  if (Array.isArray(val)) return val;
  if (typeof val === "string") {
    try {
      const parsed = JSON.parse(val);
      return Array.isArray(parsed) ? parsed : [];
    } catch {
      return [];
    }
  }
  return [];
}

export default function ReferenceLibraryDrawer({
  activeSessionId = null,
  activeProjectId = null,
  onEnsureSession,
  onPromotedToSession,
  onClose,
}) {
  const [papers, setPapers] = useState([]);
  const [projects, setProjects] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [infoMsg, setInfoMsg] = useState("");

  // Filters
  const [searchText, setSearchText] = useState("");
  const [tierFilter, setTierFilter] = useState("all");
  const [tagFilter, setTagFilter] = useState("all");
  const [projectFilter, setProjectFilter] = useState(activeProjectId || "all");
  const [visibleCount, setVisibleCount] = useState(50);

  // Import Panels
  const [importMode, setImportMode] = useState("none"); // "none" | "bib" | "pdf"
  const [bibText, setBibText] = useState("");
  const [importingBib, setImportingBib] = useState(false);
  const [uploadingPdfs, setUploadingPdfs] = useState(false);
  const [promotingId, setPromotingId] = useState("");
  const [deletingId, setDeletingId] = useState("");

  const fetchLibrary = async () => {
    setLoading(true);
    setError("");
    try {
      const [libData, projData] = await Promise.all([
        apiRequest("/api/library?limit=600"),
        apiRequest("/api/projects").catch(() => ({ projects: [] })),
      ]);
      const items = Array.isArray(libData?.papers)
        ? libData.papers
        : Array.isArray(libData?.items)
        ? libData.items
        : Array.isArray(libData)
        ? libData
        : [];
      setPapers(items);
      const projList = Array.isArray(projData?.projects) ? projData.projects : Array.isArray(projData) ? projData : [];
      setProjects(projList);
    } catch (err) {
      setError(err.message || "Failed to load Reference Library.");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    fetchLibrary();
  }, []);

  const tierCounts = useMemo(() => {
    const counts = { tier1_matrix: 0, tier2_fulltext: 0, tier3_metadata: 0 };
    papers.forEach((p) => {
      if (p.tier in counts) counts[p.tier] += 1;
      else counts.tier3_metadata += 1;
    });
    return counts;
  }, [papers]);

  const allTags = useMemo(() => {
    const tagSet = new Set();
    papers.forEach((p) => {
      parseListField(p.tags ?? p.tags_json).forEach((t) => {
        if (t) tagSet.add(String(t));
      });
    });
    return Array.from(tagSet).sort();
  }, [papers]);

  const filteredPapers = useMemo(() => {
    const q = searchText.trim().toLowerCase();
    return papers.filter((p) => {
      const tier = p.tier || "tier3_metadata";
      if (tierFilter !== "all" && tier !== tierFilter) return false;
      if (projectFilter !== "all" && p.project_id !== projectFilter) return false;
      const tags = parseListField(p.tags ?? p.tags_json);
      if (tagFilter !== "all" && !tags.includes(tagFilter)) return false;

      if (!q) return true;
      const authors = parseListField(p.authors ?? p.authors_json).join(" ");
      const haystack = `${p.title || ""} ${p.cite_key || ""} ${authors} ${p.venue || ""} ${p.doi || ""} ${p.publication_year || ""}`.toLowerCase();
      return haystack.includes(q);
    });
  }, [papers, searchText, tierFilter, tagFilter, projectFilter]);

  const targetProjectForImport = projectFilter !== "all" ? projectFilter : activeProjectId || null;

  const handleBibFilePicked = async (e) => {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file) return;
    const text = await file.text();
    setBibText(text);
  };

  const handleImportBib = async (e) => {
    e.preventDefault();
    if (!bibText.trim() || importingBib) return;
    setError("");
    setInfoMsg("");
    setImportingBib(true);
    try {
      const res = await apiRequest("/api/library/import-bib", {
        method: "POST",
        body: JSON.stringify({
          content: bibText.trim(),
          fmt: "auto",
          project_id: targetProjectForImport,
        }),
      });
      const addedCount = res?.imported_count ?? res?.added?.length ?? res?.papers?.length ?? 0;
      setBibText("");
      setImportMode("none");
      setInfoMsg(`Imported ${addedCount || "selected"} reference(s) into Tier 3 Metadata Library.`);
      await fetchLibrary();
    } catch (err) {
      setError(err.message || "BibTeX / RIS import failed.");
    } finally {
      setImportingBib(false);
    }
  };

  const handleBulkPdfUpload = async (e) => {
    const files = Array.from(e.target.files || []);
    e.target.value = "";
    if (!files.length || uploadingPdfs) return;
    setError("");
    setInfoMsg("");
    setUploadingPdfs(true);
    try {
      const res = await uploadLibraryBulkPdfs(files, targetProjectForImport);
      const count = res?.uploaded_count ?? res?.imported_count ?? res?.papers?.length ?? files.length;
      setImportMode("none");
      setInfoMsg(`Indexed ${count} full-text PDF(s) into Tier 2 Passages at ₹0 AI cost.`);
      await fetchLibrary();
    } catch (err) {
      setError(err.message || "Bulk PDF upload failed.");
    } finally {
      setUploadingPdfs(false);
    }
  };

  const handlePromote = async (paper) => {
    if (!paper?.id || promotingId) return;
    setError("");
    setInfoMsg("");
    setPromotingId(paper.id);
    try {
      let targetSid = activeSessionId;
      if (!targetSid && onEnsureSession) {
        targetSid = await onEnsureSession();
      }
      if (!targetSid) {
        throw new Error("Create or open a Matrix session first to promote this paper.");
      }
      const res = await apiRequest(`/api/library/${encodeURIComponent(paper.id)}/promote`, {
        method: "POST",
        body: JSON.stringify({
          session_id: targetSid,
        }),
      });
      setInfoMsg(
        res?.message || `Promoted "${paper.title}" to Matrix Session (${res?.total_papers || ""} papers).`
      );
      if (onPromotedToSession) {
        onPromotedToSession(res);
      }
      await fetchLibrary();
    } catch (err) {
      setError(err.message || "Could not promote paper to Matrix Session.");
    } finally {
      setPromotingId("");
    }
  };

  const handleDeletePaper = async (paperId) => {
    if (!paperId || deletingId) return;
    setError("");
    setDeletingId(paperId);
    try {
      await apiRequest(`/api/library/${encodeURIComponent(paperId)}`, { method: "DELETE" });
      setPapers((prev) => prev.filter((p) => p.id !== paperId));
    } catch (err) {
      setError(err.message || "Unable to remove paper from library.");
    } finally {
      setDeletingId("");
    }
  };

  const visibleList = filteredPapers.slice(0, visibleCount);

  return (
    <div className="quote-drawer-backdrop" onClick={onClose}>
      <div
        className="quote-drawer wide"
        onClick={(e) => e.stopPropagation()}
        role="dialog"
        aria-modal="true"
      >
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start", gap: "12px" }}>
          <div>
            <h3 style={{ fontFamily: "var(--font-heading)", fontSize: "1.1rem" }}>
              3-Tier Reference Library ({papers.length} Papers)
            </h3>
            <div style={{ fontSize: "0.75rem", color: "var(--text-muted)", marginTop: "2px" }}>
              Cross-session vault scaling to 500+ papers: Tier 1 Matrix · Tier 2 CPU Full-Text · Tier 3 BibTeX/RIS
            </div>
          </div>
          <button type="button" className="btn-remove" onClick={onClose} aria-label="Close">
            ✕
          </button>
        </div>

        {/* Tier Summary & Bulk Actions */}
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: "8px" }}>
          <div style={{ display: "flex", gap: "6px", flexWrap: "wrap" }}>
            <span className="pill-badge emerald">Tier 1 Matrix: {tierCounts.tier1_matrix}</span>
            <span className="pill-badge" style={{ background: "var(--primary-soft)", borderColor: "#bfdbfe", color: "var(--primary)" }}>
              Tier 2 Full-Text: {tierCounts.tier2_fulltext}
            </span>
            <span className="pill-badge">Tier 3 Metadata: {tierCounts.tier3_metadata}</span>
          </div>

          <div style={{ display: "flex", gap: "6px", flexWrap: "wrap" }}>
            <button
              type="button"
              className={`btn-secondary ${importMode === "bib" ? "active" : ""}`}
              onClick={() => setImportMode((m) => (m === "bib" ? "none" : "bib"))}
            >
              + Bulk .bib / .ris Import
            </button>
            <button
              type="button"
              className={`btn-secondary ${importMode === "pdf" ? "active" : ""}`}
              onClick={() => setImportMode((m) => (m === "pdf" ? "none" : "pdf"))}
            >
              + Bulk Tier-2 PDFs (₹0 AI)
            </button>
          </div>
        </div>

        {error && <div className="alert-banner error">{error}</div>}
        {infoMsg && <div className="alert-banner success">{infoMsg}</div>}

        {/* Bulk .bib / .ris Importer */}
        {importMode === "bib" && (
          <form className="info-card form-stack" onSubmit={handleImportBib} style={{ background: "var(--bg-subtle)" }}>
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: "8px" }}>
              <strong style={{ fontSize: "0.84rem" }}>Import BibTeX (.bib) or RIS (.ris) References</strong>
              <label className="btn-secondary" style={{ cursor: "pointer" }}>
                Choose .bib / .ris File
                <input type="file" accept=".bib,.ris,.txt" style={{ display: "none" }} onChange={handleBibFilePicked} />
              </label>
            </div>
            <textarea
              className="input-field"
              rows={5}
              placeholder="Paste @article{...} BibTeX or TY  - JOUR RIS entries here..."
              value={bibText}
              onChange={(e) => setBibText(e.target.value)}
              style={{ fontFamily: "var(--font-mono)", fontSize: "0.76rem" }}
            />
            <div style={{ display: "flex", gap: "8px" }}>
              <button type="submit" className="btn-primary" style={{ width: "auto", padding: "8px 16px" }} disabled={importingBib || !bibText.trim()}>
                {importingBib ? "Importing..." : "Import to Reference Library"}
              </button>
              <button type="button" className="btn-secondary" onClick={() => setImportMode("none")}>
                Cancel
              </button>
            </div>
          </form>
        )}

        {/* Bulk Tier-2 PDF Upload */}
        {importMode === "pdf" && (
          <div className="info-card form-stack" style={{ background: "var(--bg-subtle)" }}>
            <strong style={{ fontSize: "0.84rem" }}>Bulk Tier-2 Full-Text PDF Indexing (CPU PyMuPDF · ₹0 LLM Cost)</strong>
            <p style={{ fontSize: "0.76rem", color: "var(--text-muted)" }}>
              Uploads PDFs, extracts page-numbered ~200-word passages for Manuscript Studio &amp; &ldquo;Find Supporting Paper&rdquo;, without spending Matrix credits.
            </p>
            <label className="upload-dropzone" style={{ padding: "18px" }}>
              <input
                type="file"
                accept=".pdf,application/pdf"
                multiple
                style={{ display: "none" }}
                onChange={handleBulkPdfUpload}
                disabled={uploadingPdfs}
              />
              <div style={{ fontWeight: 700, fontSize: "0.85rem" }}>
                {uploadingPdfs ? "Chunking & Indexing PDFs..." : "Click to Select Multiple Supporting PDFs"}
              </div>
            </label>
          </div>
        )}

        {/* Search, Tier, Project & Tag Filters */}
        <div className="library-filters-grid">
          <input
            type="text"
            className="input-field"
            placeholder="Filter by title, author, @cite_key, DOI, or year..."
            value={searchText}
            onChange={(e) => {
              setSearchText(e.target.value);
              setVisibleCount(50);
            }}
          />

          <div style={{ display: "flex", gap: "8px", flexWrap: "wrap" }}>
            <select
              className="input-field"
              style={{ width: "auto", flex: 1 }}
              value={tierFilter}
              onChange={(e) => setTierFilter(e.target.value)}
              aria-label="Filter by Tier"
            >
              <option value="all">All Evidence Tiers</option>
              <option value="tier1_matrix">Tier 1 (Matrix)</option>
              <option value="tier2_fulltext">Tier 2 (Full-Text PDF)</option>
              <option value="tier3_metadata">Tier 3 (Metadata/BibTeX)</option>
            </select>

            {projects.length > 0 && (
              <select
                className="input-field"
                style={{ width: "auto", flex: 1 }}
                value={projectFilter}
                onChange={(e) => setProjectFilter(e.target.value)}
                aria-label="Filter by Project"
              >
                <option value="all">All Projects</option>
                {projects.map((pr) => (
                  <option key={pr.id} value={pr.id}>
                    {pr.title}
                  </option>
                ))}
              </select>
            )}

            {allTags.length > 0 && (
              <select
                className="input-field"
                style={{ width: "auto", flex: 1 }}
                value={tagFilter}
                onChange={(e) => setTagFilter(e.target.value)}
                aria-label="Filter by Tag"
              >
                <option value="all">All Tags</option>
                {allTags.map((t) => (
                  <option key={t} value={t}>
                    #{t}
                  </option>
                ))}
              </select>
            )}
          </div>
        </div>

        {/* Paper List */}
        {loading ? (
          <div style={{ fontSize: "0.84rem", color: "var(--text-muted)", textAlign: "center", padding: "24px" }}>
            Loading Reference Library...
          </div>
        ) : filteredPapers.length === 0 ? (
          <div className="info-card" style={{ textAlign: "center" }}>
            <p style={{ color: "var(--text-muted)" }}>
              No papers match your filters. Save papers from Search, import a `.bib`/`.ris` file, or bulk-upload Tier-2 PDFs above.
            </p>
          </div>
        ) : (
          <div className="library-list">
            {visibleList.map((p) => {
              const tier = p.tier || "tier3_metadata";
              const meta = TIER_META[tier] || TIER_META.tier3_metadata;
              const authors = parseListField(p.authors ?? p.authors_json);
              const tags = parseListField(p.tags ?? p.tags_json);
              return (
                <div key={p.id} className="library-paper-card">
                  <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start", gap: "8px" }}>
                    <div style={{ display: "flex", gap: "6px", flexWrap: "wrap", alignItems: "center" }}>
                      <span
                        className={`pill-badge ${meta.badgeClass === "emerald" ? "emerald" : ""}`}
                        style={
                          meta.badgeClass === "primary"
                            ? { background: "var(--primary-soft)", borderColor: "#bfdbfe", color: "var(--primary)" }
                            : undefined
                        }
                      >
                        {meta.label}
                      </span>
                      {p.cite_key && (
                        <span className="pill-badge" style={{ fontFamily: "var(--font-mono)", fontSize: "0.7rem" }}>
                          [@{p.cite_key}]
                        </span>
                      )}
                      {p.publication_year && (
                        <span style={{ fontSize: "0.73rem", color: "var(--text-muted)", fontWeight: 600 }}>
                          {p.publication_year}
                        </span>
                      )}
                    </div>
                    <button
                      type="button"
                      className="btn-remove"
                      disabled={deletingId === p.id}
                      onClick={() => handleDeletePaper(p.id)}
                      title="Delete from Reference Library"
                      aria-label={`Delete ${p.title || "paper"} from Reference Library`}
                    >
                      ✕
                    </button>
                  </div>

                  <div style={{ fontWeight: 700, fontSize: "0.88rem", color: "var(--text-main)", lineHeight: 1.35 }}>
                    {p.title}
                  </div>

                  {authors.length > 0 && (
                    <div style={{ fontSize: "0.75rem", color: "var(--text-muted)" }}>
                      {authors.slice(0, 4).join(", ")}
                      {authors.length > 4 ? ` +${authors.length - 4}` : ""}
                      {p.venue ? ` · ${p.venue}` : ""}
                    </div>
                  )}

                  {(p.tldr || p.abstract) && (
                    <div style={{ fontSize: "0.76rem", color: "var(--text-secondary)", lineHeight: 1.45 }}>
                      {(p.tldr || p.abstract).slice(0, 220)}
                      {(p.tldr || p.abstract).length > 220 ? "…" : ""}
                    </div>
                  )}

                  <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: "8px", flexWrap: "wrap", marginTop: "4px" }}>
                    <div style={{ display: "flex", gap: "5px", flexWrap: "wrap" }}>
                      {tags.map((t, i) => (
                        <span key={i} className="pill-badge" style={{ fontSize: "0.66rem", padding: "1px 6px" }}>
                          #{t}
                        </span>
                      ))}
                      {p.doi && (
                        <span style={{ fontSize: "0.69rem", fontFamily: "var(--font-mono)", color: "var(--primary)" }}>
                          DOI: {p.doi}
                        </span>
                      )}
                    </div>

                    <button
                      type="button"
                      className="btn-secondary"
                      style={{ borderColor: "#bfdbfe", color: "var(--primary)" }}
                      disabled={promotingId === p.id}
                      onClick={() => handlePromote(p)}
                    >
                      {promotingId === p.id
                        ? "Promoting..."
                        : activeSessionId
                        ? "+ Promote to Active Matrix Session"
                        : "+ Promote to New Matrix Session"}
                    </button>
                  </div>
                </div>
              );
            })}

            {filteredPapers.length > visibleList.length && (
              <button
                type="button"
                className="btn-secondary"
                style={{ justifyContent: "center" }}
                onClick={() => setVisibleCount((c) => c + 50)}
              >
                Load 50 More ({filteredPapers.length - visibleList.length} remaining)
              </button>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
