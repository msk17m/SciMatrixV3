import React, { useEffect, useState } from "react";
import {
  apiRequest,
  fetchAdminAiRouter,
  fetchAdminConfig,
  resetAdminConfig,
  testAdminAiRouter,
  updateAdminAiRouter,
  updateAdminFeaturesConfig,
  updateAdminPackageConfig,
} from "../api";

const FLAG_META = [
  { key: "visual_figures_tables_enabled", label: "Column 7 & 12 PDF Figures, Plots & Tables Viewer" },
  { key: "multisection_intake_enabled", label: "One-Input Multi-Section Report / Thesis Intake & AI Allocator" },
  { key: "batch_matrix_queue_enabled", label: "Bounded Batch Multi-Section Matrix Runner" },
  { key: "semantic_search_enabled", label: "250M+ Federated AI Semantic Paper Search" },
  { key: "custom_fact_columns_enabled", label: "On-Demand Grounded Custom Fact Columns (Col 21+)" },
  { key: "manuscript_studio_enabled", label: "Manuscript & In-Line Citations Studio" },
  { key: "reviewer_audit_enabled", label: "Reviewer #2 Claim-Citation Integrity Auditor" },
  { key: "student_discount_enabled", label: "Student ID & Academic Email Discount" },
  { key: "abstract_fallback_default", label: "Default Enable Abstract-Only Fallback for Paywalled Refs" },
  { key: "legacy_v1_packs_enabled", label: "Show Legacy ₹19 / ₹99 Packs in Billing" },
  { key: "maintenance_mode", label: "Maintenance Mode Banner (Advisory)" },
];

const QUOTA_META = [
  { key: "max_papers_full", label: "Max Papers / Full Matrix Section", min: 2, max: 50 },
  { key: "max_papers_quick", label: "Max Papers / Quick Review", min: 2, max: 10 },
  { key: "max_sections_per_project", label: "Max Sections / Thesis Project", min: 1, max: 30 },
  { key: "free_ai_allocations_per_project", label: "Free AI Section Allocations / Project", min: 0, max: 20 },
  { key: "reallocation_studio_credit_cost", label: "Re-Allocation Cost (Studio Credits)", min: 0, max: 20 },
  { key: "default_full_custom_queries", label: "Default Custom Queries (Full)", min: 0, max: 50 },
  { key: "default_quick_custom_queries", label: "Default Custom Queries (Quick)", min: 0, max: 20 },
  { key: "free_daily_search_credits", label: "Daily Free Search Credits", min: 0, max: 500 },
  { key: "pdf_retention_days", label: "Raw PDF Auto-Purge Window (Days)", min: 1, max: 365 },
];

export default function AdminConsole({ onClose, onConfigUpdated }) {
  const [activeTab, setActiveTab] = useState("analytics"); // "analytics" | "pricing" | "ai_router" | "features" | "users" | "audits" | "maintenance"
  const [overview, setOverview] = useState(null);
  const [usersList, setUsersList] = useState([]);
  const [totalUsersCount, setTotalUsersCount] = useState(0);
  const [loading, setLoading] = useState(true);
  const [usersLoading, setUsersLoading] = useState(false);
  const [error, setError] = useState("");
  const [msg, setMsg] = useState("");

  // Dynamic Platform Pricing, Features & Quotas Config
  const [adminConfig, setAdminConfig] = useState(null);
  const [configLoading, setConfigLoading] = useState(false);
  const [pkgDrafts, setPkgDrafts] = useState({});
  const [savingPkgCode, setSavingPkgCode] = useState("");
  const [flagsDraft, setFlagsDraft] = useState({});
  const [quotasDraft, setQuotasDraft] = useState({});
  const [studentDiscountDraft, setStudentDiscountDraft] = useState(30);
  const [bannerDraft, setBannerDraft] = useState("");
  const [contactEmailDraft, setContactEmailDraft] = useState("mdsqkhan@gmail.com");
  const [aboutHeadlineDraft, setAboutHeadlineDraft] = useState("");
  const [aboutSummaryDraft, setAboutSummaryDraft] = useState("");
  const [contactNoteDraft, setContactNoteDraft] = useState("");
  const [savingFeatures, setSavingFeatures] = useState(false);

  // RapidRouter Model Routing & Token Guardrails State
  const [aiRouter, setAiRouter] = useState(null);
  const [aiRouterLoading, setAiRouterLoading] = useState(false);
  const [routerPresetDraft, setRouterPresetDraft] = useState("glm_deepseek_hybrid");
  const [routerCapDraft, setRouterCapDraft] = useState(5.0);
  const [routerGroqFallbackDraft, setRouterGroqFallbackDraft] = useState(false);
  const [routerKeyDraft, setRouterKeyDraft] = useState("");
  const [stageDrafts, setStageDrafts] = useState({});
  const [savingRouter, setSavingRouter] = useState(false);
  const [testingRouter, setTestingRouter] = useState(false);
  const [testRouterResult, setTestRouterResult] = useState(null);

  // Search & Filter
  const [searchQuery, setSearchQuery] = useState("");
  const [roleFilter, setRoleFilter] = useState("all");

  // Support Credit Adjustment (All 5 Wallet Counters)
  const [grantUserId, setGrantUserId] = useState("");
  const [grantUserEmail, setGrantUserEmail] = useState("");
  const [fullDelta, setFullDelta] = useState(1);
  const [quickDelta, setQuickDelta] = useState(0);
  const [searchDelta, setSearchDelta] = useState(0);
  const [studioDelta, setStudioDelta] = useState(0);
  const [auditDelta, setAuditDelta] = useState(0);
  const [reason, setReason] = useState("");
  const [submittingCredits, setSubmittingCredits] = useState(false);

  // Email Transmission Diagnostics
  const [testEmailAddr, setTestEmailAddr] = useState("saqibkhan17may@gmail.com");
  const [testingEmail, setTestingEmail] = useState(false);
  const [testEmailResult, setTestEmailResult] = useState(null);

  const syncConfigDrafts = (cfg) => {
    setAdminConfig(cfg);
    const allPkgs = [
      ...(cfg?.bundle_packages || []),
      ...(cfg?.modular_packages || []),
      ...(cfg?.legacy_packages || []),
    ];
    const drafts = {};
    allPkgs.forEach((p) => {
      drafts[p.code] = {
        enabled: p.enabled !== false,
        name: p.name || "",
        badge: p.badge || "",
        description: p.description || "",
        amount_inr: p.amount_inr ?? 0,
        regular_inr: p.regular_inr ?? 0,
        student_amount_inr: p.student_amount_inr ?? "",
        credits: p.credits ?? 0,
        monthly_quota: p.monthly_quota ?? 0,
        search_credits: p.search_credits ?? 0,
        studio_credits: p.studio_credits ?? 0,
        audit_credits: p.audit_credits ?? 0,
        studio_pass_days: p.studio_pass_days ?? 0,
        custom_queries_per_session: p.custom_queries_per_session ?? 0,
      };
    });
    setPkgDrafts(drafts);
    setFlagsDraft(cfg?.feature_flags || {});
    setQuotasDraft(cfg?.quota_limits || {});
    setStudentDiscountDraft(cfg?.student_discount_percent ?? 30);
    setBannerDraft(cfg?.announcement_banner || "");
    setContactEmailDraft(cfg?.site_profile?.contact_email || "mdsqkhan@gmail.com");
    setAboutHeadlineDraft(cfg?.site_profile?.about_headline || "");
    setAboutSummaryDraft(cfg?.site_profile?.about_summary || "");
    setContactNoteDraft(cfg?.site_profile?.contact_note || "");
  };

  const syncAiRouterDrafts = (routerPayload) => {
    setAiRouter(routerPayload);
    setRouterPresetDraft(routerPayload?.preset || "glm_deepseek_hybrid");
    setRouterCapDraft(routerPayload?.daily_spend_cap_usd ?? 5.0);
    setRouterGroqFallbackDraft(Boolean(routerPayload?.enable_legacy_groq_fallback));
    const stMap = {};
    (routerPayload?.effective_routes || []).forEach((r) => {
      stMap[r.stage] = {
        primary_model: r.primary_model || "",
        fallback_models_str: (r.fallback_models || []).join(", "),
        max_input_chars: r.max_input_chars ?? 11000,
        max_output_tokens: r.max_output_tokens ?? 1550,
        reasoning_max_output_tokens: r.reasoning_max_output_tokens ?? 2600,
        max_prompt_usd_per_m: r.max_prompt_usd_per_m ?? 0.25,
        max_completion_usd_per_m: r.max_completion_usd_per_m ?? 0.75,
      };
    });
    setStageDrafts(stMap);
  };

  const loadAiRouter = async () => {
    setAiRouterLoading(true);
    try {
      const data = await fetchAdminAiRouter();
      syncAiRouterDrafts(data);
    } catch (err) {
      setError(err.message || "Failed to load AI router settings.");
    } finally {
      setAiRouterLoading(false);
    }
  };

  const loadConfig = async () => {
    setConfigLoading(true);
    try {
      const cfg = await fetchAdminConfig();
      syncConfigDrafts(cfg);
    } catch (err) {
      setError(err.message || "Failed to load dynamic platform config.");
    } finally {
      setConfigLoading(false);
    }
  };

  const loadOverview = async () => {
    setLoading(true);
    setError("");
    try {
      const data = await apiRequest("/api/admin/overview");
      setOverview(data);
    } catch (err) {
      setError(err.message || "Failed to load admin telemetry overview.");
    } finally {
      setLoading(false);
    }
  };

  const loadUsers = async () => {
    setUsersLoading(true);
    try {
      const params = new URLSearchParams();
      if (searchQuery.trim()) params.set("q", searchQuery.trim());
      if (roleFilter !== "all") params.set("role", roleFilter);
      params.set("limit", "100");

      const res = await apiRequest(`/api/admin/users?${params.toString()}`);
      setUsersList(res.users || []);
      setTotalUsersCount(res.total || 0);
    } catch (err) {
      // Fallback to overview recent users if endpoint error
      if (overview?.recent_users) {
        setUsersList(overview.recent_users);
        setTotalUsersCount(overview.users?.total || overview.recent_users.length);
      }
    } finally {
      setUsersLoading(false);
    }
  };

  useEffect(() => {
    loadOverview();
  }, []);

  useEffect(() => {
    if (activeTab === "users") {
      loadUsers();
    } else if ((activeTab === "pricing" || activeTab === "features") && !adminConfig) {
      loadConfig();
    } else if (activeTab === "ai_router" && !aiRouter) {
      loadAiRouter();
    }
  }, [activeTab, roleFilter]);

  const handleSaveAiRouterSettings = async (e) => {
    if (e) e.preventDefault();
    if (savingRouter) return;
    setError("");
    setMsg("");
    setSavingRouter(true);
    try {
      const payload = {
        preset: routerPresetDraft,
        daily_spend_cap_usd: Number(routerCapDraft || 0),
        enable_legacy_groq_fallback: Boolean(routerGroqFallbackDraft),
      };
      if (routerKeyDraft.trim()) {
        payload.rapidrouter_api_key = routerKeyDraft.trim();
      }
      const res = await updateAdminAiRouter(payload);
      syncAiRouterDrafts(res);
      setRouterKeyDraft("");
      if (adminConfig) await loadConfig();
      setMsg("Saved RapidRouter gateway settings, spend cap, and active routing preset.");
    } catch (err) {
      setError(err.message || "Failed to save RapidRouter settings.");
    } finally {
      setSavingRouter(false);
    }
  };

  const handleSelectPreset = async (presetId) => {
    if (savingRouter) return;
    setError("");
    setMsg("");
    setRouterPresetDraft(presetId);
    setSavingRouter(true);
    try {
      const res = await updateAdminAiRouter({ preset: presetId });
      syncAiRouterDrafts(res);
      if (adminConfig) await loadConfig();
      setMsg(`Switched AI routing preset to "${presetId}" immediately.`);
    } catch (err) {
      setError(err.message || "Failed to switch routing preset.");
    } finally {
      setSavingRouter(false);
    }
  };

  const handleSaveStageOverrides = async () => {
    if (savingRouter) return;
    setError("");
    setMsg("");
    setSavingRouter(true);
    try {
      const stage_overrides = {};
      Object.entries(stageDrafts).forEach(([stageName, d]) => {
        stage_overrides[stageName] = {
          primary_model: d.primary_model,
          fallback_models: String(d.fallback_models_str || "")
            .split(",")
            .map((s) => s.trim())
            .filter(Boolean),
          max_input_chars: Number(d.max_input_chars || 11000),
          max_output_tokens: Number(d.max_output_tokens || 1550),
          reasoning_max_output_tokens: Number(d.reasoning_max_output_tokens || 2600),
          max_prompt_usd_per_m: Number(d.max_prompt_usd_per_m || 0.25),
          max_completion_usd_per_m: Number(d.max_completion_usd_per_m || 0.75),
        };
      });
      const res = await updateAdminAiRouter({ stage_overrides });
      syncAiRouterDrafts(res);
      setMsg("Saved per-stage model routing & token guardrail overrides.");
    } catch (err) {
      setError(err.message || "Failed to save stage overrides.");
    } finally {
      setSavingRouter(false);
    }
  };

  const handleResetStageOverrides = async () => {
    if (savingRouter) return;
    setError("");
    setMsg("");
    setSavingRouter(true);
    try {
      const res = await updateAdminAiRouter({ reset_stage_overrides: true });
      syncAiRouterDrafts(res);
      setMsg("Cleared custom stage overrides back to active preset defaults.");
    } catch (err) {
      setError(err.message || "Failed to reset stage overrides.");
    } finally {
      setSavingRouter(false);
    }
  };

  const handleTestAiRouterConnection = async () => {
    setTestingRouter(true);
    setTestRouterResult(null);
    try {
      const res = await testAdminAiRouter({});
      setTestRouterResult(res);
    } catch (err) {
      setTestRouterResult({ ok: false, message: err.message || "Connection test failed." });
    } finally {
      setTestingRouter(false);
    }
  };

  const handleSavePackage = async (pkgCode) => {
    const draft = pkgDrafts[pkgCode];
    if (!draft || savingPkgCode) return;
    setError("");
    setMsg("");
    setSavingPkgCode(pkgCode);
    try {
      const payload = {
        enabled: Boolean(draft.enabled),
        name: draft.name,
        badge: draft.badge,
        description: draft.description,
        amount_inr: Number(draft.amount_inr || 0),
        regular_inr: Number(draft.regular_inr || 0),
        credits: Number(draft.credits || 0),
        monthly_quota: Number(draft.monthly_quota || 0),
        search_credits: Number(draft.search_credits || 0),
        studio_credits: Number(draft.studio_credits || 0),
        audit_credits: Number(draft.audit_credits || 0),
        studio_pass_days: Number(draft.studio_pass_days || 0),
        custom_queries_per_session: Number(draft.custom_queries_per_session || 0),
      };
      if (draft.student_amount_inr !== "" && draft.student_amount_inr !== null && draft.student_amount_inr !== undefined) {
        payload.student_amount_inr = Number(draft.student_amount_inr);
      }
      await updateAdminPackageConfig(pkgCode, payload);
      await loadConfig();
      if (onConfigUpdated) onConfigUpdated();
      setMsg(`Saved live pricing & entitlements for "${draft.name || pkgCode}". Checkout and Pricing views updated immediately.`);
    } catch (err) {
      setError(err.message || `Failed to save ${pkgCode}.`);
    } finally {
      setSavingPkgCode("");
    }
  };

  const handleSaveFeaturesAndLimits = async (e) => {
    e.preventDefault();
    if (savingFeatures) return;
    setError("");
    setMsg("");
    setSavingFeatures(true);
    try {
      const cleanedQuotas = {};
      Object.entries(quotasDraft).forEach(([k, v]) => {
        if (v !== "" && v !== null && v !== undefined) cleanedQuotas[k] = Number(v);
      });
      const updated = await updateAdminFeaturesConfig({
        feature_flags: flagsDraft,
        quota_limits: cleanedQuotas,
        student_discount_percent: Number(studentDiscountDraft),
        announcement_banner: bannerDraft,
        site_profile: {
          contact_email: contactEmailDraft.trim(),
          about_headline: aboutHeadlineDraft.trim(),
          about_summary: aboutSummaryDraft.trim(),
          contact_note: contactNoteDraft.trim(),
        },
      });
      syncConfigDrafts(updated);
      if (onConfigUpdated) onConfigUpdated();
      setMsg("Saved global feature flags, quotas, About/Contact info, student discount %, and banner.");
    } catch (err) {
      setError(err.message || "Failed to save feature flags & quotas.");
    } finally {
      setSavingFeatures(false);
    }
  };

  const handleResetAllConfig = async () => {
    if (!window.confirm("Reset all admin pricing, feature flag, and quota overrides back to factory defaults?")) return;
    setError("");
    setMsg("");
    try {
      const resetCfg = await resetAdminConfig();
      syncConfigDrafts(resetCfg);
      if (onConfigUpdated) onConfigUpdated();
      setMsg("All dynamic pricing, features, and quotas restored to factory defaults.");
    } catch (err) {
      setError(err.message || "Failed to reset config.");
    }
  };

  const handleSearchSubmit = (e) => {
    e.preventDefault();
    loadUsers();
  };

  const handleToggleRole = async (userId, currentRole) => {
    const nextRole = currentRole === "admin" ? "user" : "admin";
    setError("");
    setMsg("");
    try {
      await apiRequest(`/api/admin/users/${encodeURIComponent(userId)}/role`, {
        method: "PATCH",
        body: JSON.stringify({ role: nextRole }),
      });
      setMsg(`User role successfully changed to ${nextRole.toUpperCase()}.`);
      loadUsers();
      loadOverview();
    } catch (err) {
      setError(err.message || "Failed to update user role.");
    }
  };

  const handleResetUserPassword = async (userId, email) => {
    if (!window.confirm(`Reset password for ${email}?`)) return;
    setError("");
    setMsg("");
    try {
      const res = await apiRequest(`/api/admin/users/${encodeURIComponent(userId)}/reset-password`, {
        method: "POST",
        body: JSON.stringify({}),
      });
      alert(`Temporary password generated for ${email}:\n\n${res.temporary_password}\n\nPlease share this with the user.`);
      setMsg(`Password reset for ${email}. Temporary password: ${res.temporary_password}`);
      loadAudits();
    } catch (err) {
      setError(err.message || "Failed to reset password.");
    }
  };

  const handleQuickGrant = async (userId, email, fullCount, quickCount) => {
    setError("");
    setMsg("");
    try {
      await apiRequest(`/api/admin/users/${encodeURIComponent(userId)}/credits`, {
        method: "POST",
        body: JSON.stringify({
          full_credits_delta: fullCount,
          quick_runs_delta: quickCount,
          reason: `Admin quick grant (+${fullCount} full, +${quickCount} quick) for ${email}`,
        }),
      });
      setMsg(`Granted ${fullCount} Full Credit(s) and ${quickCount} Quick Run(s) to ${email}.`);
      loadUsers();
      loadOverview();
    } catch (err) {
      setError(err.message || "Failed to grant quick credits.");
    }
  };

  const handleGrantCredits = async (e) => {
    e.preventDefault();
    if (!grantUserId.trim()) {
      setError("Please select or enter a valid User ID.");
      return;
    }
    setError("");
    setMsg("");
    setSubmittingCredits(true);
    try {
      await apiRequest(`/api/admin/users/${encodeURIComponent(grantUserId.trim())}/credits`, {
        method: "POST",
        body: JSON.stringify({
          full_credits_delta: Number(fullDelta || 0),
          quick_runs_delta: Number(quickDelta || 0),
          search_credits_delta: Number(searchDelta || 0),
          studio_credits_delta: Number(studioDelta || 0),
          audit_credits_delta: Number(auditDelta || 0),
          reason: reason.trim() || "Audited support adjustment",
        }),
      });
      setMsg(`Credits updated successfully for user ${grantUserEmail || grantUserId}.`);
      setReason("");
      loadOverview();
      if (activeTab === "users") loadUsers();
    } catch (err) {
      setError(err.message || "Credit adjustment failed.");
    } finally {
      setSubmittingCredits(false);
    }
  };

  const handlePurgeExpired = async () => {
    setError("");
    setMsg("");
    try {
      const res = await apiRequest("/api/admin/maintenance/purge-expired-pdfs", { method: "POST" });
      setMsg(`Purged ${res.purged_files} expired PDF binary file(s) while retaining structured matrices.`);
      loadOverview();
    } catch (err) {
      setError(err.message || "Retention cleanup failed.");
    }
  };

  const handleSendTestEmail = async () => {
    if (!testEmailAddr.trim()) return;
    setTestingEmail(true);
    setTestEmailResult(null);
    try {
      const res = await apiRequest("/api/admin/test-email", {
        method: "POST",
        body: JSON.stringify({ to_email: testEmailAddr.trim() }),
      });
      setTestEmailResult(res);
    } catch (err) {
      setTestEmailResult({ ok: false, message: err.message || "Failed to trigger diagnostic test." });
    } finally {
      setTestingEmail(false);
    }
  };

  const handleRunBillingCycle = async () => {
    setError("");
    setMsg("");
    try {
      const res = await apiRequest("/api/admin/billing/run-recurring-cycle", { method: "POST" });
      setMsg(
        `Recurring cycle complete: ${res.pre_debit_sent || 0} pre-debit alert(s), ` +
          `${res.renewals_succeeded || 0} renewal(s) succeeded, ${res.renewals_failed || 0} failed, ` +
          `${res.pending_reconciled || 0} pending txnid(s) reconciled.`
      );
      loadOverview();
    } catch (err) {
      setError(err.message || "Recurring billing cycle execution failed.");
    }
  };

  // Pipeline calculations
  const totalSessions = overview?.sessions_by_status
    ? Object.values(overview.sessions_by_status).reduce((a, b) => a + b, 0)
    : 0;
  const completedSessions = overview?.sessions_by_status?.done || 0;
  const errorSessions = overview?.sessions_by_status?.error || 0;
  const successRate = totalSessions > 0 ? Math.round((completedSessions / totalSessions) * 100) : 100;

  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div
        className="modal-card wide"
        style={{ maxWidth: "1060px", width: "95vw", maxHeight: "90vh", display: "flex", flexDirection: "column" }}
        onClick={(e) => e.stopPropagation()}
        role="dialog"
        aria-modal="true"
      >
        {/* Modal Top Header */}
        <div className="modal-header" style={{ borderBottom: "1px solid var(--border-light)", paddingBottom: "14px" }}>
          <div>
            <div style={{ display: "flex", alignItems: "center", gap: "10px" }}>
              <h2 style={{ margin: 0, fontSize: "1.25rem", color: "var(--text-main)" }}>SciMatrix Administrator Control</h2>
              <span
                className="pill-badge"
                style={{
                  background: "rgba(168, 85, 247, 0.12)",
                  color: "#a855f7",
                  borderColor: "rgba(168, 85, 247, 0.4)",
                  fontWeight: 700,
                  fontSize: "0.72rem",
                }}
              >
                PROD ACTIVE
              </span>
            </div>
            <p style={{ margin: "4px 0 0", fontSize: "0.78rem", color: "var(--text-muted)" }}>
              Platform telemetry, revenue tracking, user management, and automated maintenance
            </p>
          </div>
          <div style={{ display: "flex", gap: "8px", alignItems: "center" }}>
            <button
              type="button"
              className="btn-secondary"
              style={{ fontSize: "0.78rem", padding: "6px 12px" }}
              onClick={() => {
                loadOverview();
                if (activeTab === "users") loadUsers();
                if (activeTab === "ai_router") loadAiRouter();
              }}
            >
              ↻ Refresh
            </button>
            <button type="button" className="btn-remove" onClick={onClose} aria-label="Close">
              ✕
            </button>
          </div>
        </div>

        {/* Tab Navigation */}
        <div
          style={{
            display: "flex",
            gap: "8px",
            borderBottom: "1px solid var(--border-light)",
            padding: "10px 0 0",
            marginBottom: "14px",
            flexWrap: "wrap",
          }}
        >
          <button
            type="button"
            className={`pill-badge interactive ${activeTab === "analytics" ? "active" : ""}`}
            style={{
              padding: "6px 14px",
              borderRadius: "6px 6px 0 0",
              borderBottom: activeTab === "analytics" ? "2px solid var(--primary-accent)" : "none",
            }}
            onClick={() => setActiveTab("analytics")}
          >
            📊 Platform Analytics
          </button>
          <button
            type="button"
            className={`pill-badge interactive ${activeTab === "pricing" ? "active" : ""}`}
            style={{
              padding: "6px 14px",
              borderRadius: "6px 6px 0 0",
              borderBottom: activeTab === "pricing" ? "2px solid var(--primary-accent)" : "none",
            }}
            onClick={() => setActiveTab("pricing")}
          >
            💳 Pricing &amp; Plans
          </button>
          <button
            type="button"
            className={`pill-badge interactive ${activeTab === "ai_router" ? "active" : ""}`}
            style={{
              padding: "6px 14px",
              borderRadius: "6px 6px 0 0",
              borderBottom: activeTab === "ai_router" ? "2px solid var(--primary-accent)" : "none",
            }}
            onClick={() => setActiveTab("ai_router")}
          >
            🧠 AI Router &amp; Token Limits
          </button>
          <button
            type="button"
            className={`pill-badge interactive ${activeTab === "features" ? "active" : ""}`}
            style={{
              padding: "6px 14px",
              borderRadius: "6px 6px 0 0",
              borderBottom: activeTab === "features" ? "2px solid var(--primary-accent)" : "none",
            }}
            onClick={() => setActiveTab("features")}
          >
            🎛️ Features &amp; Limits
          </button>
          <button
            type="button"
            className={`pill-badge interactive ${activeTab === "users" ? "active" : ""}`}
            style={{
              padding: "6px 14px",
              borderRadius: "6px 6px 0 0",
              borderBottom: activeTab === "users" ? "2px solid var(--primary-accent)" : "none",
            }}
            onClick={() => setActiveTab("users")}
          >
            👥 User Management {overview?.users?.total ? `(${overview.users.total})` : ""}
          </button>
          <button
            type="button"
            className={`pill-badge interactive ${activeTab === "audits" ? "active" : ""}`}
            style={{
              padding: "6px 14px",
              borderRadius: "6px 6px 0 0",
              borderBottom: activeTab === "audits" ? "2px solid var(--primary-accent)" : "none",
            }}
            onClick={() => setActiveTab("audits")}
          >
            🛡️ Audit &amp; Security Logs
          </button>
          <button
            type="button"
            className={`pill-badge interactive ${activeTab === "maintenance" ? "active" : ""}`}
            style={{
              padding: "6px 14px",
              borderRadius: "6px 6px 0 0",
              borderBottom: activeTab === "maintenance" ? "2px solid var(--primary-accent)" : "none",
            }}
            onClick={() => setActiveTab("maintenance")}
          >
            ⚙️ Maintenance &amp; Billing
          </button>
        </div>

        {/* Status Alerts */}
        {error && <div className="alert-banner error" style={{ marginBottom: "12px" }}>{error}</div>}
        {msg && <div className="alert-banner success" style={{ marginBottom: "12px" }}>{msg}</div>}

        {/* Scrollable Tab Content */}
        <div style={{ overflowY: "auto", flex: 1, paddingRight: "4px" }}>
          {loading && !overview ? (
            <div style={{ textAlign: "center", padding: "40px", color: "var(--text-muted)" }}>
              Loading administrator telemetry...
            </div>
          ) : (
            <>
              {/* TAB 1: ANALYTICS & TELEMETRY */}
              {activeTab === "analytics" && (
                <div style={{ display: "flex", flexDirection: "column", gap: "16px" }}>
                  {/* Top KPIs */}
                  <div className="kpi-grid">
                    <div className="kpi-box">
                      <div className="kpi-label">Registered Users</div>
                      <div className="kpi-val">
                        {overview?.users?.total || 0}{" "}
                        <span style={{ fontSize: "0.75rem", color: "var(--emerald)", fontWeight: 500 }}>
                          ({overview?.users?.verified || 0} verified)
                        </span>
                      </div>
                    </div>
                    <div className="kpi-box">
                      <div className="kpi-label">Gross Revenue (INR)</div>
                      <div className="kpi-val">₹{overview?.revenue?.total_inr || 0}</div>
                    </div>
                    <div className="kpi-box">
                      <div className="kpi-label">Active Pro Subscriptions</div>
                      <div className="kpi-val">{overview?.users?.active_pro_subscriptions || 0}</div>
                    </div>
                    <div className="kpi-box">
                      <div className="kpi-label">AI Gateway Incurred Cost</div>
                      <div className="kpi-val">
                        ${overview?.ai_telemetry?.estimated_cost_usd || 0}{" "}
                        <span style={{ fontSize: "0.75rem", color: "var(--text-muted)", fontWeight: 500 }}>
                          (₹{overview?.ai_telemetry?.estimated_cost_inr || 0})
                        </span>
                      </div>
                    </div>
                  </div>

                  {/* Operational Telemetry Grid */}
                  <div
                    style={{
                      display: "grid",
                      gridTemplateColumns: "repeat(auto-fit, minmax(280px, 1fr))",
                      gap: "14px",
                    }}
                  >
                    {/* Financial Breakdown */}
                    <div className="info-card">
                      <h4 style={{ margin: "0 0 10px", fontSize: "0.9rem", color: "var(--text-main)" }}>
                        💰 Revenue &amp; Orders Breakdown
                      </h4>
                      <div style={{ display: "flex", flexDirection: "column", gap: "8px", fontSize: "0.82rem" }}>
                        <div style={{ display: "flex", justifyContent: "space-between" }}>
                          <span style={{ color: "var(--text-muted)" }}>Total Paid Orders:</span>
                          <strong>{overview?.revenue?.paid_orders || 0}</strong>
                        </div>
                        <div style={{ display: "flex", justifyContent: "space-between" }}>
                          <span style={{ color: "var(--text-muted)" }}>Subscription Invoices:</span>
                          <strong>{overview?.revenue?.subscription_invoices || 0}</strong>
                        </div>
                        <div style={{ display: "flex", justifyContent: "space-between" }}>
                          <span style={{ color: "var(--text-muted)" }}>Total Collected:</span>
                          <strong style={{ color: "var(--emerald)" }}>₹{overview?.revenue?.total_inr || 0}</strong>
                        </div>
                      </div>
                    </div>

                    {/* AI Model Telemetry */}
                    <div className="info-card">
                      <h4 style={{ margin: "0 0 10px", fontSize: "0.9rem", color: "var(--text-main)" }}>
                        ⚡ RapidRouter &amp; AI Token Telemetry
                      </h4>
                      <div style={{ display: "flex", flexDirection: "column", gap: "8px", fontSize: "0.82rem" }}>
                        <div style={{ display: "flex", justifyContent: "space-between" }}>
                          <span style={{ color: "var(--text-muted)" }}>Active Routing Preset:</span>
                          <strong>{overview?.ai_telemetry?.active_preset || "glm_deepseek_hybrid"}</strong>
                        </div>
                        <div style={{ display: "flex", justifyContent: "space-between" }}>
                          <span style={{ color: "var(--text-muted)" }}>Total Input (Cached Hits):</span>
                          <strong>
                            {(overview?.ai_telemetry?.total_input_tokens || 0).toLocaleString()} (
                            <span style={{ color: "var(--emerald)" }}>
                              {(overview?.ai_telemetry?.total_cached_tokens || 0).toLocaleString()} cached
                            </span>
                            )
                          </strong>
                        </div>
                        <div style={{ display: "flex", justifyContent: "space-between" }}>
                          <span style={{ color: "var(--text-muted)" }}>Total Output (Thinking):</span>
                          <strong>
                            {(overview?.ai_telemetry?.total_output_tokens || 0).toLocaleString()} (
                            {(overview?.ai_telemetry?.total_reasoning_tokens || 0).toLocaleString()} reasoning)
                          </strong>
                        </div>
                        <div style={{ display: "flex", justifyContent: "space-between" }}>
                          <span style={{ color: "var(--text-muted)" }}>Gateway Cost (USD / INR):</span>
                          <strong style={{ color: "#a855f7" }}>
                            ${overview?.ai_telemetry?.estimated_cost_usd || 0} · ₹{overview?.ai_telemetry?.estimated_cost_inr || 0}
                          </strong>
                        </div>
                      </div>
                    </div>

                    {/* Research Pipeline Health */}
                    <div className="info-card">
                      <h4 style={{ margin: "0 0 10px", fontSize: "0.9rem", color: "var(--text-main)" }}>
                        🔬 Research Pipeline Health
                      </h4>
                      <div style={{ display: "flex", flexDirection: "column", gap: "8px", fontSize: "0.82rem" }}>
                        <div style={{ display: "flex", justifyContent: "space-between" }}>
                          <span style={{ color: "var(--text-muted)" }}>Completed Sessions:</span>
                          <strong style={{ color: "var(--emerald)" }}>{completedSessions}</strong>
                        </div>
                        <div style={{ display: "flex", justifyContent: "space-between" }}>
                          <span style={{ color: "var(--text-muted)" }}>Failed Sessions:</span>
                          <strong style={{ color: errorSessions > 0 ? "var(--danger)" : "var(--text-muted)" }}>
                            {errorSessions}
                          </strong>
                        </div>
                        <div style={{ display: "flex", justifyContent: "space-between" }}>
                          <span style={{ color: "var(--text-muted)" }}>Pipeline Success Rate:</span>
                          <strong>{successRate}%</strong>
                        </div>
                      </div>
                    </div>

                    {/* PayU AutoPay & Mandates */}
                    <div className="info-card">
                      <h4 style={{ margin: "0 0 10px", fontSize: "0.9rem", color: "var(--text-main)" }}>
                        💳 PayU &amp; UPI AutoPay Health
                      </h4>
                      <div style={{ display: "flex", flexDirection: "column", gap: "8px", fontSize: "0.82rem" }}>
                        <div style={{ display: "flex", justifyContent: "space-between" }}>
                          <span style={{ color: "var(--text-muted)" }}>Active Mandates:</span>
                          <strong style={{ color: "var(--emerald)" }}>{overview?.billing_operations?.active_mandates || 0}</strong>
                        </div>
                        <div style={{ display: "flex", justifyContent: "space-between" }}>
                          <span style={{ color: "var(--text-muted)" }}>Past-Due Subscriptions:</span>
                          <strong>{overview?.billing_operations?.past_due_subscriptions || 0}</strong>
                        </div>
                        <div style={{ display: "flex", justifyContent: "space-between" }}>
                          <span style={{ color: "var(--text-muted)" }}>Pending / Failed Txns:</span>
                          <span>
                            {overview?.billing_operations?.pending_transactions || 0} /{" "}
                            {overview?.billing_operations?.failed_transactions || 0}
                          </span>
                        </div>
                      </div>
                    </div>
                  </div>
                </div>
              )}

              {/* TAB 1B: DYNAMIC PRICING & PLANS */}
              {activeTab === "pricing" && (
                <div style={{ display: "flex", flexDirection: "column", gap: "16px" }}>
                  <div className="info-card" style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: "12px", flexWrap: "wrap" }}>
                    <div>
                      <h4 style={{ margin: 0, fontSize: "0.94rem" }}>Live Server-Authoritative Pricing &amp; Package Catalog</h4>
                      <p style={{ margin: "4px 0 0", fontSize: "0.77rem", color: "var(--text-muted)" }}>
                        Changes take effect immediately in LandingView, BillingModal, and PayU/Razorpay checkout orders. Unit margin benchmark ({adminConfig?.unit_cost_benchmarks?.active_preset || "glm_deepseek_hybrid"}): Cold 20p = ₹{adminConfig?.unit_cost_benchmarks?.cold_20p_section_inr ?? 1.58} · Warm 40% cache = ₹{adminConfig?.unit_cost_benchmarks?.warm_40pct_20p_section_inr ?? 0.96} · PayU fee = 2.3%.
                      </p>
                    </div>
                    <button type="button" className="btn-secondary" style={{ color: "var(--danger)" }} onClick={handleResetAllConfig}>
                      Reset Factory Defaults
                    </button>
                  </div>

                  {configLoading && !adminConfig ? (
                    <div style={{ textAlign: "center", padding: "30px", color: "var(--text-muted)" }}>
                      Loading dynamic pricing catalog...
                    </div>
                  ) : (
                    ["bundle_packages", "modular_packages", "legacy_packages"].map((groupKey) => {
                      const groupList = adminConfig?.[groupKey] || [];
                      if (!groupList.length) return null;
                      const groupTitle =
                        groupKey === "bundle_packages"
                          ? "All-In-One Bundles (Multi-Section & Subscriptions)"
                          : groupKey === "modular_packages"
                          ? "À La Carte Modular Passes"
                          : "Legacy & Trial SKUs";
                      return (
                        <div key={groupKey} style={{ display: "flex", flexDirection: "column", gap: "10px" }}>
                          <h4 style={{ margin: "4px 0 0", fontSize: "0.88rem", color: "var(--text-secondary)" }}>
                            {groupTitle}
                          </h4>
                          <div className="admin-pkg-grid">
                            {groupList.map((pkg) => {
                              const d = pkgDrafts[pkg.code] || {};
                              const sectionsCount = Math.max(Number(d.credits || 0), Number(d.monthly_quota || 0));
                              const netRev = Number(d.amount_inr || 0) * 0.977;
                              const coldBench = Number(adminConfig?.unit_cost_benchmarks?.cold_20p_section_inr ?? 1.58);
                              const warmBench = Number(adminConfig?.unit_cost_benchmarks?.warm_40pct_20p_section_inr ?? 0.96);
                              const coldCost = sectionsCount * coldBench + Number(d.audit_credits || 0) * 0.12;
                              const warmCost = sectionsCount * warmBench + Number(d.audit_credits || 0) * 0.07;
                              const coldMarginPct = netRev > 0 ? Math.round(((netRev - coldCost) / netRev) * 100) : null;
                              const warmMarginPct = netRev > 0 ? Math.round(((netRev - warmCost) / netRev) * 100) : null;

                              const updateField = (field, val) =>
                                setPkgDrafts((prev) => ({
                                  ...prev,
                                  [pkg.code]: { ...prev[pkg.code], [field]: val },
                                }));

                              return (
                                <div key={pkg.code} className="admin-pkg-card">
                                  <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: "8px" }}>
                                    <div>
                                      <code style={{ fontSize: "0.72rem", color: "var(--primary)", fontWeight: 700 }}>{pkg.code}</code>
                                      {coldMarginPct !== null && (
                                        <span className={`margin-pill ${coldMarginPct < 55 ? "warn" : "ok"}`} style={{ marginLeft: "8px" }}>
                                          Margin: {coldMarginPct}% cold / {warmMarginPct}% warm
                                        </span>
                                      )}
                                    </div>
                                    <label style={{ display: "inline-flex", alignItems: "center", gap: "6px", fontSize: "0.75rem", fontWeight: 600, cursor: "pointer" }}>
                                      <input
                                        type="checkbox"
                                        checked={Boolean(d.enabled)}
                                        onChange={(e) => updateField("enabled", e.target.checked)}
                                      />
                                      <span>{d.enabled ? "Enabled" : "Disabled"}</span>
                                    </label>
                                  </div>

                                  <div className="input-row-grid">
                                    <div>
                                      <label className="field-label">Plan Name</label>
                                      <input
                                        type="text"
                                        className="input-field"
                                        value={d.name || ""}
                                        onChange={(e) => updateField("name", e.target.value)}
                                      />
                                    </div>
                                    <div>
                                      <label className="field-label">Badge</label>
                                      <input
                                        type="text"
                                        className="input-field"
                                        value={d.badge || ""}
                                        onChange={(e) => updateField("badge", e.target.value)}
                                      />
                                    </div>
                                  </div>

                                  <div style={{ display: "grid", gridTemplateColumns: "repeat(3, 1fr)", gap: "8px" }}>
                                    <div>
                                      <label className="field-label">Price (₹ INR)</label>
                                      <input
                                        type="number"
                                        className="input-field"
                                        value={d.amount_inr ?? 0}
                                        onChange={(e) => updateField("amount_inr", e.target.value)}
                                      />
                                    </div>
                                    <div>
                                      <label className="field-label">Strike Price (₹)</label>
                                      <input
                                        type="number"
                                        className="input-field"
                                        value={d.regular_inr ?? 0}
                                        onChange={(e) => updateField("regular_inr", e.target.value)}
                                      />
                                    </div>
                                    <div>
                                      <label className="field-label">Student Price (₹)</label>
                                      <input
                                        type="number"
                                        className="input-field"
                                        placeholder="Auto"
                                        value={d.student_amount_inr ?? ""}
                                        onChange={(e) => updateField("student_amount_inr", e.target.value)}
                                      />
                                    </div>
                                  </div>

                                  <div style={{ display: "grid", gridTemplateColumns: "repeat(4, 1fr)", gap: "6px" }}>
                                    <div>
                                      <label className="field-label">Matrix Credits</label>
                                      <input
                                        type="number"
                                        className="input-field"
                                        value={d.credits ?? 0}
                                        onChange={(e) => updateField("credits", e.target.value)}
                                      />
                                    </div>
                                    <div>
                                      <label className="field-label">Sub Quota</label>
                                      <input
                                        type="number"
                                        className="input-field"
                                        value={d.monthly_quota ?? 0}
                                        onChange={(e) => updateField("monthly_quota", e.target.value)}
                                      />
                                    </div>
                                    <div>
                                      <label className="field-label">Search Cr.</label>
                                      <input
                                        type="number"
                                        className="input-field"
                                        value={d.search_credits ?? 0}
                                        onChange={(e) => updateField("search_credits", e.target.value)}
                                      />
                                    </div>
                                    <div>
                                      <label className="field-label">Studio Cr.</label>
                                      <input
                                        type="number"
                                        className="input-field"
                                        value={d.studio_credits ?? 0}
                                        onChange={(e) => updateField("studio_credits", e.target.value)}
                                      />
                                    </div>
                                    <div>
                                      <label className="field-label">Audit Cr.</label>
                                      <input
                                        type="number"
                                        className="input-field"
                                        value={d.audit_credits ?? 0}
                                        onChange={(e) => updateField("audit_credits", e.target.value)}
                                      />
                                    </div>
                                    <div>
                                      <label className="field-label">Studio Days</label>
                                      <input
                                        type="number"
                                        className="input-field"
                                        value={d.studio_pass_days ?? 0}
                                        onChange={(e) => updateField("studio_pass_days", e.target.value)}
                                      />
                                    </div>
                                    <div>
                                      <label className="field-label">Custom Q/Sess</label>
                                      <input
                                        type="number"
                                        className="input-field"
                                        value={d.custom_queries_per_session ?? 0}
                                        onChange={(e) => updateField("custom_queries_per_session", e.target.value)}
                                      />
                                    </div>
                                    <div style={{ display: "flex", alignItems: "flex-end" }}>
                                      <button
                                        type="button"
                                        className="btn-primary"
                                        style={{ padding: "8px 10px", fontSize: "0.75rem" }}
                                        disabled={savingPkgCode === pkg.code}
                                        onClick={() => handleSavePackage(pkg.code)}
                                      >
                                        {savingPkgCode === pkg.code ? "Saving..." : "Save SKU"}
                                      </button>
                                    </div>
                                  </div>

                                  <div>
                                    <label className="field-label">Card Description</label>
                                    <input
                                      type="text"
                                      className="input-field"
                                      value={d.description || ""}
                                      onChange={(e) => updateField("description", e.target.value)}
                                    />
                                  </div>
                                </div>
                              );
                            })}
                          </div>
                        </div>
                      );
                    })
                  )}
                </div>
              )}

              {/* TAB 1B2: RAPIDROUTER MODEL ROUTING & TOKEN GUARDRAILS */}
              {activeTab === "ai_router" && (
                <div style={{ display: "flex", flexDirection: "column", gap: "16px" }}>
                  {aiRouterLoading && !aiRouter ? (
                    <div style={{ textAlign: "center", padding: "30px", color: "var(--text-muted)" }}>
                      Loading RapidRouter configuration and telemetry...
                    </div>
                  ) : (
                    <>
                      {/* Gateway Key, Spend Cap & Live Health Tester */}
                      <form className="info-card form-stack" onSubmit={handleSaveAiRouterSettings}>
                        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: "10px", flexWrap: "wrap" }}>
                          <div>
                            <h4 style={{ margin: 0, fontSize: "0.95rem" }}>
                              RapidRouter Paid Multi-Tier Gateway &amp; Spend Guardrails
                            </h4>
                            <p style={{ margin: "3px 0 0", fontSize: "0.77rem", color: "var(--text-muted)" }}>
                              Engine: <strong>{(aiRouter?.active_engine || "unconfigured").toUpperCase()}</strong> · Key:{" "}
                              <code>{aiRouter?.key_status?.configured ? `${aiRouter.key_status.masked_key} (${aiRouter.key_status.source})` : "Not Set"}</code> ·
                              Today&apos;s Spend: <strong>${aiRouter?.spent_today_usd ?? 0}</strong> (₹{aiRouter?.spent_today_inr ?? 0}) / ${aiRouter?.daily_spend_cap_usd ?? 5}
                            </p>
                          </div>
                          <button
                            type="button"
                            className="btn-secondary"
                            style={{ width: "auto" }}
                            disabled={testingRouter}
                            onClick={handleTestAiRouterConnection}
                          >
                            {testingRouter ? "Testing..." : "⚡ Test RapidRouter Connection"}
                          </button>
                        </div>

                        <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(220px, 1fr))", gap: "10px" }}>
                          <div>
                            <label className="field-label">RapidRouter API Key (Server-Side Masked)</label>
                            <input
                              type="password"
                              className="input-field"
                              placeholder={
                                aiRouter?.key_status?.configured
                                  ? `Configured (${aiRouter.key_status.masked_key}) — paste to rotate`
                                  : "sk-rr-v1-... (or set RAPIDROUTER_API_KEY in .env)"
                              }
                              value={routerKeyDraft}
                              onChange={(e) => setRouterKeyDraft(e.target.value)}
                              autoComplete="off"
                            />
                          </div>
                          <div>
                            <label className="field-label">Daily AI Spend Cap (USD, 0 = off)</label>
                            <input
                              type="number"
                              step="0.5"
                              min={0}
                              max={10000}
                              className="input-field"
                              value={routerCapDraft}
                              onChange={(e) => setRouterCapDraft(e.target.value)}
                            />
                          </div>
                          <div style={{ display: "flex", alignItems: "flex-end" }}>
                            <label className="admin-toggle-row" style={{ width: "100%", margin: 0 }}>
                              <input
                                type="checkbox"
                                checked={Boolean(routerGroqFallbackDraft)}
                                onChange={(e) => setRouterGroqFallbackDraft(e.target.checked)}
                              />
                              <span>Emergency Legacy Groq Fallback</span>
                            </label>
                          </div>
                        </div>

                        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: "10px", flexWrap: "wrap" }}>
                          <span style={{ fontSize: "0.75rem", color: "var(--text-muted)" }}>
                            Endpoint: <code>{aiRouter?.rapidrouter_base_url || "https://rapidrouter.ai/api/v1"}</code> · Gateway repairs JSON via <code>response-healing</code> ($0).
                          </span>
                          <button type="submit" className="btn-primary" style={{ width: "auto" }} disabled={savingRouter}>
                            {savingRouter ? "Saving..." : "Save Router Settings"}
                          </button>
                        </div>

                        {testRouterResult && (
                          <div
                            style={{
                              padding: "10px 12px",
                              borderRadius: "6px",
                              fontSize: "0.8rem",
                              background: !testRouterResult.ok
                                ? "rgba(239, 68, 68, 0.1)"
                                : testRouterResult.balance_warning
                                ? "rgba(245, 158, 11, 0.12)"
                                : "rgba(16, 185, 129, 0.1)",
                              border: `1px solid ${
                                !testRouterResult.ok ? "#ef4444" : testRouterResult.balance_warning ? "#f59e0b" : "#10b981"
                              }`,
                              color: !testRouterResult.ok ? "#ef4444" : testRouterResult.balance_warning ? "#d97706" : "#10b981",
                            }}
                          >
                            <strong>
                              {!testRouterResult.ok
                                ? "❌ TEST FAILED"
                                : testRouterResult.balance_warning
                                ? "⚠️ KEY VALID · ₹0 BALANCE (FREE FALLBACK ACTIVE)"
                                : "✅ CONNECTED"}
                            </strong>
                            : {testRouterResult.message}
                            {testRouterResult.ok && (
                              <span>
                                {" "}
                                · Model: <code>{testRouterResult.model}</code> · Tokens: {testRouterResult.input_tokens} in /{" "}
                                {testRouterResult.output_tokens} out · Cost: ${testRouterResult.cost_usd} (₹{testRouterResult.cost_inr})
                              </span>
                            )}
                          </div>
                        )}
                      </form>

                      {/* 4 One-Click Presets */}
                      <div className="info-card">
                        <h4 style={{ margin: "0 0 10px", fontSize: "0.92rem" }}>
                          1-Click Hybrid Routing Presets (Updated Live Across All Stages)
                        </h4>
                        <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(220px, 1fr))", gap: "10px" }}>
                          {(aiRouter?.available_presets || []).map((preset) => {
                            const isActive = routerPresetDraft === preset.id;
                            return (
                              <button
                                key={preset.id}
                                type="button"
                                onClick={() => handleSelectPreset(preset.id)}
                                disabled={savingRouter}
                                style={{
                                  textAlign: "left",
                                  padding: "12px",
                                  borderRadius: "8px",
                                  border: isActive ? "2px solid var(--primary-accent)" : "1px solid var(--border-light)",
                                  background: isActive ? "rgba(99, 102, 241, 0.08)" : "var(--card-bg)",
                                  cursor: "pointer",
                                }}
                              >
                                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: "6px", marginBottom: "4px" }}>
                                  <strong style={{ fontSize: "0.86rem", color: "var(--text-main)" }}>{preset.name}</strong>
                                  <span className="pill-badge" style={{ fontSize: "0.68rem", padding: "2px 6px" }}>
                                    {preset.badge}
                                  </span>
                                </div>
                                <div style={{ fontSize: "0.78rem", fontWeight: 700, color: "var(--emerald)", marginBottom: "4px" }}>
                                  Cold 20p: ₹{preset.cold_20p_inr} · Warm: ₹{preset.warm_20p_inr} · {preset.clouds_count} Clouds
                                </div>
                                <div style={{ fontSize: "0.73rem", color: "var(--text-muted)", lineHeight: 1.4 }}>
                                  {preset.tagline}
                                </div>
                              </button>
                            );
                          })}
                        </div>
                      </div>

                      {/* Stage-by-Stage Model Routing & Token Cap Table */}
                      <div className="info-card">
                        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: "8px", marginBottom: "10px", flexWrap: "wrap" }}>
                          <div>
                            <h4 style={{ margin: 0, fontSize: "0.92rem" }}>Stage Model Routing, Fallback Chain &amp; Strict Token Guardrails</h4>
                            <p style={{ margin: "2px 0 0", fontSize: "0.75rem", color: "var(--text-muted)" }}>
                              Separate token caps protect reasoning models (GLM-5.3, DeepSeek V4.1) from thinking truncation while keeping non-thinking Instruct tiers lean.
                            </p>
                          </div>
                          <div style={{ display: "flex", gap: "8px" }}>
                            <button type="button" className="btn-secondary" style={{ fontSize: "0.76rem" }} onClick={handleResetStageOverrides} disabled={savingRouter}>
                              Reset Stage Overrides
                            </button>
                            <button type="button" className="btn-primary" style={{ fontSize: "0.76rem", width: "auto" }} onClick={handleSaveStageOverrides} disabled={savingRouter}>
                              Save Stage Overrides
                            </button>
                          </div>
                        </div>

                        <div style={{ overflowX: "auto" }}>
                          <table className="admin-table" style={{ fontSize: "0.76rem" }}>
                            <thead>
                              <tr>
                                <th>Stage</th>
                                <th>Primary Model ID</th>
                                <th>Fallback Chain (comma-separated)</th>
                                <th>Max In Chars</th>
                                <th>Max Out (Instruct / Reason)</th>
                                <th>Max $/1M (In / Out)</th>
                              </tr>
                            </thead>
                            <tbody>
                              {(aiRouter?.effective_routes || []).map((route) => {
                                const sd = stageDrafts[route.stage] || {};
                                const setField = (k, val) =>
                                  setStageDrafts((prev) => ({
                                    ...prev,
                                    [route.stage]: { ...prev[route.stage], [k]: val },
                                  }));
                                return (
                                  <tr key={route.stage}>
                                    <td>
                                      <strong>{route.stage}</strong>
                                      <div style={{ fontSize: "0.68rem", color: "var(--text-muted)" }}>{route.tier}</div>
                                    </td>
                                    <td>
                                      <input
                                        type="text"
                                        className="input-field"
                                        style={{ minWidth: "200px", fontSize: "0.74rem", padding: "4px 6px" }}
                                        value={sd.primary_model || ""}
                                        onChange={(e) => setField("primary_model", e.target.value)}
                                      />
                                    </td>
                                    <td>
                                      <input
                                        type="text"
                                        className="input-field"
                                        style={{ minWidth: "220px", fontSize: "0.74rem", padding: "4px 6px" }}
                                        value={sd.fallback_models_str || ""}
                                        onChange={(e) => setField("fallback_models_str", e.target.value)}
                                      />
                                    </td>
                                    <td>
                                      <input
                                        type="number"
                                        className="input-field"
                                        style={{ width: "80px", fontSize: "0.74rem", padding: "4px 6px" }}
                                        value={sd.max_input_chars ?? 11000}
                                        onChange={(e) => setField("max_input_chars", e.target.value)}
                                      />
                                    </td>
                                    <td>
                                      <div style={{ display: "flex", gap: "4px" }}>
                                        <input
                                          type="number"
                                          className="input-field"
                                          style={{ width: "68px", fontSize: "0.74rem", padding: "4px 6px" }}
                                          title="Max output tokens (non-thinking)"
                                          value={sd.max_output_tokens ?? 1550}
                                          onChange={(e) => setField("max_output_tokens", e.target.value)}
                                        />
                                        <input
                                          type="number"
                                          className="input-field"
                                          style={{ width: "68px", fontSize: "0.74rem", padding: "4px 6px" }}
                                          title="Max output tokens (reasoning models)"
                                          value={sd.reasoning_max_output_tokens ?? 2600}
                                          onChange={(e) => setField("reasoning_max_output_tokens", e.target.value)}
                                        />
                                      </div>
                                    </td>
                                    <td>
                                      <div style={{ display: "flex", gap: "4px" }}>
                                        <input
                                          type="number"
                                          step="0.01"
                                          className="input-field"
                                          style={{ width: "64px", fontSize: "0.74rem", padding: "4px 6px" }}
                                          value={sd.max_prompt_usd_per_m ?? 0.25}
                                          onChange={(e) => setField("max_prompt_usd_per_m", e.target.value)}
                                        />
                                        <input
                                          type="number"
                                          step="0.01"
                                          className="input-field"
                                          style={{ width: "64px", fontSize: "0.74rem", padding: "4px 6px" }}
                                          value={sd.max_completion_usd_per_m ?? 0.75}
                                          onChange={(e) => setField("max_completion_usd_per_m", e.target.value)}
                                        />
                                      </div>
                                    </td>
                                  </tr>
                                );
                              })}
                            </tbody>
                          </table>
                        </div>
                      </div>

                      {/* Live Stage Telemetry */}
                      <div className="info-card">
                        <h4 style={{ margin: "0 0 10px", fontSize: "0.92rem" }}>
                          Live Per-Stage Token Utilization, Prefix Cache Hits &amp; Spend Telemetry
                        </h4>
                        <div style={{ overflowX: "auto" }}>
                          <table className="admin-table" style={{ fontSize: "0.78rem" }}>
                            <thead>
                              <tr>
                                <th>Stage</th>
                                <th>Calls</th>
                                <th>Input Tokens</th>
                                <th>Cached Hits</th>
                                <th>Output Tokens</th>
                                <th>Thinking Tokens</th>
                                <th>Fallbacks</th>
                                <th>Avg Latency</th>
                                <th>Cost (USD / INR)</th>
                              </tr>
                            </thead>
                            <tbody>
                              {(aiRouter?.stage_telemetry || []).length === 0 ? (
                                <tr>
                                  <td colSpan={9} style={{ textAlign: "center", color: "var(--text-muted)" }}>
                                    No AI stage calls logged yet.
                                  </td>
                                </tr>
                              ) : (
                                aiRouter.stage_telemetry.map((row) => (
                                  <tr key={row.stage}>
                                    <td><strong>{row.stage}</strong></td>
                                    <td>{row.calls}</td>
                                    <td>{row.input_tokens.toLocaleString()}</td>
                                    <td style={{ color: "var(--emerald)" }}>{row.cached_tokens.toLocaleString()}</td>
                                    <td>{row.output_tokens.toLocaleString()}</td>
                                    <td>{row.reasoning_tokens.toLocaleString()}</td>
                                    <td>{row.fallbacks_tried}</td>
                                    <td>{row.avg_latency_ms} ms</td>
                                    <td>${row.cost_usd} (₹{row.cost_inr})</td>
                                  </tr>
                                ))
                              )}
                            </tbody>
                          </table>
                        </div>
                      </div>
                    </>
                  )}
                </div>
              )}

              {/* TAB 1C: FEATURE FLAGS, QUOTAS & ANNOUNCEMENT */}
              {activeTab === "features" && (
                <form className="info-card form-stack" onSubmit={handleSaveFeaturesAndLimits}>
                  <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: "10px", flexWrap: "wrap" }}>
                    <div>
                      <h4 style={{ margin: 0, fontSize: "0.95rem" }}>Live Feature Flags, Quotas &amp; Platform Controls</h4>
                      <p style={{ margin: "3px 0 0", fontSize: "0.77rem", color: "var(--text-muted)" }}>
                        Toggle v3 modules globally, configure Student Discount %, adjust paper/section limits, or publish an announcement banner.
                      </p>
                    </div>
                    <button type="button" className="btn-secondary" style={{ color: "var(--danger)" }} onClick={handleResetAllConfig}>
                      Reset Defaults
                    </button>
                  </div>

                  <div>
                    <label className="field-label" htmlFor="admin-banner-input">Global Top Announcement Banner (optional — leave blank to hide)</label>
                    <input
                      id="admin-banner-input"
                      type="text"
                      className="input-field"
                      placeholder="e.g., New: Click Column 7 & 12 figure icons to inspect extracted PDF charts and tables!"
                      value={bannerDraft}
                      onChange={(e) => setBannerDraft(e.target.value)}
                      maxLength={500}
                    />
                  </div>

                  <div style={{ padding: "12px", borderRadius: "10px", border: "1px solid var(--border-light)", background: "var(--bg-subtle)", display: "flex", flexDirection: "column", gap: "10px" }}>
                    <strong style={{ fontSize: "0.86rem", color: "var(--text-main)" }}>About &amp; Contact Settings (Top Header)</strong>
                    <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(220px, 1fr))", gap: "10px" }}>
                      <div>
                        <label className="field-label" htmlFor="admin-contact-email">Public Contact Email</label>
                        <input
                          id="admin-contact-email"
                          type="email"
                          className="input-field"
                          value={contactEmailDraft}
                          onChange={(e) => setContactEmailDraft(e.target.value)}
                          placeholder="mdsqkhan@gmail.com"
                          maxLength={160}
                        />
                      </div>
                      <div>
                        <label className="field-label" htmlFor="admin-about-headline">About Headline</label>
                        <input
                          id="admin-about-headline"
                          type="text"
                          className="input-field"
                          value={aboutHeadlineDraft}
                          onChange={(e) => setAboutHeadlineDraft(e.target.value)}
                          maxLength={160}
                        />
                      </div>
                    </div>
                    <div>
                      <label className="field-label" htmlFor="admin-about-summary">About Description</label>
                      <textarea
                        id="admin-about-summary"
                        rows={2}
                        className="input-field"
                        value={aboutSummaryDraft}
                        onChange={(e) => setAboutSummaryDraft(e.target.value)}
                        maxLength={1200}
                      />
                    </div>
                    <div>
                      <label className="field-label" htmlFor="admin-contact-note">Contact Support Note</label>
                      <input
                        id="admin-contact-note"
                        type="text"
                        className="input-field"
                        value={contactNoteDraft}
                        onChange={(e) => setContactNoteDraft(e.target.value)}
                        maxLength={500}
                      />
                    </div>
                  </div>

                  <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(260px, 1fr))", gap: "10px" }}>
                    {FLAG_META.map((fm) => (
                      <label key={fm.key} className="admin-toggle-row">
                        <input
                          type="checkbox"
                          checked={Boolean(flagsDraft[fm.key])}
                          onChange={(e) =>
                            setFlagsDraft((prev) => ({ ...prev, [fm.key]: e.target.checked }))
                          }
                        />
                        <span>{fm.label}</span>
                      </label>
                    ))}
                  </div>

                  <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(210px, 1fr))", gap: "10px", marginTop: "6px" }}>
                    <div>
                      <label className="field-label">Global Student Discount (%)</label>
                      <input
                        type="number"
                        min={0}
                        max={90}
                        className="input-field"
                        value={studentDiscountDraft}
                        onChange={(e) => setStudentDiscountDraft(e.target.value)}
                      />
                    </div>
                    {QUOTA_META.map((qm) => (
                      <div key={qm.key}>
                        <label className="field-label">{qm.label}</label>
                        <input
                          type="number"
                          min={qm.min}
                          max={qm.max}
                          className="input-field"
                          value={quotasDraft[qm.key] ?? ""}
                          onChange={(e) =>
                            setQuotasDraft((prev) => ({ ...prev, [qm.key]: e.target.value }))
                          }
                        />
                      </div>
                    ))}
                  </div>

                  <div style={{ display: "flex", justifyContent: "flex-end", gap: "8px", marginTop: "8px" }}>
                    <button type="submit" className="btn-primary" style={{ width: "auto" }} disabled={savingFeatures}>
                      {savingFeatures ? "Saving Config..." : "Save Feature Flags & Limits"}
                    </button>
                  </div>
                </form>
              )}

              {/* TAB 2: USER MANAGEMENT */}
              {activeTab === "users" && (
                <div style={{ display: "flex", flexDirection: "column", gap: "16px" }}>
                  {/* Search and Filters Bar */}
                  <div
                    style={{
                      display: "flex",
                      justifyContent: "space-between",
                      alignItems: "center",
                      gap: "12px",
                      flexWrap: "wrap",
                    }}
                  >
                    <form onSubmit={handleSearchSubmit} style={{ display: "flex", gap: "8px", flex: 1, minWidth: "260px" }}>
                      <input
                        type="text"
                        className="input-field"
                        placeholder="Search users by email or name..."
                        value={searchQuery}
                        onChange={(e) => setSearchQuery(e.target.value)}
                        style={{ margin: 0 }}
                      />
                      <button type="submit" className="btn-primary" style={{ padding: "6px 16px", whiteSpace: "nowrap" }}>
                        Search
                      </button>
                    </form>

                    <div style={{ display: "flex", gap: "6px", alignItems: "center" }}>
                      <span style={{ fontSize: "0.78rem", color: "var(--text-muted)" }}>Role:</span>
                      <button
                        type="button"
                        className={`pill-badge interactive ${roleFilter === "all" ? "active" : ""}`}
                        style={{ fontSize: "0.75rem", padding: "4px 10px" }}
                        onClick={() => setRoleFilter("all")}
                      >
                        All
                      </button>
                      <button
                        type="button"
                        className={`pill-badge interactive ${roleFilter === "admin" ? "active" : ""}`}
                        style={{ fontSize: "0.75rem", padding: "4px 10px" }}
                        onClick={() => setRoleFilter("admin")}
                      >
                        Admins
                      </button>
                      <button
                        type="button"
                        className={`pill-badge interactive ${roleFilter === "user" ? "active" : ""}`}
                        style={{ fontSize: "0.75rem", padding: "4px 10px" }}
                        onClick={() => setRoleFilter("user")}
                      >
                        Users
                      </button>
                    </div>
                  </div>

                  {/* Users Table */}
                  <div className="clean-table-wrap">
                    <table className="clean-table">
                      <thead>
                        <tr>
                          <th>User</th>
                          <th>Role</th>
                          <th>Verified</th>
                          <th>Full Credits</th>
                          <th>Quick Runs</th>
                          <th>Joined</th>
                          <th style={{ textAlign: "right" }}>Actions</th>
                        </tr>
                      </thead>
                      <tbody>
                        {usersLoading ? (
                          <tr>
                            <td colSpan={7} style={{ textAlign: "center", padding: "24px", color: "var(--text-muted)" }}>
                              Loading users...
                            </td>
                          </tr>
                        ) : usersList.length === 0 ? (
                          <tr>
                            <td colSpan={7} style={{ textAlign: "center", padding: "24px", color: "var(--text-muted)" }}>
                              No users match criteria.
                            </td>
                          </tr>
                        ) : (
                          usersList.map((u) => {
                            const isUserAdmin = u.role === "admin";
                            return (
                              <tr key={u.id}>
                                <td>
                                  <div style={{ display: "flex", flexDirection: "column" }}>
                                    <strong style={{ fontSize: "0.86rem", color: "var(--text-main)" }}>
                                      {u.email}
                                    </strong>
                                    <span style={{ fontSize: "0.75rem", color: "var(--text-muted)" }}>
                                      {u.full_name || "Scholar"} {u.phone ? `• ${u.phone}` : ""}
                                    </span>
                                  </div>
                                </td>
                                <td>
                                  <span
                                    className="pill-badge"
                                    style={{
                                      fontSize: "0.7rem",
                                      padding: "2px 8px",
                                      background: isUserAdmin ? "rgba(168, 85, 247, 0.15)" : "rgba(148, 163, 184, 0.12)",
                                      color: isUserAdmin ? "#a855f7" : "var(--text-muted)",
                                      borderColor: isUserAdmin ? "rgba(168, 85, 247, 0.4)" : "var(--border-light)",
                                      fontWeight: 600,
                                    }}
                                  >
                                    {u.role.toUpperCase()}
                                  </span>
                                </td>
                                <td>
                                  <span
                                    style={{
                                      fontSize: "0.75rem",
                                      color: u.email_verified ? "var(--emerald)" : "var(--amber)",
                                      fontWeight: 500,
                                    }}
                                  >
                                    {u.email_verified ? "✓ Verified" : "⏳ Unverified"}
                                  </span>
                                </td>
                                <td>
                                  <span style={{ fontWeight: 600 }}>{u.full_review_credits ?? 0}</span>
                                </td>
                                <td>
                                  <span>{u.free_quick_runs_remaining ?? 0}</span>
                                </td>
                                <td>
                                  <span style={{ fontSize: "0.75rem", color: "var(--text-muted)" }}>
                                    {u.created_at ? new Date(u.created_at).toLocaleDateString() : "—"}
                                  </span>
                                </td>
                                <td style={{ textAlign: "right" }}>
                                  <div style={{ display: "flex", gap: "6px", justifyContent: "flex-end", flexWrap: "wrap" }}>
                                    {/* Quick Grants */}
                                    <button
                                      type="button"
                                      className="btn-secondary"
                                      style={{ padding: "3px 8px", fontSize: "0.72rem" }}
                                      title="Grant 1 Full Review Credit"
                                      onClick={() => handleQuickGrant(u.id, u.email, 1, 0)}
                                    >
                                      +1 Full
                                    </button>
                                    <button
                                      type="button"
                                      className="btn-secondary"
                                      style={{ padding: "3px 8px", fontSize: "0.72rem" }}
                                      title="Grant 5 Quick Runs"
                                      onClick={() => handleQuickGrant(u.id, u.email, 0, 5)}
                                    >
                                      +5 Quick
                                    </button>
                                    {/* Role Toggle */}
                                    <button
                                      type="button"
                                      className="btn-secondary"
                                      style={{
                                        padding: "3px 8px",
                                        fontSize: "0.72rem",
                                        color: isUserAdmin ? "var(--amber)" : "#a855f7",
                                      }}
                                      onClick={() => handleToggleRole(u.id, u.role)}
                                    >
                                      {isUserAdmin ? "Demote" : "Promote"}
                                    </button>
                                    <button
                                      type="button"
                                      className="link-btn"
                                      style={{ fontSize: "0.72rem", color: "var(--amber)" }}
                                      onClick={() => handleResetUserPassword(u.id, u.email)}
                                      title="Reset user password"
                                    >
                                      Reset Pass
                                    </button>
                                    {/* Custom Adjust select */}
                                    <button
                                      type="button"
                                      className="link-btn"
                                      style={{ fontSize: "0.72rem" }}
                                      onClick={() => {
                                        setGrantUserId(u.id);
                                        setGrantUserEmail(u.email);
                                        window.scrollTo({ top: document.body.scrollHeight, behavior: "smooth" });
                                      }}
                                    >
                                      Select
                                    </button>
                                  </div>
                                </td>
                              </tr>
                            );
                          })
                        )}
                      </tbody>
                    </table>
                  </div>

                  {/* Audited Custom Credit Adjustment Card */}
                  <form className="info-card form-stack" onSubmit={handleGrantCredits} style={{ marginTop: "12px" }}>
                    <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                      <h4 style={{ margin: 0, fontSize: "0.9rem" }}>Audited Credit Adjustment</h4>
                      {grantUserEmail && (
                        <span style={{ fontSize: "0.78rem", color: "#a855f7" }}>
                          Target: <strong>{grantUserEmail}</strong>
                        </span>
                      )}
                    </div>
                    <div style={{ display: "grid", gridTemplateColumns: "2fr 1fr 1fr 1fr 1fr 1fr", gap: "8px" }}>
                      <input
                        type="text"
                        className="input-field"
                        placeholder="User ID (or click Select above)"
                        value={grantUserId}
                        onChange={(e) => setGrantUserId(e.target.value)}
                        required
                      />
                      <input
                        type="number"
                        className="input-field"
                        placeholder="Full (+/-)"
                        title="Full Matrix Credits (+/-)"
                        value={fullDelta}
                        onChange={(e) => setFullDelta(e.target.value)}
                      />
                      <input
                        type="number"
                        className="input-field"
                        placeholder="Quick (+/-)"
                        title="Quick Runs (+/-)"
                        value={quickDelta}
                        onChange={(e) => setQuickDelta(e.target.value)}
                      />
                      <input
                        type="number"
                        className="input-field"
                        placeholder="Search (+/-)"
                        title="Search Credits (+/-)"
                        value={searchDelta}
                        onChange={(e) => setSearchDelta(e.target.value)}
                      />
                      <input
                        type="number"
                        className="input-field"
                        placeholder="Studio (+/-)"
                        title="Studio Credits (+/-)"
                        value={studioDelta}
                        onChange={(e) => setStudioDelta(e.target.value)}
                      />
                      <input
                        type="number"
                        className="input-field"
                        placeholder="Audit (+/-)"
                        title="Reviewer Audit Credits (+/-)"
                        value={auditDelta}
                        onChange={(e) => setAuditDelta(e.target.value)}
                      />
                    </div>
                    <div style={{ display: "flex", gap: "8px" }}>
                      <input
                        type="text"
                        className="input-field"
                        placeholder="Audit justification rationale (e.g. support resolution, manual VIP grant)"
                        value={reason}
                        onChange={(e) => setReason(e.target.value)}
                        minLength={4}
                        required
                        style={{ margin: 0 }}
                      />
                      <button
                        type="submit"
                        className="btn-primary"
                        style={{ width: "auto", whiteSpace: "nowrap" }}
                        disabled={submittingCredits}
                      >
                        {submittingCredits ? "Applying..." : "Apply Adjustment"}
                      </button>
                    </div>
                  </form>
                </div>
              )}

              {/* TAB 3: AUDIT & SECURITY LOGS */}
              {activeTab === "audits" && (
                <div style={{ display: "flex", flexDirection: "column", gap: "12px" }}>
                  <p style={{ margin: 0, fontSize: "0.78rem", color: "var(--text-muted)" }}>
                    Real-time immutable audit trail of logins, credit adjustments, and security events.
                  </p>
                  <div className="clean-table-wrap">
                    <table className="clean-table">
                      <thead>
                        <tr>
                          <th>Timestamp</th>
                          <th>Action</th>
                          <th>User / Actor ID</th>
                          <th>Target</th>
                          <th>IP Address</th>
                        </tr>
                      </thead>
                      <tbody>
                        {(overview?.recent_audits || []).length === 0 ? (
                          <tr>
                            <td colSpan={5} style={{ textAlign: "center", padding: "24px", color: "var(--text-muted)" }}>
                              No audit logs recorded yet.
                            </td>
                          </tr>
                        ) : (
                          (overview?.recent_audits || []).map((a) => (
                            <tr key={a.id}>
                              <td style={{ fontSize: "0.75rem", color: "var(--text-muted)", whiteSpace: "nowrap" }}>
                                {a.created_at ? new Date(a.created_at).toLocaleString() : "—"}
                              </td>
                              <td>
                                <span
                                  className="pill-badge"
                                  style={{
                                    fontSize: "0.7rem",
                                    padding: "2px 6px",
                                    fontWeight: 600,
                                    borderColor: "var(--border-light)",
                                  }}
                                >
                                  {a.action}
                                </span>
                              </td>
                              <td style={{ fontSize: "0.78rem", fontFamily: "monospace" }}>
                                {a.user_id ? `${a.user_id.slice(0, 8)}...` : "system"}
                              </td>
                              <td style={{ fontSize: "0.78rem" }}>
                                {a.target_type ? `${a.target_type}: ${a.target_id?.slice(0, 8)}...` : "—"}
                              </td>
                              <td style={{ fontSize: "0.75rem", color: "var(--text-muted)", fontFamily: "monospace" }}>
                                {a.ip_address || "127.0.0.1"}
                              </td>
                            </tr>
                          ))
                        )}
                      </tbody>
                    </table>
                  </div>
                </div>
              )}

              {/* TAB 4: SYSTEM MAINTENANCE */}
              {activeTab === "maintenance" && (
                <div style={{ display: "flex", flexDirection: "column", gap: "14px" }}>
                  <div className="info-card">
                    <h4 style={{ margin: "0 0 6px", fontSize: "0.92rem", color: "var(--text-main)" }}>
                      🔄 Automated PayU UPI AutoPay Billing Engine Pass
                    </h4>
                    <p style={{ margin: "0 0 12px", fontSize: "0.78rem", color: "var(--text-muted)", lineHeight: 1.5 }}>
                      Triggers an immediate reconciliation pass for recurring subscriptions, sends 48h pre-debit
                      notifications to PayU for due renewals, executes scheduled debits, and updates credit quotas.
                    </p>
                    <button type="button" className="btn-primary" onClick={handleRunBillingCycle} style={{ width: "auto" }}>
                      Run Recurring Billing Engine Now
                    </button>
                  </div>

                  <div className="info-card">
                    <h4 style={{ margin: "0 0 6px", fontSize: "0.92rem", color: "var(--text-main)" }}>
                      🗑️ Privacy &amp; Storage Retention PDF Purge
                    </h4>
                    <p style={{ margin: "0 0 12px", fontSize: "0.78rem", color: "var(--text-muted)", lineHeight: 1.5 }}>
                      Purges binary PDF files for sessions that have exceeded the 30-day retention policy. Extracted 20-column
                      matrices, citations, and syntheses remain fully preserved in database.
                    </p>
                    <button type="button" className="btn-secondary" onClick={handlePurgeExpired} style={{ width: "auto" }}>
                      Purge Expired PDF Binaries
                    </button>
                  </div>

                  <div className="info-card">
                    <h4 style={{ margin: "0 0 6px", fontSize: "0.92rem", color: "var(--text-main)" }}>
                      📧 Transactional Email Live Diagnostics
                    </h4>
                    <p style={{ margin: "0 0 12px", fontSize: "0.78rem", color: "var(--text-muted)", lineHeight: 1.5 }}>
                      Dispatch an immediate test message through your active backend providers (Brevo HTTP API, SMTP, Resend) to diagnose delivery, authentication, firewall blocks, or spam filtering in real time.
                    </p>
                    <div style={{ display: "flex", gap: "8px", alignItems: "center", marginBottom: "10px" }}>
                      <input
                        type="email"
                        value={testEmailAddr}
                        onChange={(e) => setTestEmailAddr(e.target.value)}
                        placeholder="recipient@example.com"
                        style={{
                          flex: 1,
                          padding: "8px 12px",
                          borderRadius: "6px",
                          border: "1px solid var(--border-color)",
                          background: "var(--card-bg)",
                          color: "var(--text-main)",
                          fontSize: "0.85rem",
                        }}
                      />
                      <button
                        type="button"
                        className="btn-primary"
                        onClick={handleSendTestEmail}
                        disabled={testingEmail || !testEmailAddr.trim()}
                        style={{ width: "auto", whiteSpace: "nowrap" }}
                      >
                        {testingEmail ? "Dispatching..." : "Send Test Email"}
                      </button>
                    </div>

                    {testEmailResult && (
                      <div
                        style={{
                          padding: "10px 14px",
                          borderRadius: "6px",
                          fontSize: "0.82rem",
                          lineHeight: 1.5,
                          background: testEmailResult.ok ? "rgba(16, 185, 129, 0.1)" : "rgba(239, 68, 68, 0.1)",
                          border: `1px solid ${testEmailResult.ok ? "#10b981" : "#ef4444"}`,
                          color: testEmailResult.ok ? "#10b981" : "#ef4444",
                        }}
                      >
                        <strong>{testEmailResult.ok ? "✅ SUCCESS" : "❌ DELIVERY FAILED"}</strong>: {testEmailResult.message}
                        {testEmailResult.details && (
                          <pre style={{ margin: "8px 0 0", fontSize: "0.72rem", overflowX: "auto", background: "rgba(0,0,0,0.2)", padding: "8px", borderRadius: "4px" }}>
                            {JSON.stringify(testEmailResult.details, null, 2)}
                          </pre>
                        )}
                      </div>
                    )}
                  </div>
                </div>
              )}
            </>
          )}
        </div>
      </div>
    </div>
  );
}
