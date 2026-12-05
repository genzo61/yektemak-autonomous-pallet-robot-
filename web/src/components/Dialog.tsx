import type { ReactNode } from "react";
import { useT } from "@/app/i18n";
import { Button } from "./ui/button";
import { Dialog, DialogActions, DialogContent, DialogTitle, SheetContent } from "./ui/dialog";

// Odak tuzagi + Esc ile kapanan modal (Radix). Varsayilan odak [data-autofocus] ("Vazgec").
export function Modal({ title, children, onClose, danger, wide }: { title: string; children: ReactNode;
  onClose: () => void; danger?: boolean; wide?: boolean }) {
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent danger={danger} className={wide ? "w-[min(680px,calc(100%-2rem))]" : undefined}>
        <DialogTitle>{title}</DialogTitle>
        {children}
      </DialogContent>
    </Dialog>
  );
}

export { DialogActions };

export function ConfirmDialog({ title, body, confirmLabel, onConfirm, onCancel, danger, busy, children }: {
  title: string; body?: ReactNode; confirmLabel?: string; onConfirm: () => void; onCancel: () => void;
  danger?: boolean; busy?: boolean; children?: ReactNode }) {
  const t = useT();
  return (
    <Modal title={title} onClose={onCancel} danger={danger}>
      {body && <p className="m-0 text-muted-foreground">{body}</p>}
      {children}
      <DialogActions>
        <Button data-autofocus onClick={onCancel}>{t("common.cancel")}</Button>
        <Button variant={danger ? "destructive" : "primary"} disabled={busy} onClick={onConfirm}>
          {confirmLabel || t("common.confirm")}
        </Button>
      </DialogActions>
    </Modal>
  );
}

export function Drawer({ title, onClose, children, actions }: { title: string; onClose: () => void;
  children: ReactNode; actions?: ReactNode }) {
  const t = useT();
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <SheetContent title={title} actions={actions} closeLabel={t("common.close")}>{children}</SheetContent>
    </Dialog>
  );
}
