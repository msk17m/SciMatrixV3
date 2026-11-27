import React from "react";
import FaqSection from "./FaqSection";
import GuidedStartCanvas from "./GuidedStartCanvas";

const COMPARISON_ROWS = [
  {
    feature: "15 Deep / Full Multi-Study Literature Reviews per Month",
    scimatrix: "₹299 / mo (Pro Monthly via UPI)",
    globalTools: "$20 / mo (~₹1,700 / mo)",
  },
  {
    feature: "Pay-As-You-Go Single Review (No Subscription Required)",
    scimatrix: "From ₹19 / ₹29 one-time UPI pass",
    globalTools: "Not available (requires $20/mo plan)",
  },
  {
    feature: "High-Volume Systematic Review & Thesis Passes",
    scimatrix: "₹199 Fortnight Pass / Modular Top-Ups",
    globalTools: "$65 / mo (~₹5,500 / mo Deep tier)",
  },
  {
    feature: "Uploaded Private PDF Quote Verification (Lock 4 PyMuPDF)",
    scimatrix: "20 columns + Custom Column 21+ with page quotes",
    globalTools: "Primarily abstract search or capped extraction columns",
  },
  {
    feature: "Billing & Payment Method",
    scimatrix: "PayU India UPI & UPI AutoPay (Zero forex fee)",
    globalTools: "International credit/debit card in USD",
  },
];

export default function LandingView({
  onOpenAuth,
  onOpenContact,
  homeResetKey = 0,
  schemaColumns = [],
  platformConfig = null,
  draftTopic = "",
  onDraftTopicChange,
  draftMatrixMode = "full",
  onDraftMatrixModeChange,
}) {
  const modPkgs = platformConfig?.modular_packages || [];
  const bundlePkgs = platformConfig?.bundle_packages || [];
  const singlePkg = modPkgs.find((p) => p.code === "mod_matrix_29") || modPkgs[0];
  const fortnightPkg = bundlePkgs.find((p) => p.code === "fortnight_249");
  const proPkg = bundlePkgs.find((p) => p.code === "pro_monthly_349");

  const singlePrice = Math.round(singlePkg?.amount_inr ?? 29);
  const singleReg = Math.round(singlePkg?.regular_inr ?? 59);
  const fortnightPrice = Math.round(fortnightPkg?.amount_inr ?? 249);
  const fortnightReg = Math.round(fortnightPkg?.regular_inr ?? 499);
  const proPrice = Math.round(proPkg?.amount_inr ?? 349);
  const studentPct = platformConfig?.student_discount_percent ?? 30;

  return (
    <div className="landing-minimal-root">
      {/* Above-the-Fold Consensus-Inspired Calm Guided Start Canvas */}
      <GuidedStartCanvas
        user={null}
        platformConfig={platformConfig}
        resetKey={homeResetKey}
        topic={draftTopic}
        onTopicChange={onDraftTopicChange}
        matrixMode={draftMatrixMode}
        onMatrixModeChange={onDraftMatrixModeChange}
        onOpenAuth={onOpenAuth}
        onOpenContact={onOpenContact}
      />

      {/* Below-the-Fold Transparent Pricing & FAQ (accessible via #pricing / #faq without cluttering startup) */}
      <div className="landing-container landing-below-fold">
        <section id="pricing" className="landing-block">
          <div className="landing-block-head">
            <span className="studio-eyebrow">Transparent Pricing (INR / UPI)</span>
            <h2>Start Free, Pay Per Review, or Choose a Monthly Pass</h2>
            <p>
              PayU India UPI &amp; UPI AutoPay · Automatic credit refund on upstream AI failure ·{" "}
              {studentPct}% academic discount in Billing.
            </p>
          </div>

          <div className="pricing-grid">
            <div className="pricing-card">
              <div>
                <div className="pricing-tier-name">Complimentary Quick Trial</div>
                <div className="pricing-price">
                  ₹0 <span>/ verified account</span>
                </div>
                <ul className="pricing-features">
                  <li>✓ 1 Quick Overview unlocked on signup</li>
                  <li>✓ 2 to 3 research PDFs or links</li>
                  <li>✓ 8 core matrix columns + page quotes</li>
                </ul>
              </div>
              <button
                type="button"
                className="btn-secondary"
                style={{ justifyContent: "center" }}
                onClick={() => onOpenAuth("register")}
              >
                Claim Free Trial
              </button>
            </div>

            <div className="pricing-card featured">
              <div>
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: "8px" }}>
                  <span className="pricing-tier-name">{singlePkg?.name || "Single 20-Col Matrix Pass"}</span>
                  <span className="meta-chip risk-low">Pay-As-You-Go</span>
                </div>
                <div className="pricing-price">
                  ₹{singlePrice} {singleReg > singlePrice && <span className="price-strike">₹{singleReg}</span>}
                </div>
                <ul className="pricing-features">
                  <li>✓ <strong>1 Full Review</strong> (2–20 papers, all 20 columns)</li>
                  <li>✓ <strong>2 Re-Synthesize runs</strong> + <strong>2 Stress-Tests</strong></li>
                  <li>✓ Excel (.xlsx), Word (.docx), Markdown &amp; BibTeX exports</li>
                </ul>
              </div>
              <button type="button" className="btn-primary" onClick={() => onOpenAuth("register")}>
                Get Started — ₹{singlePrice}
              </button>
            </div>

            <div className="pricing-card">
              <div>
                <div className="pricing-tier-name">{fortnightPkg?.name || "Fortnight Thesis Sprint"}</div>
                <div className="pricing-price">
                  ₹{fortnightPrice} {fortnightReg > fortnightPrice && <span className="price-strike">₹{fortnightReg}</span>}{" "}
                  <span>/ 2 wks</span>
                </div>
                <ul className="pricing-features">
                  <li>✓ <strong>8 Full Reviews for 14 days</strong></li>
                  <li>✓ <strong>Unlimited Quick Reviews</strong></li>
                  <li>✓ Multi-Section Project Organizer + All Exports</li>
                </ul>
              </div>
              <button
                type="button"
                className="btn-secondary"
                style={{ justifyContent: "center" }}
                onClick={() => onOpenAuth("register")}
              >
                Choose Fortnight Pass — ₹{fortnightPrice}
              </button>
            </div>

            <div className="pricing-card">
              <div>
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: "8px" }}>
                  <span className="pricing-tier-name">{proPkg?.name || "Pro Researcher Monthly"}</span>
                  <span className="meta-chip">Save 80%</span>
                </div>
                <div className="pricing-price">
                  ₹{proPrice} <span>/ month</span>
                </div>
                <ul className="pricing-features">
                  <li>✓ <strong>15 Full Reviews / month</strong> (all 20 columns)</li>
                  <li>✓ <strong>Unlimited Quick Reviews</strong> + Orchestra drafts</li>
                  <li>✓ {studentPct}% Student ID Discount available inside Billing</li>
                </ul>
              </div>
              <button
                type="button"
                className="btn-secondary"
                style={{ justifyContent: "center" }}
                onClick={() => onOpenAuth("register")}
              >
                Subscribe via UPI AutoPay
              </button>
            </div>
          </div>

          <div className="comparison-card" style={{ marginTop: "20px" }}>
            <div className="comparison-head">
              <div>
                <span className="studio-eyebrow">Value Benchmark</span>
                <h3>SciMatrix vs. Global USD Subscriptions ($20–$65 / mo)</h3>
              </div>
              <span className="meta-chip risk-low">Up to 82% Lower Cost</span>
            </div>
            <div className="comparison-table-wrap">
              <table className="comparison-table">
                <thead>
                  <tr>
                    <th>Capability / Quota</th>
                    <th>SciMatrix Research Studio (INR / UPI)</th>
                    <th>Typical Global USD Literature Tools</th>
                  </tr>
                </thead>
                <tbody>
                  {COMPARISON_ROWS.map((row) => (
                    <tr key={row.feature}>
                      <td className="comp-feature">{row.feature}</td>
                      <td className="comp-scimatrix">✓ {row.scimatrix}</td>
                      <td className="comp-global">{row.globalTools}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </section>

        {schemaColumns?.length > 0 && (
          <section className="landing-block" style={{ paddingTop: "8px" }}>
            <div className="landing-block-head">
              <span className="studio-eyebrow">What SciMatrix Extracts</span>
              <h2>20 Standardized Comparison Columns per Paper</h2>
            </div>
            <div className="info-card">
              <div style={{ display: "flex", flexWrap: "wrap", gap: "8px" }}>
                {schemaColumns.map((col) => (
                  <span key={col.key} className={`schema-chip ${col.grounded ? "grounded" : ""}`}>
                    {col.grounded && <span aria-hidden="true">✓ </span>}
                    {col.label}
                  </span>
                ))}
              </div>
            </div>
          </section>
        )}

        <FaqSection onOpenAuth={onOpenAuth} />
      </div>
    </div>
  );
}
