import React, { useEffect, useState } from "react";
import { fetchAuthenticatedBlobUrl } from "../api";

function AuthFigureImage({ imageUrl, altText }) {
  const [srcUrl, setSrcUrl] = useState("");
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    let cancelled = false;
    let objectUrl = "";
    if (!imageUrl) {
      setSrcUrl("");
      return undefined;
    }
    fetchAuthenticatedBlobUrl(imageUrl)
      .then((u) => {
        if (cancelled) {
          URL.revokeObjectURL(u);
          return;
        }
        objectUrl = u;
        setSrcUrl(u);
      })
      .catch(() => {
        if (!cancelled) setFailed(true);
      });
    return () => {
      cancelled = true;
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [imageUrl]);

  if (failed || !srcUrl) return null;
  return <img src={srcUrl} alt={altText} className="doc-preview-fig-img" />;
}

function isTableRow(line) {
  const s = (line || "").trim();
  return s.startsWith("|") && s.endsWith("|") && s.split("|").length >= 3;
}

function isTableSeparator(line) {
  const s = (line || "").trim();
  if (!isTableRow(s)) return false;
  const cells = s.slice(1, -1).split("|").map((c) => c.trim());
  return cells.length > 0 && cells.every((c) => /^:?-{2,}:?$/.test(c));
}

function parseTableBlock(lines) {
  const rows = [];
  lines.forEach((raw) => {
    if (!isTableSeparator(raw)) {
      const cells = raw.trim().slice(1, -1).split("|").map((c) => c.trim());
      rows.push(cells);
    }
  });
  if (!rows.length) return { headers: [], dataRows: [] };
  const cols = Math.max(...rows.map((r) => r.length));
  const norm = rows.map((r) => [...r, ...Array(cols - r.length).fill("")]);
  return { headers: norm[0], dataRows: norm.slice(1) };
}

const FIG_STOPWORDS = new Set([
  "the", "and", "for", "with", "from", "that", "this", "into", "over", "under",
  "across", "between", "through", "using", "used", "based", "showing", "shows",
  "figure", "fig", "diagram", "schematic", "overview", "illustration", "graph",
  "plot", "chart", "table", "panel", "study", "studies", "paper", "data",
  "results", "model", "models", "method", "methods", "system", "analysis",
  "comparison", "performance", "process", "flow", "summary", "source",
  "visual", "context", "proposed",
]);

function formatInlineCiteBracket(inner, citationStyle, refByCiteKey, citeIndexByKey) {
  const keys = Array.from(inner.matchAll(/@([A-Za-z0-9_:\-\.]+)/g))
    .map((m) => m[1].replace(/[.,;:]+$/, ""))
    .filter(Boolean);
  if (!keys.length) return `[${inner}]`;

  const lookupIndex = (k) => citeIndexByKey.get(k) || citeIndexByKey.get(k.toLowerCase()) || "?";
  const lookupRef = (k) => refByCiteKey.get(k) || refByCiteKey.get(k.toLowerCase());

  if (citationStyle === "latex") {
    return `\\cite{${keys.join(", ")}}`;
  }
  if (citationStyle === "ieee") {
    return keys.map((k) => `[${lookupIndex(k)}]`).join(", ");
  }
  if (citationStyle === "vancouver") {
    return `(${keys.map((k) => lookupIndex(k)).join(",")})`;
  }
  if (citationStyle === "nature") {
    return keys.map((k) => lookupIndex(k)).join(",");
  }

  // APA / Harvard / MLA author-year
  const parts = keys.map((k) => {
    const r = lookupRef(k);
    if (!r) return k;
    const authors = Array.isArray(r.authors) ? r.authors : [];
    const yr = r.year || "n.d.";
    if (!authors.length) return `${(r.title || k).slice(0, 22)}, ${yr}`;
    const last = (a) => String(a || "").trim().split(/\s+/).slice(-1)[0];
    if (authors.length === 1) return `${last(authors[0])}, ${yr}`;
    if (authors.length === 2) return `${last(authors[0])} & ${last(authors[1])}, ${yr}`;
    return `${last(authors[0])} et al., ${yr}`;
  });
  return `(${parts.join("; ")})`;
}

function renderFormattedInline(text, citationStyle, refByCiteKey, citeIndexByKey) {
  const replacedCites = (text || "").replace(/\[([^\[\]]*@[A-Za-z0-9_:\-\.]+[^\[\]]*)\]/g, (_, inner) =>
    formatInlineCiteBracket(inner, citationStyle, refByCiteKey, citeIndexByKey)
  );
  const tokens = replacedCites.split(/(\*\*[^*]+\*\*|\*[^*]+\*|`[^`]+`)/g);
  return tokens.map((tok, i) => {
    if (!tok) return null;
    if (tok.startsWith("**") && tok.endsWith("**") && tok.length > 4) {
      return <strong key={i}>{tok.slice(2, -2)}</strong>;
    }
    if (tok.startsWith("*") && tok.endsWith("*") && tok.length > 2) {
      return <em key={i}>{tok.slice(1, -1)}</em>;
    }
    if (tok.startsWith("`") && tok.endsWith("`") && tok.length > 2) {
      return <code key={i}>{tok.slice(1, -1)}</code>;
    }
    return <React.Fragment key={i}>{tok}</React.Fragment>;
  });
}

export default function FormattedManuscriptPreview({
  title,
  content,
  citationStyle,
  wordCount,
  citedRefsOrdered = [],
  refByCiteKey,
  citedVisualFigures = [],
  formatBibEntry,
}) {
  const citeIndexByKey = new Map();
  citedRefsOrdered.forEach((r, idx) => {
    if (r?.cite_key) {
      citeIndexByKey.set(r.cite_key, idx + 1);
      citeIndexByKey.set(String(r.cite_key).toLowerCase(), idx + 1);
    }
  });

  const rawLines = (content || "").splitlines ? content.splitlines() : (content || "").split(/\r?\n/);
  const blocks = [];
  let idx = 0;
  let sectionCtx = "body";
  let skippedTopTitle = false;
  let figNum = 0;
  const usedFigIdx = new Set();
  const normDocTitle = String(title || "").trim().toLowerCase();

  while (idx < rawLines.length) {
    const line = (rawLines[idx] || "").trim();
    if (!line) {
      idx += 1;
      continue;
    }
    if (!skippedTopTitle && line.startsWith("# ")) {
      skippedTopTitle = true;
      if (line.slice(2).trim().toLowerCase() === normDocTitle) {
        idx += 1;
        continue;
      }
    }

    if (isTableRow(line)) {
      const tblLines = [];
      while (idx < rawLines.length && isTableRow((rawLines[idx] || "").trim())) {
        tblLines.push(rawLines[idx].trim());
        idx += 1;
      }
      const parsed = parseTableBlock(tblLines);
      if (parsed.headers.length > 0) {
        blocks.push({ type: "table", ...parsed });
      }
      continue;
    }

    if (line.startsWith("### ")) {
      sectionCtx = "body";
      blocks.push({ type: "h3", text: line.slice(4).trim() });
      idx += 1;
      continue;
    }
    if (line.startsWith("## ")) {
      const hTxt = line.slice(3).trim();
      sectionCtx = hTxt.toLowerCase() === "abstract" ? "abstract" : "body";
      blocks.push({ type: "h2", text: hTxt });
      idx += 1;
      continue;
    }
    if (line.startsWith("# ")) {
      sectionCtx = "body";
      blocks.push({ type: "h1", text: line.slice(2).trim() });
      idx += 1;
      continue;
    }

    const figMatch = line.match(/^(?:\*+)?\[\s*Figure\s+(?:Context|Suggestion)\s*:\s*(.+?)\s*\](?:\*+)?$/i);
    if (figMatch) {
      const cue = figMatch[1].trim();
      const cueWords = new Set(
        (cue.toLowerCase().match(/[a-z0-9]{3,}/g) || []).filter((w) => !FIG_STOPWORDS.has(w))
      );
      let bestI = -1;
      let bestCapScore = 0;
      let bestTotalScore = 0;
      if (cueWords.size > 0) {
        citedVisualFigures.forEach((fg, fi) => {
          if (usedFigIdx.has(fi)) return;
          if (fg.fallback_full_page_recommended || fg.asset?.fallback_full_page_recommended) return;
          const capHay = `${fg.caption || ""} ${fg.label || ""}`.toLowerCase();
          const fullHay = `${capHay} ${fg.paper_title || ""}`.toLowerCase();
          let capSc = 0;
          let totalSc = 0;
          cueWords.forEach((w) => {
            if (capHay.includes(w)) capSc += 1;
            if (fullHay.includes(w)) totalSc += 1;
          });
          if (capSc === 0) return;
          if (capSc >= 2 || (capSc >= 1 && totalSc >= 3)) {
            if (capSc > bestCapScore || (capSc === bestCapScore && totalSc > bestTotalScore)) {
              bestCapScore = capSc;
              bestTotalScore = totalSc;
              bestI = fi;
            }
          }
        });
      }
      const matchedFig = bestI >= 0 ? citedVisualFigures[bestI] : null;
      if (bestI >= 0) usedFigIdx.add(bestI);
      figNum += 1;
      blocks.push({ type: "figure", figNum, cue, matchedFig });
      idx += 1;
      continue;
    }

    if (line.startsWith("- ") || line.startsWith("* ")) {
      const items = [];
      while (idx < rawLines.length) {
        const cur = (rawLines[idx] || "").trim();
        if (cur.startsWith("- ") || cur.startsWith("* ")) {
          items.push(cur.slice(2).trim());
          idx += 1;
        } else {
          break;
        }
      }
      blocks.push({ type: "ul", items });
      continue;
    }

    blocks.push({ type: "p", text: line, isAbstract: sectionCtx === "abstract" });
    idx += 1;
  }

  return (
    <div className="doc-preview-paper" role="document" aria-label="Formatted Manuscript Preview">
      <header className="doc-preview-header">
        <h1>{title || "Untitled Manuscript"}</h1>
        <div className="doc-preview-meta">
          <span>Style: {String(citationStyle || "apa").toUpperCase()}</span>
          <span>·</span>
          <span>{wordCount.toLocaleString()} words</span>
          <span>·</span>
          <span>{citedRefsOrdered.length} verified references</span>
        </div>
      </header>

      <div className="doc-preview-body">
        {blocks.map((blk, i) => {
          if (blk.type === "h1" || blk.type === "h2") {
            return <h2 key={i} className="doc-preview-h2">{blk.text}</h2>;
          }
          if (blk.type === "h3") {
            return <h3 key={i} className="doc-preview-h3">{blk.text}</h3>;
          }
          if (blk.type === "table") {
            return (
              <div key={i} className="doc-preview-table-wrap">
                <table className="doc-preview-table">
                  <thead>
                    <tr>
                      {blk.headers.map((h, hi) => (
                        <th key={hi}>{renderFormattedInline(h, citationStyle, refByCiteKey, citeIndexByKey)}</th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {blk.dataRows.map((row, ri) => (
                      <tr key={ri}>
                        {row.map((cell, ci) => (
                          <td key={ci}>{renderFormattedInline(cell, citationStyle, refByCiteKey, citeIndexByKey)}</td>
                        ))}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            );
          }
          if (blk.type === "figure") {
            if (blk.matchedFig?.image_url) {
              const rawSrcCap = String(blk.matchedFig.caption || "").trim();
              const cleanSrcCap = rawSrcCap
                .replace(
                  /^(?:(?:Supplementary|Extended\s+Data)\s+)?(?:Fig(?:ure|\.)?|Scheme|Chart|Diagram|Plate|Graphical\s+Abstract)\s*[S]?\d+[A-Za-z]?\s*[:.\-–—]?\s*/i,
                  ""
                )
                .trim();
              const displayCaption =
                cleanSrcCap && !cleanSrcCap.toLowerCase().startsWith("extracted visual diagram/plot region")
                  ? cleanSrcCap
                  : blk.cue;
              return (
                <figure key={i} className="doc-preview-figure-card">
                  <AuthFigureImage imageUrl={blk.matchedFig.image_url} altText={displayCaption} />
                  <figcaption>
                    <strong>Figure {blk.figNum}:</strong> {displayCaption}
                    <span className="doc-preview-fig-src">
                      {" "}— Source: {blk.matchedFig.paper_title} (p.{blk.matchedFig.page})
                    </span>
                  </figcaption>
                </figure>
              );
            }
            return (
              <figure key={i} className="doc-preview-figure-card conceptual">
                <figcaption>
                  <strong>Proposed Conceptual Figure {blk.figNum}:</strong> {blk.cue}
                  <span className="doc-preview-fig-src">
                    {" "}— Suggested diagram specification (no matching source graphic in uploaded PDFs)
                  </span>
                </figcaption>
              </figure>
            );
          }
          if (blk.type === "ul") {
            return (
              <ul key={i} className="doc-preview-list">
                {blk.items.map((it, li) => (
                  <li key={li}>{renderFormattedInline(it, citationStyle, refByCiteKey, citeIndexByKey)}</li>
                ))}
              </ul>
            );
          }
          return (
            <p key={i} className={blk.isAbstract ? "doc-preview-abstract" : "doc-preview-p"}>
              {renderFormattedInline(blk.text, citationStyle, refByCiteKey, citeIndexByKey)}
            </p>
          );
        })}

        {figNum === 0 && citedVisualFigures.length > 0 && (
          <section style={{ marginTop: "20px" }}>
            <h2 className="doc-preview-h2">Extracted Figures from Core Studies</h2>
            <div className="doc-preview-fig-gallery">
              {citedVisualFigures.slice(0, 3).map((fg, fi) => (
                <figure key={`${fg.paper_id}-${fg.asset_id}`} className="doc-preview-figure-card">
                  <AuthFigureImage imageUrl={fg.image_url} altText={fg.caption || fg.label} />
                  <figcaption>
                    <strong>Figure {fi + 1}.</strong> {fg.caption || fg.label}{" "}
                    <span className="doc-preview-fig-src">({fg.paper_title}, p.{fg.page})</span>
                  </figcaption>
                </figure>
              ))}
            </div>
          </section>
        )}

        {citedRefsOrdered.length > 0 && (
          <section className="doc-preview-refs">
            <h2 className="doc-preview-h2">References</h2>
            <ol className="doc-preview-ref-list">
              {citedRefsOrdered.map((ref, idx) => (
                <li key={ref.cite_key}>{formatBibEntry(ref, idx, citationStyle)}</li>
              ))}
            </ol>
          </section>
        )}
      </div>
    </div>
  );
}
