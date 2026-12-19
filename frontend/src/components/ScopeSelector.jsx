import {
  CONTRACT_TYPES,
  JURISDICTIONS,
  getDomainMeta,
  getJurisdictionMeta,
} from "../data/jurisdictions";
import { InfoIcon } from "./Icons";

export default function ScopeSelector({
  idPrefix,
  jurisdiction,
  domain,
  onJurisdictionChange,
  onDomainChange,
  disabled = false,
}) {
  const jurMeta = getJurisdictionMeta(jurisdiction);
  const domainMeta = getDomainMeta(domain);
  const availableDomains = CONTRACT_TYPES.filter((d) =>
    jurMeta.domains.includes(d.id)
  );

  return (
    <div className="scope-selector">
      <div className="control-group">
        <label className="field-label" htmlFor={`${idPrefix}-jurisdiction`}>
          Jurisdiction
        </label>
        <div
          className="jurisdiction-grid"
          role="radiogroup"
          aria-label="Jurisdiction"
          id={`${idPrefix}-jurisdiction`}
        >
          {JURISDICTIONS.map((item) => {
            const active = item.id === jurisdiction;
            return (
              <button
                key={item.id}
                type="button"
                role="radio"
                aria-checked={active}
                disabled={disabled}
                className={`jur-tile ${active ? "active" : ""} ${
                  item.operational ? "" : "jur-unavailable"
                }`}
                onClick={() => onJurisdictionChange(item.id)}
              >
                <span className="jur-code">{item.shortLabel}</span>
                <span className="jur-label">{item.label}</span>
                <span
                  className={`jur-state ${
                    item.operational ? "state-ready" : "state-unbuilt"
                  }`}
                >
                  {item.operational ? "Ready" : "Not Loaded"}
                </span>
              </button>
            );
          })}
        </div>
        <div className="field-hint">{jurMeta.corpusSummary}</div>
      </div>

      <div className="control-group">
        <label className="field-label" htmlFor={`${idPrefix}-domain`}>
          Contract Type
        </label>
        <select
          id={`${idPrefix}-domain`}
          value={domain}
          disabled={disabled}
          onChange={(e) => onDomainChange(e.target.value)}
        >
          {availableDomains.map((item) => (
            <option key={item.id} value={item.id}>
              {item.label}
            </option>
          ))}
        </select>
        <div className="field-hint">{domainMeta.description}</div>
      </div>

      {!jurMeta.operational && (
        <div className="notice-box notice-warning" role="status">
          <InfoIcon size={16} />
          <div>
            <strong>{jurMeta.label} corpus unavailable</strong>
            <p>{jurMeta.disabledReason}</p>
          </div>
        </div>
      )}
    </div>
  );
}
