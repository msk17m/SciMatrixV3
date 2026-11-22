import React from "react";

const LEGAL_CONTENT = {
  terms: {
    title: "Terms of Service",
    sections: [
      {
        heading: "1. Academic Decision-Support Scope",
        body: "SciMatrix provides automated PDF structuring, 20-column evidence extraction, custom verified fact columns, cross-synthesis, hypothesis stress-testing, and citation integrity auditing to assist scholarly research. Users remain responsible for verifying primary citations prior to thesis submission or publication.",
      },
      {
        heading: "2. Acceptable Use & Document Rights",
        body: "You confirm that you hold lawful access rights to the PDF manuscripts, open-access URLs, or BibTeX/RIS bibliographies you upload or import for personal or institutional research analysis. Automated scraping, credential sharing, and abuse of rate limits are prohibited.",
      },
      {
        heading: "3. Quotas, Sub-Topics & Session Limits",
        body: "Quick Mode supports 2 to 3 papers (8 columns + custom queries). Full Literature Review Mode supports 2 to 20 papers per sub-topic bucket (up to 50 MB and 80 pages per PDF), all 20 columns, custom pinnable columns, 2 complimentary re-synthesis runs, and 2 peer stress-test critiques.",
      },
    ],
  },
  privacy: {
    title: "Privacy, Dual-Zone Anti-Scoop & Data Control (DPDP / GDPR)",
    sections: [
      {
        heading: "1. Dual-Zone Cache Isolation & Tenant Privacy",
        body: "Zone 1 (Public Published Literature): Verified public DOI, arXiv, and OpenAlex papers that you do not mark Confidential may contribute anonymized, objective Columns 1–19 to the global matrix cache—with zero user_id, zero research topic, and zero PDF binary. Zone 2 (Private Author Vault): Your research topics, Column 20 relation-to-topic notes, synthesis, hypotheses, Manuscript Studio drafts, citation audits, and any PDF marked Unpublished / Confidential are strictly isolated to your authenticated user_id and never shared with other users.",
      },
      {
        heading: "2. Lifetime Account History & 30-Day Raw PDF Purge",
        body: "Structured 20-column Study Matrices, custom columns, synthesis outputs, Manuscript Studio drafts, and compressed page texts stay preserved in your account history indefinitely so your citations and Reviewer #2 audits never break. Meanwhile, raw uploaded .pdf binaries are automatically purged after 30 days—or instantaneously at your command using the 1-click 'Shred Raw PDFs Now' button inside any session.",
      },
      {
        heading: "3. Full Account & Data Erasure",
        body: "You may shred raw PDFs immediately, delete individual sessions/projects/manuscripts at any time, or permanently delete your entire account under Account Settings—which hard-purges your user record, sessions, library entries, manuscripts, stored PDFs, and cached export files.",
      },
    ],
  },
  refunds: {
    title: "Refund & Cancellation Policy",
    sections: [
      {
        heading: "1. Automatic Credit Protection on AI Failure",
        body: "If an upstream AI provider outage prevents your session from completing cross-synthesis, SciMatrix automatically restores your reserved Full Review credit, free trial run, or monthly subscription quota.",
      },
      {
        heading: "2. Pay-As-You-Go Passes, Bundles & Student Discounts",
        body: "Non-expiring credit packs and Pay-As-You-Go passes (such as Welcome Pass ₹29, Matrix Pass ₹29, Reviewer #2 Audit Pass ₹49, Top-Up ₹19, and Scholar 5-Review Pack ₹199 / ₹139 Student) remain active until used. Recurring subscriptions (Fortnight Sprint ₹249 / ₹174 Student, Pro Monthly ₹349 / ₹244 Student, PhD Thesis 90-Day ₹899 / ₹629 Student) can have their PayU UPI AutoPay mandate cancelled at any time from Billing Settings while keeping active access through the paid period.",
      },
    ],
  },
};

export default function LegalModal({ docKey, onClose, onSwitchDoc }) {
  const doc = LEGAL_CONTENT[docKey] || LEGAL_CONTENT.terms;

  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div className="modal-card wide" onClick={(e) => e.stopPropagation()} role="dialog" aria-modal="true">
        <div className="modal-header">
          <h2>{doc.title}</h2>
          <button type="button" className="btn-remove" onClick={onClose} aria-label="Close">
            ✕
          </button>
        </div>

        <div className="tab-group">
          <button
            type="button"
            className={`tab-btn ${docKey === "terms" ? "active" : ""}`}
            onClick={() => onSwitchDoc("terms")}
          >
            Terms of Service
          </button>
          <button
            type="button"
            className={`tab-btn ${docKey === "privacy" ? "active" : ""}`}
            onClick={() => onSwitchDoc("privacy")}
          >
            Privacy &amp; Data Control
          </button>
          <button
            type="button"
            className={`tab-btn ${docKey === "refunds" ? "active" : ""}`}
            onClick={() => onSwitchDoc("refunds")}
          >
            Refunds &amp; Cancellation
          </button>
        </div>

        <div style={{ display: "flex", flexDirection: "column", gap: "14px" }}>
          {doc.sections.map((s) => (
            <div key={s.heading} className="info-card">
              <h4>{s.heading}</h4>
              <p>{s.body}</p>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}
