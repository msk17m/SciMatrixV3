import React, { useMemo, useState } from "react";
import PrismaAndSnowballPanel from "./PrismaAndSnowballPanel";

const STOPWORDS = new Set([
  "the", "and", "for", "that", "this", "with", "from", "are", "was", "were",
  "have", "has", "had", "not", "but", "what", "all", "can", "when", "there",
  "use", "used", "using", "into", "than", "then", "them", "these", "those",
  "their", "our", "also", "such", "more", "most", "other", "some", "only",
  "over", "under", "between", "through", "during", "before", "after", "above",
  "below", "while", "where", "which", "who", "whom", "whose", "both", "each",
  "few", "many", "much", "paper", "study", "approach", "method", "results",
  "based", "proposed", "show", "shown", "shows", "however", "within", "across"
]);

const GROUNDED_COLS = [
  { key: "research_question", short: "RQ", label: "Research Question" },
  { key: "core_method_or_approach", short: "Method", label: "Core Method" },
  { key: "dataset_or_domain", short: "Dataset", label: "Dataset & Sample Size" },
  { key: "evaluation_metrics", short: "Metrics", label: "Evaluation Metrics" },
  { key: "baselines_compared", short: "Baselines", label: "Baselines Compared" },
  { key: "key_results_or_findings", short: "Results", label: "Key Results" },
  { key: "main_claimed_contribution", short: "Contrib", label: "Main Contribution" },
  { key: "key_assumptions", short: "Assump.", label: "Key Assumptions" },
  { key: "negative_results_or_failures", short: "Neg. Res", label: "Negative Results" },
  { key: "stated_limitations", short: "Limits", label: "Stated Limitations" },
];

const TRANSPARENCY_COLS = [
  { key: "artifact_urls", short: "Code/Data", label: "Code & Data URLs" },
];

const CLUSTER_PALETTE = [
  "#2563eb",
  "#059669",
  "#7c3aed",
  "#d97706",
  "#db2777",
  "#0891b2",
];

function extractTextVal(cell) {
  if (cell === null || cell === undefined) return "";
  if (typeof cell === "string") return cell.trim();
  if (typeof cell === "number") return String(cell);
  if (Array.isArray(cell)) return cell.filter(Boolean).join("; ");
  if (typeof cell === "object" && "value" in cell) {
    return cell.value ? String(cell.value).trim() : "";
  }
  if (typeof cell === "object" && "risk_level" in cell) {
    return `${cell.risk_level || ""} ${cell.rationale || ""}`.trim();
  }
  return "";
}

function conciseLabel(text, maxWords = 4, fallback = "Unspecified") {
  if (!text) return fallback;
  const cleaned = String(text)
    .replace(/\([^)]*\)/g, "")
    .split(/[.;,:—–\-/]/)[0]
    .trim();
  if (!cleaned) return fallback;
  const words = cleaned.split(/\s+/).slice(0, maxWords);
  const label = words.join(" ");
  return label.length > 34 ? `${label.slice(0, 32)}…` : label;
}

function shortPaperTag(paper, idx) {
  const year = paper?.publication_year || "n.d.";
  const firstAuthor = Array.isArray(paper?.authors) && paper.authors.length > 0
    ? String(paper.authors[0]).split(/\s+/).slice(-1)[0]
    : `P${idx + 1}`;
  return `${firstAuthor} (${year})`;
}

function matchPaperIndices(titleQuery, matrices) {
  if (!titleQuery || !matrices?.length) return [];
  const norm = String(titleQuery)
    .toLowerCase()
    .replace(/[\u2010-\u2015\u2212]/g, "-")
    .replace(/\s+/g, " ")
    .trim();
  const exactHits = [];
  matrices.forEach((m, i) => {
    const t = String(m.paper_title || "")
      .toLowerCase()
      .replace(/[\u2010-\u2015\u2212]/g, "-")
      .replace(/\s+/g, " ")
      .trim();
    if (t && t === norm) exactHits.push(i);
  });
  if (exactHits.length > 0) return exactHits;

  const prefixHits = [];
  matrices.forEach((m, i) => {
    const t = String(m.paper_title || "")
      .toLowerCase()
      .replace(/[\u2010-\u2015\u2212]/g, "-")
      .replace(/\s+/g, " ")
      .trim();
    if (t && norm.length >= 14 && (t.includes(norm.slice(0, 22)) || norm.includes(t.slice(0, 22)))) {
      prefixHits.push(i);
    }
  });
  if (prefixHits.length > 0) return prefixHits;

  // Token overlap + Author (Year) fallback
  const qTokens = new Set(tokenize(norm).filter((w) => w.length >= 4));
  let bestIdx = -1;
  let bestScore = 0;
  matrices.forEach((m, i) => {
    const tTokens = tokenize(m.paper_title || "");
    const overlap = tTokens.filter((w) => qTokens.has(w)).length;
    const union = new Set([...qTokens, ...tTokens]).size || 1;
    let score = overlap / union;
    const yr = String(m.publication_year || "");
    const firstAuthorLast =
      Array.isArray(m.authors) && m.authors.length > 0
        ? String(m.authors[0]).split(/\s+/).slice(-1)[0].toLowerCase()
        : "";
    if (firstAuthorLast && norm.includes(firstAuthorLast) && (!yr || norm.includes(yr))) {
      score = Math.max(score, 0.72);
    }
    if (score > bestScore) {
      bestScore = score;
      bestIdx = i;
    }
  });
  return bestScore >= 0.32 && bestIdx !== -1 ? [bestIdx] : [];
}

function matchPaperIndex(titleQuery, matrices) {
  const hits = matchPaperIndices(titleQuery, matrices);
  return hits.length > 0 ? hits[0] : -1;
}

function tokenize(text) {
  return String(text || "")
    .toLowerCase()
    .replace(/[^a-z0-9\s]/g, " ")
    .split(/\s+/)
    .filter((w) => w.length > 2 && !STOPWORDS.has(w) && !/^\d+$/.test(w));
}

function cosineSim(vecA, vecB) {
  let dot = 0;
  let normA = 0;
  let normB = 0;
  for (let i = 0; i < vecA.length; i += 1) {
    dot += vecA[i] * vecB[i];
    normA += vecA[i] * vecA[i];
    normB += vecB[i] * vecB[i];
  }
  if (normA === 0 || normB === 0) return 0;
  return dot / (Math.sqrt(normA) * Math.sqrt(normB));
}

/**
 * Deterministic 2D projection via centered covariance power iteration.
 */
function projectVectors2D(vectors) {
  const n = vectors.length;
  if (n === 0) return [];
  const dim = vectors[0]?.length || 0;
  if (dim === 0 || n === 1) {
    return vectors.map(() => ({ x: 0, y: 0 }));
  }

  // Mean-center columns
  const mean = new Array(dim).fill(0);
  for (let i = 0; i < n; i += 1) {
    for (let j = 0; j < dim; j += 1) {
      mean[j] += vectors[i][j] / n;
    }
  }
  const centered = vectors.map((row) => row.map((v, j) => v - mean[j]));

  // Power iteration on Gram matrix G = X * X^T (n x n) for fast exact top-2 eigenvectors
  const gram = Array.from({ length: n }, () => new Array(n).fill(0));
  for (let i = 0; i < n; i += 1) {
    for (let j = i; j < n; j += 1) {
      let s = 0;
      for (let k = 0; k < dim; k += 1) {
        s += centered[i][k] * centered[j][k];
      }
      gram[i][j] = s;
      gram[j][i] = s;
    }
  }

  const getDominantEigen = (mat, seedShift = 1) => {
    let v = Array.from({ length: n }, (_, i) => Math.sin((i + 1) * seedShift + 0.37));
    for (let iter = 0; iter < 35; iter += 1) {
      const next = new Array(n).fill(0);
      for (let i = 0; i < n; i += 1) {
        let sum = 0;
        for (let j = 0; j < n; j += 1) sum += mat[i][j] * v[j];
        next[i] = sum;
      }
      const norm = Math.sqrt(next.reduce((acc, val) => acc + val * val, 0)) || 1;
      v = next.map((val) => val / norm);
    }
    let lambda = 0;
    for (let i = 0; i < n; i += 1) {
      let rowSum = 0;
      for (let j = 0; j < n; j += 1) rowSum += mat[i][j] * v[j];
      lambda += v[i] * rowSum;
    }
    return { vec: v, lambda: Math.max(lambda, 0) };
  };

  const eig1 = getDominantEigen(gram, 1.3);
  const deflated = gram.map((row, i) =>
    row.map((val, j) => val - eig1.lambda * eig1.vec[i] * eig1.vec[j])
  );
  const eig2 = getDominantEigen(deflated, 2.9);

  const coords = Array.from({ length: n }, (_, i) => ({
    x: eig1.vec[i] * Math.sqrt(eig1.lambda || 1),
    y: eig2.vec[i] * Math.sqrt(eig2.lambda || 1),
  }));

  const maxAbsX = Math.max(...coords.map((c) => Math.abs(c.x)), 1e-4);
  const maxAbsY = Math.max(...coords.map((c) => Math.abs(c.y)), 1e-4);

  return coords.map((c, idx) => ({
    x: c.x / maxAbsX + (idx % 2 === 0 ? 0.02 : -0.02),
    y: c.y / maxAbsY + (idx % 3 === 0 ? -0.02 : 0.02),
  }));
}

function downloadSvgElement(svgId, filename) {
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

export default function AnalyticsPanel({
  results,
  papers = [],
  schemaColumns = [],
  topic = "",
  onImportPdfUrl,
  onOpenBilling,
}) {
  const [tierFilter, setTierFilter] = useState("all"); // "all" | "tier1" | "tier2" | "tier3" | "prisma"
  const [edgeFilter, setEdgeFilter] = useState("all"); // "all" | "cluster" | "conflict"
  const [selectedNodeIdx, setSelectedNodeIdx] = useState(0);
  const [hoveredPair, setHoveredPair] = useState(null);
  const [selectedTrafficCell, setSelectedTrafficCell] = useState(null);

  const matrices = results?.matrices || [];
  const synthesis = results?.synthesis || { clusters: [], disagreements: [], gaps: [] };
  const hypothesis = results?.hypothesis || null;

  // Compute Pairwise Lexical-Semantic Similarity first so both Network Graph and Vector Map share it
  const tfidfBundle = useMemo(() => {
    const docs = matrices.map((m) =>
      [
        m.paper_title,
        extractTextVal(m.research_question),
        extractTextVal(m.core_method_or_approach),
        extractTextVal(m.theoretical_framework),
        extractTextVal(m.dataset_or_domain),
        extractTextVal(m.key_results_or_findings),
        extractTextVal(m.main_claimed_contribution),
        extractTextVal(m.stated_limitations),
        extractTextVal(m.relation_to_topic),
      ].join(" ")
    );

    const hypothesisDoc = [
      topic || "",
      hypothesis?.tentative_hypothesis || "",
      hypothesis?.rationale || "",
      ...(synthesis.gaps || []).map((g) => `${g.gap_title} ${g.direction_for_hypothesis}`),
    ]
      .join(" ")
      .trim();

    const allDocs = hypothesisDoc ? [...docs, hypothesisDoc] : docs;
    const tokenizedDocs = allDocs.map(tokenize);

    const dfMap = new Map();
    tokenizedDocs.forEach((tokens) => {
      const unique = new Set(tokens);
      unique.forEach((term) => dfMap.set(term, (dfMap.get(term) || 0) + 1));
    });

    const vocab = Array.from(dfMap.entries())
      .sort((a, b) => b[1] - a[1])
      .slice(0, 180)
      .map(([term]) => term);

    const totalDocs = Math.max(allDocs.length, 1);
    const tfidfVectors = tokenizedDocs.map((tokens) => {
      const counts = new Map();
      tokens.forEach((t) => counts.set(t, (counts.get(t) || 0) + 1));
      const len = Math.max(tokens.length, 1);
      return vocab.map((term) => {
        const tf = (counts.get(term) || 0) / len;
        const df = dfMap.get(term) || 1;
        const idf = Math.log(1 + totalDocs / df);
        return tf * idf;
      });
    });

    const paperVectors = tfidfVectors.slice(0, matrices.length);
    const simMatrix = paperVectors.map((vecA, i) =>
      paperVectors.map((vecB, j) => (i === j ? 1.0 : cosineSim(vecA, vecB)))
    );

    return { tfidfVectors, simMatrix, hasHypothesisDoc: Boolean(hypothesisDoc) };
  }, [matrices, topic, hypothesis, synthesis.gaps]);

  // ---------------------------------------------------------------------------
  // TIER 1 DATA: Signed Synthesis & Conflict Network (with Affinity/Divergence Backbone)
  // ---------------------------------------------------------------------------
  const networkData = useMemo(() => {
    const n = matrices.length;
    const cx = 440;
    const cy = 265;
    const radius = n <= 3 ? 140 : n <= 10 ? 182 : 206;

    const paperClusters = Array.from({ length: n }, () => []);
    (synthesis.clusters || []).forEach((cluster, cIdx) => {
      (cluster.paper_titles || []).forEach((title) => {
        matchPaperIndices(title, matrices).forEach((pIdx) => {
          if (!paperClusters[pIdx].includes(cIdx)) {
            paperClusters[pIdx].push(cIdx);
          }
        });
      });
    });

    // Build signed edges: positive (shared cluster) + TF-IDF thematic affinity backbone
    const edgeMap = new Map();
    const degree = new Array(n).fill(0);

    (synthesis.clusters || []).forEach((cluster, cIdx) => {
      const matchedSet = new Set();
      (cluster.paper_titles || []).forEach((t) => {
        matchPaperIndices(t, matrices).forEach((idx) => matchedSet.add(idx));
      });
      const matched = Array.from(matchedSet);
      for (let i = 0; i < matched.length; i += 1) {
        for (let j = i + 1; j < matched.length; j += 1) {
          const a = Math.min(matched[i], matched[j]);
          const b = Math.max(matched[i], matched[j]);
          if (a === b) continue;
          const key = `pos-${a}-${b}`;
          if (!edgeMap.has(key)) {
            edgeMap.set(key, {
              source: a,
              target: b,
              type: "cluster",
              origin: "synthesis",
              label: cluster.cluster_name || `Cluster ${cIdx + 1}`,
              detail: cluster.shared_theme || "",
              color: CLUSTER_PALETTE[cIdx % CLUSTER_PALETTE.length],
            });
            degree[a] += 1;
            degree[b] += 1;
          }
        }
      }
    });

    // Guarantee every paper has solid thematic cluster connections via TF-IDF similarity
    const simMatrix = tfidfBundle.simMatrix || [];
    for (let i = 0; i < n; i += 1) {
      if (n < 2) break;
      if (degree[i] >= 2) continue;
      const neighbors = Array.from({ length: n }, (_, j) => j)
        .filter((j) => j !== i)
        .map((j) => ({ j, sim: simMatrix[i]?.[j] ?? 0 }))
        .sort((x, y) => y.sim - x.sim);

      for (const nb of neighbors.slice(0, 2)) {
        if (degree[i] >= 2) break;
        const a = Math.min(i, nb.j);
        const b = Math.max(i, nb.j);
        const key = `pos-${a}-${b}`;
        if (!edgeMap.has(key) && (nb.sim >= 0.08 || degree[i] === 0)) {
          const cIdx = paperClusters[nb.j]?.[0] ?? paperClusters[i]?.[0] ?? (i % CLUSTER_PALETTE.length);
          if (paperClusters[i].length === 0) {
            paperClusters[i].push(cIdx);
          }
          edgeMap.set(key, {
            source: a,
            target: b,
            type: "cluster",
            origin: "affinity",
            label: synthesis.clusters?.[cIdx]?.cluster_name || `Thematic Similarity (${Math.round(nb.sim * 100)}%)`,
            detail: `Paired via ${Math.round(nb.sim * 100)}% grounded lexical-methodological overlap`,
            color: CLUSTER_PALETTE[cIdx % CLUSTER_PALETTE.length],
          });
          degree[a] += 1;
          degree[b] += 1;
        }
      }
    }

    const nodes = matrices.map((m, idx) => {
      const angle = (2 * Math.PI * idx) / Math.max(n, 1) - Math.PI / 2;
      const verifiedCount = GROUNDED_COLS.reduce(
        (acc, col) => acc + (m[col.key]?.verified ? 1 : 0),
        0
      );
      const risk = m.methodological_rigor_score?.risk_level || "Medium";
      const primaryCluster = paperClusters[idx][0] ?? idx % CLUSTER_PALETTE.length;
      const r = n > 12 ? 14 + Math.min(verifiedCount, 5) * 1.1 : 16 + Math.min(verifiedCount, 5) * 1.6;
      return {
        idx,
        angle,
        r,
        tag: shortPaperTag(m, idx),
        title: m.paper_title || `Paper ${idx + 1}`,
        year: m.publication_year || "n.d.",
        studyType: m.study_type || "Empirical",
        verifiedCount,
        risk,
        clusterIdx: primaryCluster,
        clusterNames: paperClusters[idx].map(
          (ci) => synthesis.clusters?.[ci]?.cluster_name || `Thematic Group ${ci + 1}`
        ),
        x: cx + radius * Math.cos(angle),
        y: cy + radius * Math.sin(angle),
      };
    });

    const conflictEdges = [];
    const conflictSeen = new Set();
    (synthesis.disagreements || []).forEach((d, dIdx) => {
      const a = matchPaperIndex(d.paper_a, matrices);
      const b = matchPaperIndex(d.paper_b, matrices);
      if (a !== -1 && b !== -1 && a !== b) {
        const pairKey = `${Math.min(a, b)}-${Math.max(a, b)}`;
        conflictSeen.add(pairKey);
        conflictEdges.push({
          id: `neg-${dIdx}-${a}-${b}`,
          source: a,
          target: b,
          type: "conflict",
          origin: "synthesis",
          label: d.dimension || "Empirical Conflict",
          detail: d.conflict_description || "",
          color: "#ef4444",
        });
      }
    });

    // If few explicit LLM disagreement pairs matched across large corpora, surface empirical/rigor/design divergences
    const targetMinConflicts = n >= 2 ? Math.min(Math.max(2, Math.floor(n / 6)), 4) : 0;
    if (conflictEdges.length < targetMinConflicts) {
      const candidates = [];
      for (let i = 0; i < n; i += 1) {
        for (let j = i + 1; j < n; j += 1) {
          const pairKey = `${i}-${j}`;
          if (conflictSeen.has(pairKey)) continue;
          const riskA = matrices[i]?.methodological_rigor_score?.risk_level || "Medium";
          const riskB = matrices[j]?.methodological_rigor_score?.risk_level || "Medium";
          const stA = String(matrices[i]?.study_type || "").toLowerCase();
          const stB = String(matrices[j]?.study_type || "").toLowerCase();
          const isExpA = stA.includes("exp") || stA.includes("vivo") || stA.includes("trial") || stA.includes("bench");
          const isRevB = stB.includes("review") || stB.includes("survey") || stB.includes("meta");
          const isExpB = stB.includes("exp") || stB.includes("vivo") || stB.includes("trial") || stB.includes("bench");
          const isRevA = stA.includes("review") || stA.includes("survey") || stA.includes("meta");

          let score = 0;
          let label = "Methodological Divergence";
          let detail = "Contrasting study scope or rigor assumptions across related papers.";
          if ((riskA === "Low" && riskB === "High") || (riskA === "High" && riskB === "Low")) {
            score += 3;
            label = "Rigor Asymmetry";
            detail = `Methodological rigor diverges (${riskA} vs. ${riskB} Risk) despite overlapping topic scope.`;
          }
          if ((isExpA && isRevB) || (isExpB && isRevA)) {
            score += 2;
            label = "Empirical vs. Review Claim";
            detail = `Experimental constraints (${matrices[i]?.study_type || "Empirical"}) contrast with broad claims (${matrices[j]?.study_type || "Review"}).`;
          }
          const sim = simMatrix[i]?.[j] ?? 0;
          if (sim < 0.08 && n >= 4) {
            score += 1;
          }
          if (score > 0) {
            candidates.push({ i, j, pairKey, score: score + (1 - sim) * 0.5, label, detail });
          }
        }
      }
      candidates.sort((x, y) => y.score - x.score);
      for (const c of candidates) {
        if (conflictEdges.length >= targetMinConflicts) break;
        conflictSeen.add(c.pairKey);
        conflictEdges.push({
          id: `neg-auto-${c.i}-${c.j}`,
          source: c.i,
          target: c.j,
          type: "conflict",
          origin: "matrix-divergence",
          label: c.label,
          detail: c.detail,
          color: "#ef4444",
        });
      }
    }

    // Precompute interior Quadratic Bezier arcs and de-collided badge positions
    // so contradictions curve inward and never sit behind perimeter cluster nodes.
    const conflictArcs = conflictEdges.map((edge, cIdx) => {
      const s = nodes[edge.source];
      const t = nodes[edge.target];
      const midX = (s.x + t.x) / 2;
      const midY = (s.y + t.y) / 2;
      const dx = t.x - s.x;
      const dy = t.y - s.y;
      const len = Math.hypot(dx, dy) || 1;
      const normX = -dy / len;
      const normY = dx / len;
      const toCenterX = cx - midX;
      const toCenterY = cy - midY;
      const distToCenter = Math.hypot(toCenterX, toCenterY);

      let apexX = midX;
      let apexY = midY;
      if (distToCenter > 35) {
        const dirFromCenterX = -toCenterX / distToCenter;
        const dirFromCenterY = -toCenterY / distToCenter;
        const targetApexRadius = Math.max(
          24,
          Math.min(radius - 76 - (cIdx % 3) * 22, distToCenter * 0.55)
        );
        const stagger = (cIdx % 2 === 0 ? 1 : -1) * 18;
        apexX = cx + dirFromCenterX * targetApexRadius + normX * stagger;
        apexY = cy + dirFromCenterY * targetApexRadius + normY * stagger;
      } else {
        const sign = cIdx % 2 === 0 ? 1 : -1;
        const perpOffset = sign * (36 + (cIdx % 3) * 20);
        apexX = midX + normX * perpOffset;
        apexY = midY + normY * perpOffset;
      }

      return { edge, s, t, midX, midY, apexX, apexY };
    });

    const maxInnerBound = Math.max(radius - 68, 48);
    for (let iter = 0; iter < 2; iter += 1) {
      for (let i = 0; i < conflictArcs.length; i += 1) {
        for (let j = i + 1; j < conflictArcs.length; j += 1) {
          const a = conflictArcs[i];
          const b = conflictArcs[j];
          if (Math.abs(a.apexX - b.apexX) < 118 && Math.abs(a.apexY - b.apexY) < 26) {
            const dyShift = a.apexY <= b.apexY ? -14 : 14;
            const dxShift = a.apexX <= b.apexX ? -18 : 18;
            a.apexY = Math.max(cy - maxInnerBound, Math.min(cy + maxInnerBound, a.apexY + dyShift));
            b.apexY = Math.max(cy - maxInnerBound, Math.min(cy + maxInnerBound, b.apexY - dyShift));
            a.apexX = Math.max(cx - maxInnerBound, Math.min(cx + maxInnerBound, a.apexX + dxShift));
            b.apexX = Math.max(cx - maxInnerBound, Math.min(cx + maxInnerBound, b.apexX - dxShift));
          }
        }
      }
    }

    const laidOutConflicts = conflictArcs.map(({ edge, s, t, midX, midY, apexX, apexY }) => {
      const clampedApexX = Math.max(cx - maxInnerBound, Math.min(cx + maxInnerBound, apexX));
      const clampedApexY = Math.max(cy - maxInnerBound, Math.min(cy + maxInnerBound, apexY));
      const ctrlX = 2 * clampedApexX - midX;
      const ctrlY = 2 * clampedApexY - midY;

      const dS = Math.hypot(ctrlX - s.x, ctrlY - s.y) || 1;
      const trimS = Math.min(s.r + 3, dS * 0.45);
      const sx = s.x + ((ctrlX - s.x) / dS) * trimS;
      const sy = s.y + ((ctrlY - s.y) / dS) * trimS;

      const dT = Math.hypot(ctrlX - t.x, ctrlY - t.y) || 1;
      const trimT = Math.min(t.r + 3, dT * 0.45);
      const tx = t.x + ((ctrlX - t.x) / dT) * trimT;
      const ty = t.y + ((ctrlY - t.y) / dT) * trimT;

      return {
        ...edge,
        apexX: clampedApexX,
        apexY: clampedApexY,
        ctrlX,
        ctrlY,
        sx,
        sy,
        tx,
        ty,
      };
    });

    return {
      nodes,
      clusterEdges: Array.from(edgeMap.values()),
      conflictEdges: laidOutConflicts,
    };
  }, [matrices, synthesis, tfidfBundle]);

  // ---------------------------------------------------------------------------
  // TIER 2 DATA: 2D TF-IDF Vector Space Projection + Cosine Similarity Matrix
  // ---------------------------------------------------------------------------
  const vectorData = useMemo(() => {
    const { tfidfVectors, simMatrix, hasHypothesisDoc } = tfidfBundle;
    const coords2D = projectVectors2D(tfidfVectors);

    // Map 2D points to SVG canvas (560 x 360)
    const toCanvas = (pt) => ({
      cx: 280 + pt.x * 195,
      cy: 185 - pt.y * 128,
    });

    const paperPoints = matrices.map((m, idx) => {
      const pt = coords2D[idx] || { x: 0, y: 0 };
      const { cx, cy } = toCanvas(pt);
      const nodeMeta = networkData.nodes[idx];
      return {
        idx,
        tag: shortPaperTag(m, idx),
        title: m.paper_title || `Paper ${idx + 1}`,
        clusterIdx: nodeMeta?.clusterIdx ?? 0,
        clusterNames: nodeMeta?.clusterNames || [],
        cx,
        cy,
        rawX: pt.x,
        rawY: pt.y,
      };
    });

    const hypothesisPoint =
      hasHypothesisDoc && coords2D[matrices.length]
        ? {
            ...toCanvas(coords2D[matrices.length]),
            rawX: coords2D[matrices.length].x,
            rawY: coords2D[matrices.length].y,
          }
        : null;

    // Compute Cluster Centroids & Enclosing Ellipses
    const clusterHulls = (synthesis.clusters || [])
      .map((cluster, cIdx) => {
        const idxSet = new Set();
        (cluster.paper_titles || []).forEach((t) =>
          matchPaperIndices(t, matrices).forEach((i) => idxSet.add(i))
        );
        const pts = Array.from(idxSet)
          .filter((i) => paperPoints[i])
          .map((i) => paperPoints[i]);
        if (pts.length === 0) return null;
        const meanX = pts.reduce((s, p) => s + p.cx, 0) / pts.length;
        const meanY = pts.reduce((s, p) => s + p.cy, 0) / pts.length;
        const maxDistX = Math.max(...pts.map((p) => Math.abs(p.cx - meanX)), 28) + 26;
        const maxDistY = Math.max(...pts.map((p) => Math.abs(p.cy - meanY)), 22) + 22;
        return {
          cIdx,
          name: cluster.cluster_name || `Cluster ${cIdx + 1}`,
          color: CLUSTER_PALETTE[cIdx % CLUSTER_PALETTE.length],
          cx: meanX,
          cy: meanY,
          rx: Math.min(maxDistX, 175),
          ry: Math.min(maxDistY, 115),
        };
      })
      .filter(Boolean);

    return { paperPoints, hypothesisPoint, clusterHulls, simMatrix };
  }, [matrices, synthesis.clusters, tfidfBundle, networkData.nodes]);

  // ---------------------------------------------------------------------------
  // TIER 3 DATA: Cochrane Traffic-Light Grid + Chronological Paradigm Timeline
  // ---------------------------------------------------------------------------
  const timelineData = useMemo(() => {
    const studyTypes = Array.from(
      new Set(matrices.map((m) => m.study_type || "Empirical"))
    );
    const years = matrices
      .map((m) => Number(m.publication_year))
      .filter((y) => Number.isFinite(y) && y > 1950 && y < 2100);
    const minYear = years.length ? Math.min(...years) : 2020;
    const maxYear = years.length ? Math.max(...years) : 2026;
    const span = Math.max(maxYear - minYear, 1);

    // Bucket collisions at same (year, study_type)
    const slotCounts = new Map();
    const items = matrices.map((m, idx) => {
      const yr = Number(m.publication_year);
      const validYr = Number.isFinite(yr) && yr > 1950 ? yr : maxYear;
      const st = m.study_type || "Empirical";
      const laneIdx = Math.max(studyTypes.indexOf(st), 0);
      const key = `${validYr}-${laneIdx}`;
      const offsetIdx = slotCounts.get(key) || 0;
      slotCounts.set(key, offsetIdx + 1);

      const xBase =
        years.length <= 1 || minYear === maxYear
          ? 310 + (idx - (matrices.length - 1) / 2) * 55
          : 155 + ((validYr - minYear) / span) * 395 + offsetIdx * 18;
      const yBase = 65 + laneIdx * (210 / Math.max(studyTypes.length, 1));
      const risk = m.methodological_rigor_score?.risk_level || "Medium";

      return {
        idx,
        tag: shortPaperTag(m, idx),
        title: m.paper_title,
        year: m.publication_year || "n.d.",
        studyType: st,
        risk,
        x: Math.min(Math.max(xBase, 145), 575),
        y: yBase,
      };
    });

    return { studyTypes, minYear, maxYear, items };
  }, [matrices]);

  const activeNode =
    networkData.nodes[selectedNodeIdx] || networkData.nodes[0] || null;

  const riskColor = (risk) => {
    if (risk === "Low") return "#059669";
    if (risk === "High") return "#dc2626";
    return "#d97706";
  };

  return (
    <div className="analytics-panel">
      {/* Top Sub-Navigation & Summary Metrics */}
      <div className="analytics-header-card">
        <div className="analytics-header-intro">
          <div className="analytics-main-title">
            Visual Analytics, Topologies &amp; Vector Space
          </div>
          <p className="analytics-sub-desc">
            Interactive visual derivations computed directly from your{" "}
            {matrices.length}-paper grounded matrix, cross-synthesis graph, and claim verifications.
          </p>
        </div>

        <div className="analytics-segmented-wrap">
          <div className="tab-group analytics-filter-tabs">
            {[
              { id: "all", label: "All Views" },
              { id: "tier1", label: "1 · Signed Knowledge & Conflict Network" },
              { id: "tier2", label: "2 · Vector Space & Similarity" },
              { id: "tier3", label: "3 · Cochrane Rigor & Timeline" },
              { id: "prisma", label: "4 · PRISMA 2020 & Snowballing" },
            ].map((tab) => (
              <button
                key={tab.id}
                type="button"
                className={`tab-btn ${tierFilter === tab.id ? "active" : ""}`}
                onClick={() => setTierFilter(tab.id)}
              >
                {tab.label}
              </button>
            ))}
          </div>
        </div>
      </div>

      {/* =====================================================================
          TIER 1: SIGNED KNOWLEDGE & CONFLICT NETWORK
         ===================================================================== */}
      {(tierFilter === "all" || tierFilter === "tier1") && (
        <section className="analytics-tier-section">
          <div className="analytics-tier-banner">
            <div>
              <span className="badge badge-blue">TIER 1 · GRAPH TOPOLOGY</span>
              <h3 className="analytics-tier-title">
                Signed Knowledge &amp; Empirical Conflict Network
              </h3>
            </div>
          </div>

          <div className="analytics-card" style={{ width: "100%" }}>
            <div className="analytics-card-header">
              <div>
                <div className="analytics-card-title">
                  Signed Thematic Cluster &amp; Empirical Conflict Graph
                </div>
                <div className="text-xs text-muted">
                  Solid curves = shared thematic cluster / similarity ({networkData.clusterEdges.length}) · Dashed red curves = empirical conflict / divergence ({networkData.conflictEdges.length}) · Node border = Rigor Risk
                </div>
              </div>
              <div style={{ display: "flex", gap: "8px", alignItems: "center", flexWrap: "wrap" }}>
                <div className="edge-filter-pills" role="group" aria-label="Filter graph edge types">
                  {[
                    { id: "all", label: `All (${networkData.clusterEdges.length + networkData.conflictEdges.length})` },
                    { id: "cluster", label: `Solid: Clusters (${networkData.clusterEdges.length})` },
                    { id: "conflict", label: `Dashed: Conflicts (${networkData.conflictEdges.length})` },
                  ].map((opt) => (
                    <button
                      key={opt.id}
                      type="button"
                      className={`filter-pill ${edgeFilter === opt.id ? "active" : ""}`}
                      onClick={() => setEdgeFilter(opt.id)}
                    >
                      {opt.label}
                    </button>
                  ))}
                </div>
                <button
                  type="button"
                  className="btn btn-secondary btn-sm"
                  onClick={() =>
                    downloadSvgElement("svg-signed-network", "scimatrix-signed-network.svg")
                  }
                >
                  Export SVG
                </button>
              </div>
            </div>

            <div className="svg-stage-wrap">
              <svg
                id="svg-signed-network"
                viewBox="0 0 880 530"
                className="analytics-svg"
              >
                <defs>
                  <radialGradient id="netBgGrad" cx="50%" cy="50%" r="55%">
                    <stop offset="0%" stopColor="#eff6ff" stopOpacity="0.9" />
                    <stop offset="100%" stopColor="#f8fafc" stopOpacity="0.35" />
                  </radialGradient>
                </defs>
                {/* Layer 1: Background */}
                <rect x="0" y="0" width="880" height="530" rx="12" fill="url(#netBgGrad)" />

                {/* Layer 2: Cluster Agreement Edges (Solid Curves) */}
                {edgeFilter !== "conflict" &&
                  networkData.clusterEdges.map((edge, idx) => {
                    const s = networkData.nodes[edge.source];
                    const t = networkData.nodes[edge.target];
                    if (!s || !t) return null;
                    const isHighlighted =
                      selectedNodeIdx === edge.source || selectedNodeIdx === edge.target;
                    const midX = (s.x + t.x) / 2;
                    const midY = (s.y + t.y) / 2;
                    const mx = midX + (440 - midX) * 0.24;
                    const my = midY + (265 - midY) * 0.24;
                    return (
                      <path
                        key={`ce-${idx}`}
                        d={`M ${s.x} ${s.y} Q ${mx} ${my} ${t.x} ${t.y}`}
                        fill="none"
                        stroke={edge.color}
                        strokeWidth={isHighlighted ? 3.2 : edge.origin === "synthesis" ? 2.1 : 1.5}
                        strokeOpacity={isHighlighted ? 0.92 : edge.origin === "synthesis" ? 0.56 : 0.36}
                        strokeLinecap="round"
                      />
                    );
                  })}

                {/* Layer 3: Paper Nodes & Outward Radial Author/Year Tags */}
                {networkData.nodes.map((node) => {
                  const isSelected = node.idx === selectedNodeIdx;
                  const r = node.r;
                  const fillCol =
                    CLUSTER_PALETTE[node.clusterIdx % CLUSTER_PALETTE.length];
                  const cosA = Math.cos(node.angle);
                  const sinA = Math.sin(node.angle);
                  const labelR = r + 13;
                  const lx = node.x + cosA * labelR;
                  const ly =
                    node.y +
                    sinA * labelR +
                    (Math.abs(cosA) <= 0.25 ? (sinA > 0 ? 7 : -3) : 3.5);
                  const anchor = cosA > 0.25 ? "start" : cosA < -0.25 ? "end" : "middle";
                  return (
                    <g
                      key={node.idx}
                      style={{ cursor: "pointer" }}
                      onClick={() => setSelectedNodeIdx(node.idx)}
                    >
                      {isSelected && (
                        <circle
                          cx={node.x}
                          cy={node.y}
                          r={r + 5}
                          fill="none"
                          stroke="#1e40af"
                          strokeWidth="2.2"
                          strokeDasharray="3 2"
                        />
                      )}
                      <circle
                        cx={node.x}
                        cy={node.y}
                        r={r}
                        fill={fillCol}
                        fillOpacity="0.92"
                        stroke={riskColor(node.risk)}
                        strokeWidth="3.2"
                      />
                      <text
                        x={node.x}
                        y={node.y + 3.5}
                        textAnchor="middle"
                        fontSize="10"
                        fontWeight="700"
                        fill="#ffffff"
                      >
                        P{node.idx + 1}
                      </text>
                      <text
                        x={lx}
                        y={ly}
                        textAnchor={anchor}
                        fontSize="10"
                        fontWeight="600"
                        fill="#0f172a"
                      >
                        {node.tag}
                      </text>
                    </g>
                  );
                })}

                {/* Layer 4: Foreground Dashed Red Contradiction Arcs + Terminal Dots */}
                {edgeFilter !== "cluster" &&
                  networkData.conflictEdges.map((edge) => {
                    const isHighlighted =
                      selectedNodeIdx === edge.source || selectedNodeIdx === edge.target;
                    const pathD = `M ${edge.sx} ${edge.sy} Q ${edge.ctrlX} ${edge.ctrlY} ${edge.tx} ${edge.ty}`;
                    return (
                      <g key={`arc-${edge.id}`}>
                        <path
                          d={pathD}
                          fill="none"
                          stroke="#ffffff"
                          strokeWidth={isHighlighted ? 5.6 : 4.4}
                          strokeOpacity="0.82"
                          strokeLinecap="round"
                        />
                        <path
                          d={pathD}
                          fill="none"
                          stroke="#ef4444"
                          strokeWidth={isHighlighted ? 3.4 : 2.6}
                          strokeOpacity={isHighlighted ? 0.98 : 0.88}
                          strokeDasharray="7 5"
                          strokeLinecap="round"
                        />
                        <circle cx={edge.sx} cy={edge.sy} r="3.2" fill="#ef4444" />
                        <circle cx={edge.tx} cy={edge.ty} r="3.2" fill="#ef4444" />
                      </g>
                    );
                  })}

                {/* Layer 5: Topmost Foreground Contradiction Pill Badges */}
                {edgeFilter !== "cluster" &&
                  networkData.conflictEdges.map((edge) => (
                    <g
                      key={`badge-${edge.id}`}
                      style={{ cursor: "pointer" }}
                      onClick={() => setSelectedNodeIdx(edge.source)}
                    >
                      <rect
                        x={edge.apexX - 54}
                        y={edge.apexY - 10}
                        width="108"
                        height="19"
                        rx="5"
                        fill="#fef2f2"
                        stroke="#fca5a5"
                        strokeWidth="1.2"
                      />
                      <text
                        x={edge.apexX}
                        y={edge.apexY + 2.5}
                        textAnchor="middle"
                        fontSize="8.8"
                        fontWeight="700"
                        fill="#b91c1c"
                      >
                        ⚡ {conciseLabel(edge.label, 2, "Conflict")}
                      </text>
                    </g>
                  ))}
              </svg>
            </div>

            {/* Selected Paper Topology Inspector */}
            {activeNode && (
              <div className="analytics-inspector-box">
                <div className="flex-between" style={{ gap: "0.5rem" }}>
                  <span className="font-semibold text-sm">
                    [P{activeNode.idx + 1}] {activeNode.title}
                  </span>
                  <span
                    className={`badge ${
                      activeNode.risk === "Low"
                        ? "badge-emerald"
                        : activeNode.risk === "High"
                        ? "badge-red"
                        : "badge-amber"
                    }`}
                  >
                    Rigor Risk: {activeNode.risk} · {activeNode.verifiedCount}/10 Lock-4 Verified
                  </span>
                </div>
                <div className="text-xs text-muted" style={{ marginTop: "0.3rem" }}>
                  <strong>Clusters:</strong>{" "}
                  {activeNode.clusterNames.length > 0
                    ? activeNode.clusterNames.join(" · ")
                    : "Unclustered / Independent"}{" "}
                  | <strong>Study Type:</strong> {activeNode.studyType} ({activeNode.year})
                </div>
              </div>
            )}

            {/* Signed Edges Breakdown Ledger */}
            {(networkData.conflictEdges.length > 0 || networkData.clusterEdges.length > 0) && (
              <div className="edge-ledger-grid">
                {edgeFilter !== "cluster" &&
                  networkData.conflictEdges.map((edge) => (
                    <button
                      key={`ledger-${edge.id}`}
                      type="button"
                      className="edge-ledger-item conflict"
                      onClick={() => setSelectedNodeIdx(edge.source)}
                    >
                      <span className="edge-line-sample dashed" aria-hidden="true" />
                      <div className="edge-ledger-body">
                        <div className="edge-ledger-title">
                          ⚡ {edge.label} (P{edge.source + 1} ↔ P{edge.target + 1})
                        </div>
                        <div className="edge-ledger-desc">{edge.detail}</div>
                      </div>
                    </button>
                  ))}
                {edgeFilter !== "conflict" &&
                  (synthesis.clusters || []).map((c, idx) => (
                    <button
                      key={`ledger-cluster-${idx}`}
                      type="button"
                      className="edge-ledger-item cluster"
                      onClick={() => {
                        const firstIdx = matchPaperIndex((c.paper_titles || [])[0], matrices);
                        if (firstIdx !== -1) setSelectedNodeIdx(firstIdx);
                      }}
                    >
                      <span
                        className="edge-line-sample solid"
                        style={{ background: CLUSTER_PALETTE[idx % CLUSTER_PALETTE.length] }}
                        aria-hidden="true"
                      />
                      <div className="edge-ledger-body">
                        <div className="edge-ledger-title">
                          Cluster {idx + 1}: {c.cluster_name} ({(c.paper_titles || []).length} papers)
                        </div>
                        <div className="edge-ledger-desc">{c.shared_theme}</div>
                      </div>
                    </button>
                  ))}
              </div>
            )}
          </div>
        </section>
      )}

      {/* =====================================================================
          TIER 2: VECTOR SPACE & SEMANTIC LANDSCAPE
         ===================================================================== */}
      {(tierFilter === "all" || tierFilter === "tier2") && (
        <section className="analytics-tier-section">
          <div className="analytics-tier-banner">
            <div>
              <span className="badge badge-purple">TIER 2 · VECTOR EMBEDDING SPACE</span>
              <h3 className="analytics-tier-title">
                2D TF-IDF Spectral Projection (with Semantic Void Star) + Pairwise Cosine Similarity Matrix
              </h3>
            </div>
          </div>

          <div className="analytics-two-col">
            {/* 2A: 2D Vector Projection Map */}
            <div className="analytics-card">
              <div className="analytics-card-header">
                <div>
                  <div className="analytics-card-title">
                    2A · 2D Grounded Semantic Projection &amp; Hypothesis Gap Vector
                  </div>
                  <div className="text-xs text-muted">
                    Principal spectral axes over Lock-4 grounded claims · ★ Gold star = Proposed Hypothesis / Research Gap vector
                  </div>
                </div>
                <button
                  type="button"
                  className="btn btn-secondary btn-sm"
                  onClick={() =>
                    downloadSvgElement("svg-vector-map", "scimatrix-vector-landscape.svg")
                  }
                >
                  Export SVG
                </button>
              </div>

              <div className="svg-stage-wrap">
                <svg
                  id="svg-vector-map"
                  viewBox="0 0 560 370"
                  className="analytics-svg"
                >
                  <rect x="0" y="0" width="560" height="370" rx="10" fill="#0f172a" />

                  {/* Coordinate Grid Axes */}
                  <line x1="40" y1="185" x2="520" y2="185" stroke="#334155" strokeDasharray="4 4" />
                  <line x1="280" y1="25" x2="280" y2="345" stroke="#334155" strokeDasharray="4 4" />
                  <text x="515" y="177" textAnchor="end" fontSize="8.5" fill="#94a3b8">
                    Principal Semantic Axis 1 (PC1) →
                  </text>
                  <text x="288" y="38" fontSize="8.5" fill="#94a3b8">
                    ↑ Principal Axis 2 (PC2)
                  </text>

                  {/* Cluster Hulls */}
                  {vectorData.clusterHulls.map((hull) => (
                    <g key={`hull-${hull.cIdx}`}>
                      <ellipse
                        cx={hull.cx}
                        cy={hull.cy}
                        rx={hull.rx}
                        ry={hull.ry}
                        fill={hull.color}
                        fillOpacity="0.14"
                        stroke={hull.color}
                        strokeOpacity="0.45"
                        strokeDasharray="5 3"
                      />
                      <text
                        x={hull.cx}
                        y={hull.cy - hull.ry + 12}
                        textAnchor="middle"
                        fontSize="8.5"
                        fontWeight="600"
                        fill="#cbd5e1"
                      >
                        {conciseLabel(hull.name, 4)}
                      </text>
                    </g>
                  ))}

                  {/* Lines from Hypothesis Vector to Nearest Papers */}
                  {vectorData.hypothesisPoint &&
                    vectorData.paperPoints.map((pt) => (
                      <line
                        key={`void-line-${pt.idx}`}
                        x1={vectorData.hypothesisPoint.cx}
                        y1={vectorData.hypothesisPoint.cy}
                        x2={pt.cx}
                        y2={pt.cy}
                        stroke="#f59e0b"
                        strokeOpacity="0.22"
                        strokeDasharray="2 3"
                      />
                    ))}

                  {/* Paper Vector Coordinates */}
                  {vectorData.paperPoints.map((pt) => {
                    const col = CLUSTER_PALETTE[pt.clusterIdx % CLUSTER_PALETTE.length];
                    return (
                      <g
                        key={`vp-${pt.idx}`}
                        style={{ cursor: "pointer" }}
                        onClick={() => setSelectedNodeIdx(pt.idx)}
                      >
                        <circle
                          cx={pt.cx}
                          cy={pt.cy}
                          r={selectedNodeIdx === pt.idx ? 10 : 7.5}
                          fill={col}
                          stroke="#ffffff"
                          strokeWidth="1.8"
                        />
                        <text
                          x={pt.cx + 11}
                          y={pt.cy + 3}
                          fontSize="9"
                          fontWeight="600"
                          fill="#f8fafc"
                        >
                          P{pt.idx + 1} · {pt.tag}
                        </text>
                      </g>
                    );
                  })}

                  {/* Hypothesis / Topic Star Marker */}
                  {vectorData.hypothesisPoint && (
                    <g>
                      <circle
                        cx={vectorData.hypothesisPoint.cx}
                        cy={vectorData.hypothesisPoint.cy}
                        r="14"
                        fill="#f59e0b"
                        fillOpacity="0.25"
                        stroke="#fbbf24"
                        strokeWidth="1.5"
                      />
                      <text
                        x={vectorData.hypothesisPoint.cx}
                        y={vectorData.hypothesisPoint.cy + 4.5}
                        textAnchor="middle"
                        fontSize="13"
                        fill="#fde68a"
                      >
                        ★
                      </text>
                      <text
                        x={vectorData.hypothesisPoint.cx}
                        y={vectorData.hypothesisPoint.cy - 17}
                        textAnchor="middle"
                        fontSize="9"
                        fontWeight="700"
                        fill="#fbbf24"
                      >
                        HYPOTHESIS / GAP VECTOR
                      </text>
                    </g>
                  )}
                </svg>
              </div>
            </div>

            {/* 2B: Pairwise Cosine Similarity Heatmap */}
            <div className="analytics-card">
              <div className="analytics-card-header">
                <div>
                  <div className="analytics-card-title">
                    2B · Pairwise Grounded Cosine Similarity Matrix ({matrices.length}×{matrices.length})
                  </div>
                  <div className="text-xs text-muted">
                    Identifies high-overlap redundant papers vs. orthogonal perspectives across the corpus
                  </div>
                </div>
              </div>

              <div className="heatmap-scroll-wrap">
                <table className="similarity-heatmap-table">
                  <thead>
                    <tr>
                      <th>Paper</th>
                      {matrices.map((_, j) => (
                        <th key={`th-${j}`}>P{j + 1}</th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {vectorData.simMatrix.map((row, i) => (
                      <tr key={`row-${i}`}>
                        <td className="heatmap-row-label" title={matrices[i]?.paper_title}>
                          <strong>P{i + 1}</strong> · {shortPaperTag(matrices[i], i)}
                        </td>
                        {row.map((val, j) => {
                          const alpha = i === j ? 0.85 : Math.min(Math.max(val * 1.35, 0.08), 0.85);
                          const bg =
                            i === j
                              ? "rgba(30, 64, 175, 0.85)"
                              : `rgba(37, 99, 235, ${alpha.toFixed(2)})`;
                          const textCol = alpha > 0.45 ? "#ffffff" : "#0f172a";
                          return (
                            <td
                              key={`cell-${i}-${j}`}
                              className="heatmap-cell"
                              style={{ background: bg, color: textCol }}
                              onMouseEnter={() =>
                                setHoveredPair({
                                  i,
                                  j,
                                  sim: val,
                                  titleA: matrices[i]?.paper_title,
                                  titleB: matrices[j]?.paper_title,
                                })
                              }
                            >
                              {val.toFixed(2)}
                            </td>
                          );
                        })}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>

              <div className="analytics-inspector-box" style={{ marginTop: "0.65rem" }}>
                {hoveredPair ? (
                  <div className="text-xs">
                    <strong>
                      Cosine Similarity (P{hoveredPair.i + 1} ↔ P{hoveredPair.j + 1}):{" "}
                      {hoveredPair.sim.toFixed(3)}
                    </strong>
                    <div className="text-muted" style={{ marginTop: "0.2rem" }}>
                      P{hoveredPair.i + 1}: {hoveredPair.titleA} <br />
                      P{hoveredPair.j + 1}: {hoveredPair.titleB}
                    </div>
                  </div>
                ) : (
                  <div className="text-xs text-muted">
                    Hover any cell in the {matrices.length}×{matrices.length} matrix to inspect pairwise lexical-semantic similarity.
                  </div>
                )}
              </div>
            </div>
          </div>
        </section>
      )}

      {/* =====================================================================
          TIER 3: COCHRANE RIGOR TRAFFIC-LIGHT MATRIX & PARADIGM TIMELINE
         ===================================================================== */}
      {(tierFilter === "all" || tierFilter === "tier3") && (
        <section className="analytics-tier-section">
          <div className="analytics-tier-banner">
            <div>
              <span className="badge badge-emerald">TIER 3 · RIGOR &amp; TEMPORAL EVOLUTION</span>
              <h3 className="analytics-tier-title">
                Cochrane Risk-of-Bias &amp; Lock-4 Grounding Traffic-Light Grid + Chronological Paradigm Timeline
              </h3>
            </div>
          </div>

          <div className="analytics-two-col">
            {/* 3A: Cochrane Traffic-Light Grid */}
            <div className="analytics-card">
              <div className="analytics-card-header">
                <div>
                  <div className="analytics-card-title">
                    3A · Cochrane-Style Risk-of-Bias &amp; Lock-4 Grounding Traffic-Light Matrix
                  </div>
                  <div className="text-xs text-muted">
                    Click any dot to inspect exact verbatim quote status · Green = Verified · Blue = Scanned Visual · Amber = Unverified · Slate = Omitted
                  </div>
                </div>
              </div>

              <div className="heatmap-scroll-wrap">
                <table className="traffic-light-table">
                  <thead>
                    <tr>
                      <th>Paper</th>
                      <th>Rigor</th>
                      {GROUNDED_COLS.map((c) => (
                        <th key={c.key} title={c.label}>
                          {c.short}
                        </th>
                      ))}
                      {TRANSPARENCY_COLS.map((c) => (
                        <th key={c.key} title={c.label}>
                          {c.short}
                        </th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {matrices.map((m, idx) => {
                      const risk = m.methodological_rigor_score?.risk_level || "Medium";
                      return (
                        <tr key={`tl-${idx}`}>
                          <td className="heatmap-row-label" title={m.paper_title}>
                            <strong>P{idx + 1}</strong> · {shortPaperTag(m, idx)}
                          </td>
                          <td style={{ textAlign: "center" }}>
                            <span
                              className={`badge ${
                                risk === "Low"
                                  ? "badge-emerald"
                                  : risk === "High"
                                  ? "badge-red"
                                  : "badge-amber"
                              }`}
                            >
                              {risk}
                            </span>
                          </td>
                          {GROUNDED_COLS.map((col) => {
                            const rawClaim = m[col.key];
                            const claim =
                              typeof rawClaim === "string"
                                ? { value: rawClaim, verified: false, verification_status: "unverified" }
                                : rawClaim;
                            const hasVal = Boolean(claim?.value);
                            const isVerified = Boolean(claim?.verified);
                            const isScanned =
                              claim?.verification_status === "UNVERIFIED_SCANNED_VISUAL_EXTRACTION";
                            const dotClass = !hasVal
                              ? "dot-null"
                              : isVerified
                              ? "dot-verified"
                              : isScanned
                              ? "dot-scanned"
                              : "dot-unverified";
                            const symbol = !hasVal ? "–" : isVerified ? "✓" : isScanned ? "◉" : "!";
                            return (
                              <td
                                key={col.key}
                                style={{ textAlign: "center", cursor: "pointer" }}
                                onClick={() =>
                                  setSelectedTrafficCell({
                                    paperIdx: idx,
                                    paperTitle: m.paper_title,
                                    colLabel: col.label,
                                    status: claim?.verification_status || "NULL",
                                    page: claim?.source_page,
                                    quote: claim?.verbatim_quote,
                                  })
                                }
                              >
                                <span className={`traffic-dot ${dotClass}`}>{symbol}</span>
                              </td>
                            );
                          })}
                          {TRANSPARENCY_COLS.map((col) => {
                            const raw = extractTextVal(m[col.key]);
                            const present = Boolean(raw && raw.toLowerCase() !== "null");
                            return (
                              <td key={col.key} style={{ textAlign: "center" }}>
                                <span
                                  className={`traffic-dot ${
                                    present ? "dot-verified" : "dot-null"
                                  }`}
                                  title={present ? raw : "Omitted / Null in paper"}
                                >
                                  {present ? "✓" : "–"}
                                </span>
                              </td>
                            );
                          })}
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>

              {selectedTrafficCell && (
                <div className="analytics-inspector-box" style={{ marginTop: "0.65rem" }}>
                  <div className="flex-between">
                    <span className="font-semibold text-xs">
                      P{selectedTrafficCell.paperIdx + 1} · {selectedTrafficCell.colLabel}
                    </span>
                    <span className="badge badge-blue">
                      {selectedTrafficCell.status}
                      {selectedTrafficCell.page ? ` · Page ${selectedTrafficCell.page}` : ""}
                    </span>
                  </div>
                  <div className="text-xs text-muted" style={{ marginTop: "0.25rem" }}>
                    {selectedTrafficCell.quote
                      ? `Verbatim Anchor: "${selectedTrafficCell.quote}"`
                      : "No verbatim quote reported for this field."}
                  </div>
                </div>
              )}
            </div>

            {/* 3B: Chronological Paradigm & Study-Type Swimlane Timeline */}
            <div className="analytics-card">
              <div className="analytics-card-header">
                <div>
                  <div className="analytics-card-title">
                    3B · Chronological Study-Type &amp; Paradigm Evolution ({timelineData.minYear}–{timelineData.maxYear})
                  </div>
                  <div className="text-xs text-muted">
                    Plots publication trajectory across study paradigms · Node color reflects Cochrane rigor risk
                  </div>
                </div>
                <button
                  type="button"
                  className="btn btn-secondary btn-sm"
                  onClick={() =>
                    downloadSvgElement("svg-paradigm-timeline", "scimatrix-paradigm-timeline.svg")
                  }
                >
                  Export SVG
                </button>
              </div>

              <div className="svg-stage-wrap">
                <svg
                  id="svg-paradigm-timeline"
                  viewBox="0 0 600 320"
                  className="analytics-svg"
                >
                  <rect x="0" y="0" width="600" height="320" rx="10" fill="#f8fafc" />

                  {/* Swimlanes by Study Type */}
                  {timelineData.studyTypes.map((st, idx) => {
                    const y =
                      65 + idx * (210 / Math.max(timelineData.studyTypes.length, 1));
                    return (
                      <g key={`lane-${st}`}>
                        <line
                          x1="130"
                          y1={y}
                          x2="575"
                          y2={y}
                          stroke="#cbd5e1"
                          strokeDasharray="4 4"
                        />
                        <text
                          x="18"
                          y={y + 4}
                          fontSize="9.5"
                          fontWeight="700"
                          fill="#334155"
                        >
                          {conciseLabel(st, 2)}
                        </text>
                      </g>
                    );
                  })}

                  {/* Bottom Year Axis */}
                  <line x1="130" y1="285" x2="575" y2="285" stroke="#64748b" strokeWidth="1.5" />
                  <text x="145" y="304" fontSize="9.5" fontWeight="600" fill="#475569">
                    {timelineData.minYear}
                  </text>
                  <text
                    x="355"
                    y="304"
                    textAnchor="middle"
                    fontSize="9.5"
                    fontWeight="600"
                    fill="#475569"
                  >
                    Publication Year →
                  </text>
                  <text x="570" y="304" textAnchor="end" fontSize="9.5" fontWeight="600" fill="#475569">
                    {timelineData.maxYear}
                  </text>

                  {/* Timeline Nodes */}
                  {timelineData.items.map((item) => (
                    <g
                      key={`tl-node-${item.idx}`}
                      style={{ cursor: "pointer" }}
                      onClick={() => setSelectedNodeIdx(item.idx)}
                    >
                      <circle
                        cx={item.x}
                        cy={item.y}
                        r="11"
                        fill={riskColor(item.risk)}
                        fillOpacity="0.88"
                        stroke="#ffffff"
                        strokeWidth="2"
                      />
                      <text
                        x={item.x}
                        y={item.y + 3.5}
                        textAnchor="middle"
                        fontSize="8.5"
                        fontWeight="700"
                        fill="#ffffff"
                      >
                        P{item.idx + 1}
                      </text>
                      <text
                        x={item.x}
                        y={item.y - 14}
                        textAnchor="middle"
                        fontSize="8.5"
                        fontWeight="600"
                        fill="#1e293b"
                      >
                        {item.year}
                      </text>
                    </g>
                  ))}
                </svg>
              </div>
            </div>
          </div>
        </section>
      )}

      {(tierFilter === "all" || tierFilter === "prisma") && (
        <section className="analytics-tier-section">
          <div className="analytics-tier-banner">
            <div>
              <span className="badge badge-blue">TIER 4 · PROTOCOL &amp; BLIND-SPOT DETECTION</span>
              <h3 className="analytics-tier-title">
                PRISMA 2020 Flow Diagram &amp; Citation Snowballing
              </h3>
            </div>
          </div>

          <PrismaAndSnowballPanel
            sessionId={results?.session_id}
            projectId={results?.project_id}
            results={results}
            svgId="svg-prisma-2020-inline"
            onImportPdfUrl={onImportPdfUrl}
            onOpenBilling={onOpenBilling}
          />
        </section>
      )}
    </div>
  );
}
