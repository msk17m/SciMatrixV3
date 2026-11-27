import React from "react";
import ReactDOM from "react-dom/client";
import App from "./App";
import "./index.css";

class RootErrorBoundary extends React.Component {
  constructor(props) {
    super(props);
    this.state = { error: null };
  }

  static getDerivedStateFromError(error) {
    return { error };
  }

  componentDidCatch(error, info) {
    console.error("SciMatrix UI Error:", error, info);
  }

  render() {
    if (this.state.error) {
      const msg = this.state.error?.message || String(this.state.error);
      return (
        <div
          style={{
            minHeight: "100vh",
            display: "flex",
            alignItems: "center",
            justifyContent: "center",
            padding: "24px",
            background: "var(--bg-app, #f8fafc)",
            color: "var(--text-main, #0f172a)",
            fontFamily: "var(--font-sans, system-ui, sans-serif)",
          }}
        >
          <div
            style={{
              maxWidth: "540px",
              width: "100%",
              background: "var(--bg-card, #ffffff)",
              border: "1px solid var(--danger-border, #fecaca)",
              borderRadius: "14px",
              padding: "24px",
              boxShadow: "0 10px 30px rgba(15, 23, 42, 0.08)",
            }}
          >
            <h2 style={{ margin: "0 0 8px", fontSize: "1.15rem", color: "#dc2626" }}>
              SciMatrix UI Recovery
            </h2>
            <p style={{ margin: "0 0 12px", fontSize: "0.86rem", lineHeight: 1.5, opacity: 0.85 }}>
              A view state update or stale browser cache interrupted rendering. Click below to reload cleanly.
            </p>
            <pre
              style={{
                margin: "0 0 16px",
                padding: "10px 12px",
                borderRadius: "8px",
                background: "#fef2f2",
                color: "#991b1b",
                fontSize: "0.75rem",
                whiteSpace: "pre-wrap",
                wordBreak: "break-word",
              }}
            >
              {msg}
            </pre>
            <button
              type="button"
              onClick={() => window.location.reload()}
              style={{
                background: "#2563eb",
                color: "#ffffff",
                border: "none",
                borderRadius: "8px",
                padding: "9px 16px",
                fontWeight: 700,
                cursor: "pointer",
              }}
            >
              Reload SciMatrix
            </button>
          </div>
        </div>
      );
    }
    return this.props.children;
  }
}

ReactDOM.createRoot(document.getElementById("root")).render(
  <React.StrictMode>
    <RootErrorBoundary>
      <App />
    </RootErrorBoundary>
  </React.StrictMode>
);
