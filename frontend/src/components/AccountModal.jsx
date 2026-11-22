import React, { useState } from "react";
import { apiRequest, setAccessToken } from "../api";

export default function AccountModal({ user, onClose, onUserUpdated, onAccountDeleted, onOpenAdmin }) {
  const isAdmin =
    user?.role === "admin" ||
    ["saqibkhan17may@gmail.com", "aazib12j@gmail.com", "mdsqkhan@gmail.com"].includes(
      (user?.email || "").toLowerCase().trim()
    );

  const [fullName, setFullName] = useState(user?.full_name || "");
  const [phone, setPhone] = useState(user?.phone || "");
  const [currentPassword, setCurrentPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [confirmEmail, setConfirmEmail] = useState("");
  const [saving, setSaving] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [error, setError] = useState("");
  const [successMsg, setSuccessMsg] = useState("");

  const handleUpdateProfile = async (e) => {
    e.preventDefault();
    setError("");
    setSuccessMsg("");
    setSaving(true);
    try {
      const payload = { full_name: fullName, phone: phone.trim() };
      if (newPassword) {
        payload.current_password = currentPassword;
        payload.new_password = newPassword;
      }
      const data = await apiRequest("/api/users/me", {
        method: "PATCH",
        body: JSON.stringify(payload),
      });
      if (data?.user) onUserUpdated(data.user);
      setCurrentPassword("");
      setNewPassword("");
      setSuccessMsg("Account settings saved.");
    } catch (err) {
      setError(err.message || "Could not update profile.");
    } finally {
      setSaving(false);
    }
  };

  const handleDeleteAccount = async (e) => {
    e.preventDefault();
    setError("");
    setDeleting(true);
    try {
      await apiRequest("/api/users/me", {
        method: "DELETE",
        body: JSON.stringify({ confirm_email: confirmEmail }),
      });
      setAccessToken(null);
      onAccountDeleted();
    } catch (err) {
      setError(err.message || "Account deletion failed.");
      setDeleting(false);
    }
  };

  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div className="modal-card" onClick={(e) => e.stopPropagation()} role="dialog" aria-modal="true">
        <div className="modal-header">
          <h2>Account &amp; Privacy Settings</h2>
          <div style={{ display: "flex", gap: "8px", alignItems: "center" }}>
            {isAdmin && (
              <button
                type="button"
                className="btn-secondary"
                style={{ padding: "4px 12px", fontSize: "0.8rem", color: "#a855f7", borderColor: "#a855f7", fontWeight: 700 }}
                onClick={() => {
                  onClose();
                  if (onOpenAdmin) onOpenAdmin();
                }}
              >
                Admin Console
              </button>
            )}
            <button type="button" className="btn-remove" onClick={onClose} aria-label="Close">
              ✕
            </button>
          </div>
        </div>

        {error && <div className="alert-banner error">{error}</div>}
        {successMsg && <div className="alert-banner success">{successMsg}</div>}

        <form className="form-stack" onSubmit={handleUpdateProfile}>
          <div>
            <label className="field-label">Registered Email</label>
            <input type="text" className="input-field" value={user?.email || ""} disabled />
          </div>
          <div>
            <label className="field-label" htmlFor="acct-name">Full Name</label>
            <input
              id="acct-name"
              type="text"
              className="input-field"
              value={fullName}
              onChange={(e) => setFullName(e.target.value)}
              maxLength={120}
            />
          </div>
          <div>
            <label className="field-label" htmlFor="acct-phone">10-Digit Mobile Number (for UPI AutoPay)</label>
            <input
              id="acct-phone"
              type="tel"
              className="input-field"
              placeholder="e.g. 9876543210"
              value={phone}
              onChange={(e) => setPhone(e.target.value)}
              maxLength={20}
            />
          </div>
          <div>
            <label className="field-label" htmlFor="acct-cur-pw">Current Password (only if changing password)</label>
            <input
              id="acct-cur-pw"
              type="password"
              className="input-field"
              value={currentPassword}
              onChange={(e) => setCurrentPassword(e.target.value)}
              autoComplete="current-password"
            />
          </div>
          <div>
            <label className="field-label" htmlFor="acct-new-pw">New Password</label>
            <input
              id="acct-new-pw"
              type="password"
              className="input-field"
              placeholder="Min 8 chars, uppercase, lowercase & number"
              value={newPassword}
              onChange={(e) => setNewPassword(e.target.value)}
              autoComplete="new-password"
            />
          </div>
          <button type="submit" className="btn-primary" disabled={saving}>
            {saving ? "Saving..." : "Save Profile"}
          </button>
        </form>

        <div
          style={{
            borderTop: "1px solid var(--border-light)",
            paddingTop: "14px",
            display: "flex",
            flexDirection: "column",
            gap: "10px",
          }}
        >
          <div style={{ fontWeight: 700, fontSize: "0.86rem", color: "var(--danger)" }}>
            Danger Zone — Permanent Account &amp; Data Erasure
          </div>
          <p style={{ fontSize: "0.76rem", color: "var(--text-muted)", lineHeight: 1.45 }}>
            Permanently deletes your account, all literature review sessions, extracted matrices, stored PDFs, and
            exported files. Type <strong>{user?.email}</strong> to confirm.
          </p>
          <form className="form-stack" onSubmit={handleDeleteAccount}>
            <input
              type="email"
              className="input-field"
              placeholder={user?.email || "Confirm your email"}
              value={confirmEmail}
              onChange={(e) => setConfirmEmail(e.target.value)}
              required
            />
            <button
              type="submit"
              className="btn-secondary"
              style={{
                justifyContent: "center",
                borderColor: "#fecaca",
                background: "var(--danger-soft)",
                color: "var(--danger)",
              }}
              disabled={deleting || confirmEmail.trim().toLowerCase() !== (user?.email || "").toLowerCase()}
            >
              {deleting ? "Deleting Account..." : "Permanently Delete My Account"}
            </button>
          </form>
        </div>
      </div>
    </div>
  );
}

