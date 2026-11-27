"""Zero-LLM CPU Retrieval Indexing, BM25/Cosine Ranking, Snippet Extraction & TF-IDF Sub-Topic Clustering."""

from collections import Counter
import json
import math
import re
from typing import Any, Dict, List, Optional, Set, Tuple

from sqlalchemy.orm import Session

from backend.models import (
    LibraryPaperModel,
    PaperModel,
    PaperPassageModel,
    SessionModel,
)
from backend.services.citation_service import generate_cite_key

_STOPWORDS: Set[str] = {
    "a", "about", "above", "after", "again", "against", "all", "also", "am", "an", "and",
    "any", "are", "as", "at", "be", "because", "been", "before", "being", "below", "between",
    "both", "but", "by", "can", "could", "did", "do", "does", "doing", "down", "during",
    "each", "few", "for", "from", "further", "had", "has", "have", "having", "he", "her",
    "here", "hers", "herself", "him", "himself", "his", "how", "however", "i", "if", "in",
    "into", "is", "it", "its", "itself", "just", "may", "me", "might", "more", "most",
    "must", "my", "myself", "no", "nor", "not", "now", "of", "off", "on", "once", "only",
    "or", "other", "our", "ours", "ourselves", "out", "over", "own", "paper", "propose",
    "proposed", "results", "same", "she", "should", "show", "shows", "so", "some", "study",
    "such", "than", "that", "the", "their", "theirs", "them", "themselves", "then", "there",
    "these", "they", "this", "those", "through", "to", "too", "under", "until", "up",
    "use", "used", "using", "very", "was", "we", "were", "what", "when", "where", "which",
    "while", "who", "whom", "why", "will", "with", "would", "you", "your", "yours",
}

_SECTION_HINT_RE = re.compile(
    r"^(?:\d+(?:\.\d+)*\.?\s*)?(abstract|introduction|background|related work|methodology|methods|"
    r"experimental setup|experiments|results|evaluation|discussion|limitations|conclusion|future work|appendix)\b",
    re.IGNORECASE,
)


def _tokenize(text: str, drop_stopwords: bool = True) -> List[str]:
    """Extracts lowercase alphanumeric/scientific tokens."""
    if not text:
        return []
    tokens = re.findall(r"[a-z0-9]+(?:[-_.][a-z0-9]+)*", text.lower())
    if not drop_stopwords:
        return tokens
    return [t for t in tokens if len(t) >= 2 and t not in _STOPWORDS]


def _detect_section_hint(text: str) -> Optional[str]:
    for line in (text or "").splitlines()[:5]:
        cleaned = line.strip()
        m = _SECTION_HINT_RE.match(cleaned)
        if m:
            return m.group(1).strip().title()
    return None


def _best_window_on_page(page_text: str, query_tokens: Set[str], max_chars: int) -> str:
    """Slices a `<= max_chars` window centered around the densest cluster of query tokens."""
    cleaned = (page_text or "").strip()
    if len(cleaned) <= max_chars:
        return cleaned

    if not query_tokens:
        return cleaned[:max_chars].rstrip()

    step = max(120, max_chars // 4)
    best_start = 0
    best_hits = -1
    lowered = cleaned.lower()
    for start in range(0, max(1, len(cleaned) - max_chars + 1), step):
        window = lowered[start : start + max_chars]
        w_tokens = set(_tokenize(window, drop_stopwords=True))
        hits = len(query_tokens & w_tokens)
        if hits > best_hits:
            best_hits = hits
            best_start = start

    # Expand slightly to word boundaries
    end = min(len(cleaned), best_start + max_chars)
    if best_start > 0:
        space_pos = cleaned.find(" ", best_start)
        if space_pos != -1 and space_pos - best_start < 40 and end - space_pos >= max_chars // 2:
            best_start = space_pos + 1
    return cleaned[best_start:end].strip()


def extract_top_snippets_for_query(
    page_texts: Dict[str, str],
    query: str,
    max_snippets: int = 3,
    max_chars_per_snippet: int = 1200,
) -> List[Dict[str, Any]]:
    """
    Stage 1 CPU BM25/keyword scorer over 1-based `page_texts`.
    Falls back to the first non-empty pages when keyword overlap is 0 so scanned/short docs still work.
    """
    if not page_texts or max_snippets <= 0:
        return []

    sorted_pages: List[Tuple[int, str]] = []
    for raw_k, raw_txt in page_texts.items():
        txt = (raw_txt or "").strip()
        if not txt:
            continue
        p_num = int(raw_k) if str(raw_k).isdigit() else 1
        sorted_pages.append((p_num, txt))
    sorted_pages.sort(key=lambda item: item[0])

    if not sorted_pages:
        return []

    q_tokens = _tokenize(query, drop_stopwords=True)
    if not q_tokens:
        q_tokens = _tokenize(query, drop_stopwords=False)
    q_set = set(q_tokens)
    q_counts = Counter(q_tokens)
    query_lower = (query or "").strip().lower()

    doc_tokens_list = [_tokenize(txt, drop_stopwords=True) for _, txt in sorted_pages]
    n_docs = len(sorted_pages)
    avg_dl = sum(len(dt) for dt in doc_tokens_list) / max(1, n_docs) or 1.0

    df: Counter = Counter()
    for dt in doc_tokens_list:
        for term in set(dt):
            df[term] += 1

    k1 = 1.5
    b = 0.75
    scored: List[Tuple[float, int, str]] = []

    for (p_num, txt), dt in zip(sorted_pages, doc_tokens_list):
        if not dt or not q_set:
            continue
        tf = Counter(dt)
        dl = len(dt)
        bm25 = 0.0
        overlap = 0
        for term, q_freq in q_counts.items():
            f = tf.get(term, 0)
            if f <= 0:
                continue
            overlap += 1
            idf = math.log(1.0 + (n_docs - df[term] + 0.5) / (df[term] + 0.5))
            denom = f + k1 * (1.0 - b + b * (dl / avg_dl))
            bm25 += idf * ((f * (k1 + 1.0)) / max(1e-9, denom)) * (1.0 + 0.1 * (q_freq - 1))

        if overlap > 0 and query_lower and len(query_lower) >= 4 and query_lower in txt.lower():
            bm25 += 2.5

        if overlap > 0:
            scored.append((bm25, p_num, txt))

    if not scored:
        # Fallback to first non-empty pages so scanned or sparse documents remain inspectable
        return [
            {
                "page": p_num,
                "text": txt[:max_chars_per_snippet].strip(),
                "score": 0.0,
            }
            for p_num, txt in sorted_pages[:max_snippets]
        ]

    scored.sort(key=lambda item: (-item[0], item[1]))
    results: List[Dict[str, Any]] = []
    for score, p_num, txt in scored[:max_snippets]:
        snippet = _best_window_on_page(txt, q_set, max_chars_per_snippet)
        results.append({
            "page": p_num,
            "text": snippet,
            "score": round(float(score), 4),
        })
    return results


def _chunk_words(text: str, window_words: int = 200, stride_words: int = 160) -> List[str]:
    words = (text or "").split()
    if not words:
        return []
    if len(words) <= window_words:
        return [" ".join(words)]
    chunks: List[str] = []
    start = 0
    while start < len(words):
        end = min(len(words), start + window_words)
        chunks.append(" ".join(words[start:end]))
        if end >= len(words):
            break
        start += stride_words
    return chunks


def index_library_paper_passages(
    db: Session,
    lib_paper: LibraryPaperModel,
    page_texts: Dict[str, str],
    abstract: str = "",
) -> int:
    """
    Splits 1-based `page_texts` (and optional abstract) into ~180–220 word overlapping passages
    inside `PaperPassageModel` at zero LLM cost. Idempotent per `library_paper_id`.
    """
    db.query(PaperPassageModel).filter(PaperPassageModel.library_paper_id == lib_paper.id).delete()

    rows_to_add: List[PaperPassageModel] = []
    chunk_idx = 0

    sorted_pages = sorted(
        (page_texts or {}).items(),
        key=lambda item: int(item[0]) if str(item[0]).isdigit() else 0,
    )

    for raw_pnum, raw_txt in sorted_pages:
        txt = (raw_txt or "").strip()
        if not txt:
            continue
        p_num = int(raw_pnum) if str(raw_pnum).isdigit() else 1
        hint = _detect_section_hint(txt)
        for chunk in _chunk_words(txt, window_words=200, stride_words=160):
            rows_to_add.append(
                PaperPassageModel(
                    library_paper_id=lib_paper.id,
                    user_id=lib_paper.user_id,
                    source_page=p_num,
                    chunk_index=chunk_idx,
                    section_hint=hint,
                    passage_text=chunk,
                    token_count=len(chunk.split()),
                )
            )
            chunk_idx += 1

    abs_clean = (abstract or lib_paper.abstract or "").strip()
    if abs_clean and (not rows_to_add or abs_clean[:60].lower() not in rows_to_add[0].passage_text.lower()):
        for chunk in _chunk_words(abs_clean, window_words=200, stride_words=160):
            rows_to_add.append(
                PaperPassageModel(
                    library_paper_id=lib_paper.id,
                    user_id=lib_paper.user_id,
                    source_page=1,
                    chunk_index=chunk_idx,
                    section_hint="Abstract",
                    passage_text=chunk,
                    token_count=len(chunk.split()),
                )
            )
            chunk_idx += 1

    if rows_to_add:
        db.add_all(rows_to_add)
    db.flush()
    return len(rows_to_add)


def _extract_matrix_tldr(matrix_dict: Dict[str, Any]) -> Optional[str]:
    parts: List[str] = []
    for key in ("main_claimed_contribution", "key_results_or_findings", "core_method_or_approach"):
        val = matrix_dict.get(key)
        if isinstance(val, dict) and val.get("value"):
            parts.append(str(val["value"]).strip())
        elif isinstance(val, str) and val.strip():
            parts.append(val.strip())
    return " ".join(parts)[:800] if parts else None


def sync_session_paper_to_library(
    db: Session,
    user_id: str,
    session_obj: Optional[SessionModel],
    paper_row: PaperModel,
    matrix_dict: Optional[Dict[str, Any]] = None,
    page_texts: Optional[Dict[str, str]] = None,
) -> LibraryPaperModel:
    """
    Idempotently upserts a Tier 1 Matrix paper into `LibraryPaperModel` and indexes its passages.
    Falls back to `paper_row.matrix_json` and `paper_row.page_texts_json` if omitted by callers.
    """
    import uuid

    if matrix_dict is None:
        try:
            matrix_dict = json.loads(paper_row.matrix_json) if paper_row.matrix_json else {}
        except (ValueError, TypeError):
            matrix_dict = {}
    if page_texts is None:
        try:
            page_texts = json.loads(paper_row.page_texts_json) if paper_row.page_texts_json else {}
        except (ValueError, TypeError):
            page_texts = {}

    raw_doi = (matrix_dict.get("doi") or "").strip()
    clean_doi = re.sub(r"^https?://(?:dx\.)?doi\.org/", "", raw_doi, flags=re.IGNORECASE).strip() or None
    title = str(matrix_dict.get("paper_title") or paper_row.filename or "Untitled Paper").strip()[:500]
    authors = matrix_dict.get("authors") if isinstance(matrix_dict.get("authors"), list) else []
    pub_year = matrix_dict.get("publication_year")
    venue = str(matrix_dict.get("venue") or "").strip()[:300] or None
    is_conf = bool((session_obj.is_confidential if session_obj else False) or paper_row.is_confidential)
    proj_id = session_obj.project_id if session_obj else None
    sess_id = session_obj.id if session_obj else paper_row.session_id

    existing: Optional[LibraryPaperModel] = None
    if paper_row.file_sha256:
        existing = (
            db.query(LibraryPaperModel)
            .filter(
                LibraryPaperModel.user_id == user_id,
                LibraryPaperModel.file_sha256 == paper_row.file_sha256,
            )
            .first()
        )
    if not existing and clean_doi:
        doi_matches = (
            db.query(LibraryPaperModel)
            .filter(
                LibraryPaperModel.user_id == user_id,
                LibraryPaperModel.doi == clean_doi,
            )
            .all()
        )
        norm_new = re.sub(r"[^a-z0-9]", "", title.lower())
        for cand in doi_matches:
            norm_cand = re.sub(r"[^a-z0-9]", "", (cand.title or "").lower())
            # Upgrade Tier-2/3 metadata stubs via DOI or match exact title/hash, without collapsing distinct PDFs
            if not cand.file_sha256 or cand.file_sha256 == paper_row.file_sha256 or norm_cand == norm_new:
                existing = cand
                break

    matrix_str = json.dumps(matrix_dict, ensure_ascii=False)
    tldr = _extract_matrix_tldr(matrix_dict)

    if existing:
        existing.tier = "tier1_matrix"
        existing.title = title
        if authors:
            existing.authors_json = json.dumps(authors, ensure_ascii=False)
        if pub_year:
            existing.publication_year = int(pub_year)
        if venue:
            existing.venue = venue
        if clean_doi:
            existing.doi = clean_doi
        if not existing.project_id and proj_id:
            existing.project_id = proj_id
        existing.file_sha256 = paper_row.file_sha256 or existing.file_sha256
        existing.is_confidential = existing.is_confidential or is_conf
        existing.matrix_json = matrix_str
        if tldr and not existing.tldr:
            existing.tldr = tldr
        existing.source_session_id = sess_id
        lib_paper = existing
    else:
        existing_keys = {
            row[0]
            for row in db.query(LibraryPaperModel.cite_key)
            .filter(LibraryPaperModel.user_id == user_id)
            .all()
            if row[0]
        }
        cite_key = generate_cite_key(title, authors, pub_year, existing_keys=existing_keys)
        lib_paper = LibraryPaperModel(
            id=str(uuid.uuid4()),
            user_id=user_id,
            project_id=proj_id,
            tier="tier1_matrix",
            cite_key=cite_key,
            title=title,
            authors_json=json.dumps(authors, ensure_ascii=False) if authors else None,
            publication_year=int(pub_year) if pub_year else None,
            venue=venue,
            doi=clean_doi,
            file_sha256=paper_row.file_sha256,
            is_confidential=is_conf,
            matrix_json=matrix_str,
            tldr=tldr,
            source_session_id=sess_id,
        )
        db.add(lib_paper)

    db.flush()
    index_library_paper_passages(db, lib_paper, page_texts, abstract=lib_paper.abstract or "")
    return lib_paper


def _synthetic_candidates_for_paper(lib_paper: LibraryPaperModel) -> List[Dict[str, Any]]:
    """Builds fallback retrieval text from abstract/TLDR/matrix for Tier 3 or unchunked papers."""
    candidates: List[Dict[str, Any]] = []
    if lib_paper.abstract and lib_paper.abstract.strip():
        candidates.append({
            "source_page": 1,
            "section_hint": "Abstract",
            "passage_text": lib_paper.abstract.strip(),
        })
    if lib_paper.tldr and lib_paper.tldr.strip():
        candidates.append({
            "source_page": 1,
            "section_hint": "Summary",
            "passage_text": lib_paper.tldr.strip(),
        })
    if lib_paper.matrix_json:
        try:
            m = json.loads(lib_paper.matrix_json)
            for field in (
                "research_question",
                "core_method_or_approach",
                "key_results_or_findings",
                "main_claimed_contribution",
                "stated_limitations",
            ):
                val = m.get(field)
                if isinstance(val, dict) and (val.get("verbatim_quote") or val.get("value")):
                    txt = val.get("verbatim_quote") or val.get("value")
                    candidates.append({
                        "source_page": int(val.get("source_page") or 1),
                        "section_hint": field.replace("_", " ").title(),
                        "passage_text": str(txt).strip(),
                    })
        except (ValueError, TypeError):
            pass
    return candidates


def retrieve_top_candidate_passages(
    db: Session,
    user_id: str,
    sentence: str,
    project_id: Optional[str] = None,
    session_id: Optional[str] = None,
    top_k: int = 8,
) -> List[Dict[str, Any]]:
    """
    Stage 1 CPU BM25 + token-cosine ranker across `PaperPassageModel` and `LibraryPaperModel`
    abstracts/TLDRs/matrices. Zero LLM cost.
    """
    lib_q = db.query(LibraryPaperModel).filter(LibraryPaperModel.user_id == user_id)
    if project_id:
        lib_q = lib_q.filter(LibraryPaperModel.project_id == project_id)
    elif session_id:
        sess_papers = lib_q.filter(LibraryPaperModel.source_session_id == session_id).all()
        if sess_papers:
            lib_papers = sess_papers
        else:
            sess_obj = (
                db.query(SessionModel)
                .filter(SessionModel.id == session_id, SessionModel.user_id == user_id)
                .first()
            )
            if sess_obj and sess_obj.project_id:
                lib_papers = (
                    db.query(LibraryPaperModel)
                    .filter(
                        LibraryPaperModel.user_id == user_id,
                        LibraryPaperModel.project_id == sess_obj.project_id,
                    )
                    .all()
                )
            else:
                lib_papers = db.query(LibraryPaperModel).filter(LibraryPaperModel.user_id == user_id).all()
        lib_q = None
    if lib_q is not None:
        lib_papers = lib_q.all()

    if not lib_papers:
        return []

    paper_by_id: Dict[str, LibraryPaperModel] = {p.id: p for p in lib_papers}
    passages = (
        db.query(PaperPassageModel)
        .filter(
            PaperPassageModel.user_id == user_id,
            PaperPassageModel.library_paper_id.in_(list(paper_by_id.keys())),
        )
        .all()
    )

    docs: List[Dict[str, Any]] = []
    papers_with_passages: Set[str] = set()
    for pas in passages:
        lp = paper_by_id.get(pas.library_paper_id)
        if not lp:
            continue
        papers_with_passages.add(lp.id)
        docs.append({
            "paper": lp,
            "source_page": int(pas.source_page or 1),
            "section_hint": pas.section_hint,
            "passage_text": pas.passage_text,
        })

    for lp in lib_papers:
        synth_items = _synthetic_candidates_for_paper(lp)
        if lp.id not in papers_with_passages:
            for item in synth_items:
                docs.append({"paper": lp, **item})
        elif lp.tldr:
            docs.append({
                "paper": lp,
                "source_page": 1,
                "section_hint": "TLDR",
                "passage_text": lp.tldr.strip(),
            })

    if not docs:
        return []

    q_tokens = _tokenize(sentence, drop_stopwords=True) or _tokenize(sentence, drop_stopwords=False)
    q_counts = Counter(q_tokens)
    q_norm = math.sqrt(sum(c * c for c in q_counts.values())) or 1.0

    doc_tokens_list: List[List[str]] = []
    for d in docs:
        lp = d["paper"]
        combined_txt = f"{lp.title} {d['passage_text']}"
        doc_tokens_list.append(_tokenize(combined_txt, drop_stopwords=True))

    n_docs = len(docs)
    avg_dl = sum(len(dt) for dt in doc_tokens_list) / max(1, n_docs) or 1.0
    df: Counter = Counter()
    for dt in doc_tokens_list:
        for t in set(dt):
            df[t] += 1

    k1 = 1.5
    b = 0.75
    scored: List[Tuple[float, int, Dict[str, Any]]] = []
    for idx, (d, dt) in enumerate(zip(docs, doc_tokens_list)):
        if not dt or not q_counts:
            continue
        tf = Counter(dt)
        dl = len(dt)
        bm25 = 0.0
        dot = 0.0
        d_norm_sq = 0.0
        for t, f in tf.items():
            idf = math.log(1.0 + (n_docs - df[t] + 0.5) / (df[t] + 0.5))
            w_d = f * idf
            d_norm_sq += w_d * w_d
            if t in q_counts:
                dot += w_d * (q_counts[t] * idf)
                denom = f + k1 * (1.0 - b + b * (dl / avg_dl))
                bm25 += idf * ((f * (k1 + 1.0)) / max(1e-9, denom))
        d_norm = math.sqrt(d_norm_sq) or 1.0
        cosine = dot / (q_norm * d_norm)
        hybrid = bm25 + 3.0 * cosine
        if hybrid > 0.0:
            scored.append((hybrid, idx, d))

    # Fallback: if zero lexical overlap, still surface top papers by title/abstract so Stage 2 isn't starved
    if not scored:
        for idx, d in enumerate(docs[:top_k]):
            scored.append((0.01, idx, d))

    scored.sort(key=lambda item: (-item[0], item[1]))

    results: List[Dict[str, Any]] = []
    per_paper_counts: Counter = Counter()
    seen_texts: Set[Tuple[str, str]] = set()
    for score, _, d in scored:
        lp = d["paper"]
        sig = (lp.id, d["passage_text"][:120])
        if sig in seen_texts:
            continue
        if per_paper_counts[lp.id] >= 2 and len(paper_by_id) >= 4:
            continue
        seen_texts.add(sig)
        per_paper_counts[lp.id] += 1

        authors: List[str] = []
        if lp.authors_json:
            try:
                parsed = json.loads(lp.authors_json)
                if isinstance(parsed, list):
                    authors = [str(a) for a in parsed]
            except (ValueError, TypeError):
                pass

        results.append({
            "library_paper_id": lp.id,
            "cite_key": lp.cite_key,
            "title": lp.title,
            "authors": authors,
            "publication_year": lp.publication_year,
            "tier": lp.tier,
            "source_page": d["source_page"],
            "section_hint": d["section_hint"],
            "passage_text": d["passage_text"],
            "score": round(float(score), 4),
        })
        if len(results) >= top_k:
            break

    return results


def _cosine_sparse(v1: Dict[str, float], v2: Dict[str, float]) -> float:
    if not v1 or not v2:
        return 0.0
    if len(v1) > len(v2):
        v1, v2 = v2, v1
    return sum(val * v2.get(k, 0.0) for k, val in v1.items())


def _normalize_vec(vec: Dict[str, float]) -> Dict[str, float]:
    norm = math.sqrt(sum(v * v for v in vec.values()))
    if norm <= 1e-12:
        return {}
    return {k: v / norm for k, v in vec.items()}


def _build_bucket_label(
    members: List[Dict[str, Any]],
    member_vecs: List[Dict[str, float]],
    bucket_idx: int,
) -> Tuple[str, List[str]]:
    agg: Counter = Counter()
    for vec in member_vecs:
        for term, weight in vec.items():
            if len(term) >= 3 and not term.isdigit():
                agg[term] += weight
    top_terms = [t for t, _ in agg.most_common(3)]
    if top_terms:
        pretty = " & ".join(t.upper() if len(t) <= 4 and t.isalpha() else t.title() for t in top_terms[:2])
        return f"Sub-Topic {bucket_idx}: {pretty}", top_terms
    first_title = str(members[0].get("title") or members[0].get("paper_title") or f"Cluster {bucket_idx}")
    return f"Sub-Topic {bucket_idx}: {first_title[:38]}", []


def cluster_papers_into_subtopics(
    papers: List[Dict[str, Any]],
    max_bucket_size: int = 20,
) -> List[Dict[str, Any]]:
    """
    Deterministic CPU TF-IDF Spherical K-Means clustering with strict capacity enforcement
    so every sub-topic bucket holds `<= max_bucket_size` papers.
    """
    if not papers:
        return []

    cap = max(1, int(max_bucket_size))
    n = len(papers)
    if n == 1:
        p = papers[0]
        pid = p.get("id") or p.get("library_paper_id") or p.get("cite_key") or "paper_1"
        title = str(p.get("title") or p.get("paper_title") or "Paper 1")
        kws = _tokenize(title, drop_stopwords=True)[:3]
        return [{
            "bucket_id": "bucket_1",
            "subtopic_title": f"Sub-Topic 1: {title[:42]}",
            "rationale": "Single-paper sub-topic bucket.",
            "paper_count": 1,
            "paper_ids": [pid],
            "papers": [p],
            "top_keywords": kws,
            "suggested_paper_cap": cap,
        }]

    # Build weighted TF vectors (title x2, tags x2, abstract/tldr/venue x1)
    doc_tfs: List[Counter] = []
    df: Counter = Counter()
    for p in papers:
        title = str(p.get("title") or p.get("paper_title") or "")
        abstract = str(p.get("abstract") or "")
        tldr = str(p.get("tldr") or "")
        venue = str(p.get("venue") or "")
        tags = p.get("tags") or []
        tags_str = " ".join(str(t) for t in tags) if isinstance(tags, list) else str(tags)

        t_tokens = _tokenize(title, drop_stopwords=True) * 2 + _tokenize(tags_str, drop_stopwords=True) * 2
        body_tokens = _tokenize(f"{abstract} {tldr} {venue}", drop_stopwords=True)
        all_tokens = t_tokens + body_tokens
        if not all_tokens:
            all_tokens = _tokenize(title, drop_stopwords=False) or ["untitled"]
        tf = Counter(all_tokens)
        doc_tfs.append(tf)
        for term in tf:
            df[term] += 1

    vecs: List[Dict[str, float]] = []
    for tf in doc_tfs:
        weighted = {
            term: (1.0 + math.log(cnt)) * (math.log((n + 1.0) / (df[term] + 1.0)) + 1.0)
            for term, cnt in tf.items()
        }
        vecs.append(_normalize_vec(weighted))

    min_k = math.ceil(n / cap)
    if n <= cap:
        target_k = max(min_k, min(4, n // 3)) if n >= 6 else min_k
    else:
        target_k = max(min_k, min(12, math.ceil(n / max(4, cap // 2))))
    target_k = max(1, min(n, target_k))

    # Deterministic farthest-first medoid seeding
    seed_indices: List[int] = [0]
    while len(seed_indices) < target_k:
        best_idx = -1
        lowest_max_sim = float("inf")
        for idx in range(n):
            if idx in seed_indices:
                continue
            max_sim = max(_cosine_sparse(vecs[idx], vecs[s]) for s in seed_indices)
            if max_sim < lowest_max_sim:
                lowest_max_sim = max_sim
                best_idx = idx
        if best_idx == -1:
            break
        seed_indices.append(best_idx)

    centroids: List[Dict[str, float]] = [dict(vecs[i]) for i in seed_indices]

    # Spherical K-Means iterations (unconstrained)
    assignments = [0] * n
    for _ in range(6):
        buckets_tmp: List[List[int]] = [[] for _ in range(len(centroids))]
        for idx in range(n):
            sims = [_cosine_sparse(vecs[idx], c) for c in centroids]
            best_c = max(range(len(centroids)), key=lambda ci: (sims[ci], -ci))
            assignments[idx] = best_c
            buckets_tmp[best_c].append(idx)

        new_centroids: List[Dict[str, float]] = []
        for ci, member_idxs in enumerate(buckets_tmp):
            if not member_idxs:
                new_centroids.append(centroids[ci])
                continue
            acc: Counter = Counter()
            for mi in member_idxs:
                for term, val in vecs[mi].items():
                    acc[term] += val
            new_centroids.append(_normalize_vec(dict(acc)))
        centroids = new_centroids

    # Capacity-constrained greedy assignment (strictly <= cap per bucket)
    ranked_pairs: List[Tuple[int, int, float]] = []
    for idx in range(n):
        sims = sorted(
            [(ci, _cosine_sparse(vecs[idx], c)) for ci, c in enumerate(centroids)],
            key=lambda x: (-x[1], x[0]),
        )
        margin = sims[0][1] - (sims[1][1] if len(sims) > 1 else 0.0)
        ranked_pairs.append((idx, sims[0][0], margin))

    # Assign high-margin papers first so core representatives stay together
    ranked_pairs.sort(key=lambda item: (-item[2], item[0]))
    final_buckets: List[List[int]] = [[] for _ in range(len(centroids))]
    for idx, _, _ in ranked_pairs:
        sims = sorted(
            [(ci, _cosine_sparse(vecs[idx], c)) for ci, c in enumerate(centroids)],
            key=lambda x: (-x[1], x[0]),
        )
        placed = False
        for ci, _ in sims:
            if len(final_buckets[ci]) < cap:
                final_buckets[ci].append(idx)
                placed = True
                break
        if not placed:
            final_buckets.append([idx])

    # Drop empty buckets and verify strict `<= cap` invariant
    non_empty = [sorted(b) for b in final_buckets if b]
    bounded_buckets: List[List[int]] = []
    for b in non_empty:
        for start in range(0, len(b), cap):
            bounded_buckets.append(b[start : start + cap])

    out: List[Dict[str, Any]] = []
    for b_idx, member_idxs in enumerate(bounded_buckets, start=1):
        member_papers = [papers[i] for i in member_idxs]
        member_vecs = [vecs[i] for i in member_idxs]
        label, top_terms = _build_bucket_label(member_papers, member_vecs, b_idx)
        paper_ids = [
            p.get("id") or p.get("library_paper_id") or p.get("cite_key") or f"paper_{idx}"
            for idx, p in zip(member_idxs, member_papers)
        ]
        terms_str = ", ".join(top_terms) if top_terms else "general topic similarity"
        out.append({
            "bucket_id": f"bucket_{b_idx}",
            "subtopic_title": label,
            "rationale": f"Clustered {len(member_papers)} papers by TF-IDF similarity ({terms_str}).",
            "paper_count": len(member_papers),
            "paper_ids": paper_ids,
            "papers": member_papers,
            "top_keywords": top_terms,
            "suggested_paper_cap": cap,
        })
    return out
