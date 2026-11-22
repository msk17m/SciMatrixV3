import React, { useEffect, useState } from "react";
import { ApiError, apiRequest } from "../api";

const SEARCH_STATE_CACHE_KEY = "scimatrix_paper_search_state_v2";
const SEARCH_QUERY_MAP_KEY = "scimatrix_paper_search_query_map_v2";

function loadCachedSearchState() {
  try {
    const raw = localStorage.getItem(SEARCH_STATE_CACHE_KEY);
    return raw ? JSON.parse(raw) : null;
  } catch {
    return null;
  }
}

function saveCachedSearchState(stateObj) {
  try {
    localStorage.setItem(SEARCH_STATE_CACHE_KEY, JSON.stringify(stateObj));
  } catch {
    // ignore storage quota errors
  }
}

function lookupLocalQueryCache(cacheKey) {
  try {
    const raw = localStorage.getItem(SEARCH_QUERY_MAP_KEY);
    if (!raw) return null;
    const map = JSON.parse(raw);
    return map?.[cacheKey] || null;
  } catch {
    return null;
  }
}

function writeLocalQueryCache(cacheKey, entry) {
  try {
    const raw = localStorage.getItem(SEARCH_QUERY_MAP_KEY);
    const map = raw ? JSON.parse(raw) : {};
    const keys = Object.keys(map);
    if (keys.length >= 20) {
      delete map[keys[0]];
    }
    map[cacheKey] = entry;
    localStorage.setItem(SEARCH_QUERY_MAP_KEY, JSON.stringify(map));
  } catch {
    // ignore storage quota errors
  }
}

function formatAuthors(authors) {
  if (!Array.isArray(authors) || authors.length === 0) return "Unknown Authors";
  const names = authors
    .map((a) => (typeof a === "string" ? a : a?.name || a?.author_name || ""))
    .filter(Boolean);
  if (names.length === 0) return "Unknown Authors";
  if (names.length <= 3) return names.join(", ");
  return `${names.slice(0, 3).join(", ")} +${names.length - 3}`;
}

function normalizeDoi(rawDoi) {
  if (!rawDoi) return "";
  return String(rawDoi)
    .trim()
    .replace(/^https?:\/\/(?:dx\.)?doi\.org\//i, "")
    .replace(/^doi:\s*/i, "")
    .trim();
}

function getNormalizedScorePct(item) {
  const raw = item?.relevance_score ?? item?.score ?? item?.hybrid_score;
  if (raw === null || raw === undefined || Number.isNaN(Number(raw))) return null;
  const num = Number(raw);
  if (num <= 1.0) return Math.max(1, Math.min(100, Math.round(num * 100)));
  return Math.max(1, Math.min(100, Math.round(num)));
}

export default function PaperSearchPanel({
  user,
  sessionId = null,
  papersCount,
  maxPapers,
  isProcessing,
  activeProjectId,
  initialQuery = "",
  onImportPdfUrl,
  onUserUpdated,
  onOpenBilling,
}) {
  const cached = loadCachedSearchState();

  const [query, setQuery] = useState(() => initialQuery || cached?.query || "");
  const [yearFrom, setYearFrom] = useState(() => cached?.yearFrom ?? "2020");
  const [minCitations, setMinCitations] = useState(() => cached?.minCitations ?? "0");
  const [openAccessOnly, setOpenAccessOnly] = useState(() => Boolean(cached?.openAccessOnly));

  const [searching, setSearching] = useState(false);
  const [results, setResults] = useState(() => (Array.isArray(cached?.results) ? cached.results : []));
  const [expandedQueries, setExpandedQueries] = useState(() =>
    Array.isArray(cached?.expandedQueries) ? cached.expandedQueries : []
  );
  const [hasSearched, setHasSearched] = useState(() => Boolean(cached?.hasSearched));
  const [isFromCache, setIsFromCache] = useState(() => Boolean(cached?.results?.length));
  const [error, setError] = useState("");
  const [infoMsg, setInfoMsg] = useState("");

  const [importingKey, setImportingKey] = useState("");
  const [importedKeys, setImportedKeys] = useState(() => cached?.importedKeys || {});
  const [savingKey, setSavingKey] = useState("");
  const [savedKeys, setSavedKeys] = useState(() => cached?.savedKeys || {});

  useEffect(() => {
    if (initialQuery && initialQuery.trim() && initialQuery !== query) {
      setQuery(initialQuery);
    }
  }, [initialQuery]);

  // Persist current search state to localStorage so switching tabs or reloading never clears results
  useEffect(() => {
    saveCachedSearchState({
      query,
      yearFrom,
      minCitations,
      openAccessOnly,
      results,
      expandedQueries,
      hasSearched,
      importedKeys,
      savedKeys,
    });
  }, [query, yearFrom, minCitations, openAccessOnly, results, expandedQueries, hasSearched, importedKeys, savedKeys]);

  const handleClearSearch = () => {
    setQuery("");
    setResults([]);
    setExpandedQueries([]);
    setHasSearched(false);
    setIsFromCache(false);
    setError("");
    setInfoMsg("");
    saveCachedSearchState(null);
  };

  const handleSearch = async (e, forceRefresh = false) => {
    if (e) e.preventDefault();
    const trimmed = query.trim();
    if (!trimmed || searching) return;

    setError("");
    setInfoMsg("");

    const localCacheKey = `${trimmed.toLowerCase()}|${yearFrom || ""}|${minCitations || 0}|${Boolean(openAccessOnly)}`;
    if (!forceRefresh) {
      const hit = lookupLocalQueryCache(localCacheKey);
      if (hit && Array.isArray(hit.results) && hit.results.length > 0) {
        setResults(hit.results);
        setExpandedQueries(hit.expandedQueries || []);
        setHasSearched(true);
        setIsFromCache(true);
        return;
      }
    }

    setSearching(true);
    setIsFromCache(false);
    try {
      const payload = {
        query: trimmed,
        year_from: yearFrom ? Number(yearFrom) : null,
        min_citations: minCitations ? Number(minCitations) : 0,
        oa_only: Boolean(openAccessOnly),
        limit: 15,
        session_id: sessionId || null,
        project_id: activeProjectId || null,
      };
      const data = await apiRequest("/api/search/papers", {
        method: "POST",
        body: JSON.stringify(payload),
      });

      const list = Array.isArray(data?.results)
        ? data.results
        : Array.isArray(data?.papers)
        ? data.papers
        : Array.isArray(data)
        ? data
        : [];
      const expQ = data?.expanded_queries || data?.keyword_queries || [];

      setResults(list);
      setExpandedQueries(expQ);
      setHasSearched(true);
      setIsFromCache(Boolean(data?.cache_hit));

      if (list.length > 0) {
        writeLocalQueryCache(localCacheKey, {
          results: list,
          expandedQueries: expQ,
          ts: Date.now(),
        });
      }

      if (data?.search_credits_remaining !== undefined && user && onUserUpdated) {
        onUserUpdated({ ...user, search_credits: data.search_credits_remaining });
      }
    } catch (err) {
      if (err instanceof ApiError && err.status === 402 && onOpenBilling) {
        onOpenBilling();
      }
      setError(err.message || "Federated paper search failed.");
    } finally {
      setSearching(false);
    }
  };

  const getItemKey = (item, idx) =>
    item?.id || item?.openalex_id || item?.doi || item?.arxiv_id || `${item?.title || "paper"}-${idx}`;

  const resolveDirectPdfUrl = (item) => {
    if (item?.pdf_url) return item.pdf_url;
    if (item?.open_access_pdf_url) return item.open_access_pdf_url;
    if (item?.oa_url) return item.oa_url;
    if (item?.arxiv_id) {
      const cleanId = String(item.arxiv_id).replace(/^arxiv:/i, "").trim();
      return `https://arxiv.org/pdf/${cleanId}.pdf`;
    }
    return "";
  };

  const resolveImportOrDoiUrl = (item) => {
    const direct = resolveDirectPdfUrl(item);
    if (direct) return direct;
    const cleanDoi = normalizeDoi(item?.doi);
    if (cleanDoi) return `https://doi.org/${cleanDoi}`;
    return "";
  };

  const handleImportToSession = async (item, itemKey) => {
    const targetUrl = resolveImportOrDoiUrl(item);
    if (!targetUrl || !onImportPdfUrl || isProcessing || papersCount >= maxPapers) return;
    setError("");
    setInfoMsg("");
    setImportingKey(itemKey);
    try {
      const authorsList = Array.isArray(item.authors)
        ? item.authors.map((a) => (typeof a === "string" ? a : a?.name || "")).filter(Boolean)
        : [];
      const paperMeta = {
        title: item.title || "Untitled Work",
        authors: authorsList,
        year: item.publication_year || item.year || null,
        venue: item.venue || item.journal || null,
        doi: normalizeDoi(item.doi) || null,
        abstract: item.abstract || null,
        tldr: item.tldr || null,
      };
      const ok = await onImportPdfUrl(targetUrl, paperMeta);
      if (ok) {
        setImportedKeys((prev) => ({ ...prev, [itemKey]: true }));
        setInfoMsg(`Imported "${item.title}" into your current Matrix bucket.`);
      }
    } finally {
      setImportingKey("");
    }
  };

  const handleSaveToLibrary = async (item, itemKey) => {
    if (savingKey) return;
    setError("");
    setInfoMsg("");
    setSavingKey(itemKey);
    try {
      const authorsList = Array.isArray(item.authors)
        ? item.authors.map((a) => (typeof a === "string" ? a : a?.name || "")).filter(Boolean)
        : [];

      await apiRequest("/api/library", {
        method: "POST",
        body: JSON.stringify({
          project_id: activeProjectId || null,
          tier: "tier3_metadata",
          title: item.title || "Untitled Work",
          authors: authorsList,
          publication_year: item.publication_year || item.year || null,
          venue: item.venue || item.journal || null,
          doi: normalizeDoi(item.doi) || null,
          arxiv_id: item.arxiv_id || null,
          openalex_id: item.openalex_id || null,
          pdf_url: resolveImportOrDoiUrl(item) || item.url || null,
          abstract: item.abstract || null,
          tldr: item.tldr || null,
        }),
      });
      setSavedKeys((prev) => ({ ...prev, [itemKey]: true }));
      setInfoMsg(`Saved "${item.title}" to your Reference Library.`);
    } catch (err) {
      setError(err.message || "Could not save paper to Reference Library.");
    } finally {
      setSavingKey("");
    }
  };

  return (
    <div className="paper-search-panel">
      <div className="paper-search-header">
        <div style={{ fontSize: "0.78rem", color: "var(--text-secondary)" }}>
          Federated AI Semantic Search across <strong>OpenAlex (250M+ works)</strong>,{" "}
          <strong>Semantic Scholar</strong>, <strong>arXiv</strong> &amp; <strong>Europe PMC</strong>.
        </div>
        <div style={{ display: "flex", alignItems: "center", gap: "8px" }}>
          {isFromCache && results.length > 0 && (
            <span className="meta-chip risk-low" title="Restored from search cache (0 credits used)">
              ✓ Cached Results ({results.length})
            </span>
          )}
          <button
            type="button"
            className="pill-badge chai interactive"
            onClick={() => onOpenBilling && onOpenBilling()}
            title="Search credits remaining"
          >
            Searches Left: <strong>{user?.search_credits ?? 0}</strong>
          </button>
        </div>
      </div>

      <form className="paper-search-form" onSubmit={(e) => handleSearch(e, false)}>
        <div className="paper-search-query-row">
          <input
            type="text"
            className="input-field"
            placeholder="Ask a research question or topic (e.g., lipid nanoparticle mRNA delivery Gaucher disease)..."
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            maxLength={320}
          />
          <button
            type="submit"
            className="btn-primary"
            style={{ width: "auto", padding: "10px 18px", whiteSpace: "nowrap" }}
            disabled={searching || !query.trim()}
          >
            {searching ? "Searching 250M+ Works..." : "Search Papers"}
          </button>
          {results.length > 0 && (
            <button
              type="button"
              className="btn-secondary"
              style={{ whiteSpace: "nowrap", padding: "10px 14px" }}
              disabled={searching}
              onClick={handleClearSearch}
              title="Clear cached search results"
            >
              Clear
            </button>
          )}
        </div>

        <div className="paper-search-filters">
          <label className="search-filter-field">
            <span>Year From</span>
            <input
              type="number"
              className="input-field"
              min="1950"
              max="2030"
              placeholder="2020"
              value={yearFrom}
              onChange={(e) => setYearFrom(e.target.value)}
            />
          </label>

          <label className="search-filter-field">
            <span>Min Citations</span>
            <input
              type="number"
              className="input-field"
              min="0"
              placeholder="0"
              value={minCitations}
              onChange={(e) => setMinCitations(e.target.value)}
            />
          </label>

          <label className="search-filter-checkbox">
            <input
              type="checkbox"
              checked={openAccessOnly}
              onChange={(e) => setOpenAccessOnly(e.target.checked)}
            />
            <span>Open-Access PDF Only</span>
          </label>
        </div>
      </form>

      {expandedQueries.length > 0 && (
        <div style={{ display: "flex", gap: "6px", flexWrap: "wrap", alignItems: "center" }}>
          <span style={{ fontSize: "0.71rem", color: "var(--text-muted)", fontWeight: 600 }}>AI Expanded Queries:</span>
          {expandedQueries.map((eq, i) => (
            <span key={i} className="pill-badge" style={{ fontSize: "0.68rem", padding: "2px 8px" }}>
              {eq}
            </span>
          ))}
        </div>
      )}

      {error && <div className="alert-banner error">{error}</div>}
      {infoMsg && <div className="alert-banner success">{infoMsg}</div>}

      {hasSearched && !searching && results.length === 0 && !error && (
        <div className="info-card" style={{ textAlign: "center", padding: "18px" }}>
          <p style={{ color: "var(--text-muted)" }}>
            No papers matched those filters. Try broadening the query, lowering Min Citations, or unchecking Open-Access Only.
          </p>
        </div>
      )}

      {results.length > 0 && (
        <div className="search-results-list">
          {results.map((item, idx) => {
            const key = getItemKey(item, idx);
            const scorePct = getNormalizedScorePct(item);
            const directPdfUrl = resolveDirectPdfUrl(item);
            const cleanDoi = normalizeDoi(item.doi);
            const doiHref = cleanDoi ? `https://doi.org/${cleanDoi}` : "";
            const externalPaperHref = directPdfUrl || doiHref || item.url || "";
            const importTargetUrl = directPdfUrl || doiHref;
            const citations = item.citation_count ?? item.cited_by_count ?? 0;
            const year = item.publication_year ?? item.year ?? "n.d.";
            const isImporting = importingKey === key;
            const isImported = Boolean(importedKeys[key]);
            const isSaving = savingKey === key;
            const isSaved = Boolean(savedKeys[key]);

            return (
              <div key={key} className="search-result-card">
                <div className="search-result-top">
                  <div style={{ flex: 1 }}>
                    <div className="search-result-title">
                      {externalPaperHref ? (
                        <a
                          href={externalPaperHref}
                          target="_blank"
                          rel="noopener noreferrer"
                          style={{ color: "inherit", textDecoration: "none" }}
                          title="Open paper or PDF in a new tab"
                        >
                          {item.title || "Untitled Paper"} ↗
                        </a>
                      ) : (
                        item.title || "Untitled Paper"
                      )}
                    </div>
                    <div className="search-result-meta">
                      <span>{formatAuthors(item.authors)}</span>
                      <span>· {year}</span>
                      {item.venue && <span>· {item.venue}</span>}
                      {(Array.isArray(item.sources) && item.sources.length > 0 ? item.sources.join(" + ") : item.source) && (
                        <span className="pill-badge" style={{ padding: "1px 6px", fontSize: "0.65rem" }}>
                          {Array.isArray(item.sources) && item.sources.length > 0 ? item.sources.join(" + ") : item.source}
                        </span>
                      )}
                    </div>
                  </div>

                  <div className="search-result-badges">
                    {scorePct !== null && (
                      <span className="pill-badge emerald" title="Normalized hybrid semantic relevance score">
                        {scorePct}% Match
                      </span>
                    )}
                    <span className="pill-badge" title="Total citations">
                      Citations: {citations}
                    </span>
                    {directPdfUrl ? (
                      <a
                        href={directPdfUrl}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="pill-badge"
                        style={{
                          background: "var(--primary-soft)",
                          borderColor: "color-mix(in srgb, var(--primary) 30%, transparent)",
                          color: "var(--primary)",
                          textDecoration: "none",
                        }}
                        title="Open direct PDF / Open-Access link in new tab"
                      >
                        OA PDF Ready ↗
                      </a>
                    ) : (
                      <span className="pill-badge" style={{ color: "var(--text-muted)" }}>
                        Abstract &amp; DOI
                      </span>
                    )}
                  </div>
                </div>

                {item.tldr && (
                  <div className="search-tldr-box">
                    <strong>TL;DR:</strong> {item.tldr}
                  </div>
                )}

                {item.abstract && (
                  <p className="search-abstract-preview">
                    {item.abstract.length > 340 ? `${item.abstract.slice(0, 340)}…` : item.abstract}
                  </p>
                )}

                <div className="search-result-actions">
                  {importTargetUrl && (
                    <button
                      type="button"
                      className="btn-primary"
                      style={{ width: "auto", padding: "6px 12px", fontSize: "0.75rem" }}
                      disabled={isProcessing || isImporting || isImported || papersCount >= maxPapers}
                      onClick={() => handleImportToSession(item, key)}
                    >
                      {isImporting
                        ? "Importing to Session..."
                        : isImported
                        ? "✓ Imported to Session"
                        : papersCount >= maxPapers
                        ? `Bucket Full (${maxPapers})`
                        : "+ Import PDF to Session"}
                    </button>
                  )}

                  <button
                    type="button"
                    className="btn-secondary"
                    disabled={isSaving || isSaved}
                    onClick={() => handleSaveToLibrary(item, key)}
                  >
                    {isSaving ? "Saving..." : isSaved ? "✓ Saved to Library" : "Save to Library"}
                  </button>

                  {directPdfUrl && (
                    <a
                      href={directPdfUrl}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="btn-secondary"
                      style={{ textDecoration: "none", fontSize: "0.75rem", padding: "6px 11px" }}
                      title="Open PDF or publisher full text in a new browser tab"
                    >
                      Open PDF ↗
                    </a>
                  )}

                  {cleanDoi && (
                    <a
                      href={doiHref}
                      target="_blank"
                      rel="noopener noreferrer"
                      style={{
                        fontSize: "0.72rem",
                        color: "var(--primary)",
                        fontFamily: "var(--font-mono)",
                        fontWeight: 600,
                        textDecoration: "underline",
                        textUnderlineOffset: "2px",
                      }}
                      title={`Open https://doi.org/${cleanDoi} in a new tab`}
                    >
                      DOI: {cleanDoi} ↗
                    </a>
                  )}
                </div>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
