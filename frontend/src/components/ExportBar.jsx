import React, { useEffect, useRef, useState } from "react";
import { downloadExportFile } from "../api";

export default function ExportBar({
  sessionId,
  papersCount,
  maxPapers,
  tokenSavings,
  pdfsPurged = false,
  shredding = false,
  compact = false,
  onShredPdfs,
  onOpenPrismaSnowball,
  onOpenUpload,
  onExportError,
}) {
  const [downloadingFmt, setDownloadingFmt] = useState("");
  const [menuOpen, setMenuOpen] = useState(false);
  const wrapRef = useRef(null);

  useEffect(() => {
    if (!menuOpen) return;
    const onDocClick = (e) => {
      if (wrapRef.current && !wrapRef.current.contains(e.target)) {
        setMenuOpen(false);
      }
    };
    document.addEventListener("mousedown", onDocClick);
    return () => document.removeEventListener("mousedown", onDocClick);
  }, [menuOpen]);

  const handleDownload = async (fmt) => {
    if (!sessionId || downloadingFmt) return;
    setDownloadingFmt(fmt);
    try {
      await downloadExportFile(sessionId, fmt);
      setMenuOpen(false);
    } catch (err) {
      if (onExportError) onExportError(err.message || "Export download failed.");
    } finally {
      setDownloadingFmt("");
    }
  };

  if (compact) {
    return (
      <div className="export-compact-wrap" ref={wrapRef}>
        {tokenSavings && tokenSavings.pages_trimmed > 0 && (
          <span
            className="trim-badge compact-trim-badge"
            title={`Trimmed ${tokenSavings.pages_trimmed} bibliography pages (${tokenSavings.percent_saved}% token savings)`}
          >
            -{tokenSavings.pages_trimmed}p trimmed
          </span>
        )}

        <button
          type="button"
          className="studio-toolbar-btn"
          aria-expanded={menuOpen}
          aria-haspopup="menu"
          onClick={() => setMenuOpen((prev) => !prev)}
        >
          <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
            <path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4" />
            <polyline points="7 10 12 15 17 10" />
            <line x1="12" y1="15" x2="12" y2="3" />
          </svg>
          <span>{downloadingFmt ? "Exporting..." : "Export"}</span>
          <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" aria-hidden="true">
            <path d="m6 9 6 6 6-6" />
          </svg>
        </button>

        {menuOpen && (
          <div className="studio-popover-menu" role="menu">
            <div className="popover-section-label">Thesis &amp; Reference Exports</div>
            {[
              { fmt: "excel", label: "Excel Matrix", ext: ".xlsx" },
              { fmt: "docx", label: "Word Document", ext: ".docx" },
              { fmt: "markdown", label: "Markdown Report", ext: ".md" },
              { fmt: "bibtex", label: "BibTeX Citations", ext: ".bib" },
            ].map((item) => (
              <button
                key={item.fmt}
                type="button"
                role="menuitem"
                className="popover-menu-item"
                disabled={Boolean(downloadingFmt)}
                onClick={() => handleDownload(item.fmt)}
              >
                <span>{downloadingFmt === item.fmt ? "Preparing..." : item.label}</span>
                <span className="popover-ext">{item.ext}</span>
              </button>
            ))}

            <div className="popover-divider" />
            <div className="popover-section-label">Session Actions</div>

            {onOpenUpload && (
              <button
                type="button"
                role="menuitem"
                className="popover-menu-item"
                onClick={() => {
                  setMenuOpen(false);
                  onOpenUpload();
                }}
              >
                <span>Session Setup &amp; Sources</span>
                <span className="popover-ext">
                  {papersCount}/{maxPapers}
                </span>
              </button>
            )}

            {onOpenPrismaSnowball && (
              <button
                type="button"
                role="menuitem"
                className="popover-menu-item"
                onClick={() => {
                  setMenuOpen(false);
                  onOpenPrismaSnowball();
                }}
              >
                <span>PRISMA 2020 &amp; Snowball</span>
                <span className="popover-ext">Flow</span>
              </button>
            )}

            {onShredPdfs && (
              pdfsPurged ? (
                <div className="popover-status-ok">✓ Raw PDF binaries shredded</div>
              ) : (
                <button
                  type="button"
                  role="menuitem"
                  className="popover-menu-item danger"
                  disabled={shredding || !sessionId}
                  onClick={() => {
                    setMenuOpen(false);
                    onShredPdfs();
                  }}
                >
                  <span>{shredding ? "Shredding..." : "Shred Raw PDFs Now"}</span>
                  <span className="popover-ext">Privacy</span>
                </button>
              )
            )}
          </div>
        )}
      </div>
    );
  }

  return (
    <div className="export-bar">
      <button type="button" className="btn-secondary" onClick={onOpenUpload}>
        Session Setup ({papersCount}/{maxPapers})
      </button>

      {tokenSavings && tokenSavings.pages_trimmed > 0 && (
        <span className="trim-badge" style={{ padding: "5px 10px" }}>
          Trimmed {tokenSavings.pages_trimmed} ref pages ({tokenSavings.percent_saved}% saved)
        </span>
      )}

      {[
        { fmt: "excel", label: "Excel (.xlsx)" },
        { fmt: "docx", label: "Word (.docx)" },
        { fmt: "markdown", label: "Markdown (.md)" },
        { fmt: "bibtex", label: "BibTeX (.bib)" },
      ].map((item) => (
        <button
          key={item.fmt}
          type="button"
          className="btn-secondary"
          disabled={Boolean(downloadingFmt)}
          onClick={() => handleDownload(item.fmt)}
        >
          {downloadingFmt === item.fmt ? "Preparing..." : item.label}
        </button>
      ))}

      {onOpenPrismaSnowball && (
        <button
          type="button"
          className="btn-secondary"
          style={{ borderColor: "#bfdbfe", color: "var(--primary)" }}
          onClick={onOpenPrismaSnowball}
        >
          PRISMA &amp; Snowball
        </button>
      )}

      {onShredPdfs && (
        pdfsPurged ? (
          <span
            className="pill-badge emerald"
            title="Raw PDF binaries have been shredded; your matrix, citations & page texts remain available forever"
          >
            ✓ Raw PDFs Shredded
          </span>
        ) : (
          <button
            type="button"
            className="btn-secondary"
            style={{ color: "var(--danger)", borderColor: "#fecaca" }}
            disabled={shredding || !sessionId}
            onClick={onShredPdfs}
            title="Immediately delete raw .pdf binaries from storage while keeping your structured matrix, page texts, and citations"
          >
            {shredding ? "Shredding..." : "Shred Raw PDFs Now"}
          </button>
        )
      )}
    </div>
  );
}
