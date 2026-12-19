import { useRef, useState } from "react";
import { ACCEPTED_EXTENSIONS } from "../data/jurisdictions";
import { formatFileSize } from "../utils/exportDraft";
import { FileTextIcon, UploadCloudIcon, XIcon } from "./Icons";

export default function FileDropzone({
  file,
  onSelectFile,
  onClearFile,
  onValidationError,
  disabled = false,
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
        `The file "${candidate.name}" is 0 bytes. Choose a non-empty contract document.`
      );
      return;
    }
    if (candidate.size > 15 * 1024 * 1024) {
      onValidationError(
        `The file "${candidate.name}" exceeds the 15 MB upload size limit.`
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
    <div className="control-group">
      <label className="field-label" htmlFor="contract-file-input">
        Contract Document
      </label>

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
          className={`dropzone ${isDragging ? "dragging" : ""} ${
            disabled ? "disabled" : ""
          }`}
          onClick={() => !disabled && inputRef.current?.click()}
          onKeyDown={handleKeyDown}
          onDragOver={(e) => {
            e.preventDefault();
            if (!disabled) setIsDragging(true);
          }}
          onDragLeave={() => setIsDragging(false)}
          onDrop={handleDrop}
        >
          <span className="dropzone-icon">
            <UploadCloudIcon size={22} />
          </span>
          <div className="dropzone-title">
            Drop contract here, or <span className="link-inline">browse file</span>
          </div>
          <div className="dropzone-sub">
            Supports selectable-text PDF, Word (.docx), and plain text (.txt)
          </div>
        </div>
      ) : (
        <div className="selected-file-card">
          <div className="selected-file-meta">
            <span className="file-ext-badge">{fileExt}</span>
            <div className="selected-file-text">
              <div className="selected-file-name" title={file.name}>
                {file.name}
              </div>
              <div className="selected-file-size">{formatFileSize(file.size)}</div>
            </div>
          </div>
          <div className="selected-file-actions">
            <button
              type="button"
              className="text-btn"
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

      {file && (
        <div className="field-hint-row">
          <FileTextIcon size={13} />
          <span>Ready to upload via multipart request to /api/check</span>
        </div>
      )}
    </div>
  );
}
