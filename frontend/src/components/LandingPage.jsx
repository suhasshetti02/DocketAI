import { useEffect, useState } from "react";

const DOSSIER_SAMPLES = {
  uk_services: {
    id: "uk_services",
    tab: "UK Services (conflicts)",
    file: "04_UK_Services_Conflicts.pdf",
    scope: "United Kingdom · Neutral Review",
    excerptPrefix: "The Provider will deliver a dashboard and monthly updates. ",
    excerptMark: "The Client may change the scope without written consent and without adjusting the fee.",
    excerptSuffix: "",
    metrics: [
      { label: "Sample Type", value: "Conflicts", tone: "high" },
      { label: "Jurisdiction", value: "UK", tone: "accent" },
      { label: "Review Mode", value: "Neutral", tone: "med" },
    ],
    findingKicker: "ILLUSTRATIVE ASSESSMENT",
    findingTitle: "Unilateral scope modification without consent",
    findingBody:
      "Permits one party to alter deliverables unilaterally without mutual written consent or fee adjustment. Primary exposure falls on the service provider.",
    citation: "uk:DMCC:56 · Statutory reference (illustrative)",
  },
  india_nda: {
    id: "india_nda",
    tab: "India NDA (one-sided)",
    file: "01_India_NDA_OneSided.pdf",
    scope: "India · Receiving Party",
    excerptPrefix: "The Receiving Party shall keep all information confidential ",
    excerptMark: "in perpetuity and shall not work with any competing entity for 3 years.",
    excerptSuffix: "",
    metrics: [
      { label: "Sample Type", value: "One-sided", tone: "high" },
      { label: "Jurisdiction", value: "India", tone: "accent" },
      { label: "Review Mode", value: "Receiving", tone: "med" },
    ],
    findingKicker: "ILLUSTRATIVE ASSESSMENT",
    findingTitle: "Restraint of trade & indefinite confidentiality",
    findingBody:
      "Broad post-termination non-compete language raises enforceability questions under Indian contract law alongside uncapped duration exposure.",
    citation: "india:ICA:27 · Statutory reference (illustrative)",
  },
  india_tenancy: {
    id: "india_tenancy",
    tab: "India Tenancy (balanced)",
    file: "03_India_Tenancy.pdf",
    scope: "India · Tenant Review",
    excerptPrefix: "Either party may terminate this tenancy by providing ",
    excerptMark: "60 days' prior written notice",
    excerptSuffix: ". The refundable security deposit shall be returned within 30 days of handover.",
    metrics: [
      { label: "Sample Type", value: "Balanced", tone: "ok" },
      { label: "Jurisdiction", value: "India", tone: "accent" },
      { label: "Review Mode", value: "Tenant", tone: "low" },
    ],
    findingKicker: "ILLUSTRATIVE ASSESSMENT",
    findingTitle: "Symmetric notice & deposit return term",
    findingBody:
      "Both parties share equal notice obligations with a defined deposit return timeline and no conflicting numerical deadlines detected in this excerpt.",
    citation: "No adverse trigger in this excerpt",
  },
};

const CAPABILITIES = [
  {
    num: "01 · RISK SCREENING",
    title: "Perspective-aware classification",
    body: "Evaluate agreements from Neutral, Receiving Party, Disclosing Party, Landlord, or Tenant viewpoints using deterministic rules and local semantic fallback.",
  },
  {
    num: "02 · CONTRADICTIONS",
    title: "Cross-clause conflict engine",
    body: "Compare structured obligations and numerical intervals across distant sections to distinguish unsatisfiable deadlines from overlapping wording.",
  },
  {
    num: "03 · STATUTORY EVIDENCE",
    title: "India & UK legal grounding",
    body: "Inspect retrieved statutory references via jurisdiction-isolated hybrid retrieval — BM25Plus, local MiniLM ONNX + FAISS, and NetworkX graph traversal.",
  },
  {
    num: "04 · ASK DOCKET",
    title: "Grounded document Q&A",
    body: "Ask targeted questions about duties, deadlines, or risks and jump straight to supporting clause excerpts with clickable section citations.",
  },
  {
    num: "05 · REDLINES",
    title: "Clause-level revision workflow",
    body: "Inspect word-level diffs, accept proposed edits, re-analyze the revised agreement, and view structured impact deltas before exporting.",
  },
  {
    num: "06 · GUIDED DRAFTING",
    title: "Structured agreement studio",
    body: "Configure jurisdiction, parties, commercial terms, and protections step by step alongside a live outline preview and immediate audit.",
  },
];

export default function LandingPage({ onOpenReview, onOpenDraft, themePref = "system" }) {
  const [dossierKey, setDossierKey] = useState("uk_services");
  const [highlightStep, setHighlightStep] = useState(2);

  useEffect(() => {
    const prefersReduced =
      typeof window !== "undefined" &&
      window.matchMedia?.("(prefers-reduced-motion: reduce)")?.matches;
    if (prefersReduced) {
      setHighlightStep(2);
      return undefined;
    }
    setHighlightStep(0);
    const t1 = window.setTimeout(() => setHighlightStep(1), 320);
    const t2 = window.setTimeout(() => setHighlightStep(2), 780);
    return () => {
      window.clearTimeout(t1);
      window.clearTimeout(t2);
    };
  }, []);

  const dossier = DOSSIER_SAMPLES[dossierKey];
  const scrollTo = (id) => {
    document.getElementById(id)?.scrollIntoView({ behavior: "smooth" });
  };

  const activeThemeLabel =
    themePref === "dark" ? "Obsidian & Amber" : themePref === "light" ? "Editorial Light" : "Ink & Ivory";

  return (
    <div className="st-landing">
      {/* ================================================================= */}
      {/* HERO — Concept 4 Layout (Adapts cleanly to Light & Dark modes)    */}
      {/* ================================================================= */}
      <section className="st-hero" aria-label="DocketAI overview">
        <div className="st-container st-hero-grid">
          <div className="st-hero-copy">
            <div className="st-eyebrow-pill hero-stagger-1">
              LOCAL-FIRST CONTRACT INTELLIGENCE
            </div>

            <h1 className="st-hero-title hero-stagger-1">
              Understand every clause.
              <br />
              <em>Before you sign.</em>
            </h1>

            <p className="st-hero-lead hero-stagger-2">
              Review agreements, surface cross-clause contradictions, inspect
              India and UK statutory evidence, and draft balanced terms — powered
              locally by MiniLM ONNX embeddings, FAISS, BM25Plus, NetworkX, and
              symbolic rules.
            </p>

            <div className="st-hero-actions hero-stagger-2">
              <button
                type="button"
                className="st-btn-primary"
                onClick={onOpenReview}
              >
                <span>Review a contract</span>
                <span aria-hidden="true">→</span>
              </button>
              <button
                type="button"
                className="st-btn-secondary"
                onClick={() => scrollTo("lp-demo")}
              >
                Explore interactive demo
              </button>
            </div>

            <div className="st-hero-meta hero-stagger-3">
              <div>
                <span className="st-meta-label">Jurisdictions</span>
                <strong className="st-meta-val is-accent">India &amp; UK</strong>
              </div>
              <div>
                <span className="st-meta-label">Rule Engine</span>
                <strong className="st-meta-val">Symbolic + Graph</strong>
              </div>
              <div>
                <span className="st-meta-label">Privacy</span>
                <strong className="st-meta-val is-ok">Local-First</strong>
              </div>
            </div>
          </div>

          {/* Right Hero Document Card (Illustrative Fictional Sample) */}
          <div className="st-hero-card hero-stagger-2" data-step={highlightStep}>
            <div className="st-doc-chrome">
              <div className="st-doc-chrome-left">
                <span className="st-mono-file">04_UK_Services_Conflicts.pdf</span>
                <span className="st-mini-chip">United Kingdom</span>
              </div>
              <span className="st-conflict-chip">Illustrative Sample · Conflict</span>
            </div>

            <div className="st-doc-body">
              <div className="st-doc-heading-row">
                <span className="st-doc-heading">Software Services Agreement</span>
                <span className="st-doc-sample-tag">FICTIONAL SAMPLE 04</span>
              </div>

              <div className="st-hero-doc-grid">
                <div className="st-hero-clauses">
                  <div className={`st-clause-box ${highlightStep >= 1 ? "is-lit-accent" : ""}`}>
                    <div className="st-clause-meta">
                      <span className="st-clause-id">Clause 3 · Fees &amp; Payment</span>
                      <span className="st-day-pill is-accent">30 days</span>
                    </div>
                    <p>
                      The Client shall pay GBP 4,800 per month. All undisputed
                      invoices must be paid within{" "}
                      <span className={`st-hl-accent ${highlightStep >= 1 ? "is-on" : ""}`}>
                        30 days
                      </span>{" "}
                      of receipt.
                    </p>
                  </div>

                  <div className="st-omitted-line">
                    <span>Clauses 4–7 omitted</span>
                  </div>

                  <div className={`st-clause-box ${highlightStep >= 2 ? "is-lit-error" : ""}`}>
                    <div className="st-clause-meta">
                      <span className="st-clause-id">Clause 8 · Invoicing Schedule</span>
                      <span className="st-day-pill is-error">60 days</span>
                    </div>
                    <p>
                      The Client must pay all undisputed invoices within{" "}
                      <span className={`st-hl-error ${highlightStep >= 1 ? "is-on" : ""}`}>
                        60 days
                      </span>{" "}
                      of receipt.
                    </p>
                  </div>
                </div>

                {/* Animated connector rail + callout */}
                <div className="st-hero-annot">
                  <div className={`st-callout-card ${highlightStep >= 2 ? "is-on" : ""}`}>
                    <div className="st-callout-rail" aria-hidden="true">
                      <span className="st-rail-dot is-accent" />
                      <span className="st-rail-line" />
                      <span className="st-rail-dot is-error" />
                    </div>
                    <div className="st-callout-title">
                      PAYMENT DEADLINE CONFLICT
                    </div>
                    <p>
                      <strong>Incompatible wording:</strong> Clause 3 mandates 30
                      days while Clause 8 permits 60 days.
                    </p>
                    <p className="st-callout-sub">
                      Harmonize both clauses to a single invoice payment window.
                    </p>
                  </div>
                </div>
              </div>
            </div>
          </div>
        </div>
      </section>

      {/* ================================================================= */}
      {/* INTERACTIVE DOSSIER — 3 Illustrative Sample Agreements            */}
      {/* ================================================================= */}
      <section id="lp-demo" className="st-section st-section-bordered">
        <div className="st-container">
          <div className="st-dossier-head">
            <div>
              <div className="st-kicker">INTERACTIVE DOSSIER</div>
              <h2 className="st-h2">Preview findings across illustrative samples</h2>
            </div>
            <div className="st-dossier-tabs" role="tablist" aria-label="Sample dossiers">
              {Object.values(DOSSIER_SAMPLES).map((item) => (
                <button
                  key={item.id}
                  type="button"
                  role="tab"
                  aria-selected={dossierKey === item.id}
                  className={`st-dossier-tab ${dossierKey === item.id ? "active" : ""}`}
                  onClick={() => setDossierKey(item.id)}
                >
                  {item.tab}
                </button>
              ))}
            </div>
          </div>

          <div className="st-dossier-card">
            <div className="st-dossier-left">
              <div className="st-dossier-meta">
                <span className="st-mono-file">{dossier.file}</span>
                <span className="st-mini-chip">{dossier.scope}</span>
              </div>
              <blockquote className="st-dossier-quote">
                “{dossier.excerptPrefix}
                <mark className="st-dossier-mark">{dossier.excerptMark}</mark>
                {dossier.excerptSuffix}”
              </blockquote>
              <div className="st-dossier-metrics">
                {dossier.metrics.map((m) => (
                  <div key={m.label}>
                    <span className="st-metric-k">{m.label}</span>
                    <strong className={`st-metric-v is-${m.tone}`}>{m.value}</strong>
                  </div>
                ))}
              </div>
            </div>

            <div className="st-dossier-right">
              <div className="st-kicker-muted">{dossier.findingKicker}</div>
              <h3 className="st-h3">{dossier.findingTitle}</h3>
              <p className="st-body">{dossier.findingBody}</p>
              <div className="st-dossier-cite">
                <span className="st-mono-sm">{dossier.citation}</span>
                <button type="button" className="st-text-link" onClick={onOpenReview}>
                  Run real analysis →
                </button>
              </div>
            </div>
          </div>
        </div>
      </section>

      {/* ================================================================= */}
      {/* CAPABILITIES — Six Instruments Grid                               */}
      {/* ================================================================= */}
      <section id="lp-capabilities" className="st-section st-section-bordered">
        <div className="st-container">
          <div className="st-kicker">CAPABILITIES</div>
          <h2 className="st-h2 st-mb-lg">Six instruments for rigorous contract review</h2>

          <div className="st-cap-grid">
            {CAPABILITIES.map((c) => (
              <article key={c.num} className="st-cap-card">
                <div className="st-cap-num">{c.num}</div>
                <h3 className="st-cap-title">{c.title}</h3>
                <p className="st-cap-body">{c.body}</p>
              </article>
            ))}
          </div>
        </div>
      </section>

      {/* ================================================================= */}
      {/* KNOWLEDGE GRAPH + REDLINE COMPARISON                              */}
      {/* ================================================================= */}
      <section id="lp-graph" className="st-section st-section-bordered">
        <div className="st-container st-split-grid">
          <div className="st-split-col">
            <div className="st-kicker">KNOWLEDGE GRAPH</div>
            <h2 className="st-h2-sm">Trace obligations, parameters, and statutes</h2>
            <p className="st-body">
              Every analyzed agreement builds a live NetworkX graph connecting
              Clauses, Parties, Obligations, Deadlines, Conflicts, and Statutes
              inside React Flow.
            </p>
            <div className="st-preview-panel">
              <svg viewBox="0 0 460 190" className="st-kg-svg" aria-label="Illustrative contract knowledge graph">
                <line x1="118" y1="54" x2="212" y2="54" stroke="var(--accent-primary)" strokeWidth="1.4" />
                <line x1="118" y1="136" x2="212" y2="136" stroke="var(--accent-primary)" strokeWidth="1.4" />
                <line x1="68" y1="74" x2="68" y2="116" stroke="var(--risk-high-strong)" strokeWidth="1.7" strokeDasharray="4 3" />
                <line x1="316" y1="54" x2="352" y2="86" stroke="var(--kg-edge)" strokeWidth="1.2" />
                <line x1="316" y1="136" x2="352" y2="104" stroke="var(--kg-edge)" strokeWidth="1.2" />

                <rect x="18" y="34" width="100" height="40" rx="6" fill="var(--kg-clause-bg)" stroke="var(--kg-clause-border)" strokeWidth="1.3" />
                <text x="68" y="59" textAnchor="middle" fontSize="12" fill="var(--ink-primary)" fontFamily="var(--font-mono)">Clause 3</text>

                <rect x="18" y="116" width="100" height="40" rx="6" fill="var(--kg-clause-bg)" stroke="var(--kg-clause-border)" strokeWidth="1.3" />
                <text x="68" y="141" textAnchor="middle" fontSize="12" fill="var(--ink-primary)" fontFamily="var(--font-mono)">Clause 8</text>

                <rect x="212" y="34" width="104" height="40" rx="6" fill="var(--bg-surface)" stroke="var(--border-strong)" strokeWidth="1.2" />
                <text x="264" y="59" textAnchor="middle" fontSize="11.5" fill="var(--ink-primary)" fontFamily="var(--font-mono)">Pay · 30d</text>

                <rect x="212" y="116" width="104" height="40" rx="6" fill="var(--bg-surface)" stroke="var(--border-strong)" strokeWidth="1.2" />
                <text x="264" y="141" textAnchor="middle" fontSize="11.5" fill="var(--ink-primary)" fontFamily="var(--font-mono)">Pay · 60d</text>

                <rect x="352" y="75" width="90" height="40" rx="6" fill="var(--kg-party-bg)" stroke="var(--kg-party-border)" strokeWidth="1.3" />
                <text x="397" y="100" textAnchor="middle" fontSize="11.5" fill="var(--ok-ink)" fontFamily="var(--font-mono)">Client</text>

                <rect x="22" y="84" width="92" height="22" rx="4" fill="var(--risk-high-bg)" stroke="var(--risk-high-border)" strokeWidth="1" />
                <text x="68" y="99" textAnchor="middle" fontSize="9.5" fill="var(--risk-high-ink)" fontFamily="var(--font-mono)" fontWeight="600">CONFLICTS_WITH</text>
              </svg>
            </div>
          </div>

          <div className="st-split-col">
            <div className="st-kicker">REDLINE COMPARISON</div>
            <h2 className="st-h2-sm">Harmonize conflicting terms before execution</h2>
            <p className="st-body">
              Inspect exact word-level diffs for flagged clauses, run
              re-analysis on accepted edits, and confirm changes before export.
            </p>
            <div className="st-redline-panel">
              <div className="st-redline-row is-before">
                <div className="st-rl-tag is-error">BEFORE · CLAUSE 8 (ORIGINAL)</div>
                <p>
                  The Client must pay all undisputed invoices within{" "}
                  <del className="st-del">60 days</del> of receipt.
                </p>
              </div>
              <div className="st-redline-row is-after">
                <div className="st-rl-tag is-ok">AFTER · HARMONIZED REDLINE</div>
                <p>
                  The Client must pay all undisputed invoices within{" "}
                  <ins className="st-ins">30 days</ins> of receipt, consistent
                  with Clause 3.
                </p>
              </div>
            </div>
          </div>
        </div>
      </section>

      {/* ================================================================= */}
      {/* LOCAL-FIRST ARCHITECTURE & LAUNCH CTA                             */}
      {/* ================================================================= */}
      <section id="lp-privacy" className="st-section">
        <div className="st-container">
          <div className="st-cta-card">
            <div className="st-cta-copy">
              <div className="st-local-badge">
                <span className="st-status-dot" aria-hidden="true" />
                <span>Local-First Architecture</span>
              </div>
              <h2 className="st-h2">Your agreements stay on your device by default</h2>
              <p className="st-body">
                Document parsing, MiniLM ONNX embeddings, FAISS and BM25Plus
                retrieval, NetworkX graphs, and symbolic rule checks run locally
                on your machine, with optional cloud assistance only when
                explicitly enabled.
              </p>
            </div>
            <div className="st-cta-actions">
              <button
                type="button"
                className="st-btn-primary st-btn-full"
                onClick={onOpenReview}
              >
                <span>Launch Contract Review</span>
                <span aria-hidden="true">→</span>
              </button>
              <button
                type="button"
                className="st-btn-secondary st-btn-full"
                onClick={onOpenDraft}
              >
                Start Guided Drafting
              </button>
            </div>
          </div>
        </div>
      </section>

      <footer className="st-footer">
        <div className="st-container st-footer-inner">
          <span>DocketAI · Local-first contract intelligence</span>
          <span className="st-mono-sm">Theme: {activeThemeLabel}</span>
        </div>
      </footer>
    </div>
  );
}
