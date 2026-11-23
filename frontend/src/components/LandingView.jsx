import React, { useState } from "react";
import FaqSection from "./FaqSection";

const DEMO_PAPERS = [
  {
    idx: "P1",
    title: "Optimization of hGBA1-mRNA LNP Constructs for Gaucher Disease",
    author: "Feng et al. · 2026",
    risk: "Low",
    metric: "6-fold higher GCase activity; t½ > 54h in HEK293T",
    quote: "Optimized constructs achieved 6-fold higher GCase activity 24h post-transfection with an average half-life exceeding 54 h.",
    page: 1,
  },
  {
    idx: "P2",
    title: "Ionizable Lipid Molar Ratios Governing Hepatic vs. Splenic Tropism",
    author: "Liu et al. · 2025",
    risk: "Low",
    metric: "DSPC/Cholesterol shift altered spleen:liver ratio 3.8×",
    quote: "Reducing helper lipid fraction shifted splenic expression 3.8-fold without elevating ALT/AST markers.",
    page: 7,
  },
  {
    idx: "P3",
    title: "Blood-Brain Barrier Penetration Limits in Neuronopathic Type 2/3 Gaucher",
    author: "Stirnemann et al. · 2017",
    risk: "Medium",
    metric: "Peripheral ERT/LNP shows <0.4% CNS bioavailability",
    quote: "Systemic enzyme formulations remain excluded by the blood-brain barrier, leaving CNS pathology unaddressed.",
    page: 4,
  },
];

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

export default function LandingView({ onOpenAuth, schemaColumns, platformConfig = null }) {
  const [previewIdx, setPreviewIdx] = useState(0);
  const activeDemo = DEMO_PAPERS[previewIdx];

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
    <div className="landing-container">
      {/* Editorial Hero */}
      <section className="landing-hero">
        <div className="hero-badge-pill">
          <span className="hero-badge-dot" aria-hidden="true" />
          <span>4-Lock Zero-Hallucination Academic Research Studio</span>
        </div>

        <h1>
          Synthesize 20 Research Papers into a <em>Page-Verified</em> 20-Column <em>Study Matrix</em>.
        </h1>

        <p className="hero-lead">
          Upload up to 20 research PDFs or discover from 250M+ open-access papers. SciMatrix extracts a
          page-verified 20-column study matrix, maps empirical conflicts across studies, and stress-tests
          your thesis hypothesis with verbatim PDF quotes.
        </p>

        <div className="hero-cta-row">
          <button
            type="button"
            className="btn-primary hero-primary-cta"
            onClick={() => onOpenAuth("register")}
          >
            Start Free Quick Review
          </button>
          <button
            type="button"
            className="btn-secondary hero-secondary-cta"
            onClick={() => onOpenAuth("login")}
          >
            Sign In to Studio
          </button>
          <a href="#faq" className="studio-ghost-btn" style={{ padding: "11px 16px" }}>
            Read FAQ ↓
          </a>
        </div>

        <div className="hero-sub-trust">
          <span>✓ 1 free Quick Review on email verification</span>
          <span>·</span>
          <span>✓ Full 20-paper matrix from ₹{singlePrice}</span>
          <span>·</span>
          <span>✓ 1-Click Raw PDF Shredding &amp; Verbatim Page Citations</span>
        </div>
      </section>

      {/* Interactive 3-Pane Studio Live Preview */}
      <section className="landing-preview-shell" aria-label="Interactive SciMatrix Studio Preview">
        <div className="preview-window-bar">
          <div className="preview-dots" aria-hidden="true">
            <span />
            <span />
            <span />
          </div>
          <div className="preview-window-title">
            SciMatrix Research Studio · mRNA-LNP delivery across Gaucher subtypes
          </div>
          <div className="preview-window-badge">Lock-4 Verified</div>
        </div>

        <div className="preview-three-pane">
          {/* Mini Left Sources Rail */}
          <div className="preview-pane preview-sources">
            <div className="preview-pane-head">Sources ({DEMO_PAPERS.length})</div>
            {DEMO_PAPERS.map((p, i) => (
              <button
                key={p.idx}
                type="button"
                className={`preview-source-item ${previewIdx === i ? "active" : ""}`}
                onClick={() => setPreviewIdx(i)}
              >
                <span className="source-idx-badge">{p.idx}</span>
                <div className="preview-source-text">
                  <div className="preview-source-title">{p.title}</div>
                  <div className="preview-source-sub">{p.author}</div>
                </div>
              </button>
            ))}
          </div>

          {/* Mini Center Matrix Preview */}
          <div className="preview-pane preview-center">
            <div className="preview-pane-head">20-Column Study Matrix · Interactive Click-to-Verify</div>
            <div className="preview-matrix-grid">
              {DEMO_PAPERS.map((p, i) => (
                <div
                  key={p.idx}
                  className={`preview-matrix-row ${previewIdx === i ? "active" : ""}`}
                  onClick={() => setPreviewIdx(i)}
                  role="button"
                  tabIndex={0}
                  onKeyDown={(e) => e.key === "Enter" && setPreviewIdx(i)}
                >
                  <div className="preview-matrix-cell-title">
                    <strong>{p.idx}</strong> {p.title}
                  </div>
                  <div className="preview-matrix-cell-val">
                    {p.metric}
                    <span className="quote-badge" style={{ marginLeft: "8px", marginTop: 0 }}>
                      ✓ Verified · p.{p.page}
                    </span>
                  </div>
                </div>
              ))}
            </div>
          </div>

          {/* Mini Right Reference Inspector */}
          <div className="preview-pane preview-inspector">
            <div className="preview-pane-head">Reference &amp; Lock-4 Inspector</div>
            <div className="preview-inspector-body">
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                <span className="source-idx-badge">{activeDemo.idx}</span>
                <span className={`meta-chip risk-${activeDemo.risk.toLowerCase()}`}>
                  {activeDemo.risk} Risk
                </span>
              </div>
              <div className="preview-insp-title">{activeDemo.title}</div>
              <div className="preview-insp-sub">{activeDemo.author}</div>
              <blockquote className="verbatim-box" style={{ fontSize: "0.75rem", padding: "9px 11px", margin: "8px 0" }}>
                &ldquo;{activeDemo.quote}&rdquo;
              </blockquote>
              <div style={{ fontSize: "0.71rem", color: "var(--emerald)", fontWeight: 600 }}>
                ✓ Verified in PyMuPDF text layer · Page {activeDemo.page}
              </div>
            </div>
          </div>
        </div>
      </section>

      {/* 4 Deterministic Locks */}
      <section className="landing-block">
        <div className="landing-block-head">
          <span className="studio-eyebrow">Zero-Hallucination Engine</span>
          <h2>4 Deterministic Locks Built for Peer Review</h2>
        </div>
        <div className="locks-grid">
          <div className="lock-card">
            <span className="lock-num">01</span>
            <h3>Deterministic Decoding</h3>
            <p>
              All extraction, cross-synthesis, and hypothesis calls execute at <code>temperature=0.0</code> with
              strict XML document boundaries to block prompt injection.
            </p>
          </div>
          <div className="lock-card">
            <span className="lock-num">02</span>
            <h3>Nullable 20-Column Schema</h3>
            <p>
              Missing metrics, sample sizes, or negative results return explicit <code>null</code> rather than
              fabricated prose. Post-reference Appendices are preserved automatically.
            </p>
          </div>
          <div className="lock-card">
            <span className="lock-num">03</span>
            <h3>Click-to-Verify Evidence Tuples</h3>
            <p>
              Core claims carry a structured tuple of synthesized finding, PDF page number, and exact
              verbatim sentence directly inspectable in the Right Reference Pane.
            </p>
          </div>
          <div className="lock-card">
            <span className="lock-num">04</span>
            <h3>Substring &amp; Scanned-PDF Honesty</h3>
            <p>
              Python deterministically verifies quotes against PyMuPDF page text. Pure scanned PDFs are
              labeled honestly as <em>Visual Extraction</em> — never falsely marked Verified.
            </p>
          </div>
        </div>
      </section>

      {/* Canonical 20 Columns */}
      <section className="landing-block">
        <div className="landing-block-head">
          <span className="studio-eyebrow">Structured Schema + Custom Columns 21+</span>
          <h2>Canonical 20-Column Literature Matrix + Thesis Exports</h2>
          <p>
            Export directly to Excel (.xlsx), Word (.docx), Markdown (.md), and BibTeX (.bib).
          </p>
        </div>
        <div className="info-card">
          <div style={{ display: "flex", flexWrap: "wrap", gap: "8px" }}>
            {(schemaColumns || []).map((col) => (
              <span
                key={col.key}
                className={`schema-chip ${col.grounded ? "grounded" : ""}`}
              >
                {col.grounded && <span aria-hidden="true">✓ </span>}
                {col.label}
              </span>
            ))}
          </div>
        </div>
      </section>

      {/* Transparent Pricing + Option A Category Comparison & Academic Discount Banner */}
      <section id="pricing" className="landing-block">
        <div className="landing-block-head">
          <span className="studio-eyebrow">Transparent Researcher Pricing (INR)</span>
          <h2>Pay-As-You-Go or Research Passes — 80% More Affordable Than USD Subscriptions</h2>
          <p>PayU India UPI &amp; UPI AutoPay · Automatic credit refund on upstream AI failure.</p>
        </div>

        <div className="pricing-grid">
          <div className="pricing-card">
            <div>
              <div className="pricing-tier-name">Complimentary Quick Trial</div>
              <div className="pricing-price">
                ₹0 <span>/ verified account</span>
              </div>
              <ul className="pricing-features">
                <li>✓ 1 run unlocked after email verification</li>
                <li>✓ 2 to 3 research PDFs</li>
                <li>✓ 8 core matrix columns + verbatim quotes</li>
                <li>✓ Custom verified fact queries &amp; synthesis preview</li>
              </ul>
            </div>
            <button type="button" className="btn-secondary" style={{ justifyContent: "center" }} onClick={() => onOpenAuth("register")}>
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
                <li>✓ <strong>2 free Re-Synthesize runs</strong> on cached matrices</li>
                <li>✓ <strong>2 Devil&apos;s Advocate Stress-Tests</strong></li>
                <li>✓ All <strong>4 exports</strong> (.xlsx, .docx, .md, .bib)</li>
                <li>✓ One-time PayU UPI checkout</li>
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
                ₹{fortnightPrice} {fortnightReg > fortnightPrice && <span className="price-strike">₹{fortnightReg}</span>} <span>/ 2 wks</span>
              </div>
              <ul className="pricing-features">
                <li>✓ <strong>8 Full Reviews for 14 days</strong></li>
                <li>✓ <strong>Unlimited Quick Reviews</strong></li>
                <li>✓ 2–20 papers &amp; all 20 columns per run</li>
                <li>✓ All 4 export formats included</li>
                <li>✓ Zero recurring commitment</li>
              </ul>
            </div>
            <button type="button" className="btn-secondary" style={{ justifyContent: "center" }} onClick={() => onOpenAuth("register")}>
              Choose Fortnight Pass — ₹{fortnightPrice}
            </button>
          </div>

          <div className="pricing-card">
            <div>
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: "8px" }}>
                <span className="pricing-tier-name">{proPkg?.name || "Pro Researcher Monthly"}</span>
                <span className="meta-chip">Save 80% vs. $20/mo</span>
              </div>
              <div className="pricing-price">
                ₹{proPrice} <span>/ month</span>
              </div>
              <ul className="pricing-features">
                <li>✓ <strong>15 Full Reviews / month</strong> (all 20 columns)</li>
                <li>✓ <strong>Unlimited Quick Reviews</strong> + all <strong>4 exports</strong></li>
                <li>✓ <strong>PayU UPI AutoPay</strong> (no card required)</li>
                <li>✓ {studentPct}% Student ID Discount available inside Billing</li>
              </ul>
            </div>
            <button type="button" className="btn-secondary" style={{ justifyContent: "center" }} onClick={() => onOpenAuth("register")}>
              Subscribe via UPI AutoPay
            </button>
          </div>
        </div>

        {/* Option A: Zero-Risk Benchmark Comparison Strip */}
        <div className="comparison-card">
          <div className="comparison-head">
            <div>
              <span className="studio-eyebrow">Value Benchmark</span>
              <h3>SciMatrix vs. Typical Global USD Research Subscriptions ($20–$65 / mo)</h3>
            </div>
            <span className="meta-chip risk-low">Up to 82% Lower Cost · Zero Subscription Lock-In</span>
          </div>
          <div className="comparison-table-wrap">
            <table className="comparison-table">
              <thead>
                <tr>
                  <th>Capability / Quota</th>
                  <th>SciMatrix Research Studio (INR / UPI)</th>
                  <th>Typical Global USD AI Literature Tools</th>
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

        {/* Consensus-Style Student, Faculty & Clinician Academic Discount Banner */}
        <div className="academic-discount-callout">
          <div className="academic-discount-left">
            <span className="academic-ticket-badge" aria-hidden="true">🎓</span>
            <div>
              <div className="academic-discount-title">
                Student, Faculty, or Clinician? Claim your academic discount!
              </div>
              <div className="academic-discount-desc">
                Students, PhD scholars, and faculty with a valid <code>.edu</code>, <code>.ac.in</code>, or institutional email can unlock up to 30%–40% off passes and subscriptions inside Billing.
              </div>
            </div>
          </div>
          <button
            type="button"
            className="btn-primary"
            style={{ width: "auto", padding: "10px 20px", borderRadius: "999px", whiteSpace: "nowrap" }}
            onClick={() => onOpenAuth("register")}
          >
            Claim Discount
          </button>
        </div>
      </section>

      {/* Interactive Researcher FAQ Section */}
      <FaqSection onOpenAuth={onOpenAuth} />
    </div>
  );
}
