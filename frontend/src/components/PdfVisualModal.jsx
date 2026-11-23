import React, { useEffect, useMemo, useState } from "react";
import { fetchAuthenticatedBlobUrl, fetchPaperVisualTableData } from "../api";

const KIND_LABELS = {
  diagram: "Diagram",
  plot: "Plot / Graph",
  figure: "Figure",
  table: "Table",
};

export default function PdfVisualModal({
  sessionId,
  paperId,
  paperTitle = "PDF Visual Asset",
  doi = null,
  pdfAvailable = true,
  visualAssets = [],
  initialAssetId = null,
  onClose,
}) {
  const [kindFilter, setKindFilter] = useState("all");
  const [activeAssetId, setActiveAssetId] = useState(
    initialAssetId || (visualAssets[0] && visualAssets[0].asset_id) || ""
  );
  const [fullPageMode, setFullPageMode] = useState(false);
  const [zoomPct, setZoomPct] = useState(100);
  const [viewMode, setViewMode] = useState("image"); // "image" | "table"

  const [imgUrl, setImgUrl] = useState("");
  const [loadingImg, setLoadingImg] = useState(false);
  const [imgError, setImgError] = useState("");
  const [isPurged, setIsPurged] = useState(!pdfAvailable);

  const [tableData, setTableData] = useState(null);
  const [loadingTable, setLoadingTable] = useState(false);
  const [copiedType, setCopiedType] = useState("");

  const filteredAssets = useMemo(() => {
    if (kindFilter === "all") return visualAssets;
    if (kindFilter === "diagrams") return visualAssets.filter((a) => a.kind === "diagram");
    if (kindFilter === "plots") return visualAssets.filter((a) => a.kind === "plot" || a.kind === "figure");
    if (kindFilter === "tables") return visualAssets.filter((a) => a.kind === "table");
    return visualAssets;
  }, [visualAssets, kindFilter]);

  const activeIndex = useMemo(
    () => Math.max(0, filteredAssets.findIndex((a) => a.asset_id === activeAssetId)),
    [filteredAssets, activeAssetId]
  );

  const activeAsset = filteredAssets[activeIndex] || visualAssets.find((a) => a.asset_id === activeAssetId) || visualAssets[0] || null;

  useEffect(() => {
    if (initialAssetId) {
      setActiveAssetId(initialAssetId);
      setViewMode("image");
    }
  }, [initialAssetId]);

  useEffect(() => {
    const onKeyDown = (e) => {
      if (e.key === "Escape") onClose && onClose();
      if (e.key === "ArrowRight" && filteredAssets.length > 1) {
        const nextIdx = (activeIndex + 1) % filteredAssets.length;
        setActiveAssetId(filteredAssets[nextIdx].asset_id);
        setViewMode("image");
      }
      if (e.key === "ArrowLeft" && filteredAssets.length > 1) {
        const prevIdx = (activeIndex - 1 + filteredAssets.length) % filteredAssets.length;
        setActiveAssetId(filteredAssets[prevIdx].asset_id);
        setViewMode("image");
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [filteredAssets, activeIndex, onClose]);

  useEffect(() => {
    let revoked = false;
    let currentObjUrl = "";
    if (!sessionId || !paperId || !activeAsset?.asset_id || !pdfAvailable) {
      setIsPurged(!pdfAvailable);
      setImgUrl("");
      return undefined;
    }

    setLoadingImg(true);
    setImgError("");
    setIsPurged(false);
    const dpi = zoomPct >= 175 ? 240 : 180;
    const url = `/api/sessions/${encodeURIComponent(sessionId)}/papers/${encodeURIComponent(paperId)}/visuals/${encodeURIComponent(activeAsset.asset_id)}/image?full_page=${fullPageMode ? "true" : "false"}&dpi=${dpi}`;

    fetchAuthenticatedBlobUrl(url)
      .then((blobUrl) => {
        if (revoked) {
          URL.revokeObjectURL(blobUrl);
          return;
        }
        currentObjUrl = blobUrl;
        setImgUrl(blobUrl);
      })
      .catch((err) => {
        if (revoked) return;
        if (err?.status === 410) {
          setIsPurged(true);
          setImgError(err.message || "Raw PDF binary has been shredded.");
        } else {
          setImgError(err?.message || "Failed to render PDF visual crop.");
        }
      })
      .finally(() => {
        if (!revoked) setLoadingImg(false);
      });

    return () => {
      revoked = true;
      if (currentObjUrl) {
        URL.revokeObjectURL(currentObjUrl);
      }
    };
  }, [sessionId, paperId, activeAsset?.asset_id, fullPageMode, pdfAvailable, zoomPct]);

  useEffect(() => {
    if (viewMode !== "table" || !sessionId || !paperId || !activeAsset?.asset_id || isPurged) {
      return;
    }
    setLoadingTable(true);
    setTableData(null);
    fetchPaperVisualTableData(sessionId, paperId, activeAsset.asset_id)
      .then((res) => setTableData(res))
      .catch((err) => setImgError(err?.message || "Could not extract structured table rows."))
      .finally(() => setLoadingTable(false));
  }, [viewMode, sessionId, paperId, activeAsset?.asset_id, isPurged]);

  const handleCopyText = async (txt, label) => {
    if (!txt) return;
    try {
      await navigator.clipboard.writeText(txt);
      setCopiedType(label);
      setTimeout(() => setCopiedType(""), 1800);
    } catch {
      // ignore clipboard errors
    }
  };

  const handleDownloadCsv = () => {
    if (!tableData?.csv) return;
    const blob = new Blob([tableData.csv], { type: "text/csv;charset=utf-8;" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `${(activeAsset?.label || "table").replace(/[^a-zA-Z0-9_-]+/g, "_")}.csv`;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    setTimeout(() => URL.revokeObjectURL(url), 4000);
  };

  const handleDownloadPng = () => {
    if (!imgUrl) return;
    const a = document.createElement("a");
    a.href = imgUrl;
    a.download = `${(activeAsset?.label || "visual").replace(/[^a-zA-Z0-9_-]+/g, "_")}_p${activeAsset?.page || 1}.png`;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
  };

  if (!activeAsset) return null;

  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div
        className="modal-card wide visual-modal-card"
        onClick={(e) => e.stopPropagation()}
        role="dialog"
        aria-modal="true"
        aria-label="PDF Figure and Table Viewer"
      >
        {/* Header */}
        <div className="modal-header" style={{ paddingBottom: "10px", borderBottom: "1px solid var(--border-light)" }}>
          <div style={{ minWidth: 0 }}>
            <div style={{ display: "flex", alignItems: "center", gap: "8px", flexWrap: "wrap" }}>
              <span className={`visual-chip static ${activeAsset.kind}`}>
                {activeAsset.kind === "table" ? "⊞" : activeAsset.kind === "diagram" ? "🖼" : "📈"}{" "}
                {activeAsset.label} · p.{activeAsset.page}
              </span>
              <span className="pill-badge" style={{ fontSize: "0.7rem" }}>
                {KIND_LABELS[activeAsset.kind] || "Visual"}
              </span>
            </div>
            <h2 style={{ fontSize: "0.96rem", marginTop: "6px", overflow: "hidden", textOverflow: "ellipsis" }}>
              {paperTitle}
            </h2>
          </div>
          <button type="button" className="btn-remove" onClick={onClose} aria-label="Close visual viewer">
            ✕
          </button>
        </div>

        {/* Toolbar */}
        <div className="visual-modal-toolbar">
          <div style={{ display: "flex", gap: "6px", alignItems: "center", flexWrap: "wrap" }}>
            <button
              type="button"
              className={`filter-pill ${!fullPageMode && viewMode === "image" ? "active" : ""}`}
              onClick={() => {
                setViewMode("image");
                setFullPageMode(false);
              }}
            >
              Cropped Visual
            </button>
            <button
              type="button"
              className={`filter-pill ${fullPageMode && viewMode === "image" ? "active" : ""}`}
              onClick={() => {
                setViewMode("image");
                setFullPageMode(true);
              }}
            >
              Full Page (p.{activeAsset.page})
            </button>
            {activeAsset.kind === "table" && (
              <button
                type="button"
                className={`filter-pill ${viewMode === "table" ? "active" : ""}`}
                onClick={() => setViewMode("table")}
              >
                ⊞ Extracted Table (CSV / Markdown)
              </button>
            )}
          </div>

          <div style={{ display: "flex", gap: "6px", alignItems: "center", flexWrap: "wrap" }}>
            {viewMode === "image" && (
              <>
                {[75, 100, 150, 200].map((pct) => (
                  <button
                    key={pct}
                    type="button"
                    className={`filter-pill ${zoomPct === pct ? "active" : ""}`}
                    onClick={() => setZoomPct(pct)}
                  >
                    {pct}%
                  </button>
                ))}
                {imgUrl && (
                  <button type="button" className="btn-secondary" style={{ padding: "5px 10px", fontSize: "0.74rem" }} onClick={handleDownloadPng}>
                    ↓ PNG
                  </button>
                )}
              </>
            )}
            {viewMode === "table" && tableData && (
              <>
                <button
                  type="button"
                  className="btn-secondary"
                  style={{ padding: "5px 10px", fontSize: "0.74rem" }}
                  onClick={() => handleCopyText(tableData.markdown, "md")}
                >
                  {copiedType === "md" ? "✓ Markdown Copied" : "Copy Markdown"}
                </button>
                <button
                  type="button"
                  className="btn-secondary"
                  style={{ padding: "5px 10px", fontSize: "0.74rem" }}
                  onClick={handleDownloadCsv}
                >
                  ↓ Download CSV
                </button>
              </>
            )}
          </div>
        </div>

        {/* Caption Bar */}
        {activeAsset.caption && (
          <div className="visual-caption-bar">
            {activeAsset.caption}
          </div>
        )}

        {/* Viewport */}
        <div className="visual-viewport">
          {isPurged ? (
            <div className="visual-fallback-card">
              <div style={{ fontWeight: 700, fontSize: "0.95rem", color: "var(--text-main)" }}>
                Raw PDF Binary Shredded / Expired
              </div>
              <p style={{ fontSize: "0.8rem", color: "var(--text-secondary)", maxWidth: "460px", margin: "8px auto" }}>
                In line with SciMatrix Zero-Retention Privacy, image crops are unavailable after raw PDF shredding.
                The caption and reference metadata remain permanently preserved.
              </p>
              {doi && (
                <a
                  href={`https://doi.org/${String(doi).replace(/^https?:\/\/(?:dx\.)?doi\.org\//i, "").trim()}`}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="btn-primary"
                  style={{ width: "auto", display: "inline-flex", marginTop: "6px" }}
                >
                  Open Original Paper via DOI ↗
                </a>
              )}
            </div>
          ) : viewMode === "table" ? (
            loadingTable ? (
              <div style={{ padding: "32px", color: "var(--text-muted)" }}>Extracting structured table rows from PDF...</div>
            ) : tableData?.all_rows?.length ? (
              <div className="clean-table-wrap" style={{ width: "100%", maxHeight: "52vh", overflow: "auto" }}>
                <table className="clean-table">
                  <thead>
                    <tr>
                      {(tableData.headers || []).map((h, i) => (
                        <th key={i}>{h || `Col ${i + 1}`}</th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {(tableData.rows || []).map((row, rIdx) => (
                      <tr key={rIdx}>
                        {row.map((cell, cIdx) => (
                          <td key={cIdx}>{cell}</td>
                        ))}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : (
              <div style={{ padding: "24px", color: "var(--text-muted)" }}>
                No structured borders found in this table region. Switch to Cropped Visual to view the exact PDF pixels.
              </div>
            )
          ) : loadingImg ? (
            <div style={{ padding: "40px", color: "var(--text-muted)", fontSize: "0.85rem" }}>
              Rendering {activeAsset.label} from Page {activeAsset.page}...
            </div>
          ) : imgError ? (
            <div className="alert-banner error" style={{ maxWidth: "480px" }}>{imgError}</div>
          ) : imgUrl ? (
            <img
              src={imgUrl}
              alt={`${activeAsset.label}: ${activeAsset.caption || ""}`}
              style={{
                width: `${zoomPct}%`,
                maxWidth: zoomPct <= 100 ? "100%" : "none",
                height: "auto",
                borderRadius: "8px",
                background: "#ffffff",
                boxShadow: "var(--shadow-sm)",
              }}
            />
          ) : null}
        </div>

        {/* Bottom Filmstrip Across All Visuals in Paper */}
        {visualAssets.length > 1 && (
          <div className="visual-filmstrip-wrap">
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: "8px", marginBottom: "8px", flexWrap: "wrap" }}>
              <div style={{ display: "flex", gap: "6px", flexWrap: "wrap" }}>
                {[
                  { id: "all", label: `All Visuals (${visualAssets.length})` },
                  { id: "diagrams", label: `Diagrams (${visualAssets.filter((a) => a.kind === "diagram").length})` },
                  { id: "plots", label: `Plots (${visualAssets.filter((a) => a.kind === "plot" || a.kind === "figure").length})` },
                  { id: "tables", label: `Tables (${visualAssets.filter((a) => a.kind === "table").length})` },
                ].map((f) => (
                  <button
                    key={f.id}
                    type="button"
                    className={`filter-pill ${kindFilter === f.id ? "active" : ""}`}
                    style={{ fontSize: "0.7rem", padding: "3px 9px" }}
                    onClick={() => setKindFilter(f.id)}
                  >
                    {f.label}
                  </button>
                ))}
              </div>
              <span style={{ fontSize: "0.71rem", color: "var(--text-muted)" }}>
                Tip: Use ← / → arrow keys to browse
              </span>
            </div>

            <div className="visual-filmstrip">
              {filteredAssets.map((a) => (
                <button
                  key={a.asset_id}
                  type="button"
                  className={`visual-chip ${a.kind} ${a.asset_id === activeAsset.asset_id ? "active" : ""}`}
                  onClick={() => {
                    setActiveAssetId(a.asset_id);
                    setViewMode("image");
                  }}
                  title={a.caption || a.label}
                >
                  <span>{a.kind === "table" ? "⊞" : a.kind === "diagram" ? "🖼" : "📈"}</span>
                  <span>{a.label}</span>
                  <span className="visual-chip-pg">p.{a.page}</span>
                </button>
              ))}
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
