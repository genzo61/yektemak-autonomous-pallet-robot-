import React, { useEffect, useRef } from "react";
import { useT } from "../app/i18n.jsx";

// Odak tuzagi + Esc ile kapanan modal. Varsayilan odak "Vazgec" (yanlislikla onaylamaya karsi).
export function Modal({ title, children, onClose, danger, labelledBy = "dlg-title", wide }) {
  const ref = useRef(null);
  const prev = useRef(null);
  useEffect(() => {
    prev.current = document.activeElement;
    const el = ref.current;
    const first = el.querySelector("[data-autofocus]") || el.querySelector("button, input, select, textarea");
    first && first.focus();
    const onKey = (e) => {
      if (e.key === "Escape") { e.stopPropagation(); onClose(); }
      if (e.key !== "Tab") return;
      const items = [...el.querySelectorAll("button:not(:disabled), input, select, textarea, a[href]")];
      if (!items.length) return;
      const [a, b] = [items[0], items[items.length - 1]];
      if (e.shiftKey && document.activeElement === a) { e.preventDefault(); b.focus(); }
      if (!e.shiftKey && document.activeElement === b) { e.preventDefault(); a.focus(); }
    };
    el.addEventListener("keydown", onKey);
    return () => { el.removeEventListener("keydown", onKey); prev.current && prev.current.focus && prev.current.focus(); };
  }, [onClose]);
  return (
    <div className="backdrop center" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div ref={ref} className={`dialog${danger ? " danger" : ""}`} role="dialog" aria-modal="true"
           aria-labelledby={labelledBy} style={wide ? { width: "min(680px, 100%)" } : undefined}>
        <h2 id={labelledBy}>{title}</h2>
        {children}
      </div>
    </div>
  );
}

export function ConfirmDialog({ title, body, confirmLabel, onConfirm, onCancel, danger, busy, children }) {
  const t = useT();
  return (
    <Modal title={title} onClose={onCancel} danger={danger}>
      {body && <p className="muted" style={{ margin: 0 }}>{body}</p>}
      {children}
      <div className="actions">
        <button className="btn" data-autofocus onClick={onCancel}>{t("common.cancel")}</button>
        <button className={`btn ${danger ? "btn-danger" : "btn-primary"}`} disabled={busy} onClick={onConfirm}>
          {confirmLabel || t("common.confirm")}
        </button>
      </div>
    </Modal>
  );
}

export function Drawer({ title, onClose, children, actions }) {
  const ref = useRef(null);
  useEffect(() => {
    const onKey = (e) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    ref.current && ref.current.focus();
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);
  const t = useT();
  return (
    <div className="backdrop" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <aside className="drawer" role="dialog" aria-modal="true" aria-label={title} ref={ref} tabIndex={-1}>
        <div className="drawer-h">
          <h2 className="grow">{title}</h2>
          {actions}
          <button className="btn btn-ghost icon-btn" onClick={onClose} aria-label={t("common.close")}>✕</button>
        </div>
        <div className="drawer-b">{children}</div>
      </aside>
    </div>
  );
}
