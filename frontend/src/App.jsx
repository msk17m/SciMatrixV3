import React, { Suspense, lazy, useEffect, useRef, useState } from "react";
import {
  ApiError,
  DEFAULT_MATRIX_COLUMNS,
  apiRequest,
  fetchPublicConfig,
  getAccessToken,
  getCachedUser,
  getRefreshToken,
  refreshSessionSilently,
  registerOnAuthLost,
  resolveApiUrl,
  setAccessToken,
  setCachedUser,
} from "./api";
import AboutContactModal from "./components/AboutContactModal";
import AuthModal from "./components/AuthModal";
import FaqSection from "./components/FaqSection";
import GuidedStartCanvas from "./components/GuidedStartCanvas";
import IngestionModal from "./components/IngestionModal";
import InspectorStudioRail from "./components/InspectorStudioRail";
import LandingView from "./components/LandingView";
import SetupPanel from "./components/SetupPanel";
import SourcesRail from "./components/SourcesRail";

const AccountModal = lazy(() => import("./components/AccountModal"));
const AdminConsole = lazy(() => import("./components/AdminConsole"));
const AnalyticsPanel = lazy(() => import("./components/AnalyticsPanel"));
const BillingModal = lazy(() => import("./components/BillingModal"));
const ChaiRunnerGame = lazy(() => import("./components/ChaiRunnerGame"));
const ExportBar = lazy(() => import("./components/ExportBar"));
const HistoryDrawer = lazy(() => import("./components/HistoryDrawer"));
const HypothesisPanel = lazy(() => import("./components/HypothesisPanel"));
const LegalModal = lazy(() => import("./components/LegalModal"));
const ManuscriptStudio = lazy(() => import("./components/ManuscriptStudio"));
const MatrixTable = lazy(() => import("./components/MatrixTable"));
const PrismaAndSnowballPanel = lazy(() => import("./components/PrismaAndSnowballPanel"));
const ProjectOverviewPanel = lazy(() => import("./components/ProjectOverviewPanel"));
const ProjectSubtopicBoard = lazy(() => import("./components/ProjectSubtopicBoard"));
const ReferenceLibraryDrawer = lazy(() => import("./components/ReferenceLibraryDrawer"));
const SynthesisPanel = lazy(() => import("./components/SynthesisPanel"));

function getInitials(user) {
  const name = (user?.full_name || user?.email || "U").trim();
  const parts = name.split(/[\s@._-]+/).filter(Boolean);
  if (parts.length >= 2) return (parts[0][0] + parts[1][0]).toUpperCase();
  return name.slice(0, 2).toUpperCase();
}

export default function App() {
  const [user, setUserState] = useState(() => getCachedUser());
  const [booting, setBooting] = useState(() => Boolean(!getCachedUser() && (getRefreshToken() || getAccessToken())));

  const setUser = (nextUser) => {
    setUserState(nextUser);
    setCachedUser(nextUser);
  };

  const isAdmin =
    user?.role === "admin" ||
    ["saqibkhan17may@gmail.com", "aazib12j@gmail.com", "mdsqkhan@gmail.com"].includes(
      (user?.email || "").toLowerCase().trim()
    );

  const [schemaColumns, setSchemaColumns] = useState(DEFAULT_MATRIX_COLUMNS);
  const [platformConfig, setPlatformConfig] = useState(null);

  // Modals & Drawers
  const [authModal, setAuthModal] = useState(null); // { mode, resetToken } | null
  const [showBilling, setShowBilling] = useState(false);
  const [paymentReturnTxnid, setPaymentReturnTxnid] = useState("");
  const [showHistory, setShowHistory] = useState(false);
  const [showProjects, setShowProjects] = useState(false);
  const [showLibrary, setShowLibrary] = useState(false);
  const [showPrismaSnowball, setShowPrismaSnowball] = useState(false);
  const [showAccount, setShowAccount] = useState(false);
  const [showAdmin, setShowAdmin] = useState(false);
  const [aboutContactTab, setAboutContactTab] = useState(null); // "about" | "contact" | null
  const [legalDoc, setLegalDoc] = useState(null); // "terms" | "privacy" | "refunds" | null
  const [ingestionModal, setIngestionModal] = useState({
    open: false,
    initialTab: "upload",
    workType: "matrix",
    matrixMode: "full",
    projectStrategy: "auto",
  });
  const [advancedStudioOpen, setAdvancedStudioOpen] = useState(false);
  const [useClassicSetup, setUseClassicSetup] = useState(false);
  const [homeResetKey, setHomeResetKey] = useState(0);
  const [recentSessions, setRecentSessions] = useState([]);

  const handleGoHome = () => {
    setLeftRailOpen(false);
    setRightRailOpen(false);
    setAboutContactTab(null);
    setUseClassicSetup(false);
    setIngestionModal((prev) => ({ ...prev, open: false }));
    setHomeResetKey((k) => k + 1);
    if (user) {
      setViewMode("upload");
    }
    try {
      window.scrollTo({ top: 0, behavior: "smooth" });
    } catch {
      window.scrollTo(0, 0);
    }
  };

  // 3-Pane Studio Shell State (Full-Width by default so Matrix & Manuscript get 100% screen)
  const [leftRailOpen, setLeftRailOpen] = useState(false);
  const [rightRailOpen, setRightRailOpen] = useState(false);
  const [selectedPaperIdx, setSelectedPaperIdx] = useState(0);
  const [selectedQuote, setSelectedQuote] = useState(null);
  const [showCustomExplorer, setShowCustomExplorer] = useState(false);
  const [userMenuOpen, setUserMenuOpen] = useState(false);
  const userMenuRef = useRef(null);
  const initialUrlViewRef = useRef((() => {
    try {
      return new URLSearchParams(window.location.search).get("view") || "";
    } catch {
      return "";
    }
  })());

  // Banners
  const [banner, setBanner] = useState(null); // { type, text }

  // Research Session & Project State
  const [mode, setMode] = useState("full");
  const [topic, setTopic] = useState("");
  const [sessionId, setSessionId] = useState(null);
  const [papers, setPapers] = useState([]);
  const [results, setResults] = useState(null);
  const [viewMode, setViewMode] = useState("upload"); // "upload" | "workspace"
  const [activeTab, setActiveTab] = useState("matrix"); // "matrix" | "synthesis" | "hypothesis" | "analytics" | "manuscript" | "faq"
  const [isConfidential, setIsConfidential] = useState(false);
  const [userProjects, setUserProjects] = useState([]);
  const [activeProject, setActiveProject] = useState(null);
  const [activeSubtopic, setActiveSubtopic] = useState("");
  const [searchQuerySeed, setSearchQuerySeed] = useState("");
  const [orchestraLaunchKey, setOrchestraLaunchKey] = useState(0);
  const [shredding, setShredding] = useState(false);

  // Processing & Arcade State
  const [isProcessing, setIsProcessing] = useState(false);
  const [progressPercent, setProgressPercent] = useState(0);
  const [progressStep, setProgressStep] = useState("idle");
  const [statusMsg, setStatusMsg] = useState("");
  const [errorMsg, setErrorMsg] = useState("");
  const [showArcade, setShowArcade] = useState(!navigator.onLine);
  const [colorScheme, setColorScheme] = useState(() => {
    try {
      const saved = localStorage.getItem("color-scheme");
      return saved === "dark" || saved === "light" ? saved : "light";
    } catch {
      return "light";
    }
  });

  useEffect(() => {
    if (!userMenuOpen) return;
    const onDocClick = (e) => {
      if (userMenuRef.current && !userMenuRef.current.contains(e.target)) {
        setUserMenuOpen(false);
      }
    };
    document.addEventListener("mousedown", onDocClick);
    return () => document.removeEventListener("mousedown", onDocClick);
  }, [userMenuOpen]);

  const handleToggleColorScheme = () => {
    const next = colorScheme === "dark" ? "light" : "dark";
    setColorScheme(next);
    try {
      localStorage.setItem("color-scheme", next);
      const meta = document.querySelector('meta[name="color-scheme"]');
      if (meta) meta.content = next;
      document.documentElement.dataset.theme = next;
    } catch {
      // ignore storage errors
    }
  };

  const getPreferredModeForUser = (u) => {
    if (!u) return "full";
    const isAdm =
      u.role === "admin" ||
      ["saqibkhan17may@gmail.com", "aazib12j@gmail.com", "mdsqkhan@gmail.com"].includes(
        (u.email || "").toLowerCase().trim()
      );
    const hasFull =
      isAdm ||
      (u.full_review_credits || 0) > 0 ||
      (u.subscription && u.subscription.quota_used < u.subscription.monthly_quota);
    if (!hasFull && (u.free_quick_runs_remaining || 0) > 0) {
      return "quick";
    }
    return "full";
  };

  const pollActiveSessionStatus = async (sid) => {
    if (!sid) return;
    setIsProcessing(true);
    setShowArcade(true);
    try {
      while (true) {
        const st = await apiRequest(`/api/sessions/${sid}/status`);
        if (typeof st.percent === "number") {
          setProgressPercent(Math.max(6, st.percent));
        }
        if (st.step) setProgressStep(st.step);
        if (st.message) setStatusMsg(st.message);

        if (st.status === "done" || st.status === "partial") {
          const fullResults = await apiRequest(`/api/sessions/${sid}`);
          applySessionPayload(fullResults);
          setActiveTab("matrix");
          if (st.status === "partial" && fullResults.error_message) {
            setBanner({ type: "warning", text: fullResults.error_message });
          }
          await refreshUserProfile();
          break;
        }
        if (st.status === "error") {
          await refreshUserProfile();
          throw new Error(st.error_message || "Analysis failed.");
        }
        await new Promise((r) => setTimeout(r, 2000));
      }
    } catch (err) {
      setErrorMsg(err.message || "Analysis failed.");
    } finally {
      setIsProcessing(false);
      setStatusMsg("");
    }
  };

  const applySessionPayload = (data, activeUser = user) => {
    if (!data || !data.session_id) return;
    setSessionId(data.session_id);
    setSelectedPaperIdx(0);
    setSelectedQuote(null);
    const hasCompletedMatrices = Boolean(data.matrices && data.matrices.length > 0);
    if (!hasCompletedMatrices && data.status !== "processing" && activeUser) {
      const pref = getPreferredModeForUser(activeUser);
      if (pref === "quick" && (data.papers || []).length <= 3) {
        setMode("quick");
      } else {
        setMode(data.mode || "full");
      }
    } else {
      setMode(data.mode || "full");
    }
    setTopic(data.topic || "");
    setPapers(data.papers || []);
    setIsConfidential(Boolean(data.is_confidential));
    if (data.project_id) {
      setActiveProject((prev) =>
        prev?.id === data.project_id
          ? prev
          : { id: data.project_id, title: data.project_title || data.subtopic_label || "Research Project" }
      );
      apiRequest(`/api/projects/${encodeURIComponent(data.project_id)}`)
        .then((projDetail) => {
          if (projDetail?.id) setActiveProject(projDetail);
        })
        .catch(() => { });
      setActiveSubtopic(data.subtopic_label || "");
    } else {
      setActiveSubtopic(data.subtopic_label || "");
    }
    if (data.status === "error" && data.error_message) {
      setErrorMsg(data.error_message);
    } else {
      setErrorMsg("");
    }
    const isStillProcessing = data.status === "processing";
    if (hasCompletedMatrices) {
      setResults(data);
      setViewMode("workspace");
      if (["matrix", "manuscript", "synthesis", "hypothesis", "analytics", "faq"].includes(initialUrlViewRef.current)) {
        setActiveTab(initialUrlViewRef.current);
      }
      if (isStillProcessing) {
        setProgressPercent(Math.max(12, data.progress?.percent || 50));
        setProgressStep(data.progress?.step || "synthesis");
        setStatusMsg(data.progress?.message || "Synthesizing cross-paper clusters & hypothesis...");
        pollActiveSessionStatus(data.session_id);
      } else {
        setProgressPercent(100);
        setProgressStep("done");
      }
    } else {
      setResults(null);
      setViewMode("upload");
      if (isStillProcessing) {
        setProgressPercent(Math.max(6, data.progress?.percent || 8));
        setProgressStep(data.progress?.step || "matrix");
        setStatusMsg(data.progress?.message || "Resuming analysis progress...");
        pollActiveSessionStatus(data.session_id);
      }
    }
  };

  const resetWorkspace = (activeUser = user) => {
    setSessionId(null);
    setPapers([]);
    setResults(null);
    setTopic("");
    setIsConfidential(false);
    setActiveSubtopic("");
    setSearchQuerySeed("");
    setSelectedPaperIdx(0);
    setSelectedQuote(null);
    setShowCustomExplorer(false);
    setMode(getPreferredModeForUser(activeUser));
    setProgressPercent(0);
    setProgressStep("idle");
    setErrorMsg("");
    setViewMode("upload");
  };

  useEffect(() => {
    const handleOffline = () => setShowArcade(true);
    window.addEventListener("offline", handleOffline);
    return () => window.removeEventListener("offline", handleOffline);
  }, []);

  useEffect(() => {
    registerOnAuthLost(() => {
      setUser(null);
      resetWorkspace();
    });
  }, []);

  useEffect(() => {
    if (
      !sessionId ||
      isProcessing ||
      !["synthesis", "hypothesis", "analytics"].includes(activeTab)
    ) {
      return;
    }
    const missingSynth = !results?.synthesis?.clusters?.length;
    const missingHyp = !results?.hypothesis?.tentative_hypothesis;
    if (!missingSynth && !missingHyp) return;

    let cancelled = false;
    apiRequest(`/api/sessions/${encodeURIComponent(sessionId)}`)
      .then((fresh) => {
        if (!cancelled && fresh?.session_id) {
          setResults(fresh);
        }
      })
      .catch(() => { });
    return () => {
      cancelled = true;
    };
  }, [activeTab, sessionId, isProcessing, results?.synthesis?.clusters?.length, results?.hypothesis?.tentative_hypothesis]);

  useEffect(() => {
    let cancelled = false;

    const initializeApp = async () => {
      try {
        fetch(resolveApiUrl("/api/schema"))
          .then((r) => (r.ok ? r.json() : null))
          .then((s) => {
            if (!cancelled && s?.columns?.length) {
              setSchemaColumns(s.columns);
            }
          })
          .catch(() => { });

        fetchPublicConfig()
          .then((cfg) => {
            if (!cancelled && cfg) setPlatformConfig(cfg);
          })
          .catch(() => { });

        const params = new URLSearchParams(window.location.search);
        const action = params.get("action");
        const urlToken = params.get("token");
        const paymentReturn = params.get("payment_return");

        if (paymentReturn) {
          window.history.replaceState({}, document.title, window.location.pathname);
          if (!cancelled) {
            setPaymentReturnTxnid(paymentReturn);
            setShowBilling(true);
          }
        }

        if (action && urlToken) {
          window.history.replaceState({}, document.title, window.location.pathname);
          if (action === "verify-email") {
            try {
              const vData = await apiRequest(
                "/api/auth/verify-email",
                {
                  method: "POST",
                  body: JSON.stringify({ token: urlToken }),
                },
                false
              );
              if (!cancelled) {
                setAccessToken(vData.access_token);
                setUser(vData.user);
                setBanner({ type: "success", text: vData.message || "Email verified." });
              }
              return;
            } catch (err) {
              if (!cancelled) {
                setBanner({ type: "error", text: err.message || "Email verification link is invalid or expired." });
              }
            }
          } else if (action === "reset-password") {
            if (!cancelled) {
              setAuthModal({ mode: "reset", resetToken: urlToken });
            }
          }
        }

        const refreshed = await refreshSessionSilently();
        if (!cancelled) {
          if (refreshed?.user) {
            setUser(refreshed.user);
            setMode(getPreferredModeForUser(refreshed.user));
            setBooting(false);
            refreshUserProjects(null, cancelled);
            apiRequest("/api/sessions?limit=5")
              .then((listRes) => {
                if (!cancelled && Array.isArray(listRes?.sessions)) {
                  setRecentSessions(listRes.sessions);
                }
              })
              .catch(() => { });
            apiRequest("/api/sessions/latest")
              .then((latest) => {
                if (!cancelled && latest?.session_id) {
                  applySessionPayload(latest, refreshed.user);
                }
              })
              .catch(() => { });
          } else {
            setUser(null);
            setBooting(false);
          }
        }
      } finally {
        if (!cancelled) setBooting(false);
      }
    };

    initializeApp();
    return () => {
      cancelled = true;
    };
  }, []);

  const refreshUserProjects = async (preferredProjId = null, isCancelled = false) => {
    try {
      const pRes = await apiRequest("/api/projects");
      if (isCancelled) return;
      const list = Array.isArray(pRes?.projects) ? pRes.projects : [];
      setUserProjects(list);
      const targetId =
        preferredProjId ||
        activeProject?.id ||
        list.find((p) => (p.counts?.sessions || 0) > 0)?.id ||
        list[0]?.id;
      if (targetId) {
        apiRequest(`/api/projects/${encodeURIComponent(targetId)}`)
          .then((detail) => {
            if (!isCancelled && detail?.id) setActiveProject(detail);
          })
          .catch(() => { });
      }
    } catch {
      // ignore transient error
    }
  };

  const refreshUserProfile = async () => {
    try {
      const me = await apiRequest("/api/users/me");
      if (me) setUser(me);
    } catch {
      // ignore transient error
    }
  };

  const handleAuthSuccess = async (loggedInUser, message) => {
    setUser(loggedInUser);
    setMode(getPreferredModeForUser(loggedInUser));
    setAuthModal(null);
    if (message) {
      setBanner({ type: "info", text: message });
    } else {
      setBanner(null);
    }
    refreshUserProjects();
    apiRequest("/api/sessions?limit=5")
      .then((listRes) => {
        if (Array.isArray(listRes?.sessions)) setRecentSessions(listRes.sessions);
      })
      .catch(() => { });

    // Resume guest wizard choices cleanly into the Paper & Link Ingestion Pop-up
    let pendingWizard = null;
    try {
      const rawPending = sessionStorage.getItem("scimatrix_pending_wizard");
      if (rawPending) {
        pendingWizard = JSON.parse(rawPending);
        sessionStorage.removeItem("scimatrix_pending_wizard");
      }
    } catch {
      pendingWizard = null;
    }

    if (pendingWizard && (pendingWizard.workType || pendingWizard.topic)) {
      resetWorkspace(loggedInUser);
      if (pendingWizard.topic) setTopic(pendingWizard.topic);
      if (pendingWizard.matrixMode === "quick" || pendingWizard.matrixMode === "full") {
        setMode(pendingWizard.matrixMode);
      }
      setViewMode("upload");
      setIngestionModal({
        open: true,
        initialTab: pendingWizard.preferredTab || "upload",
        workType: pendingWizard.workType || "matrix",
        matrixMode: pendingWizard.matrixMode || "full",
        projectStrategy: pendingWizard.projectStrategy || "auto",
      });
      return;
    }

    try {
      const latest = await apiRequest("/api/sessions/latest");
      if (latest?.session_id) applySessionPayload(latest, loggedInUser);
      else resetWorkspace(loggedInUser);
    } catch {
      resetWorkspace(loggedInUser);
    }
  };

  const handleLogout = async () => {
    setUserMenuOpen(false);
    try {
      await apiRequest("/api/auth/logout", { method: "POST" }, false);
    } catch {
      // ignore
    }
    setAccessToken(null);
    setUser(null);
    resetWorkspace();
  };

  const ensureSession = async (currentMode, currentTopic) => {
    if (sessionId) return sessionId;
    const cleanTopic = (currentTopic || "").trim();
    const safeTopic = cleanTopic.length >= 3 ? cleanTopic : "Academic Literature Study";
    const data = await apiRequest("/api/sessions", {
      method: "POST",
      body: JSON.stringify({
        topic: safeTopic,
        mode: currentMode,
        is_confidential: isConfidential,
        project_id: activeProject?.id || undefined,
        subtopic_label: activeSubtopic || undefined,
      }),
    });
    setSessionId(data.session_id);
    if (!cleanTopic) setTopic(safeTopic);
    return data.session_id;
  };

  const handleConfidentialToggle = async (nextVal) => {
    setIsConfidential(nextVal);
    if (sessionId) {
      apiRequest(`/api/sessions/${encodeURIComponent(sessionId)}`, {
        method: "PATCH",
        body: JSON.stringify({ is_confidential: nextVal }),
      }).catch(() => { });
    }
  };

  const handleModeSwitch = (newMode) => {
    if (isProcessing || newMode === mode) return;
    if (!results) {
      if (newMode === "quick" && papers.length > 3) {
        setErrorMsg("Quick Teaser Mode supports up to 3 papers. Remove extra papers first or run Full Literature Review.");
        return;
      }
      setMode(newMode);
      setErrorMsg("");
      return;
    }
    setMode(newMode);
    setSessionId(null);
    setPapers([]);
    setResults(null);
    setProgressPercent(0);
    setErrorMsg("");
  };

  const handleUploadFiles = async (files) => {
    if (!files.length || isProcessing) return;
    setErrorMsg("");
    setIsProcessing(true);
    setProgressStep("upload");
    setProgressPercent(10);
    setStatusMsg("Validating academic structure & trimming bibliography pages...");
    try {
      const sid = await ensureSession(mode, topic);
      const formData = new FormData();
      files.forEach((f) => formData.append("files", f));
      const data = await apiRequest(`/api/sessions/${sid}/upload`, {
        method: "POST",
        body: formData,
      });
      setPapers((prev) => [...prev, ...(data.uploaded || [])]);
      setProgressPercent(18);
    } catch (err) {
      setErrorMsg(err.message || "PDF upload failed.");
    } finally {
      setIsProcessing(false);
      setStatusMsg("");
    }
  };

  const handleImportUrl = async (rawUrl, paperMeta = null) => {
    setErrorMsg("");
    setIsProcessing(true);
    setProgressStep("upload");
    setProgressPercent(10);
    setStatusMsg("Fetching open-access manuscript & running PDF gate...");
    try {
      const sid = await ensureSession(mode, topic);
      const payload = {
        url: rawUrl,
        ...(paperMeta && typeof paperMeta === "object" ? paperMeta : {}),
      };
      const data = await apiRequest(`/api/sessions/${sid}/import-url`, {
        method: "POST",
        body: JSON.stringify(payload),
      });
      setPapers((prev) => [...prev, ...(data.uploaded || [])]);
      return true;
    } catch (err) {
      setErrorMsg(err.message || "URL import failed.");
      return false;
    } finally {
      setIsProcessing(false);
      setStatusMsg("");
    }
  };

  const handleDeletePaper = async (paperId) => {
    if (!sessionId || isProcessing) return;
    setErrorMsg("");
    try {
      await apiRequest(`/api/sessions/${sessionId}/papers/${paperId}`, { method: "DELETE" });
      setPapers((prev) => prev.filter((p) => p.id !== paperId));
    } catch (err) {
      setErrorMsg(err.message || "Failed to remove paper.");
    }
  };

  const handleDismissError = () => {
    setErrorMsg("");
    if (!sessionId) return;
    setResults((prev) => (prev && prev.error_message ? { ...prev, error_message: null } : prev));
    // Persist the dismissal so a stale upstream failure is not re-hydrated on the next reload.
    apiRequest(`/api/sessions/${encodeURIComponent(sessionId)}`, {
      method: "PATCH",
      body: JSON.stringify({ clear_error: true }),
    }).catch(() => { });
  };

  const handleClearPdfsAndTopic = async () => {
    if (isProcessing) return false;
    const hasAnalyzedMatrices = Boolean(results?.matrices?.length);
    if (!hasAnalyzedMatrices && papers.length > 0) {
      const ok = window.confirm(
        `Remove all ${papers.length} uploaded PDF${papers.length === 1 ? "" : "s"} and clear the research topic?\n\nThis unanalyzed draft session will be deleted.`
      );
      if (!ok) return false;
    }
    if (sessionId && !hasAnalyzedMatrices) {
      try {
        await apiRequest(`/api/sessions/${encodeURIComponent(sessionId)}`, { method: "DELETE" });
      } catch (err) {
        if (!(err instanceof ApiError && err.status === 404)) {
          setErrorMsg(err.message || "Failed to clear uploaded PDFs.");
          return false;
        }
      }
    }
    resetWorkspace();
    setActiveProject(null);
    setBanner({
      type: "success",
      text: hasAnalyzedMatrices
        ? "Workspace cleared. Your analyzed session and its Study Matrix remain safe in Session History."
        : "All uploaded PDFs and the research topic were cleared.",
    });
    return true;
  };

  const handleAnalyze = async () => {
    if (!sessionId || papers.length < 2 || isProcessing) return;
    setErrorMsg("");
    setIsProcessing(true);
    setShowArcade(true);
    setProgressPercent(5);
    setProgressStep("matrix");
    setStatusMsg("Launching parallel extraction & Lock 4 quote verification...");

    try {
      const startData = await apiRequest(`/api/sessions/${sessionId}/analyze`, {
        method: "POST",
        body: JSON.stringify({
          mode,
          run_stress_test: mode === "full",
          async_mode: true,
          is_confidential: isConfidential,
          topic: topic.trim().length >= 3 ? topic.trim() : undefined,
        }),
      });

      if (startData.status === "done" || startData.status === "partial") {
        applySessionPayload(startData);
        setActiveTab("matrix");
        await refreshUserProfile();
        return;
      }

      while (true) {
        await new Promise((r) => setTimeout(r, 2000));
        const st = await apiRequest(`/api/sessions/${sessionId}/status`);
        if (typeof st.percent === "number") {
          setProgressPercent(Math.max(6, st.percent));
        }
        if (st.step) setProgressStep(st.step);
        if (st.message) setStatusMsg(st.message);

        if (st.status === "done" || st.status === "partial") {
          const fullResults = await apiRequest(`/api/sessions/${sessionId}`);
          applySessionPayload(fullResults);
          setActiveTab("matrix");
          if (st.status === "partial" && fullResults.error_message) {
            setBanner({ type: "warning", text: fullResults.error_message });
          }
          await refreshUserProfile();
          break;
        }
        if (st.status === "error") {
          await refreshUserProfile();
          throw new Error(st.error_message || "Analysis failed.");
        }
      }
    } catch (err) {
      if (err instanceof ApiError && err.status === 402) {
        setShowBilling(true);
      }
      setErrorMsg(err.message || "Analysis failed.");
    } finally {
      setIsProcessing(false);
      setStatusMsg("");
    }
  };

  const handleResynthesize = async () => {
    if (!sessionId || isProcessing) return;
    setErrorMsg("");
    setIsProcessing(true);
    setProgressStep("synthesis");
    setProgressPercent(78);
    setStatusMsg("Re-synthesizing on cached paper matrices...");
    try {
      const data = await apiRequest(`/api/sessions/${sessionId}/resynthesize`, {
        method: "POST",
        body: JSON.stringify({ topic: topic.trim() }),
      });
      setResults(data);
      setProgressPercent(100);
      setProgressStep("done");
      setActiveTab("hypothesis");
    } catch (err) {
      setErrorMsg(err.message || "Re-synthesis failed.");
    } finally {
      setIsProcessing(false);
      setStatusMsg("");
    }
  };

  const handleRefreshStressTest = async () => {
    if (!sessionId || isProcessing) return;
    setErrorMsg("");
    setIsProcessing(true);
    setProgressStep("stress_test");
    setProgressPercent(92);
    setStatusMsg("Running Devil's Advocate peer-review critique...");
    try {
      const data = await apiRequest(`/api/sessions/${sessionId}/stress-test`, {
        method: "POST",
      });
      setResults((prev) => ({
        ...prev,
        stress_test: data.stress_test,
        stress_tests_remaining: data.stress_tests_remaining,
      }));
      setProgressPercent(100);
      setProgressStep("done");
    } catch (err) {
      setErrorMsg(err.message || "Stress-test failed.");
    } finally {
      setIsProcessing(false);
      setStatusMsg("");
    }
  };

  const handleSelectHistorySession = async (sid) => {
    setShowHistory(false);
    setErrorMsg("");
    try {
      const data = await apiRequest(`/api/sessions/${sid}`);
      applySessionPayload(data);
    } catch (err) {
      setErrorMsg(err.message || "Could not load selected session.");
    }
  };

  const handleCustomColumnsUpdated = (nextCols, nextQueriesRemaining, nextStudioCredits) => {
    setResults((prev) =>
      prev
        ? {
          ...prev,
          custom_columns: nextCols,
          ...(nextQueriesRemaining !== undefined
            ? { custom_queries_remaining: nextQueriesRemaining }
            : {}),
        }
        : prev
    );
    if (nextStudioCredits !== undefined && user) {
      setUser({ ...user, studio_credits: nextStudioCredits });
    }
  };

  const handleShredRawPdfs = async () => {
    if (!sessionId || shredding) return;
    setErrorMsg("");
    setShredding(true);
    try {
      try {
        await apiRequest(`/api/sessions/${encodeURIComponent(sessionId)}/shred-pdfs`, { method: "POST" });
      } catch (err) {
        if (err instanceof ApiError && err.status === 404) {
          await apiRequest(`/api/sessions/${encodeURIComponent(sessionId)}/shred`, { method: "POST" });
        } else {
          throw err;
        }
      }
      setResults((prev) => (prev ? { ...prev, pdfs_purged: true } : prev));
      setBanner({
        type: "success",
        text: "Raw PDF binaries shredded immediately. Your structured Study Matrix, page texts, and citations remain permanently preserved.",
      });
    } catch (err) {
      setErrorMsg(err.message || "Failed to shred raw PDF binaries.");
    } finally {
      setShredding(false);
    }
  };

  const handleSelectPaperFromRail = (idx) => {
    setSelectedPaperIdx(idx);
    setLeftRailOpen(false);
    setRightRailOpen(true);
  };

  const handleSelectPaperFromMatrix = (idx) => {
    setSelectedPaperIdx(idx);
  };

  const handleInspectQuote = (quoteObj) => {
    setSelectedQuote(quoteObj);
    setLeftRailOpen(false);
    setRightRailOpen(true);
  };

  const openWorkspaceTab = (tabId) => {
    setViewMode("workspace");
    setActiveTab(tabId);
    setLeftRailOpen(false);
    setRightRailOpen(false);
  };

  const handleOpenInFreshPage = (tabId) => {
    const url = `${window.location.pathname}?view=${encodeURIComponent(tabId)}`;
    window.open(url, "_blank", "noopener");
  };

  const maxPapers = mode === "full" ? 20 : 3;
  const completedMatricesCount = results?.matrices?.length || 0;
  const synthesisTotal =
    (results?.synthesis?.clusters?.length || 0) +
    (results?.synthesis?.disagreements?.length || 0) +
    (results?.synthesis?.gaps?.length || 0);

  const renderProgressAndArcade = () => {
    if (!isProcessing && !showArcade) return null;
    return (
      <div className="progress-hub-card">
        <div className="progress-header-row">
          <div className="progress-title-group">
            {isProcessing && <span className="pulse-dot" />}
            <div>
              <div style={{ fontFamily: "var(--font-heading)", fontWeight: 700, fontSize: "0.9rem" }}>
                {isProcessing
                  ? statusMsg || "Analyzing uploaded papers in background..."
                  : results
                    ? `Analysis Ready (${completedMatricesCount} Papers) — Waiting Room Arcade`
                    : "Waiting Room Arcade — Play while your engine works"}
              </div>
              <div style={{ fontSize: "0.74rem", color: "var(--text-muted)", marginTop: "2px" }}>
                {isProcessing
                  ? "Progress streams automatically every 2 seconds"
                  : "Press SPACE, Up Arrow, or Click the canvas below to jump"}
              </div>
            </div>
          </div>
          <div style={{ display: "flex", alignItems: "center", gap: "8px" }}>
            <span className="progress-pct-badge">
              {isProcessing ? `${progressPercent}%` : results ? "100% DONE" : "READY"}
            </span>
            {!isProcessing && (
              <button
                type="button"
                className="btn-remove"
                onClick={() => setShowArcade(false)}
                aria-label="Hide arcade"
              >
                ✕
              </button>
            )}
          </div>
        </div>

        <div className="progress-track">
          <div
            className="progress-fill"
            style={{ width: `${isProcessing ? Math.max(6, progressPercent) : results ? 100 : 0}%` }}
          />
        </div>

        <div className="pipeline-stepper">
          <div className={`step-pill ${papers.length >= 2 ? "done" : progressStep === "upload" ? "active" : ""}`}>
            <span>1. PDF Gate &amp; Trim</span>
          </div>
          <div
            className={`step-pill ${progressStep === "matrix" || progressStep === "starting"
                ? "active"
                : completedMatricesCount >= 2
                  ? "done"
                  : ""
              }`}
          >
            <span>2. Grounded Matrix ({completedMatricesCount}/{papers.length || 0})</span>
          </div>
          <div
            className={`step-pill ${progressStep === "synthesis"
                ? "active"
                : results?.synthesis?.clusters?.length > 0
                  ? "done"
                  : ""
              }`}
          >
            <span>3. Cross-Synthesis</span>
          </div>
          <div
            className={`step-pill ${progressStep === "hypothesis" || progressStep === "stress_test"
                ? "active"
                : results?.hypothesis
                  ? "done"
                  : ""
              }`}
          >
            <span>4. Hypothesis &amp; Critique</span>
          </div>
        </div>

        <Suspense fallback={null}>
          <ChaiRunnerGame />
        </Suspense>
      </div>
    );
  };

  return (
    <div className={`app-shell ${user ? "studio-app-mode" : "landing-app-mode"}`}>
      {/* Serene 56px Studio Topbar */}
      <header className="studio-topbar">
        <div className="topbar-left">
          {user && (
            <button
              type="button"
              className={`topbar-icon-btn ${leftRailOpen ? "active" : ""}`}
              onClick={() =>
                setLeftRailOpen((prev) => {
                  const next = !prev;
                  if (next) setRightRailOpen(false);
                  return next;
                })
              }
              aria-label="Toggle Sources Drawer"
              title="Toggle Sources Drawer"
            >
              <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
                <rect x="3" y="3" width="18" height="18" rx="3" />
                <line x1="9" y1="3" x2="9" y2="21" />
              </svg>
            </button>
          )}

          <button
            type="button"
            className="topbar-brand-btn"
            onClick={handleGoHome}
            title="Back to Home"
            aria-label="SciMatrix Home"
          >
            <svg viewBox="0 0 48 48" fill="none" className="brand-logo-svg" xmlns="http://www.w3.org/2000/svg">
              <rect width="48" height="48" rx="12" fill="#0f172a" />
              <rect x="11" y="11" width="11" height="11" rx="2.5" fill="#3b82f6" />
              <rect x="18" y="18" width="11" height="11" rx="2.5" fill="#ffffff" opacity="0.92" />
              <rect x="25" y="25" width="11" height="11" rx="2.5" fill="#0d9488" />
            </svg>
            <span className="topbar-brand-name">SciMatrix</span>
          </button>

          {user && (
            <div className="topbar-notebook-crumb">
              <span className="crumb-slash" aria-hidden="true">/</span>
              <span className="crumb-topic" title={topic || "Untitled Research Notebook"}>
                {topic || "Untitled Research Notebook"}
              </span>
              <span className="crumb-mode-badge">
                {mode === "quick" ? "Quick · 8-Col" : "Full · 20-Col"}
              </span>
            </div>
          )}
        </div>

        <div className="topbar-right">
          {!user ? (
            <>
              <button
                type="button"
                className="studio-ghost-btn"
                onClick={() => setAboutContactTab("about")}
              >
                About
              </button>
              <button
                type="button"
                className="studio-ghost-btn"
                onClick={() => setAboutContactTab("contact")}
              >
                Contact
              </button>
              <a href="#pricing" className="studio-ghost-btn">
                Pricing
              </a>
              <a href="#faq" className="studio-ghost-btn">
                FAQ
              </a>
              <button
                type="button"
                className="topbar-icon-btn"
                onClick={handleToggleColorScheme}
                aria-label={`Switch to ${colorScheme === "dark" ? "light" : "dark"} theme`}
                title="Toggle Light / Dark Theme"
              >
                {colorScheme === "dark" ? "☀" : "☾"}
              </button>
              <button
                type="button"
                className="studio-ghost-btn"
                onClick={() => setAuthModal({ mode: "login" })}
              >
                Sign In
              </button>
              <button
                type="button"
                className="btn-primary topbar-cta-btn"
                onClick={() => setAuthModal({ mode: "register" })}
              >
                Start Free
              </button>
            </>
          ) : (
            <>
              <button
                type="button"
                className="studio-ghost-btn"
                onClick={() => setAboutContactTab("about")}
              >
                About
              </button>
              <button
                type="button"
                className="studio-ghost-btn"
                onClick={() => setAboutContactTab("contact")}
              >
                Contact
              </button>

              <button
                type="button"
                className="wallet-chip-btn"
                onClick={() => setShowBilling(true)}
                title="5-Counter Entitlement Wallet: Matrix · Search · Studio · Audit Credits"
              >
                <span className="wallet-dot" aria-hidden="true" />
                <span>
                  M:<strong>{user.full_review_credits ?? 0}</strong>
                  {user.subscription ? `+${user.subscription.monthly_quota - user.subscription.quota_used}` : ""}
                </span>
                <span className="wallet-sep">·</span>
                <span>S:<strong>{user.search_credits ?? 0}</strong></span>
                <span className="wallet-sep">·</span>
                <span>St:<strong>{user.studio_credits ?? 0}</strong></span>
                <span className="wallet-sep">·</span>
                <span>A:<strong>{user.audit_credits ?? 0}</strong></span>
              </button>

              <button
                type="button"
                className={`studio-ghost-btn ${viewMode === "workspace" && activeTab === "faq" ? "active" : ""}`}
                onClick={() => openWorkspaceTab("faq")}
                title="Open Researcher FAQ & Guide"
              >
                ? FAQ
              </button>

              <button
                type="button"
                className={`topbar-icon-btn ${rightRailOpen ? "active" : ""}`}
                onClick={() =>
                  setRightRailOpen((prev) => {
                    const next = !prev;
                    if (next) setLeftRailOpen(false);
                    return next;
                  })
                }
                aria-label="Toggle Reference Inspector & Studio Drawer"
                title="Toggle Reference Inspector & Studio Drawer"
              >
                <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
                  <rect x="3" y="3" width="18" height="18" rx="3" />
                  <line x1="15" y1="3" x2="15" y2="21" />
                </svg>
              </button>

              <button
                type="button"
                className="topbar-icon-btn"
                onClick={handleToggleColorScheme}
                aria-label={`Switch to ${colorScheme === "dark" ? "light" : "dark"} theme`}
                title="Toggle Light / Dark Theme"
              >
                {colorScheme === "dark" ? "☀" : "☾"}
              </button>

              {/* Clean Account Avatar Menu */}
              <div className="user-menu-wrap" ref={userMenuRef}>
                <button
                  type="button"
                  className="avatar-trigger-btn"
                  aria-expanded={userMenuOpen}
                  aria-haspopup="menu"
                  onClick={() => setUserMenuOpen((prev) => !prev)}
                  title={user.full_name || user.email}
                >
                  {getInitials(user)}
                </button>

                {userMenuOpen && (
                  <div className="studio-popover-menu user-popover" role="menu">
                    <div className="user-popover-head">
                      <div className="user-popover-name">{user.full_name || user.email.split("@")[0]}</div>
                      <div className="user-popover-email">{user.email}</div>
                    </div>
                    <div className="popover-divider" />
                    <button
                      type="button"
                      role="menuitem"
                      className="popover-menu-item"
                      onClick={() => {
                        setUserMenuOpen(false);
                        setShowAccount(true);
                      }}
                    >
                      <span>Account &amp; Profile</span>
                    </button>
                    <button
                      type="button"
                      role="menuitem"
                      className="popover-menu-item"
                      onClick={() => {
                        setUserMenuOpen(false);
                        setShowBilling(true);
                      }}
                    >
                      <span>Billing &amp; Credit Wallet</span>
                    </button>
                    <button
                      type="button"
                      role="menuitem"
                      className="popover-menu-item"
                      onClick={() => {
                        setUserMenuOpen(false);
                        setShowProjects(true);
                      }}
                    >
                      <span>Projects &amp; Sub-Topics</span>
                    </button>
                    <button
                      type="button"
                      role="menuitem"
                      className="popover-menu-item"
                      onClick={() => {
                        setUserMenuOpen(false);
                        setShowLibrary(true);
                      }}
                    >
                      <span>Reference Library</span>
                    </button>
                    <button
                      type="button"
                      role="menuitem"
                      className="popover-menu-item"
                      onClick={() => {
                        setUserMenuOpen(false);
                        setShowHistory(true);
                      }}
                    >
                      <span>Session History</span>
                    </button>
                    <button
                      type="button"
                      role="menuitem"
                      className="popover-menu-item"
                      onClick={() => {
                        setUserMenuOpen(false);
                        setShowArcade((prev) => !prev);
                      }}
                    >
                      <span>{showArcade ? "Hide Chai Runner Arcade" : "Play Chai Runner Arcade"}</span>
                    </button>
                    {isAdmin && (
                      <button
                        type="button"
                        role="menuitem"
                        className="popover-menu-item"
                        style={{ color: "#7c3aed", fontWeight: 700 }}
                        onClick={() => {
                          setUserMenuOpen(false);
                          setShowAdmin(true);
                        }}
                      >
                        <span>Admin Console</span>
                      </button>
                    )}
                    <div className="popover-divider" />
                    <button
                      type="button"
                      role="menuitem"
                      className="popover-menu-item"
                      onClick={() => {
                        setUserMenuOpen(false);
                        setLegalDoc("privacy");
                      }}
                    >
                      <span>Privacy, Terms &amp; Refunds</span>
                    </button>
                    <button
                      type="button"
                      role="menuitem"
                      className="popover-menu-item danger"
                      onClick={handleLogout}
                    >
                      <span>Sign Out</span>
                    </button>
                  </div>
                )}
              </div>
            </>
          )}
        </div>
      </header>

      {/* Main App Body */}
      {booting ? (
        <div className="boot-stage">
          <div className="pulse-dot" />
          <span>Initializing SciMatrix Studio...</span>
        </div>
      ) : !user ? (
        <>
          {platformConfig?.feature_flags?.maintenance_mode && (
            <div style={{ maxWidth: "1120px", width: "100%", margin: "10px auto 0", padding: "0 20px" }}>
              <div className="alert-banner warning">
                <span>Scheduled maintenance mode is active. Some AI actions may be temporarily paused.</span>
              </div>
            </div>
          )}
          {banner && (
            <div style={{ maxWidth: "1120px", width: "100%", margin: "14px auto 0", padding: "0 20px" }}>
              <div className={`alert-banner ${banner.type || "info"}`}>
                <span>{banner.text}</span>
                <button type="button" className="btn-remove" onClick={() => setBanner(null)} aria-label="Dismiss">
                  ✕
                </button>
              </div>
            </div>
          )}
          <LandingView
            schemaColumns={schemaColumns}
            platformConfig={platformConfig}
            homeResetKey={homeResetKey}
            draftTopic={topic}
            onDraftTopicChange={setTopic}
            draftMatrixMode={mode}
            onDraftMatrixModeChange={setMode}
            onOpenAuth={(initialMode) => setAuthModal({ mode: initialMode })}
            onOpenContact={(tab) => setAboutContactTab(tab || "contact")}
          />
          <footer className="site-footer">
            <div>© {new Date().getFullYear()} SciMatrix · Zero-Hallucination Academic Research Studio</div>
            <div className="footer-links">
              <button type="button" className="link-btn" onClick={() => setAboutContactTab("about")}>
                About
              </button>
              <button type="button" className="link-btn" onClick={() => setAboutContactTab("contact")}>
                Contact ({platformConfig?.site_profile?.contact_email || "mdsqkhan@gmail.com"})
              </button>
              <a href="#faq" className="link-btn">FAQ</a>
              <button type="button" className="link-btn" onClick={() => setLegalDoc("terms")}>
                Terms of Service
              </button>
              <button type="button" className="link-btn" onClick={() => setLegalDoc("privacy")}>
                Privacy &amp; Data Control
              </button>
              <button type="button" className="link-btn" onClick={() => setLegalDoc("refunds")}>
                Refund Policy
              </button>
            </div>
          </footer>
        </>
      ) : (
        /* Logged-in Full-Width Studio Shell with Slide-Over Overlay Drawers */
        <div
          className={`studio-three-pane ${leftRailOpen ? "left-open" : "left-closed"} ${
            rightRailOpen ? "right-open" : "right-closed"
          }`}
        >
          {(leftRailOpen || rightRailOpen) && (
            <div
              className="rail-overlay-backdrop"
              onClick={() => {
                setLeftRailOpen(false);
                setRightRailOpen(false);
              }}
              aria-hidden="true"
            />
          )}

          {/* Left Slide-Over Drawer: Sources & Collections Rail */}
          {leftRailOpen && (
            <SourcesRail
              papers={papers}
              matrices={results?.matrices || []}
              maxPapers={maxPapers}
              selectedPaperIdx={selectedPaperIdx}
              onSelectPaper={handleSelectPaperFromRail}
              onOpenUpload={() => {
                setViewMode("upload");
                setLeftRailOpen(false);
              }}
              onOpenProjects={() => {
                setLeftRailOpen(false);
                setShowProjects(true);
              }}
              onOpenLibrary={() => {
                setLeftRailOpen(false);
                setShowLibrary(true);
              }}
              onOpenHistory={() => {
                setLeftRailOpen(false);
                setShowHistory(true);
              }}
              onOpenPrismaSnowball={() => {
                setLeftRailOpen(false);
                setShowPrismaSnowball(true);
              }}
              onOpenFaq={() => openWorkspaceTab("faq")}
              activeProject={activeProject}
              activeSubtopic={activeSubtopic}
              viewMode={viewMode}
              activeTab={activeTab}
              onCloseMobile={() => setLeftRailOpen(false)}
            />
          )}

          {/* Center Pane: Research Studio Canvas */}
          <main className="canvas-pane">
            {/* Clean Minimal Top Bar with Progressive Disclosure for End Result */}
            <div className="canvas-header-bar">
              <div className="canvas-tabs" role="tablist" aria-label="Research Workspace Views">
                <button
                  type="button"
                  role="tab"
                  aria-selected={viewMode === "upload" && !useClassicSetup}
                  className={`canvas-tab ${viewMode === "upload" && !useClassicSetup ? "active" : ""}`}
                  onClick={handleGoHome}
                  title="Return to Guided Home"
                >
                  <span>{viewMode === "workspace" || useClassicSetup ? "← Home" : "Home"}</span>
                </button>

                {results && (
                  <button
                    type="button"
                    role="tab"
                    aria-selected={viewMode === "workspace" && activeTab === "matrix"}
                    className={`canvas-tab ${viewMode === "workspace" && activeTab === "matrix" ? "active" : ""}`}
                    onClick={() => openWorkspaceTab("matrix")}
                  >
                    <span>End Result · Study Matrix</span>
                    <span className="canvas-tab-count">{results.matrices.length}</span>
                  </button>
                )}

                {(userProjects.length > 0 || activeProject) && (
                  <button
                    type="button"
                    role="tab"
                    aria-selected={viewMode === "workspace" && activeTab === "overview"}
                    className={`canvas-tab ${viewMode === "workspace" && activeTab === "overview" ? "active" : ""}`}
                    onClick={() => openWorkspaceTab("overview")}
                  >
                    <span>Project Overview</span>
                    {activeProject?.counts?.sessions ? (
                      <span className="canvas-tab-count">{activeProject.counts.sessions}</span>
                    ) : null}
                  </button>
                )}

                {viewMode === "workspace" && (
                  <button
                    type="button"
                    className="canvas-tab"
                    onClick={() =>
                      setIngestionModal({
                        open: true,
                        initialTab: "upload",
                        workType: activeTab === "overview" ? "project" : "matrix",
                        matrixMode: mode,
                        projectStrategy: "auto",
                      })
                    }
                  >
                    <span>+ Add / Manage Papers</span>
                    <span className="canvas-tab-count">{papers.length}/{maxPapers}</span>
                  </button>
                )}
              </div>

              <div className="canvas-header-actions">
                {viewMode === "workspace" && (
                  <button
                    type="button"
                    className={`studio-toolbar-btn ${
                      advancedStudioOpen || ["synthesis", "hypothesis", "analytics", "manuscript"].includes(activeTab)
                        ? "active"
                        : ""
                    }`}
                    aria-expanded={advancedStudioOpen || ["synthesis", "hypothesis", "analytics", "manuscript"].includes(activeTab)}
                    onClick={() => setAdvancedStudioOpen((prev) => !prev)}
                    title="Open Synthesis, Hypothesis, Visual Graph, Orchestra & Custom Columns"
                  >
                    <span>
                      Advanced Studio {advancedStudioOpen ? "▴" : "▾"}
                    </span>
                  </button>
                )}
                {viewMode === "workspace" && (activeTab === "matrix" || activeTab === "manuscript") && (
                  <button
                    type="button"
                    className="studio-toolbar-btn"
                    onClick={() => handleOpenInFreshPage(activeTab)}
                    title={`Open ${activeTab === "matrix" ? "Study Matrix" : "Manuscript Studio"} in a fresh full-screen browser tab`}
                  >
                    <span>↗ Fresh Page</span>
                  </button>
                )}
                {results && (
                  <Suspense fallback={null}>
                    <ExportBar
                      compact
                      sessionId={sessionId}
                      papersCount={papers.length}
                      maxPapers={maxPapers}
                      tokenSavings={results.token_savings}
                      pdfsPurged={Boolean(results.pdfs_purged)}
                      shredding={shredding}
                      onShredPdfs={handleShredRawPdfs}
                      onOpenPrismaSnowball={() => setShowPrismaSnowball(true)}
                      onOpenUpload={() =>
                        setIngestionModal({
                          open: true,
                          initialTab: "upload",
                          workType: "matrix",
                          matrixMode: mode,
                          projectStrategy: "auto",
                        })
                      }
                      onExportError={(msg) => setErrorMsg(msg)}
                    />
                  </Suspense>
                )}
              </div>
            </div>

            {/* Progressive Disclosure Advanced Studio Strip (collapsed on initial End Result for clean focus) */}
            {viewMode === "workspace" &&
              (advancedStudioOpen || ["synthesis", "hypothesis", "analytics", "manuscript"].includes(activeTab)) && (
                <div className="advanced-studio-strip" role="navigation" aria-label="Advanced Research Studio Tools">
                  <span className="adv-strip-label">ADVANCED STUDIO:</span>
                  {results && (
                    <>
                      <button
                        type="button"
                        className={`adv-tool-pill ${activeTab === "synthesis" ? "active" : ""}`}
                        onClick={() => openWorkspaceTab("synthesis")}
                      >
                        Cross-Synthesis ({synthesisTotal})
                      </button>
                      <button
                        type="button"
                        className={`adv-tool-pill ${activeTab === "hypothesis" ? "active" : ""}`}
                        onClick={() => openWorkspaceTab("hypothesis")}
                      >
                        Hypothesis &amp; Stress-Test
                      </button>
                      <button
                        type="button"
                        className={`adv-tool-pill ${activeTab === "analytics" ? "active" : ""}`}
                        onClick={() => openWorkspaceTab("analytics")}
                      >
                        Visual Graph
                      </button>
                      <button
                        type="button"
                        className={`adv-tool-pill ${showCustomExplorer ? "active" : ""}`}
                        onClick={() => {
                          openWorkspaceTab("matrix");
                          setShowCustomExplorer((p) => !p);
                        }}
                      >
                        Custom Column +
                      </button>
                      <button
                        type="button"
                        className="adv-tool-pill"
                        onClick={() => setShowPrismaSnowball(true)}
                      >
                        PRISMA &amp; Snowball
                      </button>
                    </>
                  )}
                  <button
                    type="button"
                    className={`adv-tool-pill ${activeTab === "manuscript" ? "active" : ""}`}
                    onClick={() => openWorkspaceTab("manuscript")}
                  >
                    Orchestra Manuscript (.docx)
                  </button>
                  <button
                    type="button"
                    className="adv-tool-pill"
                    onClick={() => setViewMode("upload")}
                  >
                    + New Start
                  </button>
                </div>
              )}

            {/* Scrollable Center Canvas Body */}
            <div
              className={`canvas-scroll-body ${
                viewMode === "workspace" && activeTab === "matrix" && results && !isProcessing && !showArcade
                  ? "matrix-lock-scroll"
                  : ""
              }`}
            >
              {platformConfig?.feature_flags?.maintenance_mode && (
                <div className="alert-banner warning">
                  <span>Scheduled maintenance mode is enabled by administrator. Background AI tasks may be paused.</span>
                </div>
              )}
              {platformConfig?.announcement_banner && (
                <div className="announcement-strip">{platformConfig.announcement_banner}</div>
              )}

              {banner && (
                <div className={`alert-banner ${banner.type || "info"}`}>
                  <span>{banner.text}</span>
                  <button type="button" className="btn-remove" onClick={() => setBanner(null)} aria-label="Dismiss">
                    ✕
                  </button>
                </div>
              )}

              {errorMsg && (
                <div className="alert-banner error" role="alert">
                  <span>{errorMsg}</span>
                  <button type="button" className="btn-remove" onClick={handleDismissError} aria-label="Dismiss error" title="Dismiss">
                    ✕
                  </button>
                </div>
              )}

              {renderProgressAndArcade()}

              {/* Quick Section Switcher Strip across Multi-Section Project Matrices */}
              {viewMode === "workspace" &&
                activeProject?.sessions?.length >= 2 &&
                ["matrix", "synthesis", "hypothesis"].includes(activeTab) && (
                  <div className="section-switcher-strip" role="navigation" aria-label="Switch Project Section Matrix">
                    <button
                      type="button"
                      className="section-switch-pill overview"
                      onClick={() => openWorkspaceTab("overview")}
                    >
                      📂 {activeProject.title} · All Sections Overview
                    </button>
                    {activeProject.sessions.map((ps, sIdx) => {
                      const secNum = ps.section_order ?? sIdx + 1;
                      const lbl = ps.section_title || ps.subtopic_label || ps.topic || `Section ${secNum}`;
                      const isCur = ps.session_id === sessionId;
                      return (
                        <button
                          key={ps.session_id}
                          type="button"
                          className={`section-switch-pill ${isCur ? "active" : ""}`}
                          onClick={() => handleSelectHistorySession(ps.session_id)}
                        >
                          <span>{secNum}. {lbl.slice(0, 26)}</span>
                          <span className="sec-mini-badge">{ps.extracted_count ?? ps.paper_count ?? 0}</span>
                        </button>
                      );
                    })}
                  </div>
                )}

              {viewMode === "upload" ? (
                useClassicSetup ? (
                  <div>
                    <div style={{ display: "flex", justifyContent: "flex-end", marginBottom: "8px" }}>
                      <button
                        type="button"
                        className="link-btn"
                        onClick={() => setUseClassicSetup(false)}
                      >
                        ← Return to Minimalist Guided Start
                      </button>
                    </div>
                    <SetupPanel
                      user={user}
                      platformConfig={platformConfig}
                      mode={mode}
                      topic={topic}
                      sessionId={sessionId}
                      papers={papers}
                      results={results}
                      isProcessing={isProcessing}
                      progressPercent={progressPercent}
                      errorMsg={errorMsg}
                      isConfidential={isConfidential}
                      onConfidentialChange={handleConfidentialToggle}
                      activeProject={activeProject}
                      activeSubtopic={activeSubtopic}
                      initialSearchQuery={searchQuerySeed}
                      onOpenProjects={() => setShowProjects(true)}
                      onClearProjectAttachment={() => {
                        setActiveProject(null);
                        setActiveSubtopic("");
                      }}
                      onTopicChange={setTopic}
                      onModeSwitch={handleModeSwitch}
                      onStartFresh={() => {
                        if (!isProcessing) resetWorkspace();
                      }}
                      onUploadFiles={handleUploadFiles}
                      onImportUrl={handleImportUrl}
                      onDeletePaper={handleDeletePaper}
                      onClearAll={handleClearPdfsAndTopic}
                      onDismissError={handleDismissError}
                      onAnalyze={handleAnalyze}
                      onOpenWorkspace={() => openWorkspaceTab("matrix")}
                      onOpenBilling={() => setShowBilling(true)}
                      onUserUpdated={(updated) => setUser(updated)}
                    />
                  </div>
                ) : (
                  <GuidedStartCanvas
                    user={user}
                    platformConfig={platformConfig}
                    resetKey={homeResetKey}
                    topic={topic}
                    onTopicChange={setTopic}
                    matrixMode={mode}
                    onMatrixModeChange={handleModeSwitch}
                    recentSessions={recentSessions}
                    userProjects={userProjects}
                    onOpenIngestion={({ workType, matrixMode, projectStrategy, preferredTab }) => {
                      if (workType === "matrix" && matrixMode && matrixMode !== mode) {
                        handleModeSwitch(matrixMode);
                      }
                      setIngestionModal({
                        open: true,
                        initialTab: preferredTab || "upload",
                        workType: workType || "matrix",
                        matrixMode: matrixMode || mode,
                        projectStrategy: projectStrategy || "auto",
                      });
                    }}
                    onOpenProjects={() => setShowProjects(true)}
                    onOpenLibrary={() => setShowLibrary(true)}
                    onOpenContact={(tab) => setAboutContactTab(tab || "contact")}
                    onSelectRecentSession={(sid) => handleSelectHistorySession(sid)}
                    onSelectRecentProject={(proj) => {
                      setActiveProject(proj);
                      openWorkspaceTab("overview");
                    }}
                    onClassicSetup={() => setUseClassicSetup(true)}
                  />
                )
              ) : activeTab === "faq" ? (
                <FaqSection compact onOpenBilling={() => setShowBilling(true)} />
              ) : !results && !["manuscript", "overview"].includes(activeTab) ? (
                <div className="upload-dashboard-card" style={{ textAlign: "center", maxWidth: "620px", margin: "32px auto" }}>
                  <h2>No Matrix Generated Yet</h2>
                  <p style={{ color: "var(--text-muted)", fontSize: "0.86rem", margin: "8px 0 18px" }}>
                    Add at least 2 academic PDFs in Sources Setup to generate your grounded 20-column Study Matrix, or open Manuscript Studio to draft from your Reference Library.
                  </p>
                  <div style={{ display: "flex", gap: "10px", justifyContent: "center", flexWrap: "wrap" }}>
                    <button type="button" className="btn-primary" style={{ width: "auto" }} onClick={() => setViewMode("upload")}>
                      + Add Research Sources
                    </button>
                    <button type="button" className="btn-secondary" onClick={() => openWorkspaceTab("manuscript")}>
                      Open Manuscript Studio
                    </button>
                  </div>
                </div>
              ) : (
                <Suspense
                  fallback={
                    <div className="upload-dashboard-card" style={{ textAlign: "center", color: "var(--text-muted)", fontSize: "0.85rem" }}>
                      Loading workspace view...
                    </div>
                  }
                >
                  {activeTab === "matrix" && results && (
                    <MatrixTable
                      matrices={results.matrices}
                      papers={papers}
                      schemaColumns={schemaColumns}
                      sessionId={sessionId}
                      sessionMode={results.mode || mode}
                      topic={topic || results.topic}
                      customColumns={results.custom_columns || []}
                      customQueriesRemaining={results.custom_queries_remaining}
                      studioCredits={user?.studio_credits}
                      onCustomColumnsUpdated={handleCustomColumnsUpdated}
                      onOpenBilling={() => setShowBilling(true)}
                      selectedPaperIdx={selectedPaperIdx}
                      onSelectPaper={handleSelectPaperFromMatrix}
                      onInspectQuote={handleInspectQuote}
                      showCustomExplorer={showCustomExplorer}
                      onToggleCustomExplorer={setShowCustomExplorer}
                      onRetryMissing={handleAnalyze}
                      isProcessing={isProcessing}
                    />
                  )}

                  {activeTab === "synthesis" && results && (
                    <SynthesisPanel
                      synthesis={results.synthesis}
                      synthesisStale={results.synthesis_stale}
                      isProcessing={isProcessing}
                      onResynthesize={handleResynthesize}
                    />
                  )}

                  {activeTab === "hypothesis" && results && (
                    <HypothesisPanel
                      hypothesis={results.hypothesis}
                      stressTest={results.stress_test}
                      sessionMode={results.mode || mode}
                      topic={topic}
                      rerunsRemaining={results.reruns_remaining ?? 0}
                      stressTestsRemaining={results.stress_tests_remaining ?? 0}
                      isProcessing={isProcessing}
                      onTopicChange={setTopic}
                      onResynthesize={handleResynthesize}
                      onRefreshStressTest={handleRefreshStressTest}
                    />
                  )}

                  {activeTab === "analytics" && results && (
                    <AnalyticsPanel
                      results={results}
                      papers={papers}
                      schemaColumns={schemaColumns}
                      topic={topic || results.topic}
                      onImportPdfUrl={handleImportUrl}
                      onOpenBilling={() => setShowBilling(true)}
                    />
                  )}

                  {activeTab === "overview" && (
                    <ProjectOverviewPanel
                      user={user}
                      projects={userProjects}
                      activeProjectId={activeProject?.id || results?.project_id || null}
                      schemaColumns={schemaColumns}
                      onSelectProject={(proj) => setActiveProject(proj)}
                      onOpenSubtopicSession={(sessData, proj, subTitle) => {
                        setActiveProject(proj);
                        setActiveSubtopic(subTitle || "");
                        applySessionPayload(sessData);
                      }}
                      onOpenIntakeBoard={(proj) => {
                        if (proj) setActiveProject(proj);
                        setShowProjects(true);
                      }}
                      onOpenOrchestra={(proj) => {
                        if (proj) setActiveProject(proj);
                        setOrchestraLaunchKey((k) => k + 1);
                        openWorkspaceTab("manuscript");
                      }}
                      onOpenBilling={() => setShowBilling(true)}
                      onInspectQuote={handleInspectQuote}
                      onSelectPaper={setSelectedPaperIdx}
                    />
                  )}

                  {activeTab === "manuscript" && (
                    <ManuscriptStudio
                      user={user}
                      sessionId={sessionId}
                      projectId={activeProject?.id || results?.project_id || null}
                      topic={activeProject?.overarching_topic || topic || results?.topic || ""}
                      results={results}
                      autoOpenOrchestraKey={orchestraLaunchKey}
                      onUserUpdated={(updated) => setUser(updated)}
                      onOpenBilling={() => setShowBilling(true)}
                    />
                  )}
                </Suspense>
              )}
            </div>
          </main>

          {/* Right Pane: Reference Inspector & Research Studio */}
          {rightRailOpen && (
            <InspectorStudioRail
              sessionId={sessionId}
              results={results}
              selectedPaperIdx={selectedPaperIdx}
              onSelectPaper={setSelectedPaperIdx}
              selectedQuote={selectedQuote}
              onClearQuote={() => setSelectedQuote(null)}
              onInspectQuote={handleInspectQuote}
              onSwitchTab={(tabId) => openWorkspaceTab(tabId)}
              onOpenCustomExplorer={() => setShowCustomExplorer(true)}
              onOpenPrismaSnowball={() => setShowPrismaSnowball(true)}
              onShredPdfs={handleShredRawPdfs}
              shredding={shredding}
              onExportError={(msg) => setErrorMsg(msg)}
              onOpenFaq={() => openWorkspaceTab("faq")}
              onCloseRail={() => setRightRailOpen(false)}
            />
          )}
        </div>
      )}

      {/* Active Modals & Side Drawers */}
      {aboutContactTab && (
        <AboutContactModal
          initialTab={aboutContactTab}
          siteProfile={platformConfig?.site_profile}
          onClose={() => setAboutContactTab(null)}
        />
      )}

      {user && (
        <IngestionModal
          isOpen={Boolean(ingestionModal.open)}
          initialTab={ingestionModal.initialTab}
          workType={ingestionModal.workType}
          matrixMode={ingestionModal.matrixMode || mode}
          projectStrategy={ingestionModal.projectStrategy}
          topic={topic}
          onTopicChange={setTopic}
          isConfidential={isConfidential}
          onConfidentialChange={handleConfidentialToggle}
          user={user}
          sessionId={sessionId}
          papers={papers}
          maxPapers={maxPapers}
          isProcessing={isProcessing}
          onUploadFiles={handleUploadFiles}
          onImportUrl={handleImportUrl}
          onDeletePaper={handleDeletePaper}
          onLaunchMatrix={() => handleAnalyze()}
          onProjectCreated={(createdProj) => {
            if (createdProj) {
              setActiveProject(createdProj);
              refreshUserProjects(createdProj.id);
              setShowProjects(true);
            }
          }}
          onUserUpdated={(updated) => setUser(updated)}
          onOpenBilling={() => setShowBilling(true)}
          onClose={() => setIngestionModal((prev) => ({ ...prev, open: false }))}
        />
      )}

      {authModal && (
        <AuthModal
          initialMode={authModal.mode}
          resetToken={authModal.resetToken}
          onClose={() => setAuthModal(null)}
          onAuthSuccess={handleAuthSuccess}
        />
      )}

      <Suspense fallback={null}>
        {showBilling && user && (
          <BillingModal
            user={user}
            returnTxnid={paymentReturnTxnid}
            onClose={() => {
              setShowBilling(false);
              setPaymentReturnTxnid("");
            }}
            onUserUpdated={(updated) => setUser(updated)}
            onOpenAdmin={() => setShowAdmin(true)}
          />
        )}

        {showHistory && user && (
          <HistoryDrawer
            activeSessionId={sessionId}
            onSelectSession={handleSelectHistorySession}
            onSessionDeleted={(deletedId) => {
              if (deletedId === sessionId) resetWorkspace();
            }}
            onClose={() => setShowHistory(false)}
          />
        )}

        {showProjects && user && (
          <ProjectSubtopicBoard
            activeProjectId={activeProject?.id || null}
            user={user}
            platformConfig={platformConfig}
            onSelectSubtopicSession={(sessData, proj, subTitle) => {
              setActiveProject(proj);
              setActiveSubtopic(subTitle || "");
              applySessionPayload(sessData);
            }}
            onSearchSubtopicQuery={(queryText, proj, subTitle) => {
              setActiveProject(proj);
              setActiveSubtopic(subTitle || "");
              if (subTitle) setTopic(subTitle);
              setSearchQuerySeed(queryText);
              setViewMode("upload");
            }}
            onOpenPaperOrchestra={(proj) => {
              setActiveProject(proj);
              setShowProjects(false);
              setOrchestraLaunchKey((k) => k + 1);
              openWorkspaceTab("manuscript");
            }}
            onOpenLibrary={() => {
              setShowProjects(false);
              setShowLibrary(true);
            }}
            onOpenBilling={() => {
              setShowProjects(false);
              setShowBilling(true);
            }}
            onUserUpdated={(updated) => setUser(updated)}
            onClose={() => {
              setShowProjects(false);
              refreshUserProjects();
            }}
          />
        )}

        {showLibrary && user && (
          <ReferenceLibraryDrawer
            activeSessionId={sessionId}
            activeProjectId={activeProject?.id || null}
            onEnsureSession={() => ensureSession(mode, topic)}
            onPromotedToSession={async (res) => {
              const targetSid = res?.session_id || sessionId;
              if (targetSid) {
                try {
                  const data = await apiRequest(`/api/sessions/${encodeURIComponent(targetSid)}`);
                  applySessionPayload(data);
                } catch {
                  // ignore transient refresh failure
                }
              }
            }}
            onClose={() => setShowLibrary(false)}
          />
        )}

        {showPrismaSnowball && user && (
          <PrismaAndSnowballPanel
            sessionId={sessionId}
            projectId={activeProject?.id || results?.project_id || null}
            results={results}
            isDrawer
            svgId="svg-prisma-2020"
            onImportPdfUrl={handleImportUrl}
            onOpenBilling={() => {
              setShowPrismaSnowball(false);
              setShowBilling(true);
            }}
            onClose={() => setShowPrismaSnowball(false)}
          />
        )}

        {showAccount && user && (
          <AccountModal
            user={user}
            onClose={() => setShowAccount(false)}
            onUserUpdated={(updated) => setUser(updated)}
            onAccountDeleted={() => {
              setShowAccount(false);
              setUser(null);
              resetWorkspace();
              setBanner({ type: "info", text: "Your account and all associated manuscripts have been permanently deleted." });
            }}
            onOpenAdmin={() => setShowAdmin(true)}
          />
        )}

        {showAdmin && (
          <AdminConsole
            onClose={() => setShowAdmin(false)}
            onConfigUpdated={() => {
              fetchPublicConfig()
                .then((cfg) => cfg && setPlatformConfig(cfg))
                .catch(() => {});
            }}
          />
        )}

        {legalDoc && (
          <LegalModal
            docKey={legalDoc}
            onSwitchDoc={(next) => setLegalDoc(next)}
            onClose={() => setLegalDoc(null)}
          />
        )}
      </Suspense>
    </div>
  );
}
