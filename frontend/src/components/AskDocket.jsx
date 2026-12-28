import { useEffect, useRef, useState } from "react";
import { askDocket } from "../api/client";
import { getPartyRoleLabel } from "../data/jurisdictions";
import { formatClauseRef, getClauseHeading } from "../utils/clauseLabel";

function routingBadge(data) {
  if (data.mode === "cloud") return "Gemini selection · local answer";
  if (data.fallback) return "Local fallback";
  const r = data.routing || {};
  if (r.method === "role_adapter_dual") return "Dual-role adapter";
  if (r.method === "role_adapter") return "Local role adapter";
  if (r.method === "semantic+rule" && r.modelUsed) return "Local MiniLM · semantic + rules";
  if (r.method === "semantic" && r.modelUsed) return "Local MiniLM · semantic";
  return "Local rules";
}

function PartyColumn({ party }) {
  const c = party.counts || {};
  return (
    <div className="st-cmp-col">
      <div className="st-cmp-head">
        <strong>{party.label}</strong>
        <span className="st-mono-sm st-muted">
          {c.adverse ?? 0} adverse · {c.favorable ?? 0} favorable
        </span>
      </div>
      {party.risks?.length > 0 && (
        <div className="st-cmp-sec">
          <div className="st-cmp-k is-high">Direct Risks</div>
          <ul>{party.risks.map((x, i) => <li key={i}>{x}</li>)}</ul>
        </div>
      )}
      {party.unenforceable?.length > 0 && (
        <div className="st-cmp-sec">
          <div className="st-cmp-k is-med">Enforceability Risks</div>
          <ul>{party.unenforceable.map((x, i) => <li key={i}>{x}</li>)}</ul>
        </div>
      )}
      {party.benefits?.length > 0 && (
        <div className="st-cmp-sec">
          <div className="st-cmp-k is-ok">Commercially Favorable</div>
          <ul>{party.benefits.map((x, i) => <li key={i}>{x}</li>)}</ul>
        </div>
      )}
      {party.obligations?.length > 0 && (
        <div className="st-cmp-sec">
          <div className="st-cmp-k">Obligations</div>
          <ul>{party.obligations.map((x, i) => <li key={i}>{x}</li>)}</ul>
        </div>
      )}
      {party.financial?.length > 0 && (
        <div className="st-cmp-sec">
          <div className="st-cmp-k">Financial Exposure</div>
          <ul>{party.financial.map((x, i) => <li key={i}>{x}</li>)}</ul>
        </div>
      )}
      {party.termination?.length > 0 && (
        <div className="st-cmp-sec">
          <div className="st-cmp-k">Termination / Notice</div>
          <ul>{party.termination.map((x, i) => <li key={i}>{x}</li>)}</ul>
        </div>
      )}
      {party.negotiate?.length > 0 && (
        <div className="st-cmp-sec">
          <div className="st-cmp-k">Negotiation Opportunities</div>
          <ul>{party.negotiate.map((x, i) => <li key={i}>{x}</li>)}</ul>
        </div>
      )}
      {!party.risks?.length && !party.benefits?.length && !party.obligations?.length && (
        <p className="st-muted" style={{ fontSize: 12.5, margin: "6px 0 0" }}>
          No asymmetric flags detected for this role.
        </p>
      )}
    </div>
  );
}

function Answer({ data, clauses = [], onSource, onFollow, onSend, onSwitchRole, onToggleExpand, isExpanded, pending }) {
  const [copy, setCopy] = useState("Copy answer");
  const modeLabel = routingBadge(data);
  const persp = data.perspective;
  const refFor = (idx, pages) =>
    formatClauseRef({
      heading: getClauseHeading(clauses, idx),
      clauseIndex: idx,
      pages,
      short: true,
    });

  const copyAnswer = async () => {
    try {
      const parts = [
        modeLabel,
        persp?.activeLabel ? `Perspective: ${persp.activeLabel}` : "",
        data.answer,
        ...(data.notes || []),
        ...(data.proposedFix?.proposedText
          ? ["Suggested wording (not applied): " + data.proposedFix.proposedText]
          : []),
      ].filter(Boolean);
      await navigator.clipboard.writeText(parts.join("\n"));
      setCopy("Copied");
      window.setTimeout(() => setCopy("Copy answer"), 1800);
    } catch {
      setCopy("Clipboard unavailable");
    }
  };

  const items = Array.isArray(data.items) ? data.items : [];
  const sections = Array.isArray(data.sections) ? data.sections : [];
  const followUps = Array.isArray(data.followUps) ? data.followUps : [];
  const fix = data.proposedFix;
  const clarification = data.clarification;
  const cmp = data.comparison;

  return (
    <article className="answer st-ask-answer">
      <div className="st-ask-answer-head">
        <span className="st-kicker-accent">
          DOCKETAI · {persp?.compareMode ? "PARTY COMPARISON" : persp?.isAlternative ? `${persp.activeLabel.toUpperCase()} VIEW` : "GROUNDED ANSWER"}
        </span>
        <span className="st-mono-sm st-muted">
          {modeLabel}
          {data.routing?.typoNormalized ? " · typo corrected" : ""}
        </span>
      </div>

      {/* Natural-language direct answer FIRST */}
      <h4 className="st-ask-answer-body">{data.answer}</h4>

      {/* Alternative perspective notice + optional full dashboard switch */}
      {persp?.isAlternative && (
        <div className="st-persp-callout">
          <span>
            Showing hypothetical <strong>{persp.activeLabel}</strong> exposure — dashboard stays on <strong>{persp.documentLabel}</strong>.
          </span>
          {onSwitchRole && (
            <button
              type="button"
              className="st-mini-action is-accent"
              onClick={() => onSwitchRole(persp.activeRole)}
            >
              View full analysis for this role
            </button>
          )}
        </div>
      )}

      {data.partial && (
        <p className="st-ask-warn">
          Partial extraction. Check the original document for omitted text.
        </p>
      )}

      {/* Clarification prompt with clickable options */}
      {clarification?.options?.length > 0 && (
        <div className="st-ask-clarify">
          <p className="st-ask-clarify-prompt">{clarification.prompt}</p>
          <div className="st-ask-chips">
            {clarification.options.map((opt) => (
              <button
                key={opt}
                type="button"
                className="st-followup-chip"
                disabled={pending}
                onClick={() => onSend(opt)}
              >
                {opt}
              </button>
            ))}
          </div>
        </div>
      )}

      {/* Side-by-side Party Comparison */}
      {cmp && (
        <div className="st-cmp-wrap">
          {onToggleExpand && (
            <div style={{ display: "flex", justifyContent: "flex-end" }}>
              <button type="button" className="st-mini-action" onClick={onToggleExpand}>
                {isExpanded ? "Compact view" : "Expand side-by-side"}
              </button>
            </div>
          )}
          <div className={`st-cmp-grid ${isExpanded ? "is-expanded" : ""}`}>
            <PartyColumn party={cmp.partyA} />
            <PartyColumn party={cmp.partyB} />
          </div>
          {cmp.sharedRisks?.length > 0 && (
            <div className="st-cmp-shared">
              <div className="st-cmp-k">Shared Risks &amp; Conflicts</div>
              <ul>{cmp.sharedRisks.map((x, i) => <li key={i}>{x}</li>)}</ul>
            </div>
          )}
          {cmp.missingProtections?.length > 0 && (
            <div className="st-cmp-shared">
              <div className="st-cmp-k">Missing Protections</div>
              <ul>{cmp.missingProtections.map((x, i) => <li key={i}>{x}</li>)}</ul>
            </div>
          )}
          {cmp.disclaimer && <small className="st-muted">{cmp.disclaimer}</small>}
        </div>
      )}

      {/* Concise structured observation / consequence / negotiation sections */}
      {sections.length > 0 && !cmp && (
        <div className="st-ask-sections">
          {sections.filter((s) => s.items?.length > 0).map((sec, idx) => (
            <div className={`st-ask-sec is-${sec.kind}`} key={`${sec.label}-${idx}`}>
              <div className="st-ask-sec-k">{sec.label}</div>
              <ul>
                {sec.items.map((line, i) => (
                  <li key={i}>{line}</li>
                ))}
              </ul>
            </div>
          ))}
        </div>
      )}

      {/* Grounded Redline Proposal Card */}
      {fix && (
        <div className="st-ask-fix">
          <div className="st-ask-fix-head">
            <span className="st-rl-tag is-ok">SUGGESTED CHANGE · {fix.clauseLabel}</span>
            <button type="button" className="st-mini-action" onClick={() => onSource(fix.clauseIndex)}>
              Open clause ↗
            </button>
          </div>
          {fix.proposedText && (
            <div className="st-ask-fix-diff">
              <div className="st-ask-fix-col">
                <span className="st-ask-fix-k">Original wording</span>
                <p>{fix.originalText}</p>
              </div>
              <div className="st-ask-fix-col is-proposed">
                <span className="st-ask-fix-k is-ok">Proposed revision</span>
                <p>{fix.proposedText}</p>
              </div>
            </div>
          )}
          <p className="st-ask-fix-rationale">
            <strong>Rationale:</strong> {fix.rationale}
          </p>
          <small className="st-muted">{fix.disclaimer}</small>
        </div>
      )}

      {/* Fallback compact notes when neither sections nor comparison rendered */}
      {!cmp && sections.length === 0 && items.length === 0 && data.notes?.length > 0 && (
        <div className="st-ask-notes">
          <strong>{data.basis || "Grounded findings"}</strong>
          <ul>
            {data.notes.map((note, i) => (
              <li key={i}>{note}</li>
            ))}
          </ul>
        </div>
      )}

      {/* Clickable clause citation chips */}
      {data.sources?.length > 0 && (
        <div className="st-ask-chips">
          {data.sources.map((s) => (
            <button
              key={s.index}
              type="button"
              className="st-cite-chip"
              onClick={() => onSource(s.index)}
            >
              {refFor(s.index, s.pages)} ↗
            </button>
          ))}
        </div>
      )}

      {/* Detailed clause finding cards — COLLAPSED by default to avoid noisy dumps */}
      {items.length > 0 && (
        <details className="st-ask-excerpts">
          <summary>Supporting clause cards ({items.length})</summary>
          <div className="st-ask-items" style={{ marginTop: 10 }}>
            {items.map((item, idx) => (
              <div className={`st-ask-item is-sev-${item.severity || "low"}`} key={`${item.clauseIndex}-${idx}`}>
                <div className="st-ask-item-head">
                  <span className="st-ask-item-title">
                    <span className={`st-ask-sev-pill is-${item.severity || "low"}`}>
                      {(item.severity || "low").toUpperCase()}
                    </span>
                    <strong>{item.clauseLabel}</strong>
                  </span>
                  <div className="st-ask-item-btns">
                    <button type="button" className="st-mini-action" onClick={() => onSource(item.clauseIndex)}>
                      View clause ↗
                    </button>
                    {item.hasRedline && (
                      <button
                        type="button"
                        className="st-mini-action is-accent"
                        disabled={pending}
                        onClick={() => onSend(`How do I fix clause ${item.clauseIndex + 1}?`)}
                      >
                        Suggest fix
                      </button>
                    )}
                  </div>
                </div>
                {item.title && <div className="st-ask-item-sub">{item.title}</div>}
                {item.summary && <p className="st-ask-item-body">{item.summary}</p>}
                {item.suggestion && (
                  <p className="st-ask-item-meta">
                    <strong>Negotiation point:</strong> {item.suggestion}
                  </p>
                )}
              </div>
            ))}
          </div>
        </details>
      )}

      {/* Expandable supporting contract excerpts */}
      {data.sources?.length > 0 && (
        <details className="st-ask-excerpts">
          <summary>Contract wording · Supporting excerpts ({data.sources.length})</summary>
          <div className="st-ask-excerpt-list">
            {data.sources.map((s) => (
              <div key={s.index} className="st-ask-excerpt-item">
                <button type="button" className="text-btn" onClick={() => onSource(s.index)}>
                  {formatClauseRef({
                    heading: getClauseHeading(clauses, s.index),
                    clauseIndex: s.index,
                    pages: s.pages,
                  })}
                </button>
                {data.highlighted === s.index && <small className="st-muted"> · Gemini selection</small>}
                <blockquote>
                  “{s.quote}
                  {s.truncated && "…"}”
                </blockquote>
              </div>
            ))}
          </div>
        </details>
      )}

      {/* Expandable verified statutory evidence */}
      {(data.evidence || []).map((e, i) => (
        <details key={i} className="st-ask-excerpts">
          <summary>
            Statutory evidence · {e.strength.replaceAll("_", " ")} · {e.id} · {refFor(e.index)}
          </summary>
          <div className="st-ask-excerpt-item">
            <strong>{e.label}</strong>
            <blockquote>{e.quote}</blockquote>
          </div>
        </details>
      ))}

      {/* Contextual follow-ups */}
      {followUps.length > 0 && (
        <div className="st-ask-followups">
          <span className="st-ask-followup-label">Follow up</span>
          {followUps.map((fq) => (
            <button
              key={fq}
              type="button"
              className="st-followup-chip"
              disabled={pending}
              onClick={() => onSend(fq)}
            >
              {fq}
            </button>
          ))}
        </div>
      )}

      <div className="st-ask-actions">
        <button type="button" className="text-btn" onClick={copyAnswer}>
          {copy}
        </button>
        {data.sources?.length > 0 && (
          <button
            type="button"
            className="text-btn"
            onClick={() =>
              onFollow("What is related to clause " + (data.sources[0].index + 1) + "?")
            }
          >
            Trace linked clauses
          </button>
        )}
      </div>
    </article>
  );
}

export function EvidenceExplorer({ report, flags, onSource }) {
  const clauses = Array.isArray(report.clauses) ? report.clauses : [];
  const [filter, setFilter] = useState("all");
  const facts = (report.extractedSemantics || []).flatMap((s) => {
    const values = [
      ...(s.amounts || []).map((a) => a.text),
      ...(s.deadlines || []),
      s.notice_days != null && s.notice_days + " days notice",
    ].filter(Boolean);
    return values.length ? [{ index: s.clause_index, values }] : [];
  });
  const entries = flags.filter((f) => filter === "all" || f.evidenceStatus === filter);
  return (
    <section className="evidence-index st-evidence-panel no-print">
      <h3>Amounts &amp; deadlines</h3>
      {facts.length ? (
        facts.map((f) => (
          <button key={f.index} type="button" className="fact-link" onClick={() => onSource(f.index)}>
            {formatClauseRef({ heading: getClauseHeading(clauses, f.index), clauseIndex: f.index, short: true })} · {f.values.join(" · ")} ↗
          </button>
        ))
      ) : (
        <p>No amounts or deadlines extracted.</p>
      )}
      <h3>Statutory support · {report.jurisdiction.toUpperCase()}</h3>
      <p>Evidence strength describes support for a finding. It does not measure contractual risk.</p>
      <select
        aria-label="Evidence strength"
        className="st-select st-select-compact"
        value={filter}
        onChange={(e) => setFilter(e.target.value)}
      >
        <option value="all">All findings ({flags.length})</option>
        {[...new Set(flags.map((f) => f.evidenceStatus).filter(Boolean))].map((s) => (
          <option key={s} value={s}>{s.replaceAll("_", " ")}</option>
        ))}
      </select>
      {!entries.length && <p>No matching findings.</p>}
      {entries.map((f) => (
        <details key={f.id}>
          <summary>
            {(f.evidenceStatus || "unavailable").replaceAll("_", " ")} ·{" "}
            {formatClauseRef({ heading: f.heading || getClauseHeading(clauses, f.clauseIndex), clauseIndex: f.clauseIndex, short: true })} · {f.title}
          </summary>
          <p>{f.evidenceReason}</p>
          {["direct_support", "partial_support"].includes(f.evidenceStatus) &&
          f.supportingExcerpt &&
          f.citationJurisdiction === report.jurisdiction &&
          f.citationId?.startsWith(report.jurisdiction + ":") &&
          f.citationText?.includes(f.supportingExcerpt) ? (
            <>
              <strong>{f.citationId} · {f.citationLabel}</strong>
              <blockquote>{f.supportingExcerpt}</blockquote>
            </>
          ) : (
            <p>No verified supporting passage.</p>
          )}
          <button className="text-btn" type="button" onClick={() => onSource(f.clauseIndex)}>
            Open {formatClauseRef({ heading: f.heading || getClauseHeading(clauses, f.clauseIndex), clauseIndex: f.clauseIndex, short: true })} ↗
          </button>
        </details>
      ))}
    </section>
  );
}

export default function AskDocket({
  report,
  flags,
  onSource,
  onSwitchRole = null,
  activePerspective: controlledPerspective = undefined,
  onActivePerspectiveChange = null,
  isExpanded = false,
  onToggleExpand = null,
  comparison,
  prompt,
  active,
}) {
  const docRole = report.partyRole || "neutral";
  const docRoleLabel = getPartyRoleLabel(report.domain, docRole);
  const [turns, setTurns] = useState([]);
  const [question, setQuestion] = useState("");
  const [pending, setPending] = useState(false);
  const [localPerspective, setLocalPerspective] = useState(null);
  const activePerspective = controlledPerspective !== undefined ? controlledPerspective : localPerspective;
  const setActivePerspective = onActivePerspectiveChange || setLocalPerspective;
  const controller = useRef(null);
  const input = useRef(null);
  const log = useRef(null);
  const pinnedBottom = useRef(true);

  useEffect(() => () => controller.current?.abort(), []);
  // Reset alternative perspective whenever document/version changes
  useEffect(() => {
    setActivePerspective(null);
    setTurns([]);
  }, [report.documentId, report.documentVersion]);
  useEffect(() => {
    if (prompt?.report === report) {
      setQuestion(prompt.text);
      input.current?.focus();
    }
  }, [prompt, report]);

  useEffect(() => {
    if (active && log.current && pinnedBottom.current) {
      log.current.scrollTop = log.current.scrollHeight;
    }
  }, [turns, pending, active]);

  const handleLogScroll = () => {
    const el = log.current;
    if (!el) return;
    pinnedBottom.current = el.scrollHeight - el.scrollTop - el.clientHeight < 90;
  };

  const focus = [...turns].reverse().find((t) => t.data?.focus?.length)?.data?.focus || [];
  const history = turns
    .filter((t) => t.data)
    .slice(-6)
    .map((t) => ({
      intent: t.data.intent || null,
      focus: t.data.focus || [],
      perspective: t.data.perspective?.activeRole || null,
    }));

  async function send(text, retry = false) {
    if (!text.trim() || controller.current) return;
    const req = new AbortController();
    controller.current = req;
    const turn = retry ? turns.at(-1) : { question: text.trim(), focus, history, activePerspective };
    const previous = retry ? turns.slice(0, -1) : turns.slice(-49);
    pinnedBottom.current = true;
    setPending(true);
    setTurns([...previous, turn]);
    setQuestion("");
    try {
      const data = await askDocket({
        report,
        question: turn.question,
        focus: turn.focus,
        history: turn.history,
        activePerspective: turn.activePerspective,
        signal: req.signal,
      });
      if (!req.signal.aborted) {
        if (data.perspective?.activeRole && !data.perspective?.compareMode) {
          setActivePerspective(data.perspective.activeRole === docRole ? null : data.perspective.activeRole);
        }
        setTurns([...previous, { ...turn, data }]);
      }
    } catch (err) {
      if (!req.signal.aborted) setTurns([...previous, { ...turn, error: err.message }]);
    } finally {
      if (controller.current === req) {
        controller.current = null;
        setPending(false);
      }
    }
  }

  const handleKeyDown = (e) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      send(question);
    }
  };

  const altLabel = activePerspective ? getPartyRoleLabel(report.domain, activePerspective) : null;
  const suggestions = [
    comparison && "What changed in the revised contract?",
    "Which clauses should I worry about?",
    "Compare both parties",
    report.domain === "rental_tenancy"
      ? docRole === "tenant" ? "What about the landlord?" : "What if I am the tenant?"
      : docRole === "receiving_party" ? "What about the disclosing party?" : "What if I am the receiving party?",
    report.conflicts?.length > 0 && "Do any clauses contradict each other?",
    report.missingClauses?.length > 0 && "Which protections are missing?",
    "Summarize this contract",
  ].filter(Boolean);

  if (report.askUnavailable) {
    return <p hidden={!active} role="alert">{report.askUnavailable}</p>;
  }

  return (
    <section hidden={!active} className="st-ask-layout no-print">
      <div className="st-ask-main">
        {/* Compact Contextual Perspective Bar */}
        <div className="st-persp-bar">
          <div className="st-persp-pills">
            <span className="st-persp-tag">Document: <strong>{docRoleLabel}</strong></span>
            {altLabel && (
              <span className="st-persp-tag is-alt">
                Chat view: <strong>{altLabel}</strong>
              </span>
            )}
          </div>
          <div className="st-persp-actions">
            <button
              type="button"
              className="st-mini-action"
              disabled={pending}
              onClick={() => send("Compare both parties")}
            >
              Compare parties
            </button>
            {activePerspective && onSwitchRole && (
              <button
                type="button"
                className="st-mini-action is-accent"
                disabled={pending}
                onClick={() => onSwitchRole(activePerspective)}
              >
                View full analysis for this role
              </button>
            )}
            {activePerspective && (
              <button
                type="button"
                className="text-btn"
                onClick={() => setActivePerspective(null)}
              >
                Reset
              </button>
            )}
          </div>
        </div>

        <div
          ref={log}
          className="st-ask-log"
          role="log"
          aria-label="Conversation"
          onScroll={handleLogScroll}
        >
          {!turns.length && (
            <div className="st-ask-empty">
              <div className="st-kicker-accent">ASK DOCKET</div>
              <h3>Ask from any party perspective</h3>
              <p>
                Ask naturally about risks, conflicts, or hypothetical viewpoints like{" "}
                <em>“what if I am the other party?”</em> or <em>“compare both sides.”</em>{" "}
                Alternative viewpoints recalculate via the local role adapter without
                changing your dashboard.
              </p>
            </div>
          )}
          {turns.map((t, i) => (
            <div className="st-ask-turn" key={i + t.question}>
              <div className="st-ask-q-wrap">
                <p className="st-ask-question">{t.question}</p>
              </div>
              {t.data ? (
                <Answer
                  data={t.data}
                  clauses={report.clauses || []}
                  onSource={onSource}
                  onSend={send}
                  onSwitchRole={onSwitchRole}
                  onToggleExpand={onToggleExpand}
                  isExpanded={isExpanded}
                  pending={pending}
                  onFollow={(text) => {
                    setQuestion(text);
                    input.current?.focus();
                  }}
                />
              ) : t.error ? (
                <p className="st-ask-error" role="alert">
                  {t.error}{" "}
                  <button type="button" className="text-btn" onClick={() => send(t.question, true)}>
                    Retry
                  </button>
                </p>
              ) : (
                <p className="st-ask-pending" role="status">
                  Evaluating perspective &amp; searching analyzed clauses locally…
                </p>
              )}
            </div>
          ))}
        </div>

        <form className="st-ask-composer st-ask-sticky" onSubmit={(e) => { e.preventDefault(); send(question); }}>
          <textarea
            ref={input}
            rows={2}
            aria-label="Contract question"
            placeholder="Ask about risks, another party's perspective, or compare both sides… (Enter to send)"
            maxLength={600}
            value={question}
            onChange={(e) => setQuestion(e.target.value)}
            onKeyDown={handleKeyDown}
          />
          <div className="st-ask-composer-btns">
            {turns.length > 0 && !pending && (
              <button
                type="button"
                className="secondary-btn sm"
                onClick={() => {
                  setTurns([]);
                  setQuestion("");
                  setActivePerspective(null);
                }}
              >
                Clear
              </button>
            )}
            {pending ? (
              <button
                type="button"
                className="secondary-btn sm"
                onClick={() => {
                  controller.current?.abort();
                  controller.current = null;
                  setPending(false);
                  setTurns((prev) => [...prev.slice(0, -1), { ...prev.at(-1), error: "Question cancelled." }]);
                }}
              >
                Cancel
              </button>
            ) : (
              <button className="st-btn-primary st-btn-sm" disabled={!question.trim()}>
                <span>Ask</span>
                <span aria-hidden="true">→</span>
              </button>
            )}
          </div>
        </form>
      </div>

      <aside className={`st-ask-rail ${turns.length > 0 ? "is-collapsed" : ""}`}>
        {turns.length === 0 ? (
          <>
            <div className="st-ask-rail-head">
              <h3>Suggested questions</h3>
              <span className="st-mono-sm st-muted">v{report.documentVersion?.slice(0, 8)}</span>
            </div>
            <div className="st-ask-suggestions">
              {suggestions.map((text) => (
                <button type="button" className="st-suggest-card" disabled={pending} key={text} onClick={() => send(text)}>
                  {text}
                </button>
              ))}
            </div>
          </>
        ) : (
          <details className="wb-accordion" style={{ marginBottom: 6 }}>
            <summary>More prompt ideas ({suggestions.length}) · v{report.documentVersion?.slice(0, 8)}</summary>
            <div className="st-ask-suggestions" style={{ padding: "8px 10px" }}>
              {suggestions.map((text) => (
                <button type="button" className="st-suggest-card" disabled={pending} key={text} onClick={() => send(text)}>
                  {text}
                </button>
              ))}
            </div>
          </details>
        )}
        <p className="st-ask-footnote">
          Local role recalculation + MiniLM ONNX semantic routing. Hypothetical views never alter your dashboard unless you click <em>View full analysis for this role</em>.
        </p>
      </aside>
    </section>
  );
}
