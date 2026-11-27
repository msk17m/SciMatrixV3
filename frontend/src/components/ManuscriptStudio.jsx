import React, { useEffect, useMemo, useRef, useState } from "react";
import { ApiError, apiRequest, downloadManuscriptExport } from "../api";
import FormattedManuscriptPreview from "./FormattedManuscriptPreview";
import PaperOrchestraPanel from "./PaperOrchestraPanel";

const CITATION_STYLES = [
  { id: "apa", label: "APA 7th" },
  { id: "ieee", label: "IEEE [1]" },
  { id: "vancouver", label: "Vancouver" },
  { id: "nature", label: "Nature" },
  { id: "harvard", label: "Harvard" },
  { id: "mla", label: "MLA 9th" },
  { id: "latex", label: "LaTeX (\\cite{})" },
];

const CLAIM_FIELD_LABELS = [
  { key: "research_question", label: "RQ" },
  { key: "core_method_or_approach", label: "Method" },
  { key: "key_results_or_findings", label: "Results" },
  { key: "main_claimed_contribution", label: "Contribution" },
  { key: "stated_limitations", label: "Limitations" },
];

function parseJsonSafe(val, fallback) {
  if (val === null || val === undefined) return fallback;
  if (typeof val === "string") {
    try {
      return JSON.parse(val);
    } catch {
      return fallback;
    }
  }
  return val;
}

function buildFallbackCiteKey(paper, idx) {
  const authors = parseJsonSafe(paper?.authors ?? paper?.authors_json, []);
  const firstAuthor = Array.isArray(authors) && authors.length > 0 ? String(authors[0]) : "paper";
  const lastName = firstAuthor
    .trim()
    .split(/\s+/)
    .slice(-1)[0]
    .toLowerCase()
    .replace(/[^a-z0-9]/g, "") || "ref";
  const year = paper?.publication_year || paper?.year || "nd";
  const words = String(paper?.paper_title || paper?.title || `work${idx + 1}`)
    .toLowerCase()
    .replace(/[^a-z0-9\s]/g, " ")
    .split(/\s+/)
    .filter((w) => w.length > 3 && !["with", "from", "that", "this", "using", "study"].includes(w));
  const slug = words[0] || `p${idx + 1}`;
  return `${lastName}${year}${slug}`;
}

function formatAuthorsShort(authors) {
  if (!Array.isArray(authors) || authors.length === 0) return "Unknown Author";
  if (authors.length === 1) return authors[0];
  if (authors.length === 2) return `${authors[0]} & ${authors[1]}`;
  return `${authors[0]} et al.`;
}

function formatAuthorsList(authors, style) {
  if (!Array.isArray(authors) || authors.length === 0) return "Unknown Author";
  if (style === "ieee" || style === "vancouver" || style === "nature") {
    if (authors.length <= 6) return authors.join(", ");
    return `${authors.slice(0, 3).join(", ")}, et al.`;
  }
  if (authors.length === 1) return authors[0];
  if (authors.length <= 4) {
    return `${authors.slice(0, -1).join(", ")}, & ${authors[authors.length - 1]}`;
  }
  return `${authors[0]} et al.`;
}

function formatBibliographyEntry(ref, idx, style) {
  const authorsStr = formatAuthorsList(ref.authors, style);
  const year = ref.year || "n.d.";
  const title = ref.title || "Untitled Manuscript";
  const venue = ref.venue ? ` ${ref.venue}.` : "";
  const doi = ref.doi ? ` https://doi.org/${ref.doi.replace(/^https?:\/\/doi\.org\//i, "")}` : "";

  if (style === "ieee") {
    return `[${idx + 1}] ${authorsStr}, "${title},"${venue ? ` ${ref.venue},` : ""} ${year}.${ref.doi ? ` doi: ${ref.doi}` : ""}`;
  }
  if (style === "vancouver" || style === "nature") {
    return `${idx + 1}. ${authorsStr}. ${title}.${venue} ${year}.${doi}`;
  }
  if (style === "harvard") {
    return `${authorsStr} (${year}) '${title}',${venue}${doi}`;
  }
  if (style === "mla") {
    return `${authorsStr}. "${title}."${venue} ${year}.${doi}`;
  }
  if (style === "latex") {
    return `\\bibitem{${ref.cite_key}} ${authorsStr}. "${title}."${venue} (${year}).${doi}`;
  }
  // APA 7th default
  return `${authorsStr} (${year}). ${title}.${venue}${doi}`;
}

export default function ManuscriptStudio({
  user,
  sessionId,
  projectId = null,
  topic = "",
  results = null,
  autoOpenOrchestraKey = 0,
  onUserUpdated,
  onOpenBilling,
}) {
  const [manuscripts, setManuscripts] = useState([]);
  const [activeId, setActiveId] = useState("");
  const [title, setTitle] = useState("");
  const [citationStyle, setCitationStyle] = useState("apa");
  const [content, setContent] = useState("");
  const [auditReport, setAuditReport] = useState(null);

  const [libraryPapers, setLibraryPapers] = useState([]);
  const [loadingInit, setLoadingInit] = useState(true);
  const [saveState, setSaveState] = useState("saved"); // "saved" | "saving" | "dirty"
  const [error, setError] = useState("");
  const [infoMsg, setInfoMsg] = useState("");

  // Smart @ / /cite floating palette
  const [paletteTrigger, setPaletteTrigger] = useState(null); // { startIdx, endIdx, query } | null
  const [paletteIdx, setPaletteIdx] = useState(0);
  const textareaRef = useRef(null);
  const dirtyRef = useRef(false);
  const createdInitialRef = useRef(false);

  // Split Pane Sub-Tab
  const [rightTab, setRightTab] = useState("bibliography"); // "bibliography" | "claims" | "audit"

  // 2-Stage "Find Supporting Paper"
  const [sentenceQuery, setSentenceQuery] = useState("");
  const [recommending, setRecommending] = useState(false);
  const [recommendations, setRecommendations] = useState([]);
  const [fallbackSearchResults, setFallbackSearchResults] = useState([]);
  const [searchingExternal, setSearchingExternal] = useState(false);

  // AI Grounded Section Draft & Orchestra 6-Agent Workbench + Document View Mode
  const [showDraftBox, setShowDraftBox] = useState(false);
  const [showOrchestra, setShowOrchestra] = useState(() => Boolean(autoOpenOrchestraKey));
  const [showSupportFinder, setShowSupportFinder] = useState(false);
  const [editorView, setEditorView] = useState("preview"); // "preview" | "markdown"
  const [citedVisualFigures, setCitedVisualFigures] = useState([]);
  const [serverBibEntries, setServerBibEntries] = useState([]);
  const [draftSectionTitle, setDraftSectionTitle] = useState("Related Work");
  const [draftInstructions, setDraftInstructions] = useState("");
  const [drafting, setDrafting] = useState(false);

  useEffect(() => {
    if (autoOpenOrchestraKey > 0) {
      setShowOrchestra(true);
    }
  }, [autoOpenOrchestraKey]);

  // Reviewer #2 Audit & Export
  const [auditing, setAuditing] = useState(false);
  const [exportingFmt, setExportingFmt] = useState("");

  const loadStudioContext = async () => {
    setLoadingInit(true);
    setError("");
    try {
      const [msData, libData] = await Promise.all([
        apiRequest("/api/manuscripts"),
        apiRequest("/api/library?limit=1000").catch(() => ({ items: [] })),
      ]);

      const msList = Array.isArray(msData?.manuscripts)
        ? msData.manuscripts
        : Array.isArray(msData)
        ? msData
        : [];
      const libList = Array.isArray(libData?.items)
        ? libData.items
        : Array.isArray(libData?.papers)
        ? libData.papers
        : Array.isArray(libData)
        ? libData
        : [];

      setLibraryPapers(libList);

      if (msList.length > 0) {
        setManuscripts(msList);
        const preferred =
          msList.find((m) => sessionId && m.session_id === sessionId) ||
          msList.find((m) => projectId && m.project_id === projectId) ||
          msList[0];
        selectManuscriptIntoEditor(preferred);
      } else if (!createdInitialRef.current) {
        createdInitialRef.current = true;
        try {
          const created = await apiRequest("/api/manuscripts", {
            method: "POST",
            body: JSON.stringify({
              title: topic ? `Manuscript: ${topic.slice(0, 120)}` : "Untitled Literature Manuscript",
              session_id: sessionId || null,
              project_id: projectId || null,
              citation_style: "apa",
              content_markdown: "",
            }),
          });
          const msObj = created?.manuscript || created;
          if (msObj?.id) {
            setManuscripts([msObj]);
            selectManuscriptIntoEditor(msObj);
          }
        } catch {
          // Leave empty state with "+ New Manuscript" button if auto-create fails
        }
      }
    } catch (err) {
      setError(err.message || "Failed to load Manuscript Studio.");
    } finally {
      setLoadingInit(false);
    }
  };

  useEffect(() => {
    loadStudioContext();
  }, [sessionId]);

  const selectManuscriptIntoEditor = (ms) => {
    if (!ms) return;
    setActiveId(ms.id);
    setTitle(ms.title || "");
    setCitationStyle(ms.citation_style || "apa");
    setContent(ms.content_markdown || "");
    setAuditReport(parseJsonSafe(ms.last_audit ?? ms.last_audit_json, null));
    setCitedVisualFigures(Array.isArray(ms.cited_visual_figures) ? ms.cited_visual_figures : []);
    setServerBibEntries(
      Array.isArray(ms.bibliography_preview?.bibliography_entries)
        ? ms.bibliography_preview.bibliography_entries
        : []
    );
    if ((ms.content_markdown || "").trim() && (!ms.cited_visual_figures || !ms.bibliography_preview)) {
      apiRequest(`/api/manuscripts/${encodeURIComponent(ms.id)}`)
        .then((fullMs) => {
          if (Array.isArray(fullMs?.cited_visual_figures)) {
            setCitedVisualFigures(fullMs.cited_visual_figures);
          }
          if (Array.isArray(fullMs?.bibliography_preview?.bibliography_entries)) {
            setServerBibEntries(fullMs.bibliography_preview.bibliography_entries);
          }
        })
        .catch(() => {});
    }
    dirtyRef.current = false;
    setSaveState("saved");
  };

  // Merge active session matrices, server bibliography preview, + persistent reference library into unified citations
  const unifiedReferences = useMemo(() => {
    const mapByKey = new Map();
    const seenTitles = new Set();

    (libraryPapers || []).forEach((lp, idx) => {
      const authors = parseJsonSafe(lp.authors ?? lp.authors_json, []);
      const matrix = parseJsonSafe(lp.matrix ?? lp.matrix_json, null);
      const citeKey = lp.cite_key || buildFallbackCiteKey(lp, idx);
      const normTitle = String(lp.title || "").toLowerCase().trim();
      if (normTitle) seenTitles.add(normTitle);
      mapByKey.set(citeKey, {
        id: lp.id,
        cite_key: citeKey,
        title: lp.title || "Untitled Work",
        authors: Array.isArray(authors) ? authors : [],
        year: lp.publication_year || "n.d.",
        venue: lp.venue || "",
        doi: lp.doi || "",
        tier: lp.tier || "tier3_metadata",
        project_id: lp.project_id || null,
        source_session_id: lp.source_session_id || null,
        matrix,
      });
    });

    (serverBibEntries || []).forEach((be) => {
      const ck = be?.cite_key;
      if (!ck) return;
      const existing = mapByKey.get(ck);
      const beAuthors = Array.isArray(be.authors) ? be.authors : [];
      if (existing) {
        if ((!existing.authors || existing.authors.length === 0) && beAuthors.length > 0) {
          existing.authors = beAuthors;
        }
        if ((!existing.year || existing.year === "n.d.") && be.publication_year) {
          existing.year = be.publication_year;
        }
        if (!existing.venue && be.venue) existing.venue = be.venue;
        if (!existing.doi && be.doi) existing.doi = be.doi;
      } else {
        const normTitle = String(be.title || "").toLowerCase().trim();
        if (normTitle) seenTitles.add(normTitle);
        mapByKey.set(ck, {
          id: `bib_${ck}`,
          cite_key: ck,
          title: be.title || `Reference [@${ck}]`,
          authors: beAuthors,
          year: be.publication_year || "n.d.",
          venue: be.venue || "",
          doi: be.doi || "",
          tier: "tier3_metadata",
          matrix: null,
        });
      }
    });

    (results?.matrices || []).forEach((m, idx) => {
      const normTitle = String(m?.paper_title || "").toLowerCase().trim();
      if (normTitle && seenTitles.has(normTitle)) {
        // Enrich existing library entry with live matrix claims if missing
        for (const ref of mapByKey.values()) {
          if (String(ref.title).toLowerCase().trim() === normTitle && !ref.matrix) {
            ref.matrix = m;
          }
        }
        return;
      }
      let citeKey = buildFallbackCiteKey(m, idx);
      while (mapByKey.has(citeKey)) {
        citeKey = `${citeKey}_${idx + 1}`;
      }
      if (normTitle) seenTitles.add(normTitle);
      mapByKey.set(citeKey, {
        id: `matrix_${idx}`,
        cite_key: citeKey,
        title: m.paper_title || `Session Paper ${idx + 1}`,
        authors: Array.isArray(m.authors) ? m.authors : [],
        year: m.publication_year || "n.d.",
        venue: m.venue || "",
        doi: m.doi || "",
        tier: "tier1_matrix",
        matrix: m,
      });
    });

    return Array.from(mapByKey.values());
  }, [libraryPapers, serverBibEntries, results]);

  const refByCiteKey = useMemo(() => {
    const map = new Map();
    unifiedReferences.forEach((r) => {
      if (r?.cite_key) {
        map.set(r.cite_key, r);
        map.set(String(r.cite_key).toLowerCase(), r);
      }
    });
    return map;
  }, [unifiedReferences]);

  // Extract cited keys in exact order of appearance (including multi-cite groups [@k1; @k2])
  const citedRefsOrdered = useMemo(() => {
    const seen = new Set();
    const ordered = [];
    const regex = /\[([^\[\]]*@[A-Za-z0-9_:\-\.]+[^\[\]]*)\]|\\cite[pt]?\{([^{}]+)\}/g;
    const atKeyRe = /@([A-Za-z0-9_:\-\.]+)/g;
    let match;
    while ((match = regex.exec(content || "")) !== null) {
      let keys = [];
      if (match[1]) {
        keys = Array.from(match[1].matchAll(atKeyRe)).map((m) =>
          m[1].replace(/[.,;:]+$/, "")
        );
      } else if (match[2]) {
        keys = match[2]
          .split(/[,\s]+/)
          .map((k) => k.trim().replace(/[.,;:]+$/, ""))
          .filter(Boolean);
      }
      keys.forEach((k) => {
        const lk = k.toLowerCase();
        if (!lk || seen.has(lk)) return;
        seen.add(lk);
        const found = refByCiteKey.get(k) || refByCiteKey.get(lk);
        if (found) {
          ordered.push(found);
        } else {
          ordered.push({
            id: k,
            cite_key: k,
            title: `Reference [@${k}]`,
            authors: [],
            year: "n.d.",
            venue: "",
            doi: "",
          });
        }
      });
    }
    return ordered;
  }, [content, refByCiteKey]);

  const activeManuscript = useMemo(
    () => manuscripts.find((m) => m.id === activeId) || null,
    [manuscripts, activeId]
  );

  const tierCounts = useMemo(() => {
    let tier1 = 0;
    let tier2 = 0;
    let tier3 = 0;
    unifiedReferences.forEach((r) => {
      if (r.tier === "tier1_matrix") tier1 += 1;
      else if (r.tier === "tier2_fulltext") tier2 += 1;
      else tier3 += 1;
    });
    return { tier1, tier2, tier3 };
  }, [unifiedReferences]);

  const scopedTierCounts = useMemo(() => {
    const effProjId = projectId || activeManuscript?.project_id || null;
    const effSessId = sessionId || activeManuscript?.session_id || null;
    if (!effProjId && !effSessId) return tierCounts;
    const matching = unifiedReferences.filter((r) => {
      if (effProjId) return r.project_id === effProjId;
      return r.source_session_id === effSessId || String(r.id || "").startsWith("matrix_");
    });
    if (matching.length === 0) return tierCounts;
    let tier1 = 0;
    let tier2 = 0;
    let tier3 = 0;
    matching.forEach((r) => {
      if (r.tier === "tier1_matrix") tier1 += 1;
      else if (r.tier === "tier2_fulltext") tier2 += 1;
      else tier3 += 1;
    });
    return { tier1, tier2, tier3 };
  }, [unifiedReferences, projectId, sessionId, activeManuscript, tierCounts]);

  const wordCount = useMemo(() => {
    const trimmed = (content || "").trim();
    return trimmed ? trimmed.split(/\s+/).length : 0;
  }, [content]);

  // Debounced Autosave
  const persistManuscript = async (overridePayload = null) => {
    if (!activeId) return null;
    setSaveState("saving");
    try {
      const payload = overridePayload || {
        title: title.trim() || "Untitled Manuscript",
        citation_style: citationStyle,
        content_markdown: content,
      };
      const res = await apiRequest(`/api/manuscripts/${encodeURIComponent(activeId)}`, {
        method: "PATCH",
        body: JSON.stringify(payload),
      });
      const updated = res?.manuscript || res;
      if (updated?.id) {
        setManuscripts((prev) => prev.map((m) => (m.id === updated.id ? updated : m)));
        if (Array.isArray(updated.cited_visual_figures)) {
          setCitedVisualFigures(updated.cited_visual_figures);
        }
        if (Array.isArray(updated.bibliography_preview?.bibliography_entries)) {
          setServerBibEntries(updated.bibliography_preview.bibliography_entries);
        }
      }
      dirtyRef.current = false;
      setSaveState("saved");
      return updated;
    } catch (err) {
      setSaveState("dirty");
      setError(err.message || "Autosave failed.");
      return null;
    }
  };

  useEffect(() => {
    if (!activeId || !dirtyRef.current) return undefined;
    const timer = setTimeout(() => {
      persistManuscript();
    }, 1100);
    return () => clearTimeout(timer);
  }, [activeId, title, citationStyle, content]);

  const handleCreateNewManuscript = async () => {
    setError("");
    setInfoMsg("");
    try {
      const res = await apiRequest("/api/manuscripts", {
        method: "POST",
        body: JSON.stringify({
          title: topic ? `Draft (${new Date().toLocaleDateString()}): ${topic.slice(0, 80)}` : "New Manuscript Draft",
          session_id: sessionId || null,
          project_id: projectId || null,
          citation_style: citationStyle || "apa",
          content_markdown: "",
        }),
      });
      const ms = res?.manuscript || res;
      if (ms?.id) {
        setManuscripts((prev) => [ms, ...prev]);
        selectManuscriptIntoEditor(ms);
        setInfoMsg("Created new manuscript draft.");
      }
    } catch (err) {
      setError(err.message || "Could not create manuscript.");
    }
  };

  // Detect @ or /cite trigger around cursor
  const checkCiteTrigger = (textVal, cursorPos) => {
    const before = textVal.slice(0, cursorPos);
    const atMatch = before.match(/(?:^|[\s(])@([a-zA-Z0-9_.\- ]{0,35})$/);
    if (atMatch && !atMatch[1].includes("\n")) {
      const fullQuery = atMatch[1];
      const startIdx = before.lastIndexOf("@");
      setPaletteTrigger({ startIdx, endIdx: cursorPos, query: fullQuery.trim() });
      setPaletteIdx(0);
      return;
    }
    const slashMatch = before.match(/(?:^|\s)\/cite(?:\s+([a-zA-Z0-9_.\- ]{0,35}))?$/i);
    if (slashMatch) {
      const startIdx = before.toLowerCase().lastIndexOf("/cite");
      setPaletteTrigger({ startIdx, endIdx: cursorPos, query: (slashMatch[1] || "").trim() });
      setPaletteIdx(0);
      return;
    }
    setPaletteTrigger(null);
  };

  const filteredPaletteRefs = useMemo(() => {
    if (!paletteTrigger) return [];
    const q = paletteTrigger.query.toLowerCase();
    if (!q) return unifiedReferences.slice(0, 8);
    return unifiedReferences
      .filter((ref) => {
        const claimsText = ref.matrix
          ? [
              ref.matrix.research_question?.value,
              ref.matrix.core_method_or_approach?.value,
              ref.matrix.key_results_or_findings?.value,
              ref.matrix.main_claimed_contribution?.value,
              ref.matrix.relation_to_topic,
            ]
              .filter(Boolean)
              .join(" ")
          : "";
        const hay = `${ref.cite_key} ${ref.title} ${ref.authors.join(" ")} ${ref.year} ${claimsText}`.toLowerCase();
        return hay.includes(q);
      })
      .slice(0, 8);
  }, [paletteTrigger, unifiedReferences]);

  const insertTextAtCursor = (snippet, replaceRange = null) => {
    const ta = textareaRef.current;
    const cur = content || "";
    const start = replaceRange ? replaceRange.startIdx : ta?.selectionStart ?? cur.length;
    const end = replaceRange ? replaceRange.endIdx : ta?.selectionEnd ?? cur.length;
    const nextVal = `${cur.slice(0, start)}${snippet}${cur.slice(end)}`;
    dirtyRef.current = true;
    setSaveState("dirty");
    setContent(nextVal);
    setPaletteTrigger(null);

    setTimeout(() => {
      if (ta) {
        ta.focus();
        const pos = start + snippet.length;
        ta.setSelectionRange(pos, pos);
      }
    }, 0);
  };

  const handleSelectPaletteItem = (ref) => {
    const token = `[@${ref.cite_key}] `;
    insertTextAtCursor(token, paletteTrigger);
  };

  const handleEditorKeyDown = (e) => {
    if (!paletteTrigger || filteredPaletteRefs.length === 0) return;
    if (e.key === "ArrowDown") {
      e.preventDefault();
      setPaletteIdx((i) => (i + 1) % filteredPaletteRefs.length);
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      setPaletteIdx((i) => (i - 1 + filteredPaletteRefs.length) % filteredPaletteRefs.length);
    } else if (e.key === "Enter" || e.key === "Tab") {
      e.preventDefault();
      handleSelectPaletteItem(filteredPaletteRefs[paletteIdx] || filteredPaletteRefs[0]);
    } else if (e.key === "Escape") {
      setPaletteTrigger(null);
    }
  };

  const handleCaptureSelection = () => {
    const ta = textareaRef.current;
    if (!ta) return;
    const start = ta.selectionStart;
    const end = ta.selectionEnd;
    if (end > start) {
      const selected = content.slice(start, end).trim();
      if (selected.length >= 6 && selected.length <= 600) {
        setSentenceQuery(selected);
        setShowSupportFinder(true);
      }
    }
    checkCiteTrigger(content, end);
  };

  const handleFindSupportingPaper = async () => {
    const targetSentence = sentenceQuery.trim();
    if (!targetSentence || !activeId || recommending) return;
    setError("");
    setInfoMsg("");
    setRecommending(true);
    setFallbackSearchResults([]);
    try {
      if (dirtyRef.current) await persistManuscript();
      const res = await apiRequest(
        `/api/manuscripts/${encodeURIComponent(activeId)}/recommend-citation`,
        {
          method: "POST",
          body: JSON.stringify({ sentence: targetSentence, top_k: 3 }),
        }
      );
      const recs = Array.isArray(res?.recommendations) ? res.recommendations : [];
      setRecommendations(recs);
      const nextStudio = res?.studio_credits_remaining ?? res?.studio_credits;
      if (nextStudio !== undefined && user && onUserUpdated) {
        onUserUpdated({ ...user, studio_credits: nextStudio });
      }
      if (recs.length === 0) {
        setInfoMsg("No strong match found in your local library. Try searching 250M+ external papers below.");
      }
    } catch (err) {
      if (err instanceof ApiError && err.status === 402 && onOpenBilling) onOpenBilling();
      setError(err.message || "Citation recommendation failed.");
    } finally {
      setRecommending(false);
    }
  };

  const handleExternalFallbackSearch = async () => {
    const q = sentenceQuery.trim();
    if (!q || searchingExternal) return;
    setError("");
    setSearchingExternal(true);
    try {
      const res = await apiRequest("/api/search/papers", {
        method: "POST",
        body: JSON.stringify({ query: q, limit: 5, open_access_only: false }),
      });
      setFallbackSearchResults(res?.results || res?.papers || []);
    } catch (err) {
      if (err instanceof ApiError && err.status === 402 && onOpenBilling) onOpenBilling();
      setError(err.message || "External paper search failed.");
    } finally {
      setSearchingExternal(false);
    }
  };

  const handleSaveExternalAndCite = async (item) => {
    try {
      const authorsList = Array.isArray(item.authors)
        ? item.authors.map((a) => (typeof a === "string" ? a : a?.name || "")).filter(Boolean)
        : [];
      const saved = await apiRequest("/api/library", {
        method: "POST",
        body: JSON.stringify({
          project_id: projectId || null,
          tier: "tier3_metadata",
          title: item.title,
          authors: authorsList,
          publication_year: item.publication_year || item.year || null,
          venue: item.venue || null,
          doi: item.doi || null,
          pdf_url: item.pdf_url || item.url || null,
          abstract: item.abstract || null,
          tldr: item.tldr || null,
        }),
      });
      const paperObj = saved?.paper || saved;
      if (paperObj?.cite_key) {
        setLibraryPapers((prev) => [paperObj, ...prev]);
        insertTextAtCursor(` [@${paperObj.cite_key}]`);
        setInfoMsg(`Saved & inserted [@${paperObj.cite_key}].`);
      }
    } catch (err) {
      setError(err.message || "Failed to save external paper.");
    }
  };

  const handleDraftSection = async (e) => {
    e.preventDefault();
    if (!activeId || drafting) return;
    setError("");
    setInfoMsg("");
    setDrafting(true);
    try {
      if (dirtyRef.current) await persistManuscript();
      const res = await apiRequest(
        `/api/manuscripts/${encodeURIComponent(activeId)}/draft-section`,
        {
          method: "POST",
          body: JSON.stringify({
            section_title: draftSectionTitle.trim() || "Related Work",
            topic: (topic || title || "").trim() || undefined,
            instructions: draftInstructions.trim(),
            append_to_manuscript: false,
          }),
        }
      );
      const draftMd = res?.draft_markdown || res?.markdown || "";
      if (draftMd) {
        const heading = `## ${res?.section_title || draftSectionTitle.trim()}\n\n`;
        insertTextAtCursor(`\n\n${heading}${draftMd}\n`);
        setShowDraftBox(false);
        setInfoMsg(`Inserted AI grounded "${res?.section_title || draftSectionTitle}" section with verified [@cite_key] tokens.`);
      }
      const nextStudio = res?.studio_credits_remaining ?? res?.studio_credits;
      if (nextStudio !== undefined && user && onUserUpdated) {
        onUserUpdated({ ...user, studio_credits: nextStudio });
      }
    } catch (err) {
      if (err instanceof ApiError && err.status === 402 && onOpenBilling) onOpenBilling();
      setError(err.message || "AI section drafting failed.");
    } finally {
      setDrafting(false);
    }
  };

  const handleRunAudit = async () => {
    if (!activeId || auditing) return;
    if (!content.trim()) {
      setError("Write or draft some text with [@cite_key] citations before running Reviewer #2 Audit.");
      return;
    }
    setError("");
    setInfoMsg("");
    setAuditing(true);
    try {
      await persistManuscript();
      const res = await apiRequest(
        `/api/manuscripts/${encodeURIComponent(activeId)}/audit-citations`,
        {
          method: "POST",
          body: JSON.stringify({ content_markdown: content }),
        }
      );
      const auditObj = res?.audit || res;
      setAuditReport(auditObj);
      setRightTab("audit");
      const nextAudit = res?.audit_credits_remaining ?? res?.audit_credits;
      if (nextAudit !== undefined && user && onUserUpdated) {
        onUserUpdated({ ...user, audit_credits: nextAudit });
      }
    } catch (err) {
      if (err instanceof ApiError && err.status === 402 && onOpenBilling) onOpenBilling();
      setError(err.message || "Citation integrity audit failed.");
    } finally {
      setAuditing(false);
    }
  };

  const handleManuscriptExport = async (fmt) => {
    if (!activeId || exportingFmt) return;
    setError("");
    setExportingFmt(fmt);
    try {
      if (dirtyRef.current) await persistManuscript();
      await downloadManuscriptExport(activeId, fmt);
    } catch (err) {
      setError(err.message || `Export (.${fmt}) failed.`);
    } finally {
      setExportingFmt("");
    }
  };

  const renderVerdictBadge = (status) => {
    if (status === "verified") {
      return <span className="audit-badge verified">🟢 Verified</span>;
    }
    if (status === "nuance_warning") {
      return <span className="audit-badge nuance">🟡 Scope/Nuance Warning</span>;
    }
    if (status === "contradiction_alert") {
      return <span className="audit-badge contradiction">🔴 Contradiction Alert</span>;
    }
    return <span className="audit-badge nuance">⚠ Missing Reference</span>;
  };

  if (loadingInit) {
    return (
      <div className="info-card" style={{ textAlign: "center", padding: "32px", color: "var(--text-muted)" }}>
        Loading Manuscript &amp; Citations Studio...
      </div>
    );
  }

  return (
    <div className="manuscript-studio-wrap">
      {/* Studio Top Bar */}
      <div className="studio-toolbar-card">
        <div className="studio-toolbar-left">
          <select
            className="input-field"
            style={{ width: "auto", minWidth: "210px" }}
            value={activeId}
            onChange={(e) => {
              const found = manuscripts.find((m) => m.id === e.target.value);
              if (found) selectManuscriptIntoEditor(found);
            }}
            aria-label="Select Manuscript Draft"
          >
            {manuscripts.length === 0 && <option value="">No drafts yet</option>}
            {manuscripts.map((m) => (
              <option key={m.id} value={m.id}>
                {m.title || "Untitled Manuscript"}
              </option>
            ))}
          </select>

          <button type="button" className="btn-secondary" onClick={handleCreateNewManuscript}>
            + New Manuscript
          </button>

          <select
            className="input-field"
            style={{ width: "auto" }}
            value={citationStyle}
            onChange={(e) => {
              const nextStyle = e.target.value;
              setCitationStyle(nextStyle);
              dirtyRef.current = true;
              persistManuscript({
                title: title.trim() || "Untitled Manuscript",
                citation_style: nextStyle,
                content_markdown: content,
              });
            }}
            aria-label="Citation Style"
          >
            {CITATION_STYLES.map((s) => (
              <option key={s.id} value={s.id}>
                Style: {s.label}
              </option>
            ))}
          </select>

          <button
            type="button"
            className="btn-primary"
            style={{ width: "auto", padding: "7px 13px", fontSize: "0.76rem" }}
            disabled={!activeId || Boolean(exportingFmt)}
            onClick={() => handleManuscriptExport("docx")}
            title="Download formatted Academic Word Document with headings, tables, figures & references"
          >
            {exportingFmt === "docx" ? "Building Word..." : "⬇ Word (.docx)"}
          </button>

          <span className="pill-badge" style={{ fontFamily: "var(--font-mono)", fontSize: "0.7rem" }}>
            {saveState === "saving" ? "Saving..." : saveState === "dirty" ? "Unsaved edits" : "✓ Autosaved"}
          </span>
        </div>

        <div className="studio-toolbar-right">
          <span className="pill-badge emerald" style={{ fontSize: "0.7rem" }}>
            🔒 Zone 2 Private Draft
          </span>
          <button
            type="button"
            className="pill-badge chai interactive"
            onClick={() => onOpenBilling && onOpenBilling()}
          >
            Studio: <strong>{user?.studio_credits ?? 0}</strong> · Audits: <strong>{user?.audit_credits ?? 0}</strong>
          </button>
        </div>
      </div>

      {error && <div className="alert-banner error" role="alert" aria-live="assertive">{error}</div>}
      {infoMsg && <div className="alert-banner success" role="status" aria-live="polite">{infoMsg}</div>}

      {/* Main Split-Screen Workspace */}
      <div className="manuscript-split-layout">
        {/* LEFT PANE: Editor + Smart @cite + Find Supporting Paper + Section Draft */}
        <div className="studio-editor-pane">
          <div className="studio-title-row">
            <input
              type="text"
              className="input-field"
              style={{ fontFamily: "var(--font-heading)", fontWeight: 700, fontSize: "1rem" }}
              placeholder="Manuscript Title..."
              value={title}
              onChange={(e) => {
                setTitle(e.target.value);
                dirtyRef.current = true;
                setSaveState("dirty");
              }}
              disabled={!activeId}
            />
            <span className="pill-badge" style={{ whiteSpace: "nowrap" }}>
              {wordCount} words · {citedRefsOrdered.length} cited
            </span>
          </div>

          <div className="studio-action-bar">
            <button
              type="button"
              className="btn-primary"
              style={{ width: "auto", padding: "7px 14px", fontSize: "0.78rem" }}
              disabled={!activeId}
              onClick={() => setShowOrchestra((v) => !v)}
            >
              {showOrchestra ? "▾ Hide Orchestra" : "🎼 Orchestra (6-Agent Draft)"}
            </button>

            <div className="doc-view-toggle" role="group" aria-label="Manuscript View Mode">
              <button
                type="button"
                className={`tier-seg-btn ${editorView === "preview" ? "active" : ""}`}
                onClick={() => setEditorView("preview")}
              >
                📄 Document View
              </button>
              <button
                type="button"
                className={`tier-seg-btn ${editorView === "markdown" ? "active" : ""}`}
                onClick={() => setEditorView("markdown")}
              >
                ✏️ Edit Source
              </button>
            </div>

            <button
              type="button"
              className="btn-secondary"
              disabled={!activeId}
              onClick={() => {
                setEditorView("markdown");
                setTimeout(() => {
                  const ta = textareaRef.current;
                  const pos = ta?.selectionStart ?? content.length;
                  setPaletteTrigger({ startIdx: pos, endIdx: pos, query: "" });
                  setPaletteIdx(0);
                }, 0);
              }}
            >
              @ Cite ({unifiedReferences.length})
            </button>

            <button
              type="button"
              className="btn-secondary"
              disabled={!activeId}
              onClick={() => setShowSupportFinder((v) => !v)}
            >
              🔍 Find Source
            </button>

            <button
              type="button"
              className="btn-secondary"
              disabled={!activeId}
              onClick={() => setShowDraftBox((v) => !v)}
            >
              ✨ Draft Section
            </button>

            <button
              type="button"
              className="btn-secondary"
              style={{ borderColor: "#fed7aa", color: "var(--accent)" }}
              disabled={!activeId || auditing}
              onClick={handleRunAudit}
            >
              {auditing ? "Auditing..." : "🛡️ Reviewer #2 Audit"}
            </button>
          </div>

          {activeId && !content.trim() && !showOrchestra && !showDraftBox && (
            <div className="studio-empty-cta-card">
              <div>
                <strong style={{ fontSize: "0.9rem", color: "var(--text-main)" }}>
                  Ready to turn your Study Matrix into a publication draft
                </strong>
                <p style={{ fontSize: "0.78rem", color: "var(--text-muted)", marginTop: "3px" }}>
                  Orchestrate all 6 agents from your verified matrices &amp; references, or switch to Edit Source to write with <code>@</code> citations.
                </p>
              </div>
              <button
                type="button"
                className="btn-primary"
                style={{ width: "auto", padding: "8px 14px", fontSize: "0.78rem", whiteSpace: "nowrap" }}
                onClick={() => setShowOrchestra(true)}
              >
                🎼 Launch Orchestra →
              </button>
            </div>
          )}

          {showOrchestra && activeId && (
            <PaperOrchestraPanel
              user={user}
              manuscriptId={activeId}
              initialTitle={topic || title}
              projectId={projectId || activeManuscript?.project_id || null}
              sessionId={sessionId || activeManuscript?.session_id || null}
              initialState={activeManuscript?.orchestra_state || null}
              tierCounts={scopedTierCounts}
              totalLibraryTierCounts={tierCounts}
              exportingWord={exportingFmt === "docx"}
              onDownloadWord={() => handleManuscriptExport("docx")}
              onAppliedManuscript={(msObj) => {
                if (!msObj) return;
                setManuscripts((prev) => prev.map((m) => (m.id === msObj.id ? msObj : m)));
                selectManuscriptIntoEditor(msObj);
                setEditorView("preview");
                apiRequest("/api/library?limit=1000")
                  .then((libData) => {
                    const nextLib = Array.isArray(libData?.items)
                      ? libData.items
                      : Array.isArray(libData?.papers)
                      ? libData.papers
                      : Array.isArray(libData)
                      ? libData
                      : [];
                    if (nextLib.length > 0) setLibraryPapers(nextLib);
                  })
                  .catch(() => {});
                setInfoMsg(
                  `Orchestra updated "${msObj.title}" (${msObj.word_count || 0} words) — ready to view or download as Word (.docx).`
                );
              }}
              onUserUpdated={onUserUpdated}
              onOpenBilling={onOpenBilling}
              onClose={() => setShowOrchestra(false)}
            />
          )}

          {/* AI Grounded Section Draft Drawer */}
          {showDraftBox && (
            <form className="info-card form-stack" onSubmit={handleDraftSection} style={{ background: "var(--bg-subtle)" }}>
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                <strong style={{ fontSize: "0.84rem" }}>AI Grounded Section Draft (Uses Only Verified Matrix &amp; Library Claims)</strong>
                <button type="button" className="btn-remove" aria-label="Close section draft drawer" onClick={() => setShowDraftBox(false)}>✕</button>
              </div>
              <div className="input-row-grid">
                <input
                  type="text"
                  className="input-field"
                  placeholder="Section Title (e.g., Related Work, Discussion)"
                  value={draftSectionTitle}
                  onChange={(e) => setDraftSectionTitle(e.target.value)}
                />
                <input
                  type="text"
                  className="input-field"
                  placeholder="Focus instructions (optional)..."
                  value={draftInstructions}
                  onChange={(e) => setDraftInstructions(e.target.value)}
                />
              </div>
              <button
                type="submit"
                className="btn-primary"
                style={{ width: "auto", padding: "8px 16px" }}
                disabled={drafting}
              >
                {drafting ? "Drafting Grounded Prose..." : "Generate & Insert Section"}
              </button>
            </form>
          )}

          {/* Contextual 2-Stage "Find Supporting Paper" Bar (triggered on text highlight or button click) */}
          {(showSupportFinder || recommendations.length > 0) && (
            <div className="support-finder-bar">
              <input
                type="text"
                className="input-field"
                aria-label="Claim or highlighted sentence to find supporting papers"
                placeholder="Highlight any sentence below or paste a claim to Find Supporting Paper..."
                value={sentenceQuery}
                onChange={(e) => setSentenceQuery(e.target.value)}
              />
              <button
                type="button"
                className="btn-primary"
                style={{ width: "auto", padding: "9px 14px", whiteSpace: "nowrap", fontSize: "0.78rem" }}
                disabled={recommending || !sentenceQuery.trim() || !activeId}
                onClick={handleFindSupportingPaper}
              >
                {recommending ? "Matching..." : "Match Evidence"}
              </button>
              <button
                type="button"
                className="btn-remove"
                aria-label="Hide evidence matcher"
                onClick={() => setShowSupportFinder(false)}
              >
                ✕
              </button>
            </div>
          )}

          {/* Formatted Document View OR Markdown Source Editor + Smart @ Palette */}
          {editorView === "preview" && (content || "").trim() ? (
            <FormattedManuscriptPreview
              title={title}
              content={content}
              citationStyle={citationStyle}
              wordCount={wordCount}
              citedRefsOrdered={citedRefsOrdered}
              refByCiteKey={refByCiteKey}
              citedVisualFigures={citedVisualFigures}
              formatBibEntry={formatBibliographyEntry}
            />
          ) : (
            <div className="studio-textarea-wrap">
              <textarea
                ref={textareaRef}
                className="studio-textarea"
                placeholder="Start drafting your manuscript... Type @ or /cite to autocomplete from your Matrix & 500+ Library papers, or click claims in the right pane."
                value={content}
                disabled={!activeId}
                onChange={(e) => {
                  const nextVal = e.target.value;
                  setContent(nextVal);
                  dirtyRef.current = true;
                  setSaveState("dirty");
                  checkCiteTrigger(nextVal, e.target.selectionStart);
                }}
                onKeyDown={handleEditorKeyDown}
                onKeyUp={handleCaptureSelection}
                onMouseUp={handleCaptureSelection}
              />

              {paletteTrigger && (
                <div className="cite-palette-popover" role="listbox">
                  <div className="cite-palette-head">
                    <span>Smart Citation Palette (Author, Title, Year or Matrix Claim)</span>
                    <button type="button" className="btn-remove" aria-label="Close citation palette" onClick={() => setPaletteTrigger(null)}>✕</button>
                  </div>
                  {filteredPaletteRefs.length === 0 ? (
                    <div style={{ padding: "10px 12px", fontSize: "0.78rem", color: "var(--text-muted)" }}>
                      No library/matrix papers match &ldquo;{paletteTrigger.query}&rdquo;.
                    </div>
                  ) : (
                    filteredPaletteRefs.map((ref, idx) => (
                      <button
                        key={ref.cite_key}
                        type="button"
                        className={`cite-palette-item ${idx === paletteIdx ? "active" : ""}`}
                        onClick={() => handleSelectPaletteItem(ref)}
                      >
                        <div style={{ display: "flex", justifyContent: "space-between", gap: "8px", alignItems: "center" }}>
                          <strong style={{ fontSize: "0.8rem", color: "var(--text-main)", textAlign: "left" }}>
                            {ref.title}
                          </strong>
                          <span className="pill-badge" style={{ fontFamily: "var(--font-mono)", fontSize: "0.68rem", flexShrink: 0 }}>
                            @{ref.cite_key}
                          </span>
                        </div>
                        <div style={{ fontSize: "0.71rem", color: "var(--text-muted)", textAlign: "left" }}>
                          {formatAuthorsShort(ref.authors)} ({ref.year}){ref.venue ? ` · ${ref.venue}` : ""}
                        </div>
                      </button>
                    ))
                  )}
                </div>
              )}
            </div>
          )}

          {/* 2-Stage "Find Supporting Paper" Recommendations */}
          {(recommendations.length > 0 || (sentenceQuery.trim() && !recommending)) && (
            <div className="studio-recommendations-box">
              {recommendations.length > 0 && (
                <div style={{ display: "flex", flexDirection: "column", gap: "8px" }}>
                  <div className="section-label" style={{ marginBottom: 0 }}>
                    <span>Top Verified Supporting Citations (2-Stage CPU + Lock 4)</span>
                    <button type="button" className="link-btn" onClick={() => setRecommendations([])}>
                      Clear
                    </button>
                  </div>
                  {recommendations.map((rec, idx) => {
                    const matchedRef = refByCiteKey.get(rec.cite_key);
                    const stanceClass =
                      rec.stance === "supports"
                        ? "verified"
                        : rec.stance === "contradicts"
                        ? "contradiction"
                        : "nuance";
                    return (
                      <div key={idx} className="info-card" style={{ padding: "12px 14px" }}>
                        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: "8px", flexWrap: "wrap" }}>
                          <div style={{ display: "flex", gap: "6px", alignItems: "center", flexWrap: "wrap" }}>
                            <span className={`audit-badge ${stanceClass}`}>{rec.stance || "supports"}</span>
                            <span className="pill-badge" style={{ fontFamily: "var(--font-mono)" }}>
                              [@{rec.cite_key}]
                            </span>
                            <span className="pill-badge emerald" style={{ fontSize: "0.68rem" }}>
                              {rec.verified ? "✓ Lock 4 Verified" : rec.verification_status || "Page Grounded"} · p.{rec.source_page || "?"}
                            </span>
                          </div>
                          <button
                            type="button"
                            className="btn-primary"
                            style={{ width: "auto", padding: "5px 11px", fontSize: "0.74rem" }}
                            onClick={() => insertTextAtCursor(` [@${rec.cite_key}]`)}
                          >
                            Insert [@{rec.cite_key}]
                          </button>
                        </div>
                        {matchedRef && (
                          <div style={{ fontSize: "0.78rem", fontWeight: 700, marginTop: "6px", color: "var(--text-main)" }}>
                            {matchedRef.title}
                          </div>
                        )}
                        <div style={{ fontSize: "0.78rem", color: "var(--text-secondary)", marginTop: "4px" }}>
                          {rec.rationale}
                        </div>
                        {rec.verbatim_quote && (
                          <div className="verbatim-box" style={{ marginTop: "6px", padding: "8px 10px", fontSize: "0.74rem" }}>
                            &ldquo;{rec.verbatim_quote}&rdquo;
                          </div>
                        )}
                      </div>
                    );
                  })}
                </div>
              )}

              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: "8px" }}>
                <span style={{ fontSize: "0.74rem", color: "var(--text-muted)" }}>
                  Need external evidence outside your library?
                </span>
                <button
                  type="button"
                  className="btn-secondary"
                  disabled={searchingExternal || !sentenceQuery.trim()}
                  onClick={handleExternalFallbackSearch}
                >
                  {searchingExternal ? "Searching 250M+ Papers..." : "Search 250M+ Papers for This Claim"}
                </button>
              </div>

              {fallbackSearchResults.length > 0 && (
                <div style={{ display: "flex", flexDirection: "column", gap: "6px" }}>
                  {fallbackSearchResults.map((item, idx) => (
                    <div key={idx} className="info-card" style={{ padding: "10px 12px", display: "flex", justifyContent: "space-between", gap: "10px", alignItems: "center" }}>
                      <div>
                        <div style={{ fontWeight: 700, fontSize: "0.8rem" }}>{item.title}</div>
                        <div style={{ fontSize: "0.72rem", color: "var(--text-muted)" }}>
                          {item.publication_year || item.year || "n.d."} · Citations: {item.citation_count ?? item.cited_by_count ?? 0}
                        </div>
                      </div>
                      <button
                        type="button"
                        className="btn-secondary"
                        style={{ whiteSpace: "nowrap" }}
                        onClick={() => handleSaveExternalAndCite(item)}
                      >
                        + Save &amp; Cite
                      </button>
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}

          {/* Reviewer #2 Citation Integrity Audit Inline Cards */}
          {auditReport && (
            <div className="studio-audit-box">
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: "8px" }}>
                <div>
                  <strong style={{ fontFamily: "var(--font-heading)", fontSize: "0.95rem" }}>
                    Reviewer #2 Claim-Citation Integrity Audit
                  </strong>
                  <div style={{ fontSize: "0.78rem", color: "var(--text-secondary)", marginTop: "2px" }}>
                    {auditReport.summary}
                  </div>
                </div>
                <span
                  className={`pill-badge ${
                    (auditReport.overall_integrity_score ?? 0) >= 80 ? "emerald" : "chai"
                  }`}
                  style={{ fontSize: "0.82rem" }}
                >
                  Integrity Score: <strong>{auditReport.overall_integrity_score ?? 0}/100</strong>
                </span>
              </div>

              <div style={{ display: "flex", flexDirection: "column", gap: "8px", marginTop: "10px" }}>
                {(auditReport.verdicts || []).map((v, i) => (
                  <div key={i} className={`audit-verdict-card ${v.status || "nuance_warning"}`}>
                    <div style={{ display: "flex", justifyContent: "space-between", gap: "8px", alignItems: "center", flexWrap: "wrap" }}>
                      {renderVerdictBadge(v.status)}
                      <span className="pill-badge" style={{ fontFamily: "var(--font-mono)", fontSize: "0.7rem" }}>
                        [@{v.cite_key}] {v.source_page ? `· p.${v.source_page}` : ""}
                      </span>
                    </div>
                    <div style={{ fontSize: "0.8rem", fontWeight: 600, color: "var(--text-main)", marginTop: "6px" }}>
                      &ldquo;{v.sentence}&rdquo;
                    </div>
                    <div style={{ fontSize: "0.78rem", color: "var(--text-secondary)", marginTop: "4px" }}>
                      {v.explanation}
                    </div>
                    {v.conflicting_paper_title && (
                      <div style={{ fontSize: "0.75rem", color: "var(--danger)", fontWeight: 600, marginTop: "4px" }}>
                        Conflicting Paper: {v.conflicting_paper_title}
                      </div>
                    )}
                    {v.verbatim_quote && (
                      <div className="verbatim-box" style={{ marginTop: "6px", padding: "8px 10px", fontSize: "0.74rem" }}>
                        &ldquo;{v.verbatim_quote}&rdquo;
                      </div>
                    )}
                  </div>
                ))}
              </div>
            </div>
          )}
        </div>

        {/* RIGHT PANE: Live Auto-Formatted Bibliography + Matrix Claim Inserter + Exports */}
        <div className="studio-side-pane">
          <div className="tab-group" style={{ width: "100%", justifyContent: "space-between" }}>
            <button
              type="button"
              className={`tab-btn ${rightTab === "bibliography" ? "active" : ""}`}
              style={{ flex: 1, justifyContent: "center" }}
              onClick={() => setRightTab("bibliography")}
            >
              Bibliography ({citedRefsOrdered.length})
            </button>
            <button
              type="button"
              className={`tab-btn ${rightTab === "claims" ? "active" : ""}`}
              style={{ flex: 1, justifyContent: "center" }}
              onClick={() => setRightTab("claims")}
            >
              Matrix Claims
            </button>
            <button
              type="button"
              className={`tab-btn ${rightTab === "audit" ? "active" : ""}`}
              style={{ flex: 1, justifyContent: "center" }}
              onClick={() => setRightTab("audit")}
            >
              Audit ({auditReport?.verdicts?.length || 0})
            </button>
          </div>

          {rightTab === "bibliography" && (
            <div className="studio-side-scroll">
              <div style={{ fontSize: "0.75rem", color: "var(--text-muted)", marginBottom: "8px" }}>
                Auto-formatted in{" "}
                <strong>{CITATION_STYLES.find((s) => s.id === citationStyle)?.label || citationStyle}</strong>{" "}
                from <code>[@cite_key]</code> tokens in your draft:
              </div>
              {citedRefsOrdered.length === 0 ? (
                <div className="info-card" style={{ fontSize: "0.8rem", color: "var(--text-muted)" }}>
                  No citations used yet. Type <code>@</code> in the editor or insert a Matrix Claim to build your live bibliography.
                </div>
              ) : (
                <div style={{ display: "flex", flexDirection: "column", gap: "8px" }}>
                  {citedRefsOrdered.map((ref, idx) => (
                    <div key={ref.cite_key} className="info-card" style={{ padding: "11px 13px", fontSize: "0.78rem", lineHeight: 1.5 }}>
                      <div style={{ fontFamily: "var(--font-mono)", fontSize: "0.69rem", color: "var(--primary)", marginBottom: "3px" }}>
                        [@{ref.cite_key}]
                      </div>
                      {formatBibliographyEntry(ref, idx, citationStyle)}
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}

          {rightTab === "claims" && (
            <div className="studio-side-scroll">
              <div style={{ fontSize: "0.75rem", color: "var(--text-muted)", marginBottom: "8px" }}>
                Click any Lock-4-grounded Matrix Claim to insert prose + <code>[@cite_key]</code> directly at your cursor:
              </div>
              {unifiedReferences.filter((r) => r.matrix).length === 0 ? (
                <div className="info-card" style={{ fontSize: "0.8rem", color: "var(--text-muted)" }}>
                  Generate a Study Matrix or promote Tier 1 papers to browse grounded claims here.
                </div>
              ) : (
                <div style={{ display: "flex", flexDirection: "column", gap: "10px" }}>
                  {unifiedReferences
                    .filter((r) => r.matrix)
                    .map((ref) => (
                      <div key={ref.cite_key} className="info-card" style={{ padding: "12px 14px" }}>
                        <div style={{ display: "flex", justifyContent: "space-between", gap: "6px", alignItems: "flex-start" }}>
                          <strong style={{ fontSize: "0.81rem", color: "var(--text-main)" }}>{ref.title}</strong>
                          <button
                            type="button"
                            className="pill-badge interactive"
                            style={{ fontFamily: "var(--font-mono)", fontSize: "0.68rem", flexShrink: 0 }}
                            onClick={() => insertTextAtCursor(` [@${ref.cite_key}]`)}
                          >
                            + [@{ref.cite_key}]
                          </button>
                        </div>

                        <div style={{ display: "flex", flexDirection: "column", gap: "6px", marginTop: "8px" }}>
                          {CLAIM_FIELD_LABELS.map((cf) => {
                            const claimObj = ref.matrix?.[cf.key];
                            const textVal = typeof claimObj === "object" ? claimObj?.value : claimObj;
                            if (!textVal) return null;
                            return (
                              <button
                                key={cf.key}
                                type="button"
                                className="claim-inserter-btn"
                                onClick={() => insertTextAtCursor(`${textVal} [@${ref.cite_key}] `)}
                              >
                                <span style={{ fontWeight: 700, color: "var(--primary)", marginRight: "5px" }}>
                                  {cf.label}:
                                </span>
                                <span>{String(textVal).slice(0, 145)}{String(textVal).length > 145 ? "…" : ""}</span>
                              </button>
                            );
                          })}
                        </div>
                      </div>
                    ))}
                </div>
              )}
            </div>
          )}

          {rightTab === "audit" && (
            <div className="studio-side-scroll">
              {!auditReport ? (
                <div className="info-card" style={{ fontSize: "0.8rem", color: "var(--text-muted)" }}>
                  Click <strong>Reviewer #2 Citation Audit</strong> to verify every cited sentence against your source papers.
                </div>
              ) : (
                <div style={{ display: "flex", flexDirection: "column", gap: "8px" }}>
                  <div className="info-card" style={{ padding: "12px" }}>
                    <strong>Score: {auditReport.overall_integrity_score ?? 0}/100</strong>
                    <p style={{ marginTop: "4px" }}>{auditReport.summary}</p>
                  </div>
                  {(auditReport.verdicts || []).map((v, i) => (
                    <div key={i} className={`audit-verdict-card ${v.status || "nuance_warning"}`}>
                      {renderVerdictBadge(v.status)}
                      <div style={{ fontSize: "0.78rem", fontWeight: 600, marginTop: "5px" }}>{v.sentence}</div>
                      <div style={{ fontSize: "0.74rem", color: "var(--text-secondary)", marginTop: "3px" }}>{v.explanation}</div>
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}

          {/* Manuscript Export Strip */}
          <div className="studio-export-footer">
            <div style={{ fontSize: "0.72rem", fontWeight: 700, textTransform: "uppercase", color: "var(--text-muted)", marginBottom: "6px" }}>
              Export Manuscript &amp; Bibliography
            </div>
            <div style={{ display: "flex", gap: "6px", flexWrap: "wrap" }}>
              {[
                { fmt: "docx", label: ".docx" },
                { fmt: "md", label: ".md" },
                { fmt: "tex", label: ".tex" },
                { fmt: "bib", label: ".bib" },
                { fmt: "ris", label: ".ris" },
              ].map((item) => (
                <button
                  key={item.fmt}
                  type="button"
                  className="btn-secondary"
                  disabled={!activeId || Boolean(exportingFmt)}
                  onClick={() => handleManuscriptExport(item.fmt)}
                >
                  {exportingFmt === item.fmt ? "..." : item.label}
                </button>
              ))}
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
