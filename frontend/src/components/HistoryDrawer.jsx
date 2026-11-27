import React, { useEffect, useState } from "react";
import { apiRequest } from "../api";

export default function HistoryDrawer({ activeSessionId, onSelectSession, onSessionDeleted, onClose }) {
  const [sessions, setSessions] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  const fetchHistory = async () => {
    setLoading(true);
    setError("");
    try {
      const data = await apiRequest("/api/sessions?limit=50");
      setSessions(data?.sessions || []);
    } catch (err) {
      setError(err.message || "Failed to load session history.");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    fetchHistory();
  }, []);

  const handleDelete = async (e, sid) => {
    e.stopPropagation();
    setError("");
    try {
      await apiRequest(`/api/sessions/${sid}`, { method: "DELETE" });
      setSessions((prev) => prev.filter((s) => s.session_id !== sid));
      if (onSessionDeleted) onSessionDeleted(sid);
    } catch (err) {
      setError(err.message || "Unable to delete session.");
    }
  };

  return (
    <div className="quote-drawer-backdrop" onClick={onClose}>
      <div className="quote-drawer" onClick={(e) => e.stopPropagation()} role="dialog" aria-modal="true">
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
          <h3 style={{ fontFamily: "var(--font-heading)", fontSize: "1.05rem" }}>
            Your Research History
          </h3>
          <button type="button" className="btn-remove" onClick={onClose} aria-label="Close">
            ✕
          </button>
        </div>

        {error && <div className="alert-banner error">{error}</div>}

        {loading ? (
          <div style={{ fontSize: "0.82rem", color: "var(--text-muted)" }}>Loading sessions...</div>
        ) : sessions.length === 0 ? (
          <div style={{ fontSize: "0.82rem", color: "var(--text-muted)" }}>
            No saved literature reviews yet. Upload at least 2 academic PDFs to start your first review.
          </div>
        ) : (
          <div style={{ display: "flex", flexDirection: "column", gap: "10px" }}>
            {sessions.map((s) => {
              const isCurrent = s.session_id === activeSessionId;
              return (
                <div
                  key={s.session_id}
                  onClick={() => onSelectSession(s.session_id)}
                  style={{
                    padding: "12px 14px",
                    borderRadius: "10px",
                    border: isCurrent ? "1.5px solid var(--primary)" : "1px solid var(--border-light)",
                    background: isCurrent ? "var(--primary-soft)" : "#ffffff",
                    cursor: "pointer",
                    display: "flex",
                    flexDirection: "column",
                    gap: "6px",
                  }}
                >
                  <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start", gap: "8px" }}>
                    <strong style={{ fontSize: "0.85rem", color: "var(--text-main)", lineHeight: 1.35 }}>
                      {s.topic}
                    </strong>
                    <button
                      type="button"
                      className="btn-remove"
                      title="Delete session & stored PDFs"
                      aria-label={`Delete session ${s.topic || "draft"} and stored PDFs`}
                      onClick={(e) => handleDelete(e, s.session_id)}
                    >
                      ✕
                    </button>
                  </div>
                  <div style={{ display: "flex", gap: "6px", flexWrap: "wrap", alignItems: "center", fontSize: "0.72rem", color: "var(--text-muted)" }}>
                    <span className="pill-badge" style={{ padding: "2px 8px" }}>
                      {s.mode === "full" ? "Full (20-Col)" : "Quick (8-Col)"}
                    </span>
                    <span className={`pill-badge ${s.status === "done" ? "emerald" : ""}`} style={{ padding: "2px 8px" }}>
                      {s.status}
                    </span>
                    <span>{s.paper_count} papers</span>
                    {s.created_at && <span>· {new Date(s.created_at).toLocaleDateString()}</span>}
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </div>
    </div>
  );
}

