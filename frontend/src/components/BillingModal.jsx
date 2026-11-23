import React, { useEffect, useMemo, useState } from "react";
import { apiRequest, loadRazorpayCheckoutScript, verifyStudentIdForm } from "../api";

const FALLBACK_MODULAR_PASSES = [
  {
    code: "welcome_full_29",
    kind: "credit_pack",
    tier_group: "welcome",
    name: "First-Time Welcome Pass",
    description: "1x per account: 1 Full 20-Col Matrix (up to 20 papers) + 5 Custom Fact Queries + 20 AI Searches + PRISMA",
    amount_paise: 2900,
    regular_paise: 5900,
    one_time_per_user: true,
    badge: "Welcome 1x Offer",
  },
  {
    code: "mod_discovery_29",
    kind: "credit_pack",
    tier_group: "modular",
    name: "Discovery & PRISMA Pass (7 Days)",
    description: "100 AI Semantic Paper Searches + 3 Sub-Topic Auto-Cluster Boards + Unlimited Snowballing & PRISMA 2020 SVG",
    amount_paise: 2900,
    regular_paise: 5900,
    badge: "Discovery Module",
  },
  {
    code: "mod_matrix_29",
    kind: "credit_pack",
    tier_group: "modular",
    name: "Single 20-Col Matrix Pass",
    description: "1 Full 20-Col Matrix (2–20 papers) + 5 Custom Fact Queries + Synthesis + Hypothesis + 2 Reruns + 2 Stress-Tests + Exports",
    amount_paise: 2900,
    regular_paise: 5900,
    badge: "Matrix Module",
  },
  {
    code: "mod_audit_49",
    kind: "credit_pack",
    tier_group: "modular",
    name: "Reviewer #2 Shield Audit Pass",
    description: "3 Full Manuscript Claim-Citation Integrity Audits + 3 Devil's Advocate Stress-Tests + 100 Library slots (Non-expiring)",
    amount_paise: 4900,
    regular_paise: 9900,
    badge: "Pre-Submission Shield",
  },
  {
    code: "mod_studio_69",
    kind: "credit_pack",
    tier_group: "modular",
    name: "Manuscript & Citations Studio Pass (14 Days)",
    description: "300-Paper Library + Unlimited @cite & APA/IEEE/Vancouver/BibTeX + 50 Studio Credits + 10 AI Grounded Section Drafts",
    amount_paise: 6900,
    regular_paise: 14900,
    badge: "Writing Studio",
  },
  {
    code: "mod_topup_19",
    kind: "credit_pack",
    tier_group: "modular",
    name: "Universal AI Top-Up Pack",
    description: "+30 Find Supporting Paper / Custom Fact credits + 15 AI Searches + 2 Claim-Citation Integrity Audits (Non-expiring)",
    amount_paise: 1900,
    regular_paise: 3900,
    badge: "Micro Top-Up",
  },
];

const FALLBACK_BUNDLES = [
  {
    code: "pack_5_199",
    student_code: "pack_5_199_student",
    kind: "credit_pack",
    tier_group: "bundle",
    name: "Scholar 5-Review + Studio Pack",
    description: "5 Non-Expiring Full 20-Col Matrix Runs + 30d Manuscript Studio + Unlimited Search/PRISMA + 15 Audits + 75 Studio Credits",
    amount_paise: 19900,
    regular_paise: 39900,
    student_amount_paise: 13900,
    badge: "Save 55%",
  },
  {
    code: "fortnight_249",
    student_code: "fortnight_249_student",
    kind: "subscription",
    tier_group: "bundle",
    name: "Fortnight Thesis Sprint (14 Days)",
    description: "8 Full Reviews + Unlimited Quick Reviews + 500 Library Papers + Unlimited Search/@cite/PRISMA + 25 Audits + 100 Studio Credits",
    amount_paise: 24900,
    regular_paise: 49900,
    student_amount_paise: 17400,
    billing_cycle: "FORTNIGHTLY",
    period_days: 14,
    badge: "2-Week Sprint",
  },
  {
    code: "pro_monthly_349",
    student_code: "pro_monthly_349_student",
    kind: "subscription",
    tier_group: "bundle",
    name: "Pro Researcher Monthly",
    description: "15 Full Reviews/mo + Unlimited Quick Reviews + 1,000 Library Papers + Unlimited Search/@cite/PRISMA + 50 Audits + 150 Studio Credits/mo",
    amount_paise: 34900,
    regular_paise: 59900,
    student_amount_paise: 24400,
    billing_cycle: "MONTHLY",
    period_days: 30,
    badge: "Most Popular",
  },
  {
    code: "thesis_pass_899",
    student_code: "thesis_pass_899_student",
    kind: "subscription",
    tier_group: "bundle",
    name: "PhD Thesis / Lab 90-Day Pass",
    description: "40 Full Reviews over 90d + Cross-Sub-Topic Meta-Synthesis + 2,500 Library Papers + 300 Audits + 400 Studio Credits",
    amount_paise: 89900,
    regular_paise: 199900,
    student_amount_paise: 62900,
    billing_cycle: "QUARTERLY",
    period_days: 90,
    badge: "Thesis Powerhouse",
  },
];

function submitPayUHostedCheckoutForm(actionUrl, fields) {
  const form = document.createElement("form");
  form.method = "POST";
  form.action = actionUrl;
  form.style.display = "none";

  Object.entries(fields || {}).forEach(([name, value]) => {
    const input = document.createElement("input");
    input.type = "hidden";
    input.name = name;
    input.value = value == null ? "" : String(value);
    form.appendChild(input);
  });

  document.body.appendChild(form);
  form.submit();
}

export default function BillingModal({ user, returnTxnid = "", onClose, onUserUpdated, onOpenAdmin }) {
  const isAdmin =
    user?.role === "admin" ||
    ["saqibkhan17may@gmail.com", "aazib12j@gmail.com", "mdsqkhan@gmail.com"].includes(
      (user?.email || "").toLowerCase().trim()
    );

  const [billingTab, setBillingTab] = useState("bundles"); // "bundles" | "modular" | "history"
  const [plansData, setPlansData] = useState(null);
  const [dashboard, setDashboard] = useState(null);
  const [invoices, setInvoices] = useState([]);
  const [busyCode, setBusyCode] = useState("");
  const [error, setError] = useState("");
  const [successMsg, setSuccessMsg] = useState("");

  // Student Verification Flow (Path 1 Email & Path 2 AI ID Card)
  const [showStudentForm, setShowStudentForm] = useState(false);
  const [studentEmailInput, setStudentEmailInput] = useState(user?.email || "");
  const [studentName, setStudentName] = useState(user?.full_name || "");
  const [studentInstitution, setStudentInstitution] = useState(user?.student_institution || "");
  const [studentIdFile, setStudentIdFile] = useState(null);
  const [verifyingStudent, setVerifyingStudent] = useState(false);

  // UPI AutoPay Checkout Pre-Disclosure Step
  const [selectedSubPlan, setSelectedSubPlan] = useState(null);
  const [checkoutPhone, setCheckoutPhone] = useState(user?.phone || "");
  const [acceptedDisclosure, setAcceptedDisclosure] = useState(true);

  // Mandate Cancellation Confirmation
  const [confirmingCancel, setConfirmingCancel] = useState(false);

  // Payment Return Verification Polling State
  const [activeReturnTxnid, setActiveReturnTxnid] = useState(returnTxnid || "");
  const [returnStatus, setReturnStatus] = useState(null);
  const [pollCount, setPollCount] = useState(0);

  const loadBillingInfo = async () => {
    try {
      const [plansResp, subResp, invResp] = await Promise.all([
        apiRequest("/api/billing/plans"),
        apiRequest("/api/billing/subscription"),
        apiRequest("/api/billing/invoices"),
      ]);
      setPlansData(plansResp);
      setDashboard(subResp);
      setInvoices(invResp?.invoices || subResp?.invoices || []);
    } catch (err) {
      setError(err.message || "Unable to load billing catalog.");
    }
  };

  useEffect(() => {
    loadBillingInfo();
  }, []);

  // Bounded polling when returning from PayU Hosted Checkout (`?payment_return=<txnid>`)
  useEffect(() => {
    if (!activeReturnTxnid) return undefined;
    let cancelled = false;
    let timerId = null;

    const checkReturnStatus = async (attempt) => {
      try {
        const res = await apiRequest(`/api/billing/payu/status/${encodeURIComponent(activeReturnTxnid)}`);
        if (cancelled) return;
        setReturnStatus(res);
        setPollCount(attempt);
        if (res?.user) {
          onUserUpdated(res.user);
        }
        const uiState = res?.ui_state;
        if (uiState === "mandate_active" || uiState === "payment_success") {
          loadBillingInfo();
          return;
        }
        if (
          (uiState === "authorisation_pending" || uiState === "verification_in_progress") &&
          attempt < 8
        ) {
          timerId = setTimeout(() => checkReturnStatus(attempt + 1), 2500);
        } else {
          loadBillingInfo();
        }
      } catch (err) {
        if (!cancelled) {
          setError(err.message || "Unable to verify payment status.");
        }
      }
    };

    checkReturnStatus(1);
    return () => {
      cancelled = true;
      if (timerId) clearTimeout(timerId);
    };
  }, [activeReturnTxnid]);

  const handleBuyCreditPack = async (packageCode) => {
    setError("");
    setSuccessMsg("");
    setBusyCode(packageCode);
    try {
      const orderInfo = await apiRequest("/api/billing/orders", {
        method: "POST",
        body: JSON.stringify({ package_code: packageCode }),
      });

      const scriptLoaded = await loadRazorpayCheckoutScript();
      if (!scriptLoaded || !window.Razorpay) {
        throw new Error("Unable to load payment checkout script. Check your network connection.");
      }

      const rzp = new window.Razorpay({
        key: orderInfo.razorpay_key_id,
        amount: orderInfo.amount_paise,
        currency: orderInfo.currency,
        name: "SciMatrix",
        description: orderInfo.package_name,
        order_id: orderInfo.razorpay_order_id,
        prefill: {
          name: user?.full_name || "",
          email: user?.email || "",
        },
        theme: { color: "#2563eb" },
        handler: async (paymentResp) => {
          try {
            const verifyData = await apiRequest("/api/billing/verify-payment", {
              method: "POST",
              body: JSON.stringify({
                razorpay_order_id: paymentResp.razorpay_order_id,
                razorpay_payment_id: paymentResp.razorpay_payment_id,
                razorpay_signature: paymentResp.razorpay_signature,
              }),
            });
            if (verifyData?.user) {
              onUserUpdated(verifyData.user);
            }
            setSuccessMsg(
              `Payment verified (${verifyData.invoice_number}). Added ${verifyData.credits_granted} Full Review credit(s).`
            );
            loadBillingInfo();
          } catch (vErr) {
            setError(vErr.message || "Payment signature verification failed.");
          }
        },
      });
      rzp.open();
    } catch (err) {
      setError(err.message || "Could not initialize payment order.");
    } finally {
      setBusyCode("");
    }
  };

  const handleClaimFreeVipPack = async (pkg) => {
    setError("");
    setSuccessMsg("");
    setBusyCode(pkg.code);
    try {
      const res = await apiRequest("/api/billing/payu/checkout", {
        method: "POST",
        body: JSON.stringify({
          plan_code: pkg.code,
          return_origin: window.location.origin,
        }),
      });
      if (res?.user) {
        onUserUpdated(res.user);
      }
      setSuccessMsg(res?.message || `${pkg.name} activated for free (₹0).`);
      await loadBillingInfo();
    } catch (err) {
      setError(err.message || "Could not activate complimentary pack.");
    } finally {
      setBusyCode("");
    }
  };

  const handleOpenUpiAutoPayStep = (pkg) => {
    if (pkg?.is_complimentary_vip || plansData?.is_complimentary_vip) {
      handleClaimFreeVipPack(pkg);
      return;
    }
    setError("");
    setSuccessMsg("");
    setCheckoutPhone(user?.phone || "");
    setAcceptedDisclosure(true);
    setSelectedSubPlan(pkg);
  };

  const handleContinueToPayU = async (e) => {
    e.preventDefault();
    if (!selectedSubPlan) return;
    setError("");
    setSuccessMsg("");
    setBusyCode(selectedSubPlan.code);
    try {
      const checkout = await apiRequest("/api/billing/payu/checkout", {
        method: "POST",
        body: JSON.stringify({
          plan_code: selectedSubPlan.code,
          phone: checkoutPhone.trim(),
          return_origin: window.location.origin,
        }),
      });
      if (checkout?.free_activated) {
        if (checkout.user) onUserUpdated(checkout.user);
        setSuccessMsg(checkout.message || "Pack activated for free (₹0).");
        setSelectedSubPlan(null);
        await loadBillingInfo();
        setBusyCode("");
        return;
      }
      submitPayUHostedCheckoutForm(checkout.action_url, checkout.fields);
    } catch (err) {
      setError(err.message || "Could not start PayU UPI AutoPay checkout.");
      setBusyCode("");
    }
  };

  const handleRefreshMandate = async () => {
    setError("");
    setSuccessMsg("");
    setBusyCode("refresh_mandate");
    try {
      const updated = await apiRequest("/api/billing/mandates/refresh", { method: "POST" });
      setDashboard(updated);
      const me = await apiRequest("/api/users/me");
      if (me) onUserUpdated(me);
      setSuccessMsg("UPI AutoPay mandate status synchronized with PayU.");
    } catch (err) {
      setError(err.message || "Unable to refresh mandate status.");
    } finally {
      setBusyCode("");
    }
  };

  const handleCancelSubscription = async () => {
    setError("");
    setSuccessMsg("");
    setBusyCode("cancel_sub");
    try {
      const cancelRes = await apiRequest("/api/billing/subscriptions/cancel", { method: "POST" });
      const me = await apiRequest("/api/users/me");
      if (me) onUserUpdated(me);
      await loadBillingInfo();
      setConfirmingCancel(false);
      const untilDate = cancelRes?.current_period_end
        ? new Date(cancelRes.current_period_end).toLocaleDateString()
        : "the end of your billing period";
      setSuccessMsg(
        `UPI AutoPay mandate revoked at PayU. No future renewals will be charged. Your Pro access remains active until ${untilDate}.`
      );
    } catch (err) {
      setError(err.message || "Unable to cancel UPI AutoPay mandate.");
    } finally {
      setBusyCode("");
    }
  };

  const handleVerifyStudentEmail = async () => {
    const cleanEmail = (studentEmailInput || "").trim().toLowerCase();
    if (!cleanEmail || verifyingStudent) return;
    setError("");
    setSuccessMsg("");
    setVerifyingStudent(true);
    try {
      const res = await apiRequest("/api/users/student-verify", {
        method: "POST",
        body: JSON.stringify({
          method: "email",
          institution_email: cleanEmail,
        }),
      });
      if (res?.user) {
        onUserUpdated(res.user);
      }
      setShowStudentForm(false);
      setSuccessMsg(
        `Academic email verified (${res?.student_institution || cleanEmail})! 30% Student Bundle Discount is now active.`
      );
      await loadBillingInfo();
    } catch (err) {
      setError(err.message || "Academic email verification failed.");
    } finally {
      setVerifyingStudent(false);
    }
  };

  const handleVerifyStudentSubmit = async (e) => {
    e.preventDefault();
    if (!studentIdFile || verifyingStudent) return;
    setError("");
    setSuccessMsg("");
    setVerifyingStudent(true);
    try {
      const fd = new FormData();
      fd.append("method", "id_card");
      fd.append("file", studentIdFile);
      fd.append("full_name", studentName.trim() || user?.full_name || "");
      fd.append("institution_name", studentInstitution.trim());

      const res = await verifyStudentIdForm(fd);
      if (res?.user) {
        onUserUpdated(res.user);
      } else {
        const me = await apiRequest("/api/users/me").catch(() => null);
        if (me) onUserUpdated(me);
      }
      if (res && res.verified === false) {
        setError(res?.verification?.reason || "ID card could not be verified as an active student enrollment.");
        return;
      }
      setShowStudentForm(false);
      setStudentIdFile(null);
      setSuccessMsg(
        res?.message ||
          "Student ID verified! 30% Scholarship pricing is now unlocked across all All-In-One Bundles."
      );
      await loadBillingInfo();
    } catch (err) {
      setError(err.message || "Student ID verification failed. Ensure the ID card shows your name and active institution.");
    } finally {
      setVerifyingStudent(false);
    }
  };

  const isStudentVerified = Boolean(user?.student_verified || user?.student_id_status === "verified");
  const isAcademicDomain = /\.(ac\.in|edu|edu\.in|res\.in|org\.in|ac\.uk|edu\.au)$/i.test(user?.email || "");

  // Organize modular passes & bundle packages strictly from live server catalog (with offline fallback)
  const { bundlePackages, modularPackages } = useMemo(() => {
    if (plansData) {
      const serverBundles = Array.isArray(plansData.bundle_packages) ? [...plansData.bundle_packages] : [];
      const serverModular = Array.isArray(plansData.modular_packages) ? [...plansData.modular_packages] : [];
      const showLegacy = Boolean(plansData.feature_flags?.legacy_v1_packs_enabled);
      const serverLegacy = Array.isArray(plansData.packages) ? plansData.packages : [];
      const seen = new Set([...serverBundles.map((b) => b.code), ...serverModular.map((m) => m.code)]);
      serverLegacy.forEach((p) => {
        if (p?.code && !seen.has(p.code) && !p.requires_student_verified) {
          if (p.kind !== "free_trial" && !showLegacy) return;
          if (p.tier_group === "bundle") serverBundles.push(p);
          else serverModular.push(p);
          seen.add(p.code);
        }
      });
      return { bundlePackages: serverBundles, modularPackages: serverModular };
    }
    return { bundlePackages: FALLBACK_BUNDLES, modularPackages: FALLBACK_MODULAR_PASSES };
  }, [plansData]);

  const sub = dashboard?.subscription || user?.subscription || null;
  const mandate = dashboard?.mandate || null;
  const transactions = dashboard?.transactions || [];
  const hasActiveSub = sub && (sub.status === "active" || sub.status === "past_due") && !sub.cancel_at_period_end;

  const renderPackageCard = (pkg, applyStudentDiscount = false) => {
    const isVip = Boolean(pkg.is_complimentary_vip || plansData?.is_complimentary_vip);
    const studentPct = Number(plansData?.student_discount_percent ?? 30);
    const studentDiscountAllowed = plansData?.feature_flags?.student_discount_enabled !== false;
    const useStudentVariant =
      applyStudentDiscount && studentDiscountAllowed && isStudentVerified && pkg.student_code && pkg.student_amount_paise;
    const effectiveCode = useStudentVariant ? pkg.student_code : pkg.code;
    const effectivePaise = useStudentVariant ? pkg.student_amount_paise : pkg.amount_paise;
    const amountInr = Math.round((effectivePaise || 0) / 100);
    const regularInr = Math.round(
      ((useStudentVariant ? pkg.amount_paise : pkg.regular_paise) || 0) / 100
    );
    const isSub = pkg.kind === "subscription";
    const isFreeTrial = pkg.kind === "free_trial";
    const welcomeBlocked = pkg.one_time_per_user && user?.welcome_pass_used;
    const cycleLabel =
      pkg.billing_cycle === "FORTNIGHTLY"
        ? " / 2 wks"
        : pkg.billing_cycle === "MONTHLY"
        ? " / mo"
        : pkg.billing_cycle === "QUARTERLY"
        ? " / 90d"
        : pkg.billing_cycle === "YEARLY"
        ? " / yr"
        : "";

    const checkoutPkg = {
      ...pkg,
      code: effectiveCode,
      name: useStudentVariant ? `${pkg.name} (Student ${studentPct}% Off)` : pkg.name,
      amount_paise: effectivePaise,
      is_complimentary_vip: isVip,
    };

    return (
      <div
        key={pkg.code}
        className={`pricing-card ${
          pkg.code === "pro_monthly_349" || pkg.code === "pro_monthly_299" || pkg.code === "fortnight_249"
            ? "featured"
            : ""
        }`}
      >
        {(useStudentVariant ? `${studentPct}% Student Discount` : pkg.badge) && (
          <div className="pricing-badge-strip">
            {useStudentVariant ? `${studentPct}% Student Discount` : pkg.badge}
          </div>
        )}

        <div>
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: "6px" }}>
            <span style={{ fontWeight: 700, fontFamily: "var(--font-heading)", fontSize: "1rem" }}>
              {pkg.name}
            </span>
          </div>

          <div className="pricing-price" style={{ margin: "10px 0 6px" }}>
            ₹{amountInr}
            {regularInr > amountInr && (
              <span className="price-strike" style={{ fontSize: "0.9rem", fontWeight: 500 }}>
                ₹{regularInr}
              </span>
            )}
            {cycleLabel && (
              <span style={{ fontSize: "0.82rem", color: "var(--text-muted)", fontWeight: 500 }}>
                {cycleLabel}
              </span>
            )}
          </div>

          {!useStudentVariant && studentDiscountAllowed && pkg.student_amount_paise && (
            <div style={{ fontSize: "0.73rem", color: "var(--emerald)", fontWeight: 700 }}>
              Student ID Price: ₹{Math.round(pkg.student_amount_paise / 100)}
              {cycleLabel} ({studentPct}% Off)
            </div>
          )}

          <p style={{ fontSize: "0.8rem", color: "var(--text-secondary)", lineHeight: 1.5, marginTop: "6px" }}>
            {pkg.description}
          </p>
        </div>

        {isVip ? (
          <button
            type="button"
            className="btn-primary"
            style={{ justifyContent: "center" }}
            disabled={Boolean(busyCode)}
            onClick={() => handleClaimFreeVipPack(checkoutPkg)}
          >
            {busyCode === effectiveCode ? "Activating..." : "Activate Free · ₹0 (VIP)"}
          </button>
        ) : isFreeTrial ? (
          <button type="button" className="btn-secondary" style={{ justifyContent: "center" }} disabled>
            {`${user?.free_quick_runs_remaining ?? 0} Free Quick Run(s) Available`}
          </button>
        ) : welcomeBlocked ? (
          <button type="button" className="btn-secondary" style={{ justifyContent: "center" }} disabled>
            Already Claimed (1x/Account)
          </button>
        ) : isSub ? (
          hasActiveSub && (sub?.plan_code === pkg.code || sub?.plan_code === effectiveCode) ? (
            <button type="button" className="btn-secondary" style={{ justifyContent: "center" }} disabled>
              Active Plan
            </button>
          ) : (
            <button
              type="button"
              className="btn-primary"
              style={{ justifyContent: "center" }}
              disabled={!plansData?.subscriptions_configured || Boolean(busyCode) || hasActiveSub}
              onClick={() => handleOpenUpiAutoPayStep(checkoutPkg)}
            >
              {`Get ${pkg.name} · ₹${amountInr}${cycleLabel}`}
            </button>
          )
        ) : plansData?.payu_configured ? (
          <button
            type="button"
            className="btn-secondary"
            style={{ justifyContent: "center" }}
            disabled={Boolean(busyCode)}
            onClick={() => handleOpenUpiAutoPayStep(checkoutPkg)}
          >
            {`Pay via PayU UPI · ₹${amountInr}`}
          </button>
        ) : (
          <button
            type="button"
            className="btn-secondary"
            style={{ justifyContent: "center" }}
            disabled={!plansData?.razorpay_configured || Boolean(busyCode)}
            onClick={() => handleBuyCreditPack(effectiveCode)}
          >
            {busyCode === effectiveCode ? "Opening..." : `Buy Credit Pack · ₹${amountInr}`}
          </button>
        )}
      </div>
    );
  };

  const renderReturnVerificationBanner = () => {
    if (!activeReturnTxnid) return null;
    const uiState = returnStatus?.ui_state || "verification_in_progress";

    let bannerClass = "info";
    let title = "Verification in progress";
    let detail = `Verifying transaction ${activeReturnTxnid} and UPI AutoPay mandate registration with PayU (check ${pollCount}/8)...`;

    if (uiState === "authorisation_pending") {
      bannerClass = "warning";
      title = "Authorisation pending";
      detail = `Waiting for bank/UPI AutoPay confirmation for reference ${activeReturnTxnid} (attempt ${pollCount}/8).`;
    } else if (uiState === "mandate_active") {
      bannerClass = "success";
      title = "Payment successful & Mandate registration successful";
      detail = `Your UPI AutoPay mandate is active${returnStatus?.invoice_number ? ` (Invoice ${returnStatus.invoice_number})` : ""}. Next renewal: ${
        returnStatus?.next_billing_at ? new Date(returnStatus.next_billing_at).toLocaleDateString() : "Scheduled"
      }.`;
    } else if (uiState === "payment_success") {
      bannerClass = "success";
      title = "Payment verified & Credits added";
      detail = `Added ${returnStatus?.credits_granted || 1} credit/pass entitlement(s) to your account${
        returnStatus?.invoice_number ? ` (Invoice ${returnStatus.invoice_number})` : ""
      }.`;
    } else if (uiState === "mandate_failed") {
      bannerClass = "error";
      title = "Mandate registration failed";
      detail =
        returnStatus?.failure_reason ||
        "Initial payment was processed, but the recurring UPI AutoPay mandate was not activated. Subscription was not activated.";
    } else if (uiState === "payment_failed") {
      bannerClass = "error";
      title = "Payment failed";
      detail = returnStatus?.failure_reason || "UPI AutoPay authorisation was declined or cancelled.";
    }

    return (
      <div className={`alert-banner ${bannerClass}`} style={{ flexDirection: "column", alignItems: "flex-start", gap: "6px" }}>
        <div style={{ fontWeight: 700, fontSize: "0.86rem" }}>{title}</div>
        <div style={{ fontSize: "0.78rem" }}>{detail}</div>
        <div style={{ display: "flex", gap: "8px", marginTop: "4px" }}>
          {(uiState === "authorisation_pending" || uiState === "verification_in_progress") && (
            <button
              type="button"
              className="btn-secondary"
              style={{ padding: "4px 10px", fontSize: "0.75rem" }}
              onClick={() => setPollCount((c) => c + 1)}
            >
              Recheck Status
            </button>
          )}
          <button
            type="button"
            className="btn-secondary"
            style={{ padding: "4px 10px", fontSize: "0.75rem" }}
            onClick={() => {
              setActiveReturnTxnid("");
              setReturnStatus(null);
            }}
          >
            Dismiss
          </button>
        </div>
      </div>
    );
  };

  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div
        className="modal-card wide"
        style={{ width: "min(960px, 96vw)" }}
        onClick={(e) => e.stopPropagation()}
        role="dialog"
        aria-modal="true"
      >
        <div className="modal-header">
          <h2>5-Counter Wallet, Student Passes &amp; Billing</h2>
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

        {renderReturnVerificationBanner()}

        {plansData && !plansData.payu_configured && (
          <div className="alert-banner warning">
            <span>
              PayU UPI AutoPay keys (<code>PAYU_MERCHANT_KEY</code> / <code>PAYU_MERCHANT_SALT</code>) are not configured on this server yet.
            </span>
          </div>
        )}

        {error && <div className="alert-banner error">{error}</div>}
        {successMsg && <div className="alert-banner success">{successMsg}</div>}

        {/* 5-Counter Entitlement Wallet */}
        <div className="wallet-kpi-grid">
          <div className="kpi-box">
            <div className="kpi-label">Full Matrix</div>
            <div className="kpi-val">{user?.full_review_credits ?? 0}</div>
            <div className="wallet-sub">
              {sub && (sub.status === "active" || sub.status === "past_due")
                ? `Pro: ${sub.monthly_quota - sub.quota_used}/${sub.monthly_quota} left`
                : `Quick Runs: ${user?.free_quick_runs_remaining ?? 0}`}
            </div>
          </div>
          <div className="kpi-box">
            <div className="kpi-label">Searches</div>
            <div className="kpi-val">{user?.search_credits ?? 0}</div>
            <div className="wallet-sub">250M+ Federated Search</div>
          </div>
          <div className="kpi-box">
            <div className="kpi-label">Studio</div>
            <div className="kpi-val">{user?.studio_credits ?? 0}</div>
            <div className="wallet-sub">
              {user?.studio_pass_expires_at
                ? `Pass until ${new Date(user.studio_pass_expires_at).toLocaleDateString()}`
                : "Support & Custom Facts"}
            </div>
          </div>
          <div className="kpi-box">
            <div className="kpi-label">Audits</div>
            <div className="kpi-val">{user?.audit_credits ?? 0}</div>
            <div className="wallet-sub">Reviewer #2 Integrity</div>
          </div>
          <div className="kpi-box">
            <div className="kpi-label">Plan &amp; Mandate</div>
            <div className="kpi-val" style={{ fontSize: "0.95rem" }}>
              {sub && (sub.status === "active" || sub.status === "past_due")
                ? sub.plan_name || "Pro Active"
                : "Pay-As-You-Go"}
            </div>
            <div className="wallet-sub">
              Mandate: {mandate ? mandate.status.toUpperCase() : "None"}
            </div>
          </div>
        </div>

        {/* UPI / AutoPay Pre-Checkout Disclosure View */}
        {selectedSubPlan && (
          <form className="info-card form-stack" onSubmit={handleContinueToPayU}>
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
              <span className="pill-badge emerald">
                {selectedSubPlan.kind === "subscription"
                  ? "SciMatrix · PayU India Hosted UPI AutoPay"
                  : "SciMatrix · PayU India Hosted UPI Checkout"}
              </span>
              <button type="button" className="link-btn" onClick={() => setSelectedSubPlan(null)}>
                Change Plan
              </button>
            </div>
            <h3 style={{ margin: "2px 0", fontSize: "1rem" }}>
              {selectedSubPlan.kind === "subscription"
                ? `Subscribe to ${selectedSubPlan.name} via UPI AutoPay`
                : `Purchase ${selectedSubPlan.name} via PayU UPI`}
            </h3>
            <div
              style={{
                display: "grid",
                gridTemplateColumns: "repeat(auto-fit, minmax(150px, 1fr))",
                gap: "10px",
                fontSize: "0.8rem",
                background: "var(--bg-subtle)",
                padding: "10px 12px",
                borderRadius: "8px",
              }}
            >
              <div>
                <div style={{ color: "var(--text-muted)", fontSize: "0.72rem" }}>Amount</div>
                <div style={{ fontWeight: 700 }}>₹{Math.round(selectedSubPlan.amount_paise / 100)}.00 INR</div>
              </div>
              <div>
                <div style={{ color: "var(--text-muted)", fontSize: "0.72rem" }}>Billing Type</div>
                <div style={{ fontWeight: 700 }}>
                  {selectedSubPlan.kind === "subscription"
                    ? `${selectedSubPlan.billing_cycle || "MONTHLY"} AutoPay`
                    : `One-Time Pass`}
                </div>
              </div>
              {selectedSubPlan.kind === "subscription" && (
                <div>
                  <div style={{ color: "var(--text-muted)", fontSize: "0.72rem" }}>Next Billing Date</div>
                  <div style={{ fontWeight: 700 }}>
                    {new Date(Date.now() + (selectedSubPlan.period_days || 30) * 86400 * 1000).toLocaleDateString()}
                  </div>
                </div>
              )}
              <div>
                <div style={{ color: "var(--text-muted)", fontSize: "0.72rem" }}>Payment Method</div>
                <div style={{ fontWeight: 700 }}>
                  {selectedSubPlan.kind === "subscription"
                    ? "UPI AutoPay (No Card Required)"
                    : "PayU UPI (No Card Required)"}
                </div>
              </div>
            </div>

            <div>
              <label className="field-label" htmlFor="payu-mobile">
                10-Digit Mobile Number Linked to Your UPI App
              </label>
              <input
                id="payu-mobile"
                type="tel"
                className="input-field"
                placeholder="e.g. 9876543210"
                value={checkoutPhone}
                onChange={(e) => setCheckoutPhone(e.target.value)}
                required
              />
            </div>

            {selectedSubPlan.kind === "subscription" ? (
              <div style={{ fontSize: "0.76rem", color: "var(--text-secondary)", lineHeight: 1.5 }}>
                <strong>UPI AutoPay Mandate Disclosure:</strong> You will be securely redirected to{" "}
                <strong>PayU India Hosted Checkout</strong> to authorise a standing instruction mandate of{" "}
                <strong>₹{Math.round(selectedSubPlan.amount_paise / 100)}.00 / {(selectedSubPlan.billing_cycle || "month").toLowerCase()}</strong>{" "}
                in your UPI app. Per RBI &amp; NPCI regulations, you will receive a pre-debit notification 24–36 hours
                before each renewal. You can cancel your UPI AutoPay mandate anytime from this dashboard.
              </div>
            ) : (
              <div style={{ fontSize: "0.76rem", color: "var(--text-secondary)", lineHeight: 1.5 }}>
                <strong>PayU UPI Checkout:</strong> You will be securely redirected to{" "}
                <strong>PayU India Hosted Checkout</strong> to complete a one-time payment of{" "}
                <strong>₹{Math.round(selectedSubPlan.amount_paise / 100)}.00 INR</strong> via UPI QR or UPI ID.
              </div>
            )}

            <label style={{ display: "flex", alignItems: "center", gap: "8px", fontSize: "0.78rem", cursor: "pointer" }}>
              <input
                type="checkbox"
                checked={acceptedDisclosure}
                onChange={(e) => setAcceptedDisclosure(e.target.checked)}
                required
              />
              <span>
                {selectedSubPlan.kind === "subscription"
                  ? "I understand the recurring UPI AutoPay mandate terms and cancellation policy."
                  : "I confirm this one-time UPI purchase on PayU Hosted Checkout."}
              </span>
            </label>

            <div style={{ display: "flex", gap: "10px" }}>
              <button
                type="submit"
                className="btn-primary"
                disabled={!acceptedDisclosure || busyCode === selectedSubPlan.code}
              >
                {busyCode === selectedSubPlan.code
                  ? "Redirecting to PayU..."
                  : selectedSubPlan.kind === "subscription"
                  ? "Continue to UPI AutoPay"
                  : `Continue to PayU UPI · ₹${Math.round(selectedSubPlan.amount_paise / 100)}`}
              </button>
              <button type="button" className="btn-secondary" onClick={() => setSelectedSubPlan(null)}>
                Back
              </button>
            </div>
          </form>
        )}

        {/* Billing Tabs */}
        <div className="tab-group" style={{ width: "100%", justifyContent: "flex-start" }}>
          <button
            type="button"
            className={`tab-btn ${billingTab === "bundles" ? "active" : ""}`}
            onClick={() => setBillingTab("bundles")}
          >
            All-In-One Bundles (30% Student Off)
          </button>
          <button
            type="button"
            className={`tab-btn ${billingTab === "modular" ? "active" : ""}`}
            onClick={() => setBillingTab("modular")}
          >
            Pay-As-You-Go Feature Passes (₹19–₹69)
          </button>
          <button
            type="button"
            className={`tab-btn ${billingTab === "history" ? "active" : ""}`}
            onClick={() => setBillingTab("history")}
          >
            Mandates &amp; Invoices ({invoices.length})
          </button>
        </div>

        {/* TAB 1: ALL-IN-ONE BUNDLES + 30% STUDENT ID DISCOUNT */}
        {billingTab === "bundles" && (
          <div style={{ display: "flex", flexDirection: "column", gap: "14px" }}>
            <div className={`student-discount-banner ${isStudentVerified ? "verified" : ""}`}>
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: "12px", flexWrap: "wrap" }}>
                <div>
                  <div style={{ fontWeight: 700, fontSize: "0.9rem", color: isStudentVerified ? "var(--emerald)" : "var(--text-main)" }}>
                    {isStudentVerified
                      ? `✓ 30% Student ID Discount Active${user?.student_institution ? ` (${user.student_institution})` : ""}`
                      : "🎓 30% Student & PhD Scholar Discount Available"}
                  </div>
                  <div style={{ fontSize: "0.76rem", color: "var(--text-secondary)", marginTop: "2px" }}>
                    {isStudentVerified
                      ? "Student pricing (₹139 / ₹174 / ₹244 / ₹629) is automatically applied to all bundles below."
                      : isAcademicDomain
                      ? "Your academic email domain qualifies automatically, or upload your Student ID card for instant 2-second AI verification."
                      : "Sign up with .ac.in / .edu email OR upload your College ID Card / Fee Receipt for 2-second AI verification."}
                  </div>
                </div>

                {!isStudentVerified && (
                  <button
                    type="button"
                    className="btn-secondary"
                    style={{ borderColor: "#a7f3d0", color: "var(--emerald)" }}
                    onClick={() => setShowStudentForm((v) => !v)}
                  >
                    {showStudentForm ? "Close Verification" : "Verify Student ID (Unlock 30% Off)"}
                  </button>
                )}
              </div>

              {showStudentForm && !isStudentVerified && (
                <div style={{ display: "flex", flexDirection: "column", gap: "10px", marginTop: "10px" }}>
                  <div className="info-card" style={{ padding: "12px" }}>
                    <div style={{ fontWeight: 700, fontSize: "0.82rem", marginBottom: "6px" }}>
                      Path 1: Instant Academic Email Check (.ac.in / .edu / .edu.in / .res.in) — ₹0
                    </div>
                    <div style={{ display: "flex", gap: "8px", flexWrap: "wrap" }}>
                      <input
                        type="email"
                        className="input-field"
                        style={{ flex: 1, minWidth: "220px" }}
                        placeholder="you@university.ac.in"
                        value={studentEmailInput}
                        onChange={(e) => setStudentEmailInput(e.target.value)}
                      />
                      <button
                        type="button"
                        className="btn-secondary"
                        disabled={verifyingStudent || !studentEmailInput.trim()}
                        onClick={handleVerifyStudentEmail}
                      >
                        {verifyingStudent ? "Checking..." : "Verify Academic Email"}
                      </button>
                    </div>
                  </div>

                  <form className="info-card form-stack" onSubmit={handleVerifyStudentSubmit}>
                    <div style={{ fontWeight: 700, fontSize: "0.82rem" }}>
                      Path 2: AI College ID Card / Fee Receipt Verification (For @gmail.com Scholars)
                    </div>
                    <div className="input-row-grid">
                      <div>
                        <label className="field-label" htmlFor="stu-name">Full Name on Student ID *</label>
                        <input
                          id="stu-name"
                          type="text"
                          className="input-field"
                          placeholder="e.g., Priya Sharma"
                          value={studentName}
                          onChange={(e) => setStudentName(e.target.value)}
                          required
                        />
                      </div>
                      <div>
                        <label className="field-label" htmlFor="stu-inst">College / University Name *</label>
                        <input
                          id="stu-inst"
                          type="text"
                          className="input-field"
                          placeholder="e.g., IIT Bombay / AIIMS Delhi"
                          value={studentInstitution}
                          onChange={(e) => setStudentInstitution(e.target.value)}
                          required
                        />
                      </div>
                    </div>
                    <div>
                      <label className="field-label" htmlFor="stu-file">Upload Student ID Card or Active Fee Receipt (JPG, PNG, WebP, or PDF) *</label>
                      <input
                        id="stu-file"
                        type="file"
                        accept="image/*,.pdf"
                        className="input-field"
                        onChange={(e) => setStudentIdFile(e.target.files?.[0] || null)}
                        required
                      />
                    </div>
                    <div style={{ display: "flex", gap: "8px" }}>
                      <button
                        type="submit"
                        className="btn-primary"
                        style={{ width: "auto", padding: "9px 18px" }}
                        disabled={verifyingStudent || !studentIdFile}
                      >
                        {verifyingStudent ? "Verifying ID Card..." : "Verify & Unlock 30% Discount"}
                      </button>
                    </div>
                  </form>
                </div>
              )}
            </div>

            <div className="pricing-grid">
              {bundlePackages.map((pkg) => renderPackageCard(pkg, true))}
            </div>
          </div>
        )}

        {/* TAB 2: PAY-AS-YOU-GO MODULAR FEATURE PASSES */}
        {billingTab === "modular" && (
          <div className="pricing-grid">
            {modularPackages.map((pkg) => renderPackageCard(pkg, false))}
          </div>
        )}

        {/* TAB 3: ACTIVE SUBSCRIPTION, MANDATE & INVOICES */}
        {billingTab === "history" && (
          <div style={{ display: "flex", flexDirection: "column", gap: "14px" }}>
            {sub && (
              <div className="info-card" style={{ display: "flex", flexDirection: "column", gap: "10px" }}>
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: "8px" }}>
                  <div>
                    <div style={{ fontWeight: 700, fontSize: "0.92rem" }}>
                      Subscription &amp; UPI AutoPay Mandate Details
                    </div>
                    <div style={{ fontSize: "0.76rem", color: "var(--text-muted)" }}>
                      Plan: <strong>{sub.plan_name || sub.plan_code}</strong> · Amount:{" "}
                      <strong>₹{sub.amount_inr || 349} / {(sub.billing_interval || "MONTHLY").toLowerCase()}</strong>
                    </div>
                  </div>
                  <span
                    className={`pill-badge ${
                      sub.status === "active" ? "emerald" : sub.status === "past_due" ? "chai" : ""
                    }`}
                  >
                    Subscription: {sub.status}
                  </span>
                </div>

                <div
                  style={{
                    display: "grid",
                    gridTemplateColumns: "repeat(auto-fit, minmax(160px, 1fr))",
                    gap: "10px",
                    fontSize: "0.78rem",
                  }}
                >
                  <div>
                    <span style={{ color: "var(--text-muted)" }}>Next Billing Date: </span>
                    <strong>
                      {sub.cancel_at_period_end
                        ? "Cancelled (No Renewal)"
                        : sub.next_billing_at
                        ? new Date(sub.next_billing_at).toLocaleDateString()
                        : "—"}
                    </strong>
                  </div>
                  <div>
                    <span style={{ color: "var(--text-muted)" }}>Current Period Ends: </span>
                    <strong>
                      {sub.current_period_end ? new Date(sub.current_period_end).toLocaleDateString() : "—"}
                    </strong>
                  </div>
                  <div>
                    <span style={{ color: "var(--text-muted)" }}>Mandate Status: </span>
                    <strong>{mandate ? mandate.status : sub.mandate_status || "—"}</strong>
                  </div>
                  <div>
                    <span style={{ color: "var(--text-muted)" }}>PayU Mandate Ref: </span>
                    <strong style={{ fontFamily: "var(--font-mono)" }}>
                      {mandate?.payu_mandate_id || sub.payu_mandate_id || "Pending"}
                    </strong>
                  </div>
                </div>

                {sub.grace_until && sub.status === "past_due" && (
                  <div className="alert-banner warning" style={{ fontSize: "0.76rem" }}>
                    Last renewal attempt failed. Grace period active until{" "}
                    <strong>{new Date(sub.grace_until).toLocaleDateString()}</strong>.
                  </div>
                )}

                <div style={{ display: "flex", gap: "8px", flexWrap: "wrap" }}>
                  {mandate?.payu_mandate_id && (
                    <button
                      type="button"
                      className="btn-secondary"
                      style={{ width: "auto", fontSize: "0.76rem", padding: "6px 12px" }}
                      disabled={busyCode === "refresh_mandate"}
                      onClick={handleRefreshMandate}
                    >
                      {busyCode === "refresh_mandate" ? "Checking PayU..." : "Refresh Mandate Status"}
                    </button>
                  )}

                  {hasActiveSub && !confirmingCancel && (
                    <button
                      type="button"
                      className="btn-secondary"
                      style={{ width: "auto", fontSize: "0.76rem", padding: "6px 12px", color: "var(--danger)" }}
                      onClick={() => setConfirmingCancel(true)}
                    >
                      Cancel Subscription &amp; Revoke Mandate
                    </button>
                  )}
                </div>

                {confirmingCancel && (
                  <div
                    style={{
                      border: "1px solid #fecaca",
                      background: "var(--danger-soft)",
                      padding: "10px 12px",
                      borderRadius: "8px",
                      display: "flex",
                      flexDirection: "column",
                      gap: "8px",
                      fontSize: "0.78rem",
                    }}
                  >
                    <div>
                      <strong>Confirm UPI AutoPay Mandate Cancellation:</strong> This immediately revokes your PayU UPI
                      AutoPay mandate so no future renewals can be charged. You will keep your remaining quota until{" "}
                      <strong>
                        {sub.current_period_end ? new Date(sub.current_period_end).toLocaleDateString() : "period end"}
                      </strong>
                      .
                    </div>
                    <div style={{ display: "flex", gap: "8px" }}>
                      <button
                        type="button"
                        className="btn-primary"
                        style={{ width: "auto", background: "var(--danger)" }}
                        disabled={busyCode === "cancel_sub"}
                        onClick={handleCancelSubscription}
                      >
                        {busyCode === "cancel_sub" ? "Revoking at PayU..." : "Confirm Mandate Cancellation"}
                      </button>
                      <button
                        type="button"
                        className="btn-secondary"
                        style={{ width: "auto" }}
                        onClick={() => setConfirmingCancel(false)}
                      >
                        Keep Subscription
                      </button>
                    </div>
                  </div>
                )}
              </div>
            )}

            {transactions.length > 0 && (
              <div>
                <span className="section-label">UPI AutoPay Payment &amp; Mandate History</span>
                <div className="clean-table-wrap">
                  <table className="clean-table">
                    <thead>
                      <tr>
                        <th>PayU Txn ID</th>
                        <th>Type</th>
                        <th>Amount</th>
                        <th>Status</th>
                        <th>PayU Payment ID</th>
                        <th>Date</th>
                      </tr>
                    </thead>
                    <tbody>
                      {transactions.map((t) => (
                        <tr key={t.id}>
                          <td style={{ fontFamily: "var(--font-mono)" }}>{t.payu_txnid}</td>
                          <td>{t.payment_type}</td>
                          <td>₹{t.amount_inr}</td>
                          <td>
                            <span
                              className={`pill-badge ${
                                t.status === "success" ? "emerald" : t.status === "pending" ? "chai" : ""
                              }`}
                            >
                              {t.status}
                            </span>
                          </td>
                          <td style={{ fontFamily: "var(--font-mono)" }}>{t.payu_payment_id || "—"}</td>
                          <td>{t.transaction_at ? new Date(t.transaction_at).toLocaleDateString() : "—"}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            )}

            <div>
              <span className="section-label">Invoices &amp; Receipts</span>
              {invoices.length === 0 ? (
                <div style={{ fontSize: "0.8rem", color: "var(--text-muted)" }}>No invoices issued yet.</div>
              ) : (
                <div className="clean-table-wrap">
                  <table className="clean-table">
                    <thead>
                      <tr>
                        <th>Invoice #</th>
                        <th>Plan / Package</th>
                        <th>Amount</th>
                        <th>Tax</th>
                        <th>Status</th>
                        <th>Date</th>
                      </tr>
                    </thead>
                    <tbody>
                      {invoices.map((inv) => (
                        <tr key={inv.id}>
                          <td style={{ fontFamily: "var(--font-mono)" }}>{inv.invoice_number || "Pending"}</td>
                          <td>{inv.plan_code || inv.package_code}</td>
                          <td>₹{inv.amount_inr}</td>
                          <td>₹{inv.tax_paise ? (inv.tax_paise / 100).toFixed(2) : "0.00"}</td>
                          <td>
                            <span className={`pill-badge ${inv.status === "paid" ? "emerald" : ""}`}>{inv.status}</span>
                          </td>
                          <td>{inv.created_at ? new Date(inv.created_at).toLocaleDateString() : "—"}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
