import React, { useEffect, useState } from "react";
import { ApiError, apiRequest } from "../api";

const EXAMPLE_QUERIES = [
  "Learning rate & batch size",
  "Sample inclusion/exclusion criteria",
  "Reaction temperature & yield",
];

function getRowBadgeMeta(row) {
  const status = row?.verification_status;
  if (status === "verified" || (!status && row?.verified === true)) {
    return { className: "quote-badge", label: "✓ Verified" };
  }
  if (status === "scanned_visual" || status === "UNVERIFIED_SCANNED_VISUAL_EXTRACTION") {
    return { className: "quote-badge scanned", label: "Visual Extraction" };
  }
  return { className: "quote-badge unverified", label: "⚠ Unverified" };
}

export default function CustomFactExplorer({
  sessionId,
  sessionMode,
  customColumns = [],
  customQueriesRemaining,
  studioCredits,
  onCustomColumnsUpdated,
  onInspectQuote,
  onOpenBilling,
}) {
  const [query, setQuery] = useState("");
  const [loading, setLoading] = useState(false);
  const [pinningId, setPinningId] = useState("");
  const [deletingId, setDeletingId] = useState("");
  const [error, setError] = useState("");
  const [activeColId, setActiveColId] = useState(
    () => (customColumns.length > 0 ? customColumns[customColumns.length - 1].id : "")
  );

  useEffect(() => {
    if (!customColumns.length) {
      setActiveColId("");
      return;
    }
    const stillExists = customColumns.some((c) => c.id === activeColId);
    if (!stillExists) {
      setActiveColId(customColumns[customColumns.length - 1].id);
    }
  }, [customColumns, activeColId]);

  const activeCol =
    customColumns.find((c) => c.id === activeColId) ||
    (customColumns.length > 0 ? customColumns[customColumns.length - 1] : null);

  const nextColLabel = sessionMode === "quick" ? "9+" : "21+";

  const handleSubmit = async (e) => {
    e.preventDefault();
    const trimmed = query.trim();
    if (!trimmed || !sessionId || loading) return;
    setError("");
    setLoading(true);
    try {
      const res = await apiRequest(`/api/sessions/${encodeURIComponent(sessionId)}/custom-column`, {
        method: "POST",
        body: JSON.stringify({ query: trimmed }),
      });

      const createdCol = res?.column || (res?.id ? res : null);
      const nextCols = Array.isArray(res?.custom_columns)
        ? res.custom_columns
        : createdCol
        ? [...customColumns.filter((c) => c.id !== createdCol.id), createdCol]
        : customColumns;

      if (createdCol?.id) {
        setActiveColId(createdCol.id);
      } else if (nextCols.length > 0) {
        setActiveColId(nextCols[nextCols.length - 1].id);
      }

      if (onCustomColumnsUpdated) {
        onCustomColumnsUpdated(
          nextCols,
          res?.custom_queries_remaining,
          res?.studio_credits
        );
      }
      setQuery("");
    } catch (err) {
      if (err instanceof ApiError && err.status === 402 && onOpenBilling) {
        onOpenBilling();
      }
      setError(err.message || "Custom fact extraction failed.");
    } finally {
      setLoading(false);
    }
  };

  const handleTogglePin = async (col) => {
    if (!sessionId || !col?.id || pinningId) return;
    setError("");
    setPinningId(col.id);
    try {
      const nextPinned = !col.pinned;
      const res = await apiRequest(
        `/api/sessions/${encodeURIComponent(sessionId)}/custom-column/${encodeURIComponent(col.id)}/pin`,
        {
          method: "POST",
          body: JSON.stringify({ pinned: nextPinned }),
        }
      );
      const nextCols = Array.isArray(res?.custom_columns)
        ? res.custom_columns
        : customColumns.map((c) =>
            c.id === col.id ? { ...c, pinned: res?.column?.pinned ?? nextPinned } : c
          );
      if (onCustomColumnsUpdated) {
        onCustomColumnsUpdated(nextCols);
      }
    } catch (err) {
      setError(err.message || "Could not update column pin state.");
    } finally {
      setPinningId("");
    }
  };

  const handleDeleteColumn = async (col) => {
    if (!sessionId || !col?.id || deletingId) return;
    setError("");
    setDeletingId(col.id);
    try {
      const res = await apiRequest(
        `/api/sessions/${encodeURIComponent(sessionId)}/custom-column/${encodeURIComponent(col.id)}`,
        { method: "DELETE" }
      );
      const nextCols = Array.isArray(res?.custom_columns)
        ? res.custom_columns
        : customColumns.filter((c) => c.id !== col.id);
      if (onCustomColumnsUpdated) {
        onCustomColumnsUpdated(nextCols);
      }
    } catch (err) {
      setError(err.message || "Failed to delete custom column.");
    } finally {
      setDeletingId("");
    }
  };

  const rows = activeCol?.rows || [];
  const reportedCount = rows.filter(
    (r) => r.extracted_value !== null && r.extracted_value !== undefined && String(r.extracted_value).trim() !== ""
  ).length;

  return (
    <div className="custom-explorer-card">
      <div className="custom-explorer-header">
        <div>
          <div className="custom-explorer-title">
            <span>Custom Verified Fact &amp; Column Explorer</span>
            <span className="pill-badge emerald" style={{ fontSize: "0.68rem", padding: "2px 8px" }}>
              Lock 4 Page-Grounded
            </span>
          </div>
          <div style={{ fontSize: "0.76rem", color: "var(--text-muted)", marginTop: "2px" }}>
            Extract any specialized parameter across all session papers ({sessionMode === "quick" ? "Quick" : "Full"} Mode) and pin it as Column {nextColLabel}.
          </div>
        </div>

        <div className="custom-quota-group">
          <span className="pill-badge" title="Session custom queries remaining">
            Session Queries Left: <strong>{customQueriesRemaining ?? 0}</strong>
          </span>
          <button
            type="button"
            className="pill-badge chai interactive"
            onClick={() => onOpenBilling && onOpenBilling()}
            title="Studio credits can be used once session custom queries are exhausted"
          >
            Studio Credits: <strong>{studioCredits ?? 0}</strong>
          </button>
        </div>
      </div>

      <form className="custom-explorer-form" onSubmit={handleSubmit}>
        <input
          type="text"
          className="input-field"
          placeholder="Ask any custom parameter or fact across all papers (not in the 20 columns)..."
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          maxLength={240}
          disabled={loading || !sessionId}
        />
        <button
          type="submit"
          className="btn-primary"
          style={{ width: "auto", padding: "10px 18px", whiteSpace: "nowrap" }}
          disabled={loading || !query.trim() || !sessionId}
        >
          {loading ? "Extracting & Verifying..." : "+ Extract Custom Fact"}
        </button>
      </form>

      <div className="custom-example-pills">
        <span style={{ fontSize: "0.72rem", color: "var(--text-muted)", fontWeight: 600 }}>Examples:</span>
        {EXAMPLE_QUERIES.map((example) => (
          <button
            key={example}
            type="button"
            className="filter-pill"
            onClick={() => setQuery(example)}
            disabled={loading}
          >
            {example}
          </button>
        ))}
      </div>

      {error && <div className="alert-banner error">{error}</div>}

      {customColumns.length > 0 && (
        <div className="custom-columns-tabs">
          {customColumns.map((col) => {
            const label = col.column_label || col.label || col.query || "Custom Fact";
            return (
              <button
                key={col.id}
                type="button"
                className={`filter-pill ${activeCol?.id === col.id ? "active" : ""}`}
                onClick={() => setActiveColId(col.id)}
              >
                {col.pinned ? "📌 " : ""}
                {label}
              </button>
            );
          })}
        </div>
      )}

      {activeCol && (
        <div className="custom-result-box">
          <div className="custom-summary-card">
            <div className="custom-summary-top">
              <div>
                <div style={{ display: "flex", alignItems: "center", gap: "8px", flexWrap: "wrap" }}>
                  <h4 style={{ fontFamily: "var(--font-heading)", fontSize: "0.95rem", color: "var(--text-main)" }}>
                    {activeCol.column_label || activeCol.label || "Executive Comparative Summary"}
                  </h4>
                  <span className="pill-badge" style={{ fontSize: "0.68rem" }}>
                    Reported in {reportedCount}/{rows.length} papers
                  </span>
                  {activeCol.pinned && (
                    <span className="pill-badge emerald" style={{ fontSize: "0.68rem" }}>
                      Pinned as Column {nextColLabel}
                    </span>
                  )}
                </div>
                {activeCol.query && (
                  <div style={{ fontSize: "0.73rem", color: "var(--text-muted)", marginTop: "2px" }}>
                    Query: &ldquo;{activeCol.query}&rdquo;
                  </div>
                )}
              </div>

              <div style={{ display: "flex", gap: "8px", flexWrap: "wrap" }}>
                <button
                  type="button"
                  className={activeCol.pinned ? "btn-secondary" : "btn-primary"}
                  style={{
                    width: "auto",
                    padding: "7px 12px",
                    fontSize: "0.76rem",
                  }}
                  disabled={pinningId === activeCol.id}
                  onClick={() => handleTogglePin(activeCol)}
                >
                  {pinningId === activeCol.id
                    ? "Updating..."
                    : activeCol.pinned
                    ? "Unpin from Matrix"
                    : `📌 Pin as Column ${nextColLabel} in Matrix & Exports`}
                </button>
                <button
                  type="button"
                  className="btn-secondary"
                  style={{ color: "var(--danger)", borderColor: "#fecaca" }}
                  disabled={deletingId === activeCol.id}
                  onClick={() => handleDeleteColumn(activeCol)}
                >
                  {deletingId === activeCol.id ? "Deleting..." : "Delete"}
                </button>
              </div>
            </div>

            <p style={{ fontSize: "0.83rem", color: "var(--text-secondary)", lineHeight: 1.55, marginTop: "8px" }}>
              {activeCol.cross_paper_summary || activeCol.summary || "No cross-paper summary returned."}
            </p>
          </div>

          <div className="clean-table-wrap">
            <table className="clean-table">
              <thead>
                <tr>
                  <th>Paper Title</th>
                  <th>Year</th>
                  <th>Extracted Value</th>
                  <th>Context / Units</th>
                  <th>Evidence (Lock 4)</th>
                </tr>
              </thead>
              <tbody>
                {rows.length === 0 ? (
                  <tr>
                    <td colSpan={5} style={{ textAlign: "center", color: "var(--text-muted)", padding: "16px" }}>
                      No rows returned for this query.
                    </td>
                  </tr>
                ) : (
                  rows.map((row, idx) => {
                    const hasValue =
                      row.extracted_value !== null &&
                      row.extracted_value !== undefined &&
                      String(row.extracted_value).trim() !== "";
                    const badge = getRowBadgeMeta(row);
                    return (
                      <tr key={row.paper_id ?? idx}>
                        <td style={{ fontWeight: 600, maxWidth: "260px" }}>
                          {row.paper_title || `Paper ${idx + 1}`}
                        </td>
                        <td style={{ fontFamily: "var(--font-mono)", fontSize: "0.76rem" }}>
                          {row.publication_year || "—"}
                        </td>
                        <td>
                          {hasValue ? (
                            <span style={{ fontWeight: 600, color: "var(--text-main)" }}>{row.extracted_value}</span>
                          ) : (
                            <span className="null-val">Not Stated</span>
                          )}
                        </td>
                        <td style={{ fontSize: "0.78rem", color: "var(--text-secondary)" }}>
                          {row.units_or_context || <span className="null-val">—</span>}
                        </td>
                        <td>
                          {row.verbatim_quote ? (
                            <button
                              type="button"
                              className={badge.className}
                              style={{ marginTop: 0 }}
                              onClick={() =>
                                onInspectQuote &&
                                onInspectQuote({
                                  paperTitle: row.paper_title,
                                  columnLabel: activeCol.column_label || activeCol.label || "Custom Column",
                                  value: row.extracted_value,
                                  verbatim_quote: row.verbatim_quote,
                                  source_page: row.source_page,
                                  verification_status: row.verification_status,
                                  verified: row.verified,
                                })
                              }
                            >
                              {badge.label} · p.{row.source_page || "?"}
                            </button>
                          ) : (
                            <span className="null-val">—</span>
                          )}
                        </td>
                      </tr>
                    );
                  })
                )}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  );
}
