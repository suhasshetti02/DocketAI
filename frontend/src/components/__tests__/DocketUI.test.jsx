import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("../../api/client", () => ({
  requestRedline: vi.fn(),
  reanalyzeContract: vi.fn(),
  exportRedlineDocx: vi.fn(),
  downloadRedlineDocx: vi.fn(),
}));

import { reanalyzeContract, requestRedline } from "../../api/client";
import ContradictionsPanel from "../ContradictionsPanel";
import FlagCard from "../FlagCard";
import { RedlineDiffDrawer } from "../RedlineDiffDrawer";
import ReportWorkspace from "../ReportWorkspace";
import RoleSelector from "../RoleSelector";

const baseReport = {
  jurisdiction: "india",
  domain: "nda_service",
  partyRole: "disclosing_party",
  generatedAt: "2026-12-19T12:00:00Z",
  classificationMethod: "deterministic_neuro_symbolic",
  llmEnabled: false,
  clausesReviewed: 2,
  extractedText:
    "1. Limitation of Liability\nEach party caps liability at 12 months fees.\n\n2. Indemnification\nReceiving Party indemnifies without limit.",
  summary: { high: 1, medium: 1, low: 0, uncertain: 0, missing: 0, ok: 0, conflicts: 1 },
  warnings: [
    {
      code: "SUB_JURISDICTION_NOTICE",
      severity: "info",
      message: "State-specific rent/stamp statutes for Maharashtra are not loaded; central Indian statutes applied.",
    },
  ],
  conflicts: [
    {
      id: "conflict-0",
      conflictType: "LIABILITY_CAP_VS_UNCAPPED_INDEMNITY",
      severity: "high",
      title: "Liability cap conflicts with uncapped indemnity",
      description: "Clause 1 caps liability while Clause 2 imposes uncapped indemnity.",
      clauseAIndex: 0,
      clauseBIndex: 1,
      clauseAExcerpt: "Each party caps liability at 12 months fees.",
      clauseBExcerpt: "Receiving Party indemnifies without limit.",
      valueA: "capped liability",
      valueB: "uncapped indemnity",
      suggestedResolution: "Subordinate indemnity to the liability cap.",
    },
  ],
  stages: {
    Signing: [],
    Performance: [
      {
        id: "performance-0",
        clauseIndex: 0,
        heading: "Indemnification",
        severity: "high",
        baseSeverity: "high",
        exposureStatus: "adverse",
        roleImpactSummary: "Direct exposure on your side.",
        title: "Unlimited indemnity exposure",
        clauseType: "Indemnification",
        clauseTypes: ["Indemnification"],
        clauseText: "Receiving Party shall indemnify without limit.",
        matchedSpan: "without limit",
        explanation: "Creates uncapped liability.",
        recommendation: "Add a mutual liability cap.",
        confidence: 0.9,
        evidenceStatus: "direct_support",
        evidenceReason: "Directly aligns with indemnity rules.",
        supportingExcerpt: "A contract of indemnity...",
        citationId: "india:ICA:124",
        citationLabel: "ICA Sec. 124 — Contract of indemnity",
        citationText: "A contract by which one party promises to save the other from loss.",
        citationJurisdiction: "india",
        citationSource: "hybrid",
        citations: [
          {
            nodeId: "india:ICA:124",
            title: "ICA Sec. 124 — Contract of indemnity",
            text: "A contract by which one party promises to save the other from loss.",
            retrievalSignals: { graphRank: 1, bm25Rank: 1, vectorRank: null },
            amendmentNotices: [
              {
                targetNodeId: "uk:HFHHA:1",
                targetTitle: "HFHHA Sec. 1",
                reason: "Updated statutory duty.",
              },
            ],
          },
        ],
      },
    ],
    Termination: [],
  },
  missingClauses: [],
  contractGraph: { nodes: [{ id: "clause:0", type: "Clause", label: "Clause 1" }], edges: [] },
};

describe("DocketAI Frontend Components", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it("RoleSelector renders NDA roles and invokes onChange", () => {
    const onChange = vi.fn();
    render(<RoleSelector idPrefix="chk" domain="nda_service" value="neutral" onChange={onChange} />);
    expect(screen.getByRole("radio", { name: /Neutral Review/i })).toHaveAttribute("aria-checked", "true");
    fireEvent.click(screen.getByRole("radio", { name: /Receiving Party/i }));
    expect(onChange).toHaveBeenCalledWith("receiving_party");
  });

  it("RoleSelector switches to Tenant/Landlord for rental_tenancy", () => {
    render(<RoleSelector idPrefix="chk" domain="rental_tenancy" value="tenant" onChange={vi.fn()} />);
    expect(screen.getByRole("radio", { name: "Tenant" })).toHaveAttribute("aria-checked", "true");
    expect(screen.getByRole("radio", { name: "Landlord" })).toBeInTheDocument();
  });

  it("ContradictionsPanel renders conflict values and fires inspect/trace callbacks", () => {
    const onInspect = vi.fn();
    const onTrace = vi.fn();
    render(<ContradictionsPanel conflicts={baseReport.conflicts} onInspect={onInspect} onTrace={onTrace} />);
    expect(screen.getByText("capped liability")).toBeInTheDocument();
    expect(screen.getByText("uncapped indemnity")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Inspect in Contract/i }));
    fireEvent.click(screen.getByRole("button", { name: /Trace in Graph/i }));
    expect(onInspect).toHaveBeenCalledWith(baseReport.conflicts[0]);
    expect(onTrace).toHaveBeenCalledWith(baseReport.conflicts[0]);
  });

  it("FlagCard renders evidence badge, role exposure, provenance pills, amendment notice, and matchedSpan", () => {
    const locate = vi.fn();
    const flag = { ...baseReport.stages.Performance[0], stageName: "Performance", pages: [3],
      supportingExcerpt: "one party promises" };
    render(
      <FlagCard
        flag={flag}
        report={baseReport}
        partyRole="receiving_party"
        selected={false}
        cardRef={() => {}}
        clauseText={flag.clauseText}
        acceptedRevision={null}
        redlineEnabled={false}
        onLocate={locate}
        onTrace={vi.fn()}
        onAcceptRevision={vi.fn()}
        onRevertRevision={vi.fn()}
      />
    );
    fireEvent.click(screen.getByRole("button", { name: /(?:Segment|Clause) .*p\. 3/ }));
    expect(locate).toHaveBeenCalledWith(flag.clauseIndex);
    const toggle = screen.getByRole("button", { name: /Retrieved statute/i });
    fireEvent.click(toggle);
    expect(toggle).toHaveAttribute("aria-expanded", "true");
    expect(document.querySelector(".citation-quote mark")).toHaveTextContent("one party promises");
    expect(screen.getByText("Direct Support")).toBeInTheDocument();
    expect(screen.getByText("Adverse")).toBeInTheDocument();
    expect(screen.getByText("Graph #1")).toBeInTheDocument();
    expect(screen.getByText("BM25 #1")).toBeInTheDocument();
    expect(screen.getByText(/Amended \/ superseded by HFHHA Sec. 1/i)).toBeInTheDocument();
    const mark = screen.getByText("without limit");
    expect(mark.tagName).toBe("MARK");
  });

  it("FlagCard displays Unenforceable Risk and Favorable to You badges for role perspective", () => {
    const unenf = {
      ...baseReport.stages.Performance[0],
      stageName: "Performance",
      severity: "medium",
      baseSeverity: "high",
      exposureStatus: "unenforceable_risk",
    };
    const { rerender } = render(
      <FlagCard
        flag={unenf}
        report={baseReport}
        partyRole="disclosing_party"
        selected={false}
        cardRef={() => {}}
        clauseText={unenf.clauseText}
        acceptedRevision={null}
        redlineEnabled={false}
        onLocate={vi.fn()}
        onTrace={vi.fn()}
        onAcceptRevision={vi.fn()}
        onRevertRevision={vi.fn()}
      />
    );
    expect(screen.getByText("Inherent · HIGH RISK")).toBeInTheDocument();
    expect(screen.getByText("Your exposure · medium")).toBeInTheDocument();
    expect(screen.getByText("Unenforceable Risk")).toBeInTheDocument();

    rerender(
      <FlagCard
        flag={{ ...unenf, severity: "low", exposureStatus: "favorable_to_you" }}
        report={baseReport}
        partyRole="disclosing_party"
        selected={false}
        cardRef={() => {}}
        clauseText={unenf.clauseText}
        acceptedRevision={null}
        redlineEnabled={false}
        onLocate={vi.fn()}
        onTrace={vi.fn()}
        onAcceptRevision={vi.fn()}
        onRevertRevision={vi.fn()}
      />
    );
    expect(screen.getByText("Favorable to You")).toBeInTheDocument();
  });

  it("RedlineDiffDrawer renders diff tokens and triggers accept/revert callbacks", async () => {
    requestRedline.mockResolvedValueOnce({
      clauseIndex: 0,
      clauseType: "Indemnification",
      originalText: "unlimited indemnity",
      proposedText: "capped indemnity",
      rationale: "Adds a mutual cap.",
      source: "deterministic",
      diffTokens: [
        { op: "delete", text: "unlimited" },
        { op: "insert", text: "capped" },
        { op: "equal", text: " indemnity" },
      ],
      disclaimer: "Review with counsel.",
    });

    const onAccept = vi.fn();
    const onRevert = vi.fn();
    render(
      <RedlineDiffDrawer
        flag={{ ...baseReport.stages.Performance[0], id: "performance-0" }}
        clauseText="unlimited indemnity"
        scope={{ jurisdiction: "india", domain: "nda_service", partyRole: "receiving_party" }}
        accepted={null}
        onAccept={onAccept}
        onRevert={onRevert}
        onClose={vi.fn()}
      />
    );

    expect(await screen.findByText("unlimited")).toHaveClass("rl-del");
    expect(screen.getByText("capped")).toHaveClass("rl-ins");
    fireEvent.click(screen.getByRole("button", { name: /Accept Revision/i }));
    expect(onAccept).toHaveBeenCalledTimes(1);
    fireEvent.click(screen.getByRole("button", { name: /Reject \/ Revert/i }));
    expect(onRevert).toHaveBeenCalledWith(0);
  });

  it("RedlineDiffDrawer ignores aborted request error on unmount (StrictMode safety)", async () => {
    let rejectPending;
    requestRedline.mockImplementationOnce(
      () => new Promise((_, reject) => { rejectPending = reject; })
    );
    const { unmount } = render(
      <RedlineDiffDrawer
        flag={{ ...baseReport.stages.Performance[0], id: "performance-0" }}
        clauseText="unlimited indemnity"
        scope={{ jurisdiction: "india", domain: "nda_service", partyRole: "neutral" }}
        accepted={null}
        onAccept={vi.fn()}
        onRevert={vi.fn()}
        onClose={vi.fn()}
      />
    );
    unmount();
    rejectPending?.(new DOMException("Aborted", "AbortError"));
    await Promise.resolve();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("ReportWorkspace renders warnings, 5 KPI cards, RedlineActionBar, and updates KPI delta after re-analysis", async () => {
    requestRedline.mockResolvedValueOnce({
      clauseIndex: 0,
      clauseType: "Indemnification",
      originalText: "Receiving Party shall indemnify without limit.",
      proposedText: "Each party's indemnity is capped at 12 months fees.",
      rationale: "Caps indemnity.",
      source: "deterministic",
      diffTokens: [{ op: "insert", text: "Each party's indemnity is capped at 12 months fees." }],
    });
    reanalyzeContract.mockResolvedValueOnce({
      revisedText: "Each party's indemnity is capped at 12 months fees.",
      report: {
        ...baseReport,
        summary: { high: 0, medium: 0, low: 1, uncertain: 0, missing: 0, ok: 1, conflicts: 0 },
        conflicts: [],
      },
      delta: {
        highBefore: 1,
        highAfter: 0,
        mediumBefore: 1,
        mediumAfter: 0,
        conflictsBefore: 1,
        conflictsAfter: 0,
      },
    });

    render(<ReportWorkspace report={baseReport} sourceLabel="sample.txt" />);

    expect(screen.getByText(/Regional coverage notice/i)).toBeInTheDocument();
    expect(screen.getAllByText("Cross-Clause Conflicts").length).toBeGreaterThanOrEqual(1);
    expect(screen.getAllByText("High Risk").length).toBeGreaterThanOrEqual(1);
    expect(screen.getByLabelText("Executive analysis report")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /Suggest Redline/i }));
    fireEvent.click(await screen.findByRole("button", { name: /Accept Revision/i }));

    expect(screen.getByRole("region", { name: /Accepted redlines/i })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Re-Analyze Accepted Edits/i }));

    await waitFor(() => {
      expect(screen.getByRole("status", { name: /Before and after risk delta/i })).toBeInTheDocument();
    });
    expect(screen.getAllByText("(-1)").length).toBe(3);
  });
});
