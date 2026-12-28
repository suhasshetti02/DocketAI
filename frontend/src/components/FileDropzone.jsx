import { useRef, useState } from "react";
import { ACCEPTED_EXTENSIONS } from "../data/jurisdictions";
import { formatFileSize } from "../utils/exportDraft";
import { XIcon } from "./Icons";

function DocumentIllustration({ dragging }) {
  return (
    <svg
      width="56"
      height="56"
      viewBox="0 0 64 64"
      fill="none"
      className={`dk-doc-illus ${dragging ? "is-dragging" : ""}`}
      aria-hidden="true"
    >
      <rect x="16" y="10" width="34" height="44" rx="6" fill="var(--bg-subtle)" stroke="var(--border-strong)" strokeWidth="1.5" transform="rotate(-4 16 10)" />
      <rect x="14" y="10" width="36" height="44" rx="6" fill="var(--bg-surface)" stroke={dragging ? "var(--accent-primary)" : "var(--border-strong)"} strokeWidth="1.5" />
      <path d="M22 22h20M22 29h14M22 36h18M22 43h11" stroke="var(--ink-muted)" strokeWidth="2" strokeLinecap="round" />
      <circle cx="46" cy="44" r="10" fill={dragging ? "var(--accent-primary)" : "var(--accent-primary)"} />
      <path d="M46 48v-8M42.5 43.5 46 40l3.5 3.5" stroke="var(--ink-on-accent)" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

export default function FileDropzone({
  file,
  onSelectFile,
  onClearFile,
  onValidationError,
  disabled = false,
  compact = false,
  maxSizeMb = 15,
}) {
  const inputRef = useRef(null);
  const [isDragging, setIsDragging] = useState(false);

  const validateAndAccept = (candidate) => {
    if (!candidate) return;
    const dotIndex = candidate.name.lastIndexOf(".");
    const ext = dotIndex >= 0 ? candidate.name.slice(dotIndex).toLowerCase() : "";
    if (!ACCEPTED_EXTENSIONS.includes(ext)) {
      onValidationError(
        `Unsupported file "${candidate.name}". Upload a .pdf, .docx, or .txt contract file.`
      );
      return;
    }
    if (candidate.size === 0) {
      onValidationError(
        `The file "${candidate.name}" is empty. Choose a non-empty contract document.`
      );
      return;
    }
    if (candidate.size > maxSizeMb * 1024 * 1024) {
      onValidationError(
        `The file "${candidate.name}" exceeds the ${maxSizeMb} MB size limit.`
      );
      return;
    }
    onValidationError(null);
    onSelectFile(candidate);
  };

  const handleDrop = (e) => {
    e.preventDefault();
    setIsDragging(false);
    if (disabled) return;
    const dropped = e.dataTransfer?.files?.[0];
    if (dropped) validateAndAccept(dropped);
  };

  const handleKeyDown = (e) => {
    if (disabled) return;
    if (e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      inputRef.current?.click();
    }
  };

  const fileExt = file?.name?.split(".").pop()?.toUpperCase() || "DOC";

  return (
    <div className="dk-drop-wrap">
      <input
        ref={inputRef}
        id="contract-file-input"
        type="file"
        accept=".pdf,.docx,.txt"
        className="sr-only"
        disabled={disabled}
        onChange={(e) => {
          const picked = e.target.files?.[0];
          if (picked) validateAndAccept(picked);
          e.target.value = "";
        }}
      />

      {!file ? (
        <div
          role="button"
          tabIndex={disabled ? -1 : 0}
          aria-disabled={disabled}
          aria-label="Drop contract file or browse"
          className={`dk-dropzone ${compact ? "is-compact" : ""} ${isDragging ? "dragging" : ""} ${disabled ? "disabled" : ""}`}
          onClick={() => !disabled && inputRef.current?.click()}
          onKeyDown={handleKeyDown}
          onDragOver={(e) => {
            e.preventDefault();
            if (!disabled) setIsDragging(true);
          }}
          onDragLeave={() => setIsDragging(false)}
          onDrop={handleDrop}
        >
          {!compact && <DocumentIllustration dragging={isDragging} />}
          <div className="dk-drop-title">
            {isDragging ? "Release to load contract" : <>Drop a contract here, or <span className="dk-link">browse files</span></>}
          </div>
          <div className="dk-drop-sub">
            Selectable-text PDF, Word (.docx), or plain text (.txt) · up to {maxSizeMb} MB
          </div>
        </div>
      ) : (
        <div className="dk-file-selected">
          <div className="dk-file-meta">
            <span className="dk-file-ext">{fileExt}</span>
            <div className="dk-file-text">
              <div className="dk-file-name" title={file.name}>{file.name}</div>
              <div className="dk-file-size">{formatFileSize(file.size)} · Ready to analyze</div>
            </div>
          </div>
          <div className="dk-file-actions">
            <button
              type="button"
              className="secondary-btn sm"
              disabled={disabled}
              onClick={() => inputRef.current?.click()}
            >
              Replace
            </button>
            <button
              type="button"
              className="icon-btn"
              disabled={disabled}
              onClick={onClearFile}
              aria-label="Remove selected file"
              title="Remove selected file"
            >
              <XIcon size={15} />
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
