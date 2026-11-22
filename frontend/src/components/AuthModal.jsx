import React, { useEffect, useRef, useState } from "react";
import { apiRequest, resolveApiUrl, setAccessToken } from "../api";

const DEFAULT_GOOGLE_CLIENT_ID =
  "436539783207-fujqu1b9h2qbq68ko64fal4n3kqkds18.apps.googleusercontent.com";
const ENV_GOOGLE_CLIENT_ID = (
  import.meta.env?.VITE_GOOGLE_CLIENT_ID || DEFAULT_GOOGLE_CLIENT_ID
).trim();

function loadGoogleIdentityScript() {
  return new Promise((resolve, reject) => {
    if (window.google?.accounts?.id) {
      resolve(window.google);
      return;
    }
    const existing = document.getElementById("google-gis-script");
    if (existing) {
      existing.addEventListener("load", () => resolve(window.google));
      existing.addEventListener("error", () => reject(new Error("Failed to load Google Sign-In script.")));
      return;
    }
    const script = document.createElement("script");
    script.id = "google-gis-script";
    script.src = "https://accounts.google.com/gsi/client";
    script.async = true;
    script.defer = true;
    script.onload = () => resolve(window.google);
    script.onerror = () => reject(new Error("Failed to load Google Sign-In script."));
    document.head.appendChild(script);
  });
}

export default function AuthModal({ initialMode = "login", resetToken = "", onClose, onAuthSuccess }) {
  const [mode, setMode] = useState(initialMode); // login | register | forgot | reset
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [fullName, setFullName] = useState("");
  const [tokenInput, setTokenInput] = useState(resetToken || "");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [infoMsg, setInfoMsg] = useState("");
  const [googleClientId, setGoogleClientId] = useState(ENV_GOOGLE_CLIENT_ID);
  const [gisRendered, setGisRendered] = useState(false);
  const googleBtnContainerRef = useRef(null);

  useEffect(() => {
    let cancelled = false;
    if (googleClientId) return undefined;
    fetch(resolveApiUrl("/api/auth/google/config"))
      .then((r) => (r.ok ? r.json() : null))
      .then((cfg) => {
        if (!cancelled && cfg?.client_id) {
          setGoogleClientId(cfg.client_id.trim());
        }
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, [googleClientId]);

  const exchangeGoogleToken = async (payload) => {
    setError("");
    setInfoMsg("");
    setLoading(true);
    try {
      const data = await apiRequest(
        "/api/auth/google",
        {
          method: "POST",
          body: JSON.stringify(payload),
        },
        false
      );
      setAccessToken(data.access_token, data.refresh_token);
      onAuthSuccess(data.user, data.message);
    } catch (err) {
      setError(err.message || "Google authentication failed.");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    let cancelled = false;
    if (!googleClientId || (mode !== "login" && mode !== "register")) {
      setGisRendered(false);
      return undefined;
    }
    loadGoogleIdentityScript()
      .then((google) => {
        if (cancelled || !google?.accounts?.id || !googleBtnContainerRef.current) return;
        google.accounts.id.initialize({
          client_id: googleClientId,
          callback: (resp) => {
            if (resp?.credential) {
              exchangeGoogleToken({ id_token: resp.credential });
            }
          },
        });
        googleBtnContainerRef.current.replaceChildren();
        google.accounts.id.renderButton(googleBtnContainerRef.current, {
          theme: "outline",
          size: "large",
          text: mode === "register" ? "signup_with" : "continue_with",
          shape: "rectangular",
          width: 340,
        });
        setGisRendered(true);
      })
      .catch(() => {
        if (!cancelled) setGisRendered(false);
      });
    return () => {
      cancelled = true;
    };
  }, [googleClientId, mode]);

  const handleFallbackGoogleClick = async () => {
    setError("");
    setInfoMsg("");
    if (!googleClientId) {
      setError(
        "Google OAuth requires GOOGLE_CLIENT_ID on the backend (Render) or VITE_GOOGLE_CLIENT_ID on the frontend (Vercel)."
      );
      return;
    }
    try {
      const google = await loadGoogleIdentityScript();
      if (google?.accounts?.oauth2) {
        const tokenClient = google.accounts.oauth2.initTokenClient({
          client_id: googleClientId,
          scope: "openid email profile",
          callback: (tokenResp) => {
            if (tokenResp?.access_token) {
              exchangeGoogleToken({ access_token: tokenResp.access_token });
            } else if (tokenResp?.error) {
              setError(`Google Sign-In cancelled or failed (${tokenResp.error}).`);
            }
          },
        });
        tokenClient.requestAccessToken();
      } else if (google?.accounts?.id) {
        google.accounts.id.prompt();
      }
    } catch (err) {
      setError(err.message || "Could not launch Google Sign-In.");
    }
  };

  const handleSubmit = async (e) => {
    e.preventDefault();
    setError("");
    setInfoMsg("");
    setLoading(true);

    try {
      if (mode === "register") {
        const data = await apiRequest(
          "/api/auth/register",
          {
            method: "POST",
            body: JSON.stringify({ email, password, full_name: fullName }),
          },
          false
        );
        setAccessToken(data.access_token, data.refresh_token);
        onAuthSuccess(data.user, data.message);
        return;
      }

      if (mode === "login") {
        const data = await apiRequest(
          "/api/auth/login",
          {
            method: "POST",
            body: JSON.stringify({ email, password }),
          },
          false
        );
        setAccessToken(data.access_token, data.refresh_token);
        onAuthSuccess(data.user);
        return;
      }

      if (mode === "forgot") {
        const data = await apiRequest(
          "/api/auth/forgot-password",
          {
            method: "POST",
            body: JSON.stringify({ email }),
          },
          false
        );
        setInfoMsg(data.message || "If an account exists, recovery instructions have been sent.");
        return;
      }

      if (mode === "reset") {
        const data = await apiRequest(
          "/api/auth/reset-password",
          {
            method: "POST",
            body: JSON.stringify({ token: tokenInput.trim(), new_password: password }),
          },
          false
        );
        setInfoMsg(data.message || "Password updated. Sign in with your new password.");
        setPassword("");
        setMode("login");
      }
    } catch (err) {
      setError(err.message || "Authentication request failed.");
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div className="modal-card" onClick={(e) => e.stopPropagation()} role="dialog" aria-modal="true">
        <div className="modal-header">
          <h2>
            {mode === "login" && "Sign In to SciMatrix"}
            {mode === "register" && "Create Researcher Account"}
            {mode === "forgot" && "Reset Your Password"}
            {mode === "reset" && "Choose a New Password"}
          </h2>
          <button type="button" className="btn-remove" onClick={onClose} aria-label="Close">
            ✕
          </button>
        </div>

        {error && <div className="alert-banner error">{error}</div>}
        {infoMsg && <div className="alert-banner success">{infoMsg}</div>}

        {(mode === "login" || mode === "register") && (
          <div style={{ display: "flex", flexDirection: "column", gap: "10px", marginBottom: "4px" }}>
            <div
              ref={googleBtnContainerRef}
              style={{
                display: gisRendered ? "flex" : "none",
                justifyContent: "center",
                width: "100%",
              }}
            />
            {!gisRendered && (
              <button
                type="button"
                className="btn-secondary"
                onClick={handleFallbackGoogleClick}
                disabled={loading}
                style={{
                  width: "100%",
                  justifyContent: "center",
                  gap: "10px",
                  padding: "10px 14px",
                  fontWeight: 600,
                }}
              >
                <svg width="18" height="18" viewBox="0 0 48 48" aria-hidden="true">
                  <path
                    fill="#EA4335"
                    d="M24 9.5c3.54 0 6.71 1.22 9.21 3.6l6.85-6.85C35.9 2.38 30.47 0 24 0 14.62 0 6.51 5.38 2.56 13.22l7.98 6.19C12.43 13.72 17.74 9.5 24 9.5z"
                  />
                  <path
                    fill="#4285F4"
                    d="M46.98 24.55c0-1.57-.15-3.09-.38-4.55H24v9.02h12.94c-.58 2.96-2.26 5.48-4.78 7.18l7.73 6c4.51-4.18 7.09-10.36 7.09-17.65z"
                  />
                  <path
                    fill="#FBBC05"
                    d="M10.53 28.59c-.48-1.45-.76-2.99-.76-4.59s.27-3.14.76-4.59l-7.98-6.19C.92 16.46 0 20.12 0 24c0 3.88.92 7.54 2.56 10.78l7.97-6.19z"
                  />
                  <path
                    fill="#34A853"
                    d="M24 48c6.48 0 11.93-2.13 15.89-5.81l-7.73-6c-2.15 1.45-4.92 2.3-8.16 2.3-6.26 0-11.57-4.22-13.47-9.91l-7.98 6.19C6.51 42.62 14.62 48 24 48z"
                  />
                </svg>
                <span>{mode === "register" ? "Sign up with Google" : "Continue with Google"}</span>
              </button>
            )}
            <div
              style={{
                display: "flex",
                alignItems: "center",
                gap: "10px",
                color: "var(--text-muted)",
                fontSize: "0.74rem",
                textTransform: "uppercase",
                letterSpacing: "0.04em",
              }}
            >
              <div style={{ flex: 1, height: "1px", background: "var(--border-light)" }} />
              <span>or with email</span>
              <div style={{ flex: 1, height: "1px", background: "var(--border-light)" }} />
            </div>
          </div>
        )}

        <form className="form-stack" onSubmit={handleSubmit}>
          {mode === "register" && (
            <div>
              <label className="field-label" htmlFor="auth-fullname">Full Name</label>
              <input
                id="auth-fullname"
                type="text"
                className="input-field"
                placeholder="Dr. / Researcher Name"
                value={fullName}
                onChange={(e) => setFullName(e.target.value)}
                maxLength={120}
              />
            </div>
          )}

          {(mode === "login" || mode === "register" || mode === "forgot") && (
            <div>
              <label className="field-label" htmlFor="auth-email">Email Address</label>
              <input
                id="auth-email"
                type="email"
                className="input-field"
                placeholder="you@university.edu"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                required
                autoComplete="email"
              />
            </div>
          )}

          {mode === "reset" && (
            <div>
              <label className="field-label" htmlFor="auth-reset-token">Reset Token</label>
              <input
                id="auth-reset-token"
                type="text"
                className="input-field"
                placeholder="Paste reset token from email"
                value={tokenInput}
                onChange={(e) => setTokenInput(e.target.value)}
                required
              />
            </div>
          )}

          {(mode === "login" || mode === "register" || mode === "reset") && (
            <div>
              <label className="field-label" htmlFor="auth-password">
                {mode === "reset" ? "New Password" : "Password"}
              </label>
              <input
                id="auth-password"
                type="password"
                className="input-field"
                placeholder={mode === "login" ? "Enter your password" : "Min 8 chars, uppercase, lowercase & number"}
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                required
                minLength={mode === "login" ? 1 : 8}
                autoComplete={mode === "login" ? "current-password" : "new-password"}
              />
            </div>
          )}

          <button type="submit" className="btn-primary" disabled={loading}>
            {loading
              ? "Please wait..."
              : mode === "login"
              ? "Sign In"
              : mode === "register"
              ? "Create Account"
              : mode === "forgot"
              ? "Send Recovery Link"
              : "Save New Password"}
          </button>
        </form>

        <div style={{ display: "flex", justifyContent: "space-between", flexWrap: "wrap", gap: "8px", fontSize: "0.78rem" }}>
          {mode !== "login" && (
            <button type="button" className="link-btn" onClick={() => { setError(""); setMode("login"); }}>
              Already have an account? Sign In
            </button>
          )}
          {mode === "login" && (
            <>
              <button type="button" className="link-btn" onClick={() => { setError(""); setMode("register"); }}>
                Create a free account
              </button>
              <button type="button" className="link-btn" onClick={() => { setError(""); setMode("forgot"); }}>
                Forgot password?
              </button>
            </>
          )}
        </div>
      </div>
    </div>
  );
}

