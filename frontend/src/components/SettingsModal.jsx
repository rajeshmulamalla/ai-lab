import { useState } from "react";

export default function SettingsModal({ secret, baseUrl, onSave, onClose }) {
  const [draftSecret, setDraftSecret] = useState(secret);
  const [draftBaseUrl, setDraftBaseUrl] = useState(baseUrl);

  function handleSubmit(e) {
    e.preventDefault();
    onSave({
      secret: draftSecret.trim(),
      baseUrl: draftBaseUrl.trim().replace(/\/+$/, ""),
    });
    onClose();
  }

  return (
    <div className="modal-backdrop" onClick={onClose} role="dialog" aria-modal="true" aria-labelledby="settings-title">
      <form className="modal" onClick={(e) => e.stopPropagation()} onSubmit={handleSubmit}>
        <div className="modal__header">
          <h2 id="settings-title">Connection Settings</h2>
          <button type="button" className="icon-btn" onClick={onClose} aria-label="Close settings">
            &times;
          </button>
        </div>

        <p className="modal__hint">
          Your secret is kept only in <code>sessionStorage</code> for this browser tab and never persisted to disk.
        </p>

        <label className="field">
          <span>API Secret (<code>X-Webhook-Secret</code>)</span>
          <input
            type="password"
            value={draftSecret}
            onChange={(e) => setDraftSecret(e.target.value)}
            placeholder="Enter webhook secret"
            autoComplete="off"
          />
        </label>

        <label className="field">
          <span>Backend URL (optional)</span>
          <input
            type="url"
            value={draftBaseUrl}
            onChange={(e) => setDraftBaseUrl(e.target.value)}
            placeholder="Leave empty for proxy / same-origin"
          />
        </label>

        <div className="modal__actions">
          <button type="button" className="btn btn--ghost" onClick={onClose}>
            Cancel
          </button>
          <button type="submit" className="btn btn--primary">
            Save
          </button>
        </div>
      </form>
    </div>
  );
}
