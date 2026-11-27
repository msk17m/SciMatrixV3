import React, { useMemo, useState } from "react";
import CustomFactExplorer from "./CustomFactExplorer";
import PdfVisualModal from "./PdfVisualModal";

function getQuoteBadgeMeta(claimObj) {
  const status = claimObj?.verification_status;
  if (status === "verified" || (!status && claimObj?.verified === true)) {
    return { className: "quote-badge", label: "✓ Verified" };
  }
  if (status === "scanned_visual" || status === "UNVERIFIED_SCANNED_VISUAL_EXTRACTION") {
    return { className: "quote-badge scanned", label: "Visual Extraction" };
  }
  return { className: "quote-badge unverified", label: "⚠ Unverified" };
}

export default function MatrixTable({
  matrices,
  papers = [],
  schemaColumns,
  sessionId,
  sessionMode,
  topic,
  customColumns = [],
  customQueriesRemaining,
  studioCredits,
  onCustomColumnsUpdated,
  onOpenBilling,
  selectedPaperIdx = null,
  onSelectPaper,
  onInspectQuote,
  showCustomExplorer = false,
  onToggleCustomExplorer,
  onRetryMissing = null,
  isProcessing = false,
}) {
  const [categoryFilter, setCategoryFilter] = useState("all");
  const [localSelectedQuote, setLocalSelectedQuote] = useState(null);
  const [localVisualTarget, setLocalVisualTarget] = useState(null);
  const [localExplorerOpen, setLocalExplorerOpen] = useState(false);

  const isExplorerOpen =
    typeof onToggleCustomExplorer === "function" ? showCustomExplorer : localExplorerOpen;

  const toggleExplorer = () => {
    if (typeof onToggleCustomExplorer === "function") {
      onToggleCustomExplorer(!showCustomExplorer);
    } else {
      setLocalExplorerOpen((prev) => !prev);
    }
  };

  const handleInspectQuote = (quoteObj, paperIdx) => {
    if (typeof onSelectPaper === "function" && typeof paperIdx === "number") {
      onSelectPaper(paperIdx);
    }
    if (typeof onInspectQuote === "function") {
      onInspectQuote(quoteObj);
    } else {
      setLocalSelectedQuote(quoteObj);
    }
  };

  const modeColumns = useMemo(
    () =>
      sessionMode === "quick"
        ? (schemaColumns || []).filter((col) => col.quick)
        : schemaColumns || [],
    [schemaColumns, sessionMode]
  );

  const pinnedCustomColumns = useMemo(() => {
    const baseCount = sessionMode === "quick" ? 8 : 20;
    return (customColumns || [])
      .filter((c) => c && c.pinned)
      .map((c, idx) => ({
        key: `custom_${c.id || idx}`,
        label: `${baseCount + idx + 1}. ${c.column_label || c.label || "Custom Fact"}`,
        category: "custom",
        isCustom: true,
        customCol: c,
      }));
  }, [customColumns, sessionMode]);

  const visibleColumns = useMemo(() => {
    const titleCol = modeColumns.find((col) => col.key === "paper_title");
    if (categoryFilter === "all") {
      return [...modeColumns, ...pinnedCustomColumns];
    }
    const baseVisible = modeColumns.filter((col) => col.category === categoryFilter);
    const customVisible = categoryFilter === "custom" ? pinnedCustomColumns : [];
    const combined = [...baseVisible, ...customVisible];
    if (titleCol && !combined.some((c) => c.key === "paper_title")) {
      return [titleCol, ...combined];
    }
    return combined;
  }, [modeColumns, pinnedCustomColumns, categoryFilter]);

  const isSubSection = categoryFilter !== "all";

  const getColStyle = (col, totalCols) => {
    if (isSubSection) {
      if (col.key === "paper_title") {
        return { width: totalCols <= 3 ? "28%" : totalCols <= 4 ? "24%" : "21%" };
      }
      if (col.key === "publication_year") return { width: "68px" };
      if (col.key === "study_type") return { width: "120px" };
      if (col.key === "artifact_urls") return { width: "15%" };
      return undefined;
    }
    if (col.key === "paper_title") return { width: "240px" };
    if (col.key === "publication_year") return { width: "76px" };
    if (col.key === "study_type") return { width: "136px" };
    return { width: "235px" };
  };

  const findCustomRowForMatrix = (customCol, matrix, matrixIdx) => {
    const rows = customCol?.rows || [];
    if (!rows.length) return null;

    const matchingPaper =
      papers.find((p) => p?.matrix?.paper_title && p.matrix.paper_title === matrix?.paper_title) ||
      papers[matrixIdx];
    const pid = matrix?._paper_id ?? matchingPaper?.id;

    if (pid !== undefined && pid !== null) {
      const byId = rows.find((r) => String(r.paper_id) === String(pid));
      if (byId) return byId;
    }

    const normTitle = String(matrix?.paper_title || "").toLowerCase().trim();
    if (normTitle) {
      const byTitle = rows.find(
        (r) => String(r.paper_title || "").toLowerCase().trim() === normTitle
      );
      if (byTitle) return byTitle;
    }
    return rows[matrixIdx] || null;
  };

  const findPaperForMatrix = (matrix, matrixIdx) => {
    return (
      papers.find((p) => p?.matrix?.paper_title && p.matrix.paper_title === matrix?.paper_title) ||
      papers[matrixIdx] ||
      null
    );
  };

  const renderVisualChips = (paperObj, matrix, colTag) => {
    const allVisuals = paperObj?.visual_assets || [];
    if (!allVisuals.length) return null;
    const matched = allVisuals.filter((v) =>
      Array.isArray(v.column_tags) ? v.column_tags.includes(colTag) : false
    );
    const list = matched.length > 0 ? matched : [];
    if (!list.length) return null;

    const preview = list.slice(0, 3);
    const extraCount = list.length - preview.length;

    return (
      <div className="visual-chips-row">
        {preview.map((asset) => {
          const icon = asset.kind === "table" ? "⊞" : asset.kind === "diagram" ? "🖼" : "📈";
          return (
            <button
              key={asset.asset_id}
              type="button"
              className={`visual-chip ${asset.kind || "figure"}`}
              title={asset.caption || `${asset.label} (Page ${asset.page}) — Click to view extracted PDF visual`}
              onClick={(e) => {
                e.stopPropagation();
                setLocalVisualTarget({
                  sessionId: paperObj.session_id || sessionId,
                  paperId: paperObj.id,
                  paperTitle: matrix.paper_title || paperObj.filename,
                  doi: matrix.doi || null,
                  pdfAvailable: paperObj.pdf_available !== false,
                  visualAssets: allVisuals,
                  initialAssetId: asset.asset_id,
                });
              }}
            >
              <span aria-hidden="true">{icon}</span>
              <span>{asset.label}</span>
              <span className="visual-chip-pg">p.{asset.page}</span>
            </button>
          );
        })}
        {extraCount > 0 && (
          <button
            type="button"
            className="visual-chip more"
            onClick={(e) => {
              e.stopPropagation();
              setLocalVisualTarget({
                sessionId: paperObj.session_id || sessionId,
                paperId: paperObj.id,
                paperTitle: matrix.paper_title || paperObj.filename,
                doi: matrix.doi || null,
                pdfAvailable: paperObj.pdf_available !== false,
                visualAssets: allVisuals,
                initialAssetId: list[3]?.asset_id || list[0]?.asset_id,
              });
            }}
          >
            +{extraCount} more
          </button>
        )}
      </div>
    );
  };

  const renderCell = (matrix, col, matrixIdx) => {
    if (col.isCustom) {
      const row = findCustomRowForMatrix(col.customCol, matrix, matrixIdx);
      if (
        !row ||
        row.extracted_value === null ||
        row.extracted_value === undefined ||
        String(row.extracted_value).trim() === ""
      ) {
        return <span className="null-val">—</span>;
      }
      const badge = getQuoteBadgeMeta(row);
      return (
        <div>
          <div style={{ fontWeight: 500, color: "var(--text-main)" }}>{row.extracted_value}</div>
          {row.units_or_context && (
            <div style={{ fontSize: "0.73rem", color: "var(--text-muted)", marginTop: "3px" }}>
              {row.units_or_context}
            </div>
          )}
          {row.verbatim_quote && (
            <button
              type="button"
              className={badge.className}
              onClick={(e) => {
                e.stopPropagation();
                handleInspectQuote(
                  {
                    paperTitle: matrix.paper_title || row.paper_title,
                    columnLabel: col.label,
                    value: row.extracted_value,
                    verbatim_quote: row.verbatim_quote,
                    source_page: row.source_page,
                    verification_status: row.verification_status,
                    verified: row.verified,
                  },
                  matrixIdx
                );
              }}
            >
              {badge.label} · p.{row.source_page || "?"}
            </button>
          )}
        </div>
      );
    }

    if (col.key === "paper_title") {
      return (
        <div>
          <div style={{ display: "flex", alignItems: "center", gap: "6px", marginBottom: "4px", flexWrap: "wrap" }}>
            <span className="source-idx-badge">P{matrixIdx + 1}</span>
            {matrix.publication_year && (
              <span style={{ fontSize: "0.7rem", color: "var(--text-muted)", fontFamily: "var(--font-mono)" }}>
                {matrix.publication_year}
              </span>
            )}
            {matrix._section_label && (
              <span className="pill-badge" style={{ padding: "1px 7px", fontSize: "0.66rem" }} title={`Section: ${matrix._section_label}`}>
                {matrix._section_label}
              </span>
            )}
          </div>
          <div style={{ fontWeight: 700, color: "var(--text-main)", lineHeight: 1.4 }}>
            {matrix.paper_title || "Untitled Manuscript"}
          </div>
          {Array.isArray(matrix.authors) && matrix.authors.length > 0 && (
            <div className="matrix-authors-clamp" title={matrix.authors.join(", ")}>
              {matrix.authors.join(", ")}
            </div>
          )}
          {(matrix.venue || matrix.doi) && (
            <div style={{ fontSize: "0.7rem", color: "var(--primary)", marginTop: "3px", fontFamily: "var(--font-mono)", fontWeight: 500 }}>
              {matrix.venue ? matrix.venue : ""}
              {matrix.venue && matrix.doi ? " · " : ""}
              {matrix.doi ? (
                <a
                  href={`https://doi.org/${String(matrix.doi).replace(/^https?:\/\/(?:dx\.)?doi\.org\//i, "").trim()}`}
                  target="_blank"
                  rel="noopener noreferrer"
                  onClick={(e) => e.stopPropagation()}
                  style={{ color: "var(--primary)", textDecoration: "underline", textUnderlineOffset: "2px" }}
                  title="Open original DOI paper in a new tab"
                >
                  DOI: {matrix.doi} ↗
                </a>
              ) : (
                ""
              )}
            </div>
          )}
        </div>
      );
    }

    if (col.key === "visual_architecture_summary" || col.key === "key_graph_trends") {
      const colTag = col.key === "visual_architecture_summary" ? "col7" : "col12";
      const paperObj = findPaperForMatrix(matrix, matrixIdx);
      const val = matrix[col.key];
      const textStr =
        val && typeof val === "object" && "value" in val ? val.value : val;
      const chipsNode = renderVisualChips(paperObj, matrix, colTag);

      if (!textStr && !chipsNode) {
        return <span className="null-val">—</span>;
      }
      return (
        <div>
          {textStr ? (
            <div>{String(textStr)}</div>
          ) : (
            <span className="null-val" style={{ fontSize: "0.74rem" }}>
              Extracted PDF Visuals
            </span>
          )}
          {chipsNode}
        </div>
      );
    }

    const val = matrix[col.key];
    if (val === null || val === undefined) {
      return <span className="null-val">—</span>;
    }

    if (col.key === "methodological_rigor_score" && typeof val === "object") {
      return (
        <div>
          <strong style={{ color: val.risk_level === "Low" ? "var(--emerald)" : val.risk_level === "High" ? "var(--danger)" : "var(--amber)" }}>
            [{val.risk_level || "Medium"} Risk]
          </strong>{" "}
          <span>{val.rationale}</span>
        </div>
      );
    }

    if (typeof val === "object" && "value" in val) {
      if (!val.value) return <span className="null-val">—</span>;
      const badge = getQuoteBadgeMeta(val);
      return (
        <div>
          <div>{val.value}</div>
          {val.verbatim_quote && (
            <button
              type="button"
              className={badge.className}
              onClick={(e) => {
                e.stopPropagation();
                handleInspectQuote(
                  {
                    paperTitle: matrix.paper_title,
                    columnLabel: col.label,
                    ...val,
                  },
                  matrixIdx
                );
              }}
            >
              {badge.label} · p.{val.source_page || "?"}
            </button>
          )}
        </div>
      );
    }

    return <span>{String(val)}</span>;
  };

  const selectedStatus = localSelectedQuote?.verification_status;
  const isSelectedVerified =
    selectedStatus === "verified" || (!selectedStatus && localSelectedQuote?.verified === true);
  const missingPapers = useMemo(
    () => (papers || []).filter((p) => p && p.extraction_status !== "done"),
    [papers]
  );
  const failedMissingCount = useMemo(
    () => missingPapers.filter((p) => p.extraction_status === "failed").length,
    [missingPapers]
  );
  const pendingMissingCount = missingPapers.length - failedMissingCount;

  const isSelectedScanned =
    selectedStatus === "scanned_visual" || selectedStatus === "UNVERIFIED_SCANNED_VISUAL_EXTRACTION";

  return (
    <div className="matrix-studio-view">
      {sessionMode === "quick" && (
        <div className="alert-banner info">
          <span>
            Quick Teaser Mode displays the 8 core columns across up to 3 papers. Upgrade to Full Review (₹29) for all
            20 columns, visual diagram &amp; plot extraction, 20 papers, and Devil&apos;s Advocate stress-testing.
          </span>
          {onOpenBilling && (
            <button type="button" className="btn-secondary" onClick={onOpenBilling}>
              Unlock Full Matrix Pass
            </button>
          )}
        </div>
      )}

      {missingPapers.length > 0 && (
        <div
          className="alert-banner warning"
          style={{ flexDirection: "column", alignItems: "stretch", gap: "8px" }}
        >
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: "10px" }}>
            <span style={{ fontSize: "0.82rem", fontWeight: 600 }}>
              ⚠ {missingPapers.length} of {papers.length} uploaded paper(s) were not extracted yet ({failedMissingCount} failed · {pendingMissingCount} pending) and are omitted from the matrix below.
            </span>
            {onRetryMissing && (
              <button
                type="button"
                className="btn-secondary"
                style={{ padding: "5px 12px", fontSize: "0.76rem", fontWeight: 700 }}
                disabled={isProcessing}
                onClick={onRetryMissing}
              >
                {isProcessing ? "Retrying Extraction..." : "↻ Retry Missing Papers (0 Credits)"}
              </button>
            )}
          </div>
          <details style={{ fontSize: "0.75rem" }}>
            <summary style={{ cursor: "pointer", fontWeight: 600 }}>
              View omitted paper details ({missingPapers.length})
            </summary>
            <div style={{ display: "flex", flexDirection: "column", gap: "4px", marginTop: "6px" }}>
              {missingPapers.map((mp) => (
                <div key={mp.id} style={{ display: "flex", gap: "8px", alignItems: "baseline", flexWrap: "wrap" }}>
                  <strong>{mp.filename}</strong>
                  <span style={{ opacity: 0.85 }}>
                    — {mp.extraction_error || mp.extraction_status || "pending"}
                  </span>
                </div>
              ))}
            </div>
          </details>
        </div>
      )}

      {/* Compact Single-Row Matrix Toolbar: Column Groups + Custom Fact Drawer Trigger */}
      <div className="matrix-toolbar-strip">
        <div className="filter-pills" role="tablist" aria-label="Matrix column categories">
          {[
            {
              id: "all",
              label: `${sessionMode === "quick" ? "All 8" : "All 20"}${pinnedCustomColumns.length > 0 ? ` + ${pinnedCustomColumns.length}` : ""
                }`,
            },
            { id: "id", label: "ID & Topic" },
            { id: "method", label: "Methodology" },
            ...(sessionMode === "full" ? [{ id: "visual", label: "Diagrams & Plots" }] : []),
            { id: "data", label: "Results & Data" },
            { id: "rigor", label: "Rigor & Limits" },
            ...(pinnedCustomColumns.length > 0
              ? [{ id: "custom", label: `Custom (${pinnedCustomColumns.length})` }]
              : []),
          ].map((f) => (
            <button
              key={f.id}
              type="button"
              role="tab"
              aria-selected={categoryFilter === f.id}
              className={`filter-pill ${categoryFilter === f.id ? "active" : ""}`}
              onClick={() => setCategoryFilter(f.id)}
            >
              {f.label}
            </button>
          ))}
        </div>

        <button
          type="button"
          className={`custom-fact-toggle-btn ${isExplorerOpen ? "active" : ""}`}
          onClick={toggleExplorer}
        >
          <span aria-hidden="true">✦</span>
          <span>
            {isExplorerOpen
              ? "Hide Custom Fact Bar"
              : `Ask Custom Fact${customColumns.length > 0 ? ` (${customColumns.length})` : " (Col 21+)"}`}
          </span>
        </button>
      </div>

      {/* Expandable Custom Verified Fact Bar */}
      {isExplorerOpen && (
        <CustomFactExplorer
          sessionId={sessionId}
          sessionMode={sessionMode}
          customColumns={customColumns}
          customQueriesRemaining={customQueriesRemaining}
          studioCredits={studioCredits}
          onCustomColumnsUpdated={onCustomColumnsUpdated}
          onInspectQuote={(quoteObj) => handleInspectQuote(quoteObj)}
          onOpenBilling={onOpenBilling}
        />
      )}

      {/* Main 20-Column Grounded Matrix Table */}
      <div
        className={`matrix-container ${isSubSection ? "matrix-subview" : ""}`}
        tabIndex={0}
        role="region"
        aria-label="Structured Literature Review Matrix"
      >
        <table className={`matrix-table ${isSubSection ? "matrix-subview" : ""}`}>
          <colgroup>
            {visibleColumns.map((col) => (
              <col key={col.key} style={getColStyle(col, visibleColumns.length)} />
            ))}
          </colgroup>
          <thead>
            <tr>
              {visibleColumns.map((col) => (
                <th key={col.key} className={col.isCustom ? "custom-pinned-th" : ""}>
                  {col.label}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {(matrices || []).map((m, idx) => {
              const isRowSelected = selectedPaperIdx === idx;
              return (
                <tr
                  key={idx}
                  className={isRowSelected ? "matrix-row-selected" : ""}
                  onClick={() => onSelectPaper && onSelectPaper(idx)}
                >
                  {visibleColumns.map((col, colIdx) =>
                    colIdx === 0 ? (
                      <th key={col.key} scope="row" className="sticky-row-header">
                        {renderCell(m, col, idx)}
                      </th>
                    ) : (
                      <td key={col.key}>{renderCell(m, col, idx)}</td>
                    )
                  )}
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>

      {/* PDF Visual Lightbox Modal for Columns 7 & 12 Figures, Plots & Tables */}
      {localVisualTarget && (
        <PdfVisualModal
          sessionId={localVisualTarget.sessionId || sessionId}
          paperId={localVisualTarget.paperId}
          paperTitle={localVisualTarget.paperTitle}
          doi={localVisualTarget.doi}
          pdfAvailable={localVisualTarget.pdfAvailable}
          visualAssets={localVisualTarget.visualAssets}
          initialAssetId={localVisualTarget.initialAssetId}
          onClose={() => setLocalVisualTarget(null)}
        />
      )}

      {/* Fallback Quote Modal only when used without external Right Inspector */}
      {localSelectedQuote && (
        <div className="quote-drawer-backdrop" onClick={() => setLocalSelectedQuote(null)}>
          <div className="quote-drawer" onClick={(e) => e.stopPropagation()} role="dialog" aria-modal="true">
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
              <span className="pill-badge emerald">Lock 4 Click-to-Verify Evidence</span>
              <button type="button" className="btn-remove" onClick={() => setLocalSelectedQuote(null)} aria-label="Close">
                ✕
              </button>
            </div>
            <div>
              <div style={{ fontSize: "0.74rem", color: "var(--text-muted)" }}>Paper Title</div>
              <div style={{ fontWeight: 700, fontSize: "0.95rem", marginTop: "2px", fontFamily: "var(--font-heading)" }}>
                {localSelectedQuote.paperTitle}
              </div>
            </div>
            <div>
              <div style={{ fontSize: "0.74rem", color: "var(--text-muted)" }}>Matrix Field</div>
              <div style={{ fontWeight: 600, fontSize: "0.86rem", color: "var(--primary)", marginTop: "2px" }}>
                {localSelectedQuote.columnLabel} (Page {localSelectedQuote.source_page || "?"})
              </div>
            </div>
            <div>
              <div style={{ fontSize: "0.74rem", color: "var(--text-muted)", marginBottom: "6px" }}>
                Synthesized Claim
              </div>
              <div style={{ fontSize: "0.86rem", lineHeight: 1.5, color: "var(--text-secondary)" }}>
                {localSelectedQuote.value}
              </div>
            </div>
            <div>
              <div style={{ fontSize: "0.74rem", color: "var(--text-muted)", marginBottom: "6px" }}>
                Verbatim Excerpt from PDF (Page {localSelectedQuote.source_page || "?"})
              </div>
              <div className="verbatim-box">&ldquo;{localSelectedQuote.verbatim_quote}&rdquo;</div>
            </div>
            <div
              style={{
                fontSize: "0.76rem",
                fontWeight: 500,
                color: isSelectedVerified
                  ? "var(--emerald)"
                  : isSelectedScanned
                    ? "var(--primary)"
                    : "var(--amber)",
              }}
            >
              {isSelectedVerified &&
                "✓ Deterministic Python Quote Verifier (Lock 4) confirmed this exact normalized substring exists in the extracted PyMuPDF text layer."}
              {isSelectedScanned &&
                "ℹ Scanned PDF (Visual Extraction — No Text Layer): Extracted multimodally from page images. Inspect the cited PDF page visually to confirm."}
              {!isSelectedVerified &&
                !isSelectedScanned &&
                "⚠ Exact substring match not found in the extracted text layer (e.g., OCR hyphenation or math ligatures). Verify directly on the cited PDF page."}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
