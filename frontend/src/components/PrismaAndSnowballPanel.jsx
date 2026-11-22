import React, { useEffect, useState } from "react";
import { ApiError, apiRequest } from "../api";

function downloadPrismaSvg(svgId, filename) {
  const el = document.getElementById(svgId);
  if (!el) return;
  const serializer = new XMLSerializer();
  const source = serializer.serializeToString(el);
  const blob = new Blob([source], { type: "image/svg+xml;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  document.body.removeChild(link);
  URL.revokeObjectURL(url);
}

function normalizePrismaStats(raw, results) {
  const paperCount = results?.papers?.length || results?.matrices?.length || 0;
  const matrixCount = results?.matrices?.length || 0;
  const failedCount = Math.max(0, paperCount - matrixCount);

  const stats = raw?.stats || raw?.prisma_stats || raw || {};
  const identified = Number(stats.identified ?? stats.records_identified ?? Math.max(paperCount, 0));
  const duplicates = Number(stats.duplicates_removed ?? 0);
  const screened = Number(stats.screened ?? stats.records_screened ?? Math.max(0, identified - duplicates));
  const excludedScreening = Number(stats.excluded_screening ?? stats.records_excluded ?? 0);
  const sought = Number(stats.reports_sought ?? Math.max(0, screened - excludedScreening));
  const notRetrieved = Number(stats.reports_not_retrieved ?? 0);
  const assessed = Number(stats.reports_assessed ?? Math.max(0, sought - notRetrieved, paperCount));
  const excludedFullText = Number(stats.excluded_full_text ?? stats.reports_excluded ?? failedCount);
  const included = Number(stats.included ?? stats.studies_included ?? Math.max(matrixCount, assessed - excludedFullText));

  return {
    identified,
    duplicates,
    screened,
    excludedScreening,
    sought,
    notRetrieved,
    assessed,
    excludedFullText,
    included,
  };
}

export default function PrismaAndSnowballPanel({
  sessionId,
  projectId = null,
  results = null,
  isDrawer = false,
  svgId = "svg-prisma-2020",
  onImportPdfUrl,
  onOpenBilling,
  onClose,
}) {
  const [prismaData, setPrismaData] = useState(null);
  const [loadingPrisma, setLoadingPrisma] = useState(false);

  const [snowballing, setSnowballing] = useState(false);
  const [backwardPapers, setBackwardPapers] = useState([]);
  const [forwardPapers, setForwardPapers] = useState([]);
  const [hasSnowballed, setHasSnowballed] = useState(false);
  const [error, setError] = useState("");
  const [infoMsg, setInfoMsg] = useState("");

  const [savingMap, setSavingMap] = useState({});
  const [importingMap, setImportingMap] = useState({});

  const fetchPrisma = async () => {
    if (!projectId) {
      setPrismaData(results?.prisma_stats ? { prisma_stats: results.prisma_stats } : null);
      return;
    }
    setLoadingPrisma(true);
    try {
      const data = await apiRequest(`/api/projects/${encodeURIComponent(projectId)}/prisma`);
      setPrismaData(data);
    } catch {
      // Gracefully fall back to computing PRISMA stats from active session results
      setPrismaData(results?.prisma_stats ? { prisma_stats: results.prisma_stats } : null);
    } finally {
      setLoadingPrisma(false);
    }
  };

  useEffect(() => {
    fetchPrisma();
  }, [projectId, sessionId]);

  const stats = normalizePrismaStats(prismaData || results?.prisma_stats, results);

  const handleRunSnowball = async () => {
    if (snowballing) return;
    setError("");
    setInfoMsg("");
    setSnowballing(true);
    try {
      const matrices = results?.matrices || [];
      const seedPapers = matrices.map((m) => ({
        title: m.paper_title,
        doi: m.doi || null,
        year: m.publication_year || null,
      }));

      const res = await apiRequest("/api/search/snowball", {
        method: "POST",
        body: JSON.stringify({
          session_id: sessionId || null,
          project_id: projectId || null,
          seed_papers: seedPapers.length > 0 ? seedPapers : undefined,
          limit: 15,
        }),
      });

      const backward =
        res?.missing_seminal_papers || res?.backward_missing || res?.missing_foundational || res?.backward || [];
      const forward =
        res?.forward_citing_papers || res?.forward_citing || res?.recent_citing || res?.forward || [];
      setBackwardPapers(Array.isArray(backward) ? backward : []);
      setForwardPapers(Array.isArray(forward) ? forward : []);
      setHasSnowballed(true);
    } catch (err) {
      if (err instanceof ApiError && err.status === 402 && onOpenBilling) onOpenBilling();
      setError(err.message || "Citation snowballing failed.");
    } finally {
      setSnowballing(false);
    }
  };

  const handleSavePaper = async (item, key) => {
    setError("");
    setInfoMsg("");
    setSavingMap((p) => ({ ...p, [key]: "saving" }));
    try {
      const authors = Array.isArray(item.authors)
        ? item.authors.map((a) => (typeof a === "string" ? a : a?.name || "")).filter(Boolean)
        : [];
      await apiRequest("/api/library", {
        method: "POST",
        body: JSON.stringify({
          project_id: projectId || null,
          tier: "tier3_metadata",
          title: item.title,
          authors,
          publication_year: item.publication_year || item.year || null,
          venue: item.venue || null,
          doi: item.doi || null,
          openalex_id: item.openalex_id || null,
          pdf_url: item.pdf_url || item.oa_url || null,
          abstract: item.abstract || null,
        }),
      });
      setSavingMap((p) => ({ ...p, [key]: "saved" }));
      setInfoMsg(`Saved "${item.title}" to Reference Library.`);
    } catch (err) {
      setSavingMap((p) => ({ ...p, [key]: "" }));
      setError(err.message || "Failed to save paper.");
    }
  };

  const handleImportPaper = async (item, key) => {
    const pdfUrl = item?.pdf_url || item?.open_access_pdf_url || item?.oa_url;
    if (!pdfUrl || !onImportPdfUrl) return;
    setError("");
    setInfoMsg("");
    setImportingMap((p) => ({ ...p, [key]: "importing" }));
    try {
      const ok = await onImportPdfUrl(pdfUrl);
      if (ok) {
        setImportingMap((p) => ({ ...p, [key]: "imported" }));
        setInfoMsg(`Imported "${item.title}" into your current session.`);
      } else {
        setImportingMap((p) => ({ ...p, [key]: "" }));
      }
    } catch {
      setImportingMap((p) => ({ ...p, [key]: "" }));
    }
  };

  const renderSnowballList = (items, prefix) => {
    if (!items.length) {
      return (
        <div className="info-card" style={{ fontSize: "0.78rem", color: "var(--text-muted)" }}>
          No additional papers detected in this direction.
        </div>
      );
    }
    return (
      <div style={{ display: "flex", flexDirection: "column", gap: "8px" }}>
        {items.map((item, idx) => {
          const key = `${prefix}-${item.openalex_id || item.doi || idx}`;
          const pdfUrl = item.pdf_url || item.open_access_pdf_url || item.oa_url;
          const coCitePct = item.co_citation_percent || item.coverage_pct;
          const coCiteCount = item.co_citation_count || item.overlap_count;

          return (
            <div key={key} className="info-card" style={{ padding: "12px 14px" }}>
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start", gap: "8px", flexWrap: "wrap" }}>
                <div style={{ flex: 1 }}>
                  <div style={{ fontWeight: 700, fontSize: "0.84rem", color: "var(--text-main)" }}>
                    {item.title || "Untitled Work"}
                  </div>
                  <div style={{ fontSize: "0.74rem", color: "var(--text-muted)", marginTop: "2px" }}>
                    {Array.isArray(item.authors) && item.authors.length > 0
                      ? `${item.authors.slice(0, 3).join(", ")} · `
                      : ""}
                    {item.publication_year || item.year || "n.d."}
                    {item.venue ? ` · ${item.venue}` : ""}
                  </div>
                </div>
                <div style={{ display: "flex", gap: "5px", flexWrap: "wrap" }}>
                  {(coCitePct || coCiteCount || item.alert_message) && (
                    <span className="pill-badge chai" style={{ fontSize: "0.68rem" }}>
                      {item.alert_message || (coCitePct ? `Cited by ${coCitePct}%` : `Co-cited by ${coCiteCount} papers`)}
                    </span>
                  )}
                  <span className="pill-badge" style={{ fontSize: "0.68rem" }}>
                    Citations: {item.citation_count ?? item.cited_by_count ?? 0}
                  </span>
                </div>
              </div>

              <div style={{ display: "flex", gap: "8px", flexWrap: "wrap", marginTop: "8px" }}>
                {pdfUrl && onImportPdfUrl && (
                  <button
                    type="button"
                    className="btn-primary"
                    style={{ width: "auto", padding: "5px 11px", fontSize: "0.74rem" }}
                    disabled={Boolean(importingMap[key])}
                    onClick={() => handleImportPaper(item, key)}
                  >
                    {importingMap[key] === "importing"
                      ? "Importing..."
                      : importingMap[key] === "imported"
                      ? "✓ Imported"
                      : "+ Import PDF to Session"}
                  </button>
                )}
                <button
                  type="button"
                  className="btn-secondary"
                  disabled={Boolean(savingMap[key])}
                  onClick={() => handleSavePaper(item, key)}
                >
                  {savingMap[key] === "saving"
                    ? "Saving..."
                    : savingMap[key] === "saved"
                    ? "✓ Saved to Library"
                    : "Save to Library"}
                </button>
                {item.doi && (
                  <span style={{ fontSize: "0.7rem", fontFamily: "var(--font-mono)", color: "var(--text-muted)", alignSelf: "center" }}>
                    DOI: {item.doi}
                  </span>
                )}
              </div>
            </div>
          );
        })}
      </div>
    );
  };

  const innerContent = (
    <div style={{ display: "flex", flexDirection: "column", gap: "16px" }}>
      {error && <div className="alert-banner error">{error}</div>}
      {infoMsg && <div className="alert-banner success">{infoMsg}</div>}

      {/* PRISMA 2020 SVG Section */}
      <div className="analytics-card">
        <div className="analytics-card-header">
          <div>
            <div className="analytics-card-title">PRISMA 2020 Flow Diagram &amp; Screening Protocol</div>
            <div style={{ fontSize: "0.75rem", color: "var(--text-muted)" }}>
              Automatically tracks Identification &rarr; Deduplication &rarr; Screening &rarr; Matrix Inclusion (₹0 LLM cost).
            </div>
          </div>
          <button
            type="button"
            className="btn-secondary"
            onClick={() => downloadPrismaSvg(svgId, "scimatrix-prisma-2020.svg")}
          >
            ⬇ Download PRISMA (.svg)
          </button>
        </div>

        {loadingPrisma ? (
          <div style={{ fontSize: "0.8rem", color: "var(--text-muted)", padding: "12px 0" }}>
            Loading PRISMA stats...
          </div>
        ) : (
          <div className="svg-stage-wrap">
            <svg id={svgId} viewBox="0 0 720 420" className="analytics-svg">
              <rect x="0" y="0" width="720" height="420" rx="10" fill="#ffffff" />

              {/* Left Phase Strip */}
              <rect x="16" y="20" width="90" height="72" rx="8" fill="#dbeafe" stroke="#93c5fd" />
              <text x="61" y="60" textAnchor="middle" fontSize="11" fontWeight="700" fill="#1e40af">Identification</text>

              <rect x="16" y="114" width="90" height="170" rx="8" fill="#fef3c7" stroke="#fcd34d" />
              <text x="61" y="203" textAnchor="middle" fontSize="11" fontWeight="700" fill="#92400e">Screening</text>

              <rect x="16" y="306" width="90" height="86" rx="8" fill="#d1fae5" stroke="#6ee7b7" />
              <text x="61" y="353" textAnchor="middle" fontSize="11" fontWeight="700" fill="#065f46">Included</text>

              {/* Main Flow Boxes */}
              <rect x="130" y="20" width="260" height="72" rx="8" fill="#f8fafc" stroke="#cbd5e1" strokeWidth="1.5" />
              <text x="260" y="47" textAnchor="middle" fontSize="11" fontWeight="700" fill="#0f172a">
                Records Identified (Search / Upload)
              </text>
              <text x="260" y="69" textAnchor="middle" fontSize="12" fontWeight="700" fill="#2563eb">
                n = {stats.identified}
              </text>

              <rect x="430" y="20" width="266" height="72" rx="8" fill="#fff7ed" stroke="#fed7aa" strokeWidth="1.5" />
              <text x="563" y="47" textAnchor="middle" fontSize="11" fontWeight="700" fill="#9a3412">
                Duplicates Removed (SHA-256 / DOI)
              </text>
              <text x="563" y="69" textAnchor="middle" fontSize="12" fontWeight="700" fill="#ea580c">
                n = {stats.duplicates}
              </text>

              <rect x="130" y="114" width="260" height="68" rx="8" fill="#f8fafc" stroke="#cbd5e1" strokeWidth="1.5" />
              <text x="260" y="140" textAnchor="middle" fontSize="11" fontWeight="700" fill="#0f172a">
                Records Screened (Abstract Triage)
              </text>
              <text x="260" y="162" textAnchor="middle" fontSize="12" fontWeight="700" fill="#2563eb">
                n = {stats.screened}
              </text>

              <rect x="430" y="114" width="266" height="68" rx="8" fill="#fef2f2" stroke="#fecaca" strokeWidth="1.5" />
              <text x="563" y="140" textAnchor="middle" fontSize="11" fontWeight="700" fill="#991b1b">
                Excluded at Screening
              </text>
              <text x="563" y="162" textAnchor="middle" fontSize="12" fontWeight="700" fill="#dc2626">
                n = {stats.excludedScreening}
              </text>

              <rect x="130" y="210" width="260" height="74" rx="8" fill="#f8fafc" stroke="#cbd5e1" strokeWidth="1.5" />
              <text x="260" y="238" textAnchor="middle" fontSize="11" fontWeight="700" fill="#0f172a">
                Full-Text PDFs Assessed (PDF Gate)
              </text>
              <text x="260" y="260" textAnchor="middle" fontSize="12" fontWeight="700" fill="#2563eb">
                n = {stats.assessed}
              </text>

              <rect x="430" y="210" width="266" height="74" rx="8" fill="#fef2f2" stroke="#fecaca" strokeWidth="1.5" />
              <text x="563" y="238" textAnchor="middle" fontSize="11" fontWeight="700" fill="#991b1b">
                Full-Text Excluded / Failed Gate
              </text>
              <text x="563" y="260" textAnchor="middle" fontSize="12" fontWeight="700" fill="#dc2626">
                n = {stats.excludedFullText}
              </text>

              <rect x="130" y="306" width="566" height="86" rx="8" fill="#ecfdf5" stroke="#34d399" strokeWidth="2" />
              <text x="413" y="338" textAnchor="middle" fontSize="12" fontWeight="700" fill="#065f46">
                Studies Included in Grounded Matrix &amp; Cross-Synthesis
              </text>
              <text x="413" y="366" textAnchor="middle" fontSize="14" fontWeight="700" fill="#059669">
                n = {stats.included}
              </text>

              {/* Connecting Arrows */}
              <line x1="390" y1="56" x2="430" y2="56" stroke="#64748b" strokeWidth="1.6" />
              <line x1="260" y1="92" x2="260" y2="114" stroke="#64748b" strokeWidth="1.6" />
              <line x1="390" y1="148" x2="430" y2="148" stroke="#64748b" strokeWidth="1.6" />
              <line x1="260" y1="182" x2="260" y2="210" stroke="#64748b" strokeWidth="1.6" />
              <line x1="390" y1="247" x2="430" y2="247" stroke="#64748b" strokeWidth="1.6" />
              <line x1="260" y1="284" x2="260" y2="306" stroke="#059669" strokeWidth="2" />
            </svg>
          </div>
        )}
      </div>

      {/* Citation Snowballing Blind-Spot Detector */}
      <div className="analytics-card">
        <div className="analytics-card-header">
          <div>
            <div className="analytics-card-title">Citation Snowballing &amp; Blind-Spot Detector (₹0 LLM Cost)</div>
            <div style={{ fontSize: "0.75rem", color: "var(--text-muted)" }}>
              Runs backward co-citation &amp; forward citation graph intersection across OpenAlex / Semantic Scholar.
            </div>
          </div>
          <button
            type="button"
            className="btn-primary"
            style={{ width: "auto", padding: "8px 14px", fontSize: "0.78rem" }}
            disabled={snowballing}
            onClick={handleRunSnowball}
          >
            {snowballing ? "Scanning Citation Graph..." : "Run Citation Snowball"}
          </button>
        </div>

        {hasSnowballed && (
          <div style={{ display: "flex", flexDirection: "column", gap: "14px", marginTop: "6px" }}>
            <div>
              <span className="section-label">
                Missing Foundational Papers (Backward Co-Citation) ({backwardPapers.length})
              </span>
              {renderSnowballList(backwardPapers, "back")}
            </div>

            <div>
              <span className="section-label">
                Recent Citing Papers (Forward) ({forwardPapers.length})
              </span>
              {renderSnowballList(forwardPapers, "fwd")}
            </div>
          </div>
        )}
      </div>
    </div>
  );

  if (isDrawer) {
    return (
      <div className="quote-drawer-backdrop" onClick={onClose}>
        <div
          className="quote-drawer wide"
          onClick={(e) => e.stopPropagation()}
          role="dialog"
          aria-modal="true"
        >
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
            <h3 style={{ fontFamily: "var(--font-heading)", fontSize: "1.08rem" }}>
              PRISMA 2020 &amp; Citation Snowballing
            </h3>
            <button type="button" className="btn-remove" onClick={onClose} aria-label="Close">
              ✕
            </button>
          </div>
          {innerContent}
        </div>
      </div>
    );
  }

  return innerContent;
}
