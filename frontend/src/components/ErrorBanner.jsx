import { AlertTriangleIcon, XIcon } from "./Icons";

export default function ErrorBanner({ title = "Request Error", message, onDismiss }) {
  if (!message) return null;

  return (
    <div className="error-banner" role="alert">
      <div className="error-banner-body">
        <AlertTriangleIcon size={17} />
        <div>
          <div className="error-banner-title">{title}</div>
          <div className="error-banner-msg">{message}</div>
        </div>
      </div>
      {onDismiss && (
        <button
          type="button"
          className="icon-btn"
          onClick={onDismiss}
          aria-label="Dismiss error"
        >
          <XIcon size={15} />
        </button>
      )}
    </div>
  );
}
