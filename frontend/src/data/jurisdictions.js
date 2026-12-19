export const JURISDICTIONS = [
  {
    id: "india",
    label: "India",
    shortLabel: "IN",
    operational: true,
    corpusSummary: "12 Indian Acts indexed · Isolated KG & lexical/vector index",
    domains: ["nda_service", "rental_tenancy"],
  },
  {
    id: "uk",
    label: "United Kingdom",
    shortLabel: "UK",
    operational: true,
    corpusSummary: "14 UK Statutes indexed · Isolated KG & lexical/vector index",
    domains: ["nda_service", "rental_tenancy"],
  },
  {
    id: "us",
    label: "United States",
    shortLabel: "US",
    operational: false,
    corpusSummary: "Corpus not configured in active backend",
    disabledReason:
      "United States statutory data, knowledge graph, and FAISS index are not populated in this repository. Select India or United Kingdom to run verified contract review or guided drafting.",
    domains: ["nda_service"],
  },
];

export const CONTRACT_TYPES = [
  {
    id: "nda_service",
    label: "NDA / Service Agreement",
    description: "Confidentiality, indemnification, termination, governing law, and service scope checks.",
  },
  {
    id: "rental_tenancy",
    label: "Rental / Tenancy Agreement",
    description: "Deposit protection, notice periods, repairing obligations, and unfair-terms screening.",
  },
];

export const ACCEPTED_EXTENSIONS = [".pdf", ".docx", ".txt"];

export function getJurisdictionMeta(jurisdictionId) {
  return JURISDICTIONS.find((j) => j.id === jurisdictionId) || JURISDICTIONS[0];
}

export function getDomainMeta(domainId) {
  return CONTRACT_TYPES.find((d) => d.id === domainId) || CONTRACT_TYPES[0];
}

export function isComboOperational(jurisdictionId, domainId) {
  const jur = getJurisdictionMeta(jurisdictionId);
  return Boolean(jur.operational && jur.domains.includes(domainId));
}

export const INTERVIEW_FIELDS = {
  nda_service: [
    {
      name: "party_a",
      label: "Disclosing / Hiring Party",
      type: "text",
      placeholder: "e.g. Horizon Systems Pvt Ltd",
      required: true,
      defaultValue: "",
    },
    {
      name: "party_b",
      label: "Receiving / Service-Provider Party",
      type: "text",
      placeholder: "e.g. Vertex Consulting LLP",
      required: true,
      defaultValue: "",
    },
    {
      name: "term_months",
      label: "Initial Term (months)",
      type: "number",
      min: 1,
      max: 120,
      placeholder: "12",
      required: true,
      defaultValue: "12",
    },
    {
      name: "auto_renew",
      label: "Auto-Renew Each Term?",
      type: "select",
      options: ["No", "Yes"],
      required: true,
      defaultValue: "No",
    },
    {
      name: "scope",
      label: "Scope of Work / Purpose",
      type: "textarea",
      rows: 2,
      placeholder: "e.g. Enterprise software engineering and API integration",
      required: true,
      defaultValue: "",
    },
  ],
  rental_tenancy: [
    {
      name: "landlord",
      label: "Landlord Legal Name",
      type: "text",
      placeholder: "e.g. Anand Sharma",
      required: true,
      defaultValue: "",
    },
    {
      name: "tenant",
      label: "Tenant Legal Name",
      type: "text",
      placeholder: "e.g. Priya Nair",
      required: true,
      defaultValue: "",
    },
    {
      name: "term_months",
      label: "Fixed Tenancy Term (months)",
      type: "number",
      min: 1,
      max: 120,
      placeholder: "11",
      required: true,
      defaultValue: "11",
    },
    {
      name: "deposit_amount",
      label: "Security Deposit Amount",
      type: "text",
      placeholder: "e.g. INR 1,00,000 or GBP 1,500",
      required: true,
      defaultValue: "",
    },
    {
      name: "renewal_notice_days",
      label: "Renewal / Termination Notice (days)",
      type: "number",
      min: 0,
      max: 365,
      placeholder: "30",
      required: true,
      defaultValue: "30",
    },
  ],
};

export function getInitialAnswers(domainId) {
  const fields = INTERVIEW_FIELDS[domainId] || [];
  return fields.reduce((acc, field) => {
    acc[field.name] = field.defaultValue ?? "";
    return acc;
  }, {});
}
