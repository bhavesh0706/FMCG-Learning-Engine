import { useEffect } from "react";
import { TrapFocus } from "./ConfirmDialog";
import ModalIcon, { modalIconFor } from "./ModalIcon";

/* Compact dialog used by Catalog and Team: title, body, footer buttons.
   Escape or a click outside closes it; the first field gets focus. */
export default function Modal({ title, subtitle, onClose, onBack = null, children, footer, size = null, icon = null }) {
  const iconName = icon || modalIconFor(title);
  useEffect(() => {
    const onKey = (e) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);
  // Start typing straight away: focus the first field (after the focus trap sets up).
  useEffect(() => {
    const t = setTimeout(() => {
      const first = document.querySelector(".modal-body input:not([type=checkbox]), .modal-body select, .modal-body textarea");
      if (first) first.focus();
    }, 30);
    return () => clearTimeout(t);
  }, []);
  return (
    <div className="modal-backdrop" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <TrapFocus className={`modal${size ? ` modal-${size}` : ""}`} role="dialog" aria-modal="true" aria-labelledby="modal-title" lockScroll>
        <div className={`modal-head has-icon icon-${iconName}`}>
          <ModalIcon name={iconName} />
          <div className="modal-head-text">
            <h2 id="modal-title">{title}</h2>
            {subtitle && <p className="muted">{subtitle}</p>}
          </div>
          <button type="button" className="icon-btn modal-x" aria-label="Close" onClick={onClose}>×</button>
        </div>
        <div className="modal-body">{children}</div>
        <div className="modal-foot">
          {/* Back: leaves the popup without saving anything (left side, opposite Cancel / Save) */}
          {onBack && (
            <button type="button" className="btn btn-secondary modal-back" onClick={onBack}>← Back</button>
          )}
          {footer}
        </div>
      </TrapFocus>
    </div>
  );
}