import React, { useEffect, useState } from "react";
import { downloadExportFile } from "../api";
import PdfVisualModal from "./PdfVisualModal";

const INSPECTOR_FIELDS = [
  { key: "research_question", label: "Research Question" },
  { key: "core_method_or_approach", label: "Core Method" },
  { key: "dataset_or_domain", label: "Dataset & Sample Size" },
  { key: "evaluation_metrics", label: "Evaluation Metrics" },
  { key: "baselines_compared", label: "Baselines Compared" },
  { key: "key_results_or_findings", label: "Quantitative Results" },
  { key: "main_claimed_contribution", label: "Claimed Contribution" },
  { key: "key_assumptions", label: "Key Assumptions" },
  { key: "negative_results_or_failures", label: "Negative Results" },
  { key: "stated_limitations", label: "Stated Limitations" },
];

function formatApaCitation(m) {
  if (!m) return "";
  const authors = Array.isArray(m.authors) && m.authors.length > 0
    ? m.authors.join(", ")
    : "Unknown Author";
  const year = m.publication_year ? `(${m.publication_year})` : "(n.d.)";
  const title = m.paper_title || "Untitled Manuscript";
  const venue = m.venue ? ` ${m.venue}.` : "";
  const doi = m.doi ? ` https://doi.org/${String(m.doi).replace(/^https?:\/\/doi\.org\//i, "")}` : "";
  return `${authors} ${year}. ${title}.${venue}${doi}`.trim();
}

function formatBibtexCitation(m, idx) {
  if (!m) return "";
  const firstAuthor = Array.isArray(m.authors) && m.authors.length > 0
    ? String(m.authors[0]).split(/\s+/).slice(-1)[0].replace(/[^a-zA-Z0-9]/g, "")
    : `Paper${idx + 1}`;
  const yr = m.publication_year || "nd";
  const key = `${firstAuthor.toLowerCase()}${yr}_p${idx + 1}`;
  const lines = [
    `@article{${key},`,
    `  title = {${m.paper_title || "Untitled Manuscript"}},`,
    `  author = {${Array.isArray(m.authors) ? m.authors.join(" and ") : "Unknown"}},`,
    `  year = {${m.publication_year || ""}},`,
  ];
  if (m.venue) lines.push(`  journal = {${m.venue}},`);
  if (m.doi) lines.push(`  doi = {${m.doi}},`);
  lines.push("}");
  return lines.join("\n");
}

export default function InspectorStudioRail({
  sessionId,
  results,
  selectedPaperIdx = 0,
  onSelectPaper,
  selectedQuote = null,
  onClearQuote,
  onInspectQuote,
  onSwitchTab,
  onOpenCustomExplorer,
  onOpenPrismaSnowball,
  onShredPdfs,
  shredding = false,
  onExportError,
  onOpenFaq,
  onCloseRail,
}) {
  const [railTab, setRailTab] = useState("inspector"); // "inspector" | "studio"
  const [copiedFmt, setCopiedFmt] = useState("");
  const [downloadingFmt, setDownloadingFmt] = useState("");
  const [visualModalAssetId, setVisualModalAssetId] = useState("");

  useEffect(() => {
    if (selectedQuote) {
      setRailTab("inspector");
    }
  }, [selectedQuote]);

  const matrices = results?.matrices || [];
  const activePaper = matrices[selectedPaperIdx] || matrices[0] || null;
  const activeIdx = matrices[selectedPaperIdx] ? selectedPaperIdx : 0;
  const activePaperRecord = (results?.papers || [])[activeIdx] || null;
  const activeVisuals = activePaperRecord?.visual_assets || [];

  const clusterCount = results?.synthesis?.clusters?.length || 0;
  const conflictCount = results?.synthesis?.disagreements?.length || 0;
  const gapCount = results?.synthesis?.gaps?.length || 0;
  const customCount = results?.custom_columns?.length || 0;

  const copyCitation = async (fmt) => {
    if (!activePaper) return;
    const text = fmt === "apa" ? formatApaCitation(activePaper) : formatBibtexCitation(activePaper, activeIdx);
    try {
      await navigator.clipboard.writeText(text);
      setCopiedFmt(fmt);
      setTimeout(() => setCopiedFmt(""), 1800);
    } catch {
      // ignore clipboard error in restricted contexts
    }
  };

  const handleDownload = async (fmt) => {
    if (!sessionId || downloadingFmt) return;
    setDownloadingFmt(fmt);
    try {
      await downloadExportFile(sessionId, fmt);
    } catch (err) {
      onExportError && onExportError(err.message || "Export download failed.");
    } finally {
      setDownloadingFmt("");
    }
  };

  const selectedStatus = selectedQuote?.verification_status;
  const isSelectedVerified =
    selectedStatus === "verified" || (!selectedStatus && selectedQuote?.verified === true);
  const isSelectedScanned =
    selectedStatus === "scanned_visual" || selectedStatus === "UNVERIFIED_SCANNED_VISUAL_EXTRACTION";

  return (
    <aside className="inspector-rail" aria-label="Reference Inspector & Research Studio">
      {/* Top Segmented Tab Switcher */}
      <div className="inspector-rail-header" style={{ display: "flex", alignItems: "center", gap: "8px" }}>
        <div className="rail-segmented-tabs" style={{ flex: 1 }} role="tablist" aria-label="Inspector and Studio modes">
          <button
            type="button"
            role="tab"
            aria-selected={railTab === "inspector"}
            className={`rail-seg-btn ${railTab === "inspector" ? "active" : ""}`}
            onClick={() => setRailTab("inspector")}
          >
            Reference
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={railTab === "studio"}
            className={`rail-seg-btn ${railTab === "studio" ? "active" : ""}`}
            onClick={() => setRailTab("studio")}
          >
            Studio
          </button>
        </div>
        {onCloseRail && (
          <button
            type="button"
            className="btn-remove"
            onClick={onCloseRail}
            aria-label="Close Inspector drawer"
            title="Close Inspector drawer"
          >
            ✕
          </button>
        )}
      </div>

      <div className="inspector-rail-scroll">
        {railTab === "inspector" ? (
          <>
            {/* Live Lock-4 Evidence Quote Card when a quote badge is clicked */}
            {selectedQuote && (
              <div className="evidence-inspector-card">
                <div className="evidence-card-top">
                  <span className={`quote-badge ${isSelectedVerified ? "" : isSelectedScanned ? "scanned" : "unverified"}`} style={{ marginTop: 0 }}>
                    {isSelectedVerified
                      ? "✓ Lock-4 Verified"
                      : isSelectedScanned
                      ? "Visual Extraction"
                      : "⚠ Check Source"}
                    {selectedQuote.source_page ? ` · p.${selectedQuote.source_page}` : ""}
                  </span>
                  <button
                    type="button"
                    className="btn-remove"
                    onClick={onClearQuote}
                    aria-label="Close quote preview"
                  >
                    ✕
                  </button>
                </div>
                <div className="evidence-field-label">{selectedQuote.columnLabel}</div>
                <div className="evidence-paper-title">{selectedQuote.paperTitle}</div>
                {selectedQuote.value && (
                  <p className="evidence-claim-text">{selectedQuote.value}</p>
                )}
                <blockquote className="verbatim-box" style={{ fontSize: "0.78rem", padding: "10px 12px" }}>
                  &ldquo;{selectedQuote.verbatim_quote}&rdquo;
                </blockquote>
                <div className="evidence-footnote">
                  {isSelectedVerified
                    ? "Exact normalized substring verified in PyMuPDF page text."
                    : isSelectedScanned
                    ? "Extracted from scanned page image — verify visually on cited page."
                    : "Verify wording directly on the cited PDF page."}
                </div>
              </div>
            )}

            {/* Selected Paper Bibliographic Record */}
            {activePaper ? (
              <div className="refcard-record">
                <div className="refcard-stepper-row">
                  <span className="source-idx-badge">P{activeIdx + 1} of {matrices.length}</span>
                  <div className="refcard-step-btns">
                    <button
                      type="button"
                      className="icon-mini-btn"
                      disabled={activeIdx <= 0}
                      onClick={() => onSelectPaper && onSelectPaper(activeIdx - 1)}
                      aria-label="Previous paper"
                      title="Previous paper"
                    >
                      ←
                    </button>
                    <button
                      type="button"
                      className="icon-mini-btn"
                      disabled={activeIdx >= matrices.length - 1}
                      onClick={() => onSelectPaper && onSelectPaper(activeIdx + 1)}
                      aria-label="Next paper"
                      title="Next paper"
                    >
                      →
                    </button>
                  </div>
                </div>

                <h3 className="refcard-title">{activePaper.paper_title || "Untitled Manuscript"}</h3>

                {Array.isArray(activePaper.authors) && activePaper.authors.length > 0 && (
                  <div className="refcard-authors">{activePaper.authors.join(", ")}</div>
                )}

                <div className="refcard-meta-chips">
                  {activePaper.publication_year && (
                    <span className="meta-chip">{activePaper.publication_year}</span>
                  )}
                  {activePaper.study_type && (
                    <span className="meta-chip">{activePaper.study_type}</span>
                  )}
                  {activePaper.methodological_rigor_score?.risk_level && (
                    <span
                      className={`meta-chip risk-${String(
                        activePaper.methodological_rigor_score.risk_level
                      ).toLowerCase()}`}
                    >
                      {activePaper.methodological_rigor_score.risk_level} Risk
                    </span>
                  )}
                </div>

                {(activePaper.venue || activePaper.doi) && (
                  <div className="refcard-venue-box">
                    {activePaper.venue && <div>{activePaper.venue}</div>}
                    {activePaper.doi && (
                      <a
                        href={`https://doi.org/${String(activePaper.doi).replace(/^https?:\/\/(?:dx\.)?doi\.org\//i, "").trim()}`}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="refcard-doi"
                        style={{ textDecoration: "underline", textUnderlineOffset: "2px" }}
                        title="Open original paper via DOI in a new tab"
                      >
                        DOI: {activePaper.doi} ↗
                      </a>
                    )}
                  </div>
                )}

                <div className="refcard-copy-row">
                  <button type="button" className="studio-ghost-btn" onClick={() => copyCitation("apa")}>
                    {copiedFmt === "apa" ? "✓ APA Copied" : "Copy APA"}
                  </button>
                  <button type="button" className="studio-ghost-btn" onClick={() => copyCitation("bibtex")}>
                    {copiedFmt === "bibtex" ? "✓ BibTeX Copied" : "Copy BibTeX"}
                  </button>
                </div>

                {activeVisuals.length > 0 && (
                  <div className="refcard-field-card" style={{ marginTop: "8px" }}>
                    <div className="refcard-field-head">
                      <span>Extracted Figures &amp; Tables ({activeVisuals.length})</span>
                    </div>
                    <div className="visual-chips-row">
                      {activeVisuals.slice(0, 6).map((v) => (
                        <button
                          key={v.asset_id}
                          type="button"
                          className={`visual-chip ${v.kind || "figure"}`}
                          title={v.caption || v.label}
                          onClick={() => setVisualModalAssetId(v.asset_id)}
                        >
                          <span>{v.kind === "table" ? "⊞" : v.kind === "diagram" ? "🖼" : "📈"}</span>
                          <span>{v.label}</span>
                          <span className="visual-chip-pg">p.{v.page}</span>
                        </button>
                      ))}
                    </div>
                  </div>
                )}

                <div className="refcard-fields-list">
                  {INSPECTOR_FIELDS.map((field) => {
                    const cell = activePaper[field.key];
                    const text = typeof cell === "object" && cell !== null ? cell.value : cell;
                    if (!text) return null;
                    return (
                      <div key={field.key} className="refcard-field-card">
                        <div className="refcard-field-head">
                          <span>{field.label}</span>
                          {cell?.verbatim_quote && (
                            <button
                              type="button"
                              className="refcard-quote-trigger"
                              onClick={() =>
                                onInspectQuote &&
                                onInspectQuote({
                                  paperTitle: activePaper.paper_title,
                                  columnLabel: field.label,
                                  ...cell,
                                })
                              }
                            >
                              {cell.verified ? "✓" : "ℹ"} p.{cell.source_page || "?"}
                            </button>
                          )}
                        </div>
                        <p className="refcard-field-val">{text}</p>
                      </div>
                    );
                  })}
                </div>
              </div>
            ) : (
              <div className="rail-empty-state" style={{ marginTop: "18px" }}>
                <div className="rail-empty-title">Reference Inspector</div>
                <p className="rail-empty-desc">
                  Run a literature review or select any source on the left to inspect its bibliographic card and Lock-4 verbatim quotes.
                </p>
              </div>
            )}
          </>
        ) : (
          /* Research Studio Panel */
          <div className="studio-actions-stack">
            <div className="rail-section-kicker">Research Outputs</div>
            <div className="studio-tile-grid">
              <button
                type="button"
                className="studio-tile tile-blue"
                onClick={() => {
                  onSwitchTab && onSwitchTab("matrix");
                  onOpenCustomExplorer && onOpenCustomExplorer();
                }}
              >
                <span className="studio-tile-icon" aria-hidden="true">✦</span>
                <span className="studio-tile-title">Custom Fact</span>
                <span className="studio-tile-sub">
                  {customCount > 0 ? `${customCount} extracted` : "Ask Col 21+"}
                </span>
              </button>

              <button
                type="button"
                className="studio-tile tile-emerald"
                onClick={() => onSwitchTab && onSwitchTab("synthesis")}
              >
                <span className="studio-tile-icon" aria-hidden="true">❖</span>
                <span className="studio-tile-title">Synthesis</span>
                <span className="studio-tile-sub">
                  {clusterCount} clusters · {conflictCount} conflicts
                </span>
              </button>

              <button
                type="button"
                className="studio-tile tile-purple"
                onClick={() => onSwitchTab && onSwitchTab("hypothesis")}
              >
                <span className="studio-tile-icon" aria-hidden="true">⚡</span>
                <span className="studio-tile-title">Stress-Test</span>
                <span className="studio-tile-sub">
                  {gapCount > 0 ? `${gapCount} gap${gapCount > 1 ? "s" : ""} → thesis` : "Peer critique"}
                </span>
              </button>

              <button
                type="button"
                className="studio-tile tile-amber"
                onClick={() => onSwitchTab && onSwitchTab("analytics")}
              >
                <span className="studio-tile-icon" aria-hidden="true">◎</span>
                <span className="studio-tile-title">Visual Graph</span>
                <span className="studio-tile-sub">Network &amp; PCA</span>
              </button>

              <button
                type="button"
                className="studio-tile tile-slate"
                onClick={() => onSwitchTab && onSwitchTab("manuscript")}
              >
                <span className="studio-tile-icon" aria-hidden="true">✎</span>
                <span className="studio-tile-title">Manuscript</span>
                <span className="studio-tile-sub">Draft &amp; cite</span>
              </button>

              <button
                type="button"
                className="studio-tile tile-rose"
                onClick={onOpenPrismaSnowball}
              >
                <span className="studio-tile-icon" aria-hidden="true">⎇</span>
                <span className="studio-tile-title">PRISMA 2020</span>
                <span className="studio-tile-sub">Snowballing</span>
              </button>
            </div>

            {/* Thesis Exports */}
            {results && (
              <div className="studio-box">
                <div className="rail-section-kicker">Thesis &amp; Reference Exports</div>
                <div className="studio-export-list">
                  {[
                    { fmt: "excel", label: "Excel Study Matrix", ext: ".xlsx" },
                    { fmt: "docx", label: "Word Thesis Table", ext: ".docx" },
                    { fmt: "markdown", label: "Markdown Report", ext: ".md" },
                    { fmt: "bibtex", label: "BibTeX Citations", ext: ".bib" },
                  ].map((item) => (
                    <button
                      key={item.fmt}
                      type="button"
                      className="studio-export-row"
                      disabled={Boolean(downloadingFmt)}
                      onClick={() => handleDownload(item.fmt)}
                    >
                      <span>{downloadingFmt === item.fmt ? "Preparing..." : item.label}</span>
                      <span className="studio-ext-tag">{item.ext}</span>
                    </button>
                  ))}
                </div>
              </div>
            )}

            {/* Zero-Retention Privacy Card */}
            {results && onShredPdfs && (
              <div className="studio-box privacy-box">
                <div className="rail-section-kicker">Zero-Retention Privacy</div>
                <p className="studio-box-desc">
                  {results.pdfs_purged
                    ? "Raw PDF binaries have been shredded. Your structured Study Matrix, page texts, and citations remain preserved."
                    : "Erase raw .pdf files from server storage immediately while keeping your matrix and Lock-4 citations forever."}
                </p>
                {results.pdfs_purged ? (
                  <span className="meta-chip risk-low">✓ Raw PDFs Shredded</span>
                ) : (
                  <button
                    type="button"
                    className="btn-secondary"
                    style={{ width: "100%", justifyContent: "center", color: "var(--danger)", borderColor: "var(--danger-border)" }}
                    disabled={shredding || !sessionId}
                    onClick={onShredPdfs}
                  >
                    {shredding ? "Shredding..." : "Shred Raw PDFs Now"}
                  </button>
                )}
              </div>
            )}

            <button type="button" className="studio-ghost-btn" style={{ width: "100%", justifyContent: "center" }} onClick={onOpenFaq}>
              ? Open Researcher FAQ &amp; Guide
            </button>
          </div>
        )}
      </div>
      {visualModalAssetId && activePaperRecord && (
        <PdfVisualModal
          sessionId={sessionId}
          paperId={activePaperRecord.id}
          paperTitle={activePaper?.paper_title || activePaperRecord.filename}
          doi={activePaper?.doi || null}
          pdfAvailable={activePaperRecord.pdf_available !== false}
          visualAssets={activeVisuals}
          initialAssetId={visualModalAssetId}
          onClose={() => setVisualModalAssetId("")}
        />
      )}
    </aside>
  );
}
