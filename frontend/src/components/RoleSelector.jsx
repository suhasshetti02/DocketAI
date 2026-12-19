import { PARTY_ROLES } from "../data/jurisdictions";

export default function RoleSelector({ idPrefix, domain, value, onChange, disabled = false }) {
  const roles = PARTY_ROLES[domain] || PARTY_ROLES.nda_service;
  return (
    <div className="control-group role-selector">
      <span className="field-label" id={`${idPrefix}-role-label`}>
        Your Role / Perspective
      </span>
      <div className="role-pills" role="radiogroup" aria-labelledby={`${idPrefix}-role-label`}>
        {roles.map((role) => (
          <button
            key={role.id}
            type="button"
            role="radio"
            aria-checked={value === role.id}
            disabled={disabled}
            className={`role-pill ${value === role.id ? "active" : ""}`}
            onClick={() => onChange(role.id)}
          >
            {role.label}
          </button>
        ))}
      </div>
      <div className="field-hint">
        Re-weights severity and flags which terms work against the party you represent.
      </div>
    </div>
  );
}
