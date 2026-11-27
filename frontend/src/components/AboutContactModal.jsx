import React, { useEffect, useState } from "react";

const DEFAULT_PROFILE = {
  contact_email: "mdsqkhan@gmail.com",
  about_headline: "Zero-Hallucination Academic Research Studio",
  about_summary:
    "SciMatrix turns research PDFs, DOIs, and literature links into structured, page-quoted comparison tables, multi-section thesis projects, and verifiable Word (.docx) manuscripts — built to be clear for both seasoned researchers and first-time readers.",
  contact_note: "Questions, feedback, institutional plans, or bug reports — reach out directly by email.",
};

export default function AboutContactModal({ initialTab = "about", siteProfile = null, onClose }) {
  const [tab, setTab] = useState(initialTab === "contact" ? "contact" : "about");
  const [copied, setCopied] = useState(false);

  useEffect(() => {
    setTab(initialTab === "contact" ? "contact" : "about");
  }, [initialTab]);

  useEffect(() => {
    const onKeyDown = (e) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [onClose]);

  const profile = {
    contact_email: siteProfile?.contact_email || DEFAULT_PROFILE.contact_email,
    about_headline: siteProfile?.about_headline || DEFAULT_PROFILE.about_headline,
    about_summary: siteProfile?.about_summary || DEFAULT_PROFILE.about_summary,
    contact_note: siteProfile?.contact_note || DEFAULT_PROFILE.contact_note,
  };

  const handleCopyEmail = async () => {
    try {
      await navigator.clipboard.writeText(profile.contact_email);
      setCopied(true);
      setTimeout(() => setCopied(false), 2200);
    } catch {
      // ignore clipboard errors
    }
  };

  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div
        className="modal-card about-contact-modal"
        onClick={(e) => e.stopPropagation()}
        role="dialog"
        aria-modal="true"
        aria-label={tab === "about" ? "About SciMatrix" : "Contact SciMatrix"}
      >
        <div className="modal-header">
          <div style={{ display: "flex", alignItems: "center", gap: "10px" }}>
            <svg viewBox="0 0 48 48" fill="none" width="26" height="26" xmlns="http://www.w3.org/2000/svg" aria-hidden="true">
              <rect width="48" height="48" rx="12" fill="#0f172a" />
              <rect x="11" y="11" width="11" height="11" rx="2.5" fill="#3b82f6" />
              <rect x="18" y="18" width="11" height="11" rx="2.5" fill="#ffffff" opacity="0.92" />
              <rect x="25" y="25" width="11" height="11" rx="2.5" fill="#0d9488" />
            </svg>
            <h2 style={{ margin: 0, fontSize: "1.1rem" }}>
              {tab === "about" ? "About SciMatrix" : "Contact & Support"}
            </h2>
          </div>
          <button type="button" className="btn-remove" onClick={onClose} aria-label="Close About and Contact dialog">
            ✕
          </button>
        </div>

        <div className="tab-group" role="tablist" aria-label="About and Contact Tabs">
          <button
            type="button"
            role="tab"
            aria-selected={tab === "about"}
            className={`tab-btn ${tab === "about" ? "active" : ""}`}
            onClick={() => setTab("about")}
          >
            About
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={tab === "contact"}
            className={`tab-btn ${tab === "contact" ? "active" : ""}`}
            onClick={() => setTab("contact")}
          >
            Contact
          </button>
        </div>

        {tab === "about" ? (
          <div className="about-contact-body">
            <div className="about-hero-card">
              <span className="studio-eyebrow">Built for Clarity &amp; Proof</span>
              <h3>{profile.about_headline}</h3>
              <p>{profile.about_summary}</p>
            </div>

            <div className="about-steps-grid">
              <div className="about-step-item">
                <span className="about-step-num">1</span>
                <div>
                  <strong>Choose Your Goal</strong>
                  <p>Pick a quick 2–20 paper comparison table or a multi-section project.</p>
                </div>
              </div>
              <div className="about-step-item">
                <span className="about-step-num">2</span>
                <div>
                  <strong>Add PDFs, Links or Search</strong>
                  <p>Drop files, paste DOIs/arXiv URLs, or pull from 250M+ open-access papers.</p>
                </div>
              </div>
              <div className="about-step-item">
                <span className="about-step-num">3</span>
                <div>
                  <strong>Get Verified Answers</strong>
                  <p>Inspect clean tables with exact PDF page quotes — open Orchestra or graphs when ready.</p>
                </div>
              </div>
            </div>
          </div>
        ) : (
          <div className="about-contact-body">
            <div className="contact-email-card">
              <span className="studio-eyebrow">Direct Email</span>
              <a href={`mailto:${profile.contact_email}`} className="contact-email-link">
                {profile.contact_email}
              </a>
              <p>{profile.contact_note}</p>
              <div style={{ display: "flex", gap: "10px", flexWrap: "wrap", marginTop: "8px" }}>
                <a href={`mailto:${profile.contact_email}`} className="btn-primary" style={{ width: "auto", textDecoration: "none" }}>
                  Send Email
                </a>
                <button type="button" className="btn-secondary" onClick={handleCopyEmail}>
                  {copied ? "✓ Email Copied" : "Copy Email Address"}
                </button>
              </div>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
