import { ScaleIcon } from "./Icons";

export default function EmptyState({
  title,
  description,
  steps = [],
}) {
  return (
    <div className="empty-workspace">
      <div className="empty-icon-wrap">
        <ScaleIcon size={24} />
      </div>
      <h3>{title}</h3>
      <p className="empty-desc">{description}</p>

      {steps.length > 0 && (
        <div className="empty-steps-grid">
          {steps.map((step, index) => (
            <div className="empty-step-card" key={step.title}>
              <span className="empty-step-num">0{index + 1}</span>
              <div>
                <div className="empty-step-title">{step.title}</div>
                <div className="empty-step-text">{step.detail}</div>
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
