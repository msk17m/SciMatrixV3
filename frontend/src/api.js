/**
 * Authenticated API client for SciMatrix SaaS.
 * Holds short-lived JWT access token in memory and silently rotates
 * HttpOnly refresh cookies on 401 or initial app boot.
 */

export const DEFAULT_MATRIX_COLUMNS = [
  { key: "paper_title", label: "1. Paper Title", category: "id", grounded: false, quick: true },
  { key: "publication_year", label: "2. Year", category: "id", grounded: false, quick: true },
  { key: "study_type", label: "3. Study Type", category: "id", grounded: false, quick: false },
  { key: "research_question", label: "4. Research Question", category: "method", grounded: true, quick: true },
  { key: "core_method_or_approach", label: "5. Core Method / Approach", category: "method", grounded: true, quick: true },
  { key: "theoretical_framework", label: "6. Theoretical Framework", category: "method", grounded: false, quick: false },
  { key: "visual_architecture_summary", label: "7. Visual Architecture (Diagrams)", category: "visual", grounded: false, quick: false },
  { key: "dataset_or_domain", label: "8. Dataset / Sample Size & Domain", category: "data", grounded: true, quick: true },
  { key: "evaluation_metrics", label: "9. Evaluation Metrics", category: "data", grounded: true, quick: false },
  { key: "baselines_compared", label: "10. Baselines Compared", category: "data", grounded: true, quick: false },
  { key: "key_results_or_findings", label: "11. Key Quantitative Results", category: "data", grounded: true, quick: true },
  { key: "key_graph_trends", label: "12. Key Graph / Plot Trends", category: "visual", grounded: false, quick: false },
  { key: "main_claimed_contribution", label: "13. Main Claimed Contribution", category: "method", grounded: true, quick: false },
  { key: "key_assumptions", label: "14. Key Assumptions", category: "rigor", grounded: true, quick: false },
  { key: "negative_results_or_failures", label: "15. Negative Results / Failures", category: "rigor", grounded: true, quick: false },
  { key: "stated_limitations", label: "16. Stated Limitations", category: "rigor", grounded: true, quick: true },
  { key: "methodological_rigor_score", label: "17. Methodological Rigor & Bias", category: "rigor", grounded: false, quick: false },
  { key: "author_future_work", label: "18. Author Future Work", category: "rigor", grounded: false, quick: false },
  { key: "artifact_urls", label: "19. Artifact URLs (Code/Data)", category: "id", grounded: false, quick: false },
  { key: "relation_to_topic", label: "20. Relation to Proposed Topic", category: "id", grounded: false, quick: true },
];

const ACCESS_TOKEN_KEY = "scimatrix_access_token";
const REFRESH_TOKEN_KEY = "scimatrix_refresh_token";
const CACHED_USER_KEY = "scimatrix_cached_user";

let accessToken = (() => {
  try {
    return localStorage.getItem(ACCESS_TOKEN_KEY) || null;
  } catch {
    return null;
  }
})();
let refreshInFlight = null;
let onAuthLostCallback = null;

export function getCachedUser() {
  try {
    const raw = localStorage.getItem(CACHED_USER_KEY);
    return raw ? JSON.parse(raw) : null;
  } catch {
    return null;
  }
}

export function setCachedUser(u) {
  try {
    if (u) {
      localStorage.setItem(CACHED_USER_KEY, JSON.stringify(u));
    } else {
      localStorage.removeItem(CACHED_USER_KEY);
    }
  } catch {
    // Ignore storage quota exceptions
  }
}

export function getRefreshToken() {
  try {
    return localStorage.getItem(REFRESH_TOKEN_KEY) || null;
  } catch {
    return null;
  }
}

export function setTokens(accessTok, refreshTok = null) {
  accessToken = accessTok || null;
  try {
    if (accessTok) {
      localStorage.setItem(ACCESS_TOKEN_KEY, accessTok);
    } else {
      localStorage.removeItem(ACCESS_TOKEN_KEY);
      localStorage.removeItem(CACHED_USER_KEY);
    }
    if (refreshTok) {
      localStorage.setItem(REFRESH_TOKEN_KEY, refreshTok);
    } else if (accessTok === null) {
      localStorage.removeItem(REFRESH_TOKEN_KEY);
    }
  } catch {
    // Ignore storage quota or private browsing exceptions
  }
}

export function setAccessToken(token, refreshToken = null) {
  setTokens(token, refreshToken);
}

export function getAccessToken() {
  return accessToken;
}

export function registerOnAuthLost(cb) {
  onAuthLostCallback = cb;
}

export class ApiError extends Error {
  constructor(message, status, payload = null) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.payload = payload;
  }
}

export const API_BASE_URL = (import.meta.env?.VITE_API_BASE_URL || "").replace(/\/+$/, "");

export function resolveApiUrl(path) {
  if (!path) return "";
  if (path.startsWith("http://") || path.startsWith("https://")) {
    return path;
  }
  const cleanPath = path.startsWith("/") ? path : `/${path}`;
  return API_BASE_URL ? `${API_BASE_URL}${cleanPath}` : cleanPath;
}

export async function refreshSessionSilently() {
  if (refreshInFlight) {
    return refreshInFlight;
  }
  refreshInFlight = (async () => {
    try {
      const storedRefresh = getRefreshToken();
      if (!storedRefresh && !accessToken) {
        return null;
      }
      const resp = await fetch(resolveApiUrl("/api/auth/refresh"), {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        credentials: "include",
        body: JSON.stringify({ refresh_token: storedRefresh || undefined }),
      });
      if (!resp.ok) {
        setTokens(null, null);
        return null;
      }
      const data = await resp.json();
      setTokens(data.access_token || null, data.refresh_token || null);
      if (data.user) {
        setCachedUser(data.user);
      }
      return data;
    } catch {
      return null;
    } finally {
      refreshInFlight = null;
    }
  })();
  return refreshInFlight;
}

export async function apiRequest(path, options = {}, allowRefresh = true) {
  const headers = new Headers(options.headers || {});
  const isFormData = options.body instanceof FormData;
  if (!isFormData && options.body && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  if (accessToken && !headers.has("Authorization")) {
    headers.set("Authorization", `Bearer ${accessToken}`);
  }

  const targetUrl = resolveApiUrl(path);
  const resp = await fetch(targetUrl, {
    ...options,
    headers,
    credentials: "include",
  });

  if (resp.status === 401 && allowRefresh && !path.startsWith("/api/auth/login") && !path.startsWith("/api/auth/refresh")) {
    const refreshed = await refreshSessionSilently();
    if (refreshed && refreshed.access_token) {
      return apiRequest(path, options, false);
    }
    if (onAuthLostCallback) {
      onAuthLostCallback();
    }
  }

  let data = null;
  const contentType = resp.headers.get("content-type") || "";
  if (contentType.includes("application/json")) {
    try {
      data = await resp.json();
    } catch {
      data = null;
    }
  }

  if (!resp.ok) {
    const detail = (data && data.detail) || `Request failed (${resp.status})`;
    throw new ApiError(detail, resp.status, data);
  }

  return data;
}

async function _fetchBlobWithAuth(path) {
  const doFetch = async () => {
    const headers = new Headers();
    if (accessToken) {
      headers.set("Authorization", `Bearer ${accessToken}`);
    }
    return fetch(resolveApiUrl(path), { method: "GET", headers, credentials: "include" });
  };

  let resp = await doFetch();
  if (resp.status === 401) {
    const refreshed = await refreshSessionSilently();
    if (refreshed && refreshed.access_token) {
      resp = await doFetch();
    } else if (onAuthLostCallback) {
      onAuthLostCallback();
    }
  }
  return resp;
}

async function _triggerBlobDownload(resp, fallbackName) {
  if (!resp.ok) {
    let msg = `Export failed (${resp.status})`;
    try {
      const errJson = await resp.json();
      if (errJson && errJson.detail) msg = errJson.detail;
    } catch {
      // ignore non-json error body
    }
    throw new ApiError(msg, resp.status);
  }

  const blob = await resp.blob();
  const disposition = resp.headers.get("content-disposition") || "";
  const match = disposition.match(/filename="?([^";]+)"?/i);
  const filename = match ? match[1] : fallbackName;

  const blobUrl = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = blobUrl;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  document.body.removeChild(link);
  setTimeout(() => URL.revokeObjectURL(blobUrl), 5000);
}

export async function downloadExportFile(sessionId, fmt) {
  const path = `/api/sessions/${encodeURIComponent(sessionId)}/export/${encodeURIComponent(fmt)}`;
  const resp = await _fetchBlobWithAuth(path);
  const extMap = { excel: "xlsx", markdown: "md", bibtex: "bib", docx: "docx" };
  const fallbackName = `research_export_${String(sessionId).slice(0, 8)}.${extMap[fmt] || fmt}`;
  await _triggerBlobDownload(resp, fallbackName);
}

export async function downloadManuscriptExport(manuscriptId, fmt) {
  const cleanFmt = String(fmt || "docx").toLowerCase().trim();
  const primaryPath = `/api/manuscripts/${encodeURIComponent(manuscriptId)}/export/${encodeURIComponent(cleanFmt)}`;
  let resp = await _fetchBlobWithAuth(primaryPath);
  if (resp.status === 404 || resp.status === 405) {
    const altPath = `/api/manuscripts/${encodeURIComponent(manuscriptId)}/export?fmt=${encodeURIComponent(cleanFmt)}`;
    resp = await _fetchBlobWithAuth(altPath);
  }
  const extMap = { docx: "docx", markdown: "md", md: "md", latex: "tex", tex: "tex", bibtex: "bib", bib: "bib", ris: "ris" };
  const fallbackName = `manuscript_${String(manuscriptId).slice(0, 8)}.${extMap[cleanFmt] || cleanFmt}`;
  await _triggerBlobDownload(resp, fallbackName);
}

export async function verifyStudentIdForm(formData) {
  try {
    return await apiRequest("/api/users/student-verify", {
      method: "POST",
      body: formData,
    });
  } catch (err) {
    if (err instanceof ApiError && err.status === 404) {
      return apiRequest("/api/billing/student-verify", {
        method: "POST",
        body: formData,
      });
    }
    throw err;
  }
}

export async function uploadLibraryBulkPdfs(files, projectId = null) {
  const formData = new FormData();
  (files || []).forEach((f) => formData.append("files", f));
  if (projectId) {
    formData.append("project_id", projectId);
  }
  const qs = projectId ? `?project_id=${encodeURIComponent(projectId)}` : "";
  return apiRequest(`/api/library/bulk-pdf${qs}`, {
    method: "POST",
    body: formData,
  });
}

export async function fetchAuthenticatedBlobUrl(path) {
  const resp = await _fetchBlobWithAuth(path);
  if (!resp.ok) {
    let msg = `Request failed (${resp.status})`;
    try {
      const errJson = await resp.json();
      if (errJson && errJson.detail) msg = errJson.detail;
    } catch {
      // ignore
    }
    throw new ApiError(msg, resp.status);
  }
  const blob = await resp.blob();
  return URL.createObjectURL(blob);
}

export async function fetchPaperVisualTableData(sessionId, paperId, assetId) {
  return apiRequest(
    `/api/sessions/${encodeURIComponent(sessionId)}/papers/${encodeURIComponent(paperId)}/visuals/${encodeURIComponent(assetId)}/table-data`
  );
}

export async function uploadProjectBulkFiles(
  projectId,
  files,
  { isConfidential = false, enrichMetadata = true } = {}
) {
  const formData = new FormData();
  (files || []).forEach((f) => formData.append("files", f));
  formData.append("is_confidential", isConfidential ? "true" : "false");
  formData.append("enrich_metadata", enrichMetadata ? "true" : "false");
  return apiRequest(`/api/projects/${encodeURIComponent(projectId)}/bulk-ingest`, {
    method: "POST",
    body: formData,
  });
}

export async function refreshProjectOaLinks(projectId) {
  return apiRequest(`/api/projects/${encodeURIComponent(projectId)}/refresh-oa-links`, {
    method: "POST",
  });
}

export async function incorporateProjectOaPdfs(projectId) {
  return apiRequest(`/api/projects/${encodeURIComponent(projectId)}/incorporate-oa-pdfs`, {
    method: "POST",
  });
}

export async function getProjectIncorporateOaStatus(projectId) {
  return apiRequest(`/api/projects/${encodeURIComponent(projectId)}/incorporate-oa-status`);
}

export async function aiAllocateProjectSections(projectId, payload = {}) {
  return apiRequest(`/api/projects/${encodeURIComponent(projectId)}/ai-allocate-sections`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function materializeProjectSection(projectId, bucketId, payload = {}) {
  return apiRequest(
    `/api/projects/${encodeURIComponent(projectId)}/sections/${encodeURIComponent(bucketId)}/materialize-session`,
    {
      method: "POST",
      body: JSON.stringify(payload),
    }
  );
}

export async function attachPdfToSectionPaper(projectId, bucketId, libraryPaperId, file) {
  const formData = new FormData();
  formData.append("library_paper_id", libraryPaperId);
  formData.append("file", file);
  return apiRequest(
    `/api/projects/${encodeURIComponent(projectId)}/sections/${encodeURIComponent(bucketId)}/attach-pdf`,
    {
      method: "POST",
      body: formData,
    }
  );
}

export async function runProjectBatchMatrices(projectId, payload = {}) {
  return apiRequest(`/api/projects/${encodeURIComponent(projectId)}/run-batch-matrices`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function getProjectBatchStatus(projectId) {
  return apiRequest(`/api/projects/${encodeURIComponent(projectId)}/batch-status`);
}

export async function fetchPublicConfig() {
  return apiRequest("/api/config/public", { method: "GET" }, false);
}

export async function fetchAdminConfig() {
  return apiRequest("/api/admin/config");
}

export async function updateAdminPackageConfig(packageCode, updates) {
  return apiRequest(`/api/admin/config/packages/${encodeURIComponent(packageCode)}`, {
    method: "PUT",
    body: JSON.stringify(updates),
  });
}

export async function updateAdminFeaturesConfig(payload) {
  return apiRequest("/api/admin/config/features", {
    method: "PUT",
    body: JSON.stringify(payload),
  });
}

export async function resetAdminConfig() {
  return apiRequest("/api/admin/config/reset", { method: "POST" });
}

export async function fetchAdminAiRouter() {
  return apiRequest("/api/admin/ai-router");
}

export async function updateAdminAiRouter(payload) {
  return apiRequest("/api/admin/ai-router", {
    method: "PUT",
    body: JSON.stringify(payload),
  });
}

export async function testAdminAiRouter(payload = {}) {
  return apiRequest("/api/admin/ai-router/test", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

let razorpayScriptPromise = null;

export function loadRazorpayCheckoutScript() {
  if (typeof window !== "undefined" && window.Razorpay) {
    return Promise.resolve(true);
  }
  if (razorpayScriptPromise) {
    return razorpayScriptPromise;
  }
  razorpayScriptPromise = new Promise((resolve) => {
    const script = document.createElement("script");
    script.src = "https://checkout.razorpay.com/v1/checkout.js";
    script.async = true;
    script.onload = () => resolve(true);
    script.onerror = () => {
      razorpayScriptPromise = null;
      resolve(false);
    };
    document.body.appendChild(script);
  });
  return razorpayScriptPromise;
}
