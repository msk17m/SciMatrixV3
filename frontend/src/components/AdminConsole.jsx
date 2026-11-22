import React, { useEffect, useState } from "react";
import { apiRequest } from "../api";

export default function AdminConsole({ onClose }) {
  const [activeTab, setActiveTab] = useState("analytics"); // "analytics" | "users" | "audits" | "maintenance"
  const [overview, setOverview] = useState(null);
  const [usersList, setUsersList] = useState([]);
  const [totalUsersCount, setTotalUsersCount] = useState(0);
  const [loading, setLoading] = useState(true);
  const [usersLoading, setUsersLoading] = useState(false);
  const [error, setError] = useState("");
  const [msg, setMsg] = useState("");

  // Search & Filter
  const [searchQuery, setSearchQuery] = useState("");
  const [roleFilter, setRoleFilter] = useState("all");

  // Support Credit Adjustment
  const [grantUserId, setGrantUserId] = useState("");
  const [grantUserEmail, setGrantUserEmail] = useState("");
  const [fullDelta, setFullDelta] = useState(1);
  const [quickDelta, setQuickDelta] = useState(0);
  const [reason, setReason] = useState("");
  const [submittingCredits, setSubmittingCredits] = useState(false);

  // Email Transmission Diagnostics
  const [testEmailAddr, setTestEmailAddr] = useState("saqibkhan17may@gmail.com");
  const [testingEmail, setTestingEmail] = useState(false);
  const [testEmailResult, setTestEmailResult] = useState(null);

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
    }
  }, [activeTab, roleFilter]);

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
          full_credits_delta: Number(fullDelta),
          quick_runs_delta: Number(quickDelta),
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
                      <div className="kpi-label">Gemini AI Incurred Cost</div>
                      <div className="kpi-val">${overview?.ai_telemetry?.estimated_cost_usd || 0}</div>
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
                        ⚡ Gemini AI Token Telemetry
                      </h4>
                      <div style={{ display: "flex", flexDirection: "column", gap: "8px", fontSize: "0.82rem" }}>
                        <div style={{ display: "flex", justifyContent: "space-between" }}>
                          <span style={{ color: "var(--text-muted)" }}>Total Input Tokens:</span>
                          <strong>{(overview?.ai_telemetry?.total_input_tokens || 0).toLocaleString()}</strong>
                        </div>
                        <div style={{ display: "flex", justifyContent: "space-between" }}>
                          <span style={{ color: "var(--text-muted)" }}>Total Output Tokens:</span>
                          <strong>{(overview?.ai_telemetry?.total_output_tokens || 0).toLocaleString()}</strong>
                        </div>
                        <div style={{ display: "flex", justifyContent: "space-between" }}>
                          <span style={{ color: "var(--text-muted)" }}>Est. Upstream Cost:</span>
                          <strong style={{ color: "#a855f7" }}>${overview?.ai_telemetry?.estimated_cost_usd || 0} USD</strong>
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
                    <div style={{ display: "grid", gridTemplateColumns: "2fr 1fr 1fr", gap: "8px" }}>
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
                        placeholder="Full Credits (+/-)"
                        value={fullDelta}
                        onChange={(e) => setFullDelta(e.target.value)}
                      />
                      <input
                        type="number"
                        className="input-field"
                        placeholder="Quick Runs (+/-)"
                        value={quickDelta}
                        onChange={(e) => setQuickDelta(e.target.value)}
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
