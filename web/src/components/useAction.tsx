import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useCallback } from "react";
import { ApiError } from "@/api/fetcher";
import { useT } from "@/app/i18n";
import { useToast } from "./Toasts";

type OkText<R> = string | ((r: R) => string) | undefined;

// API aksiyonu (TanStack Query mutation): calisirken busy, hata kodunu cevirip bildirim olarak gosterir,
// basarida ilgili sorgulari tazeler.
export function useAction() {
  const t = useT();
  const toast = useToast();
  const qc = useQueryClient();
  const mutation = useMutation<unknown, unknown, () => Promise<unknown>>({ mutationFn: (fn) => fn() });
  const errorText = useCallback(
    (e: unknown) => {
      const err = e instanceof ApiError ? e : new ApiError(0, "INTERNAL", String(e));
      const key = `err.${err.code}`;
      const tr = t(key);
      return tr !== key ? tr : err.message || err.code;
    },
    [t],
  );
  const { mutateAsync } = mutation;
  const run = useCallback(
    async <R,>(fn: () => Promise<R>, okText?: OkText<R>): Promise<R> => {
      try {
        const r = (await mutateAsync(fn)) as R;
        if (okText) toast(typeof okText === "function" ? okText(r) : okText);
        void qc.invalidateQueries();
        return r;
      } catch (e) {
        toast(t("common.error", { msg: errorText(e) }), "err");
        throw e;
      }
    },
    [mutateAsync, qc, t, toast, errorText],
  );
  return { run, busy: mutation.isPending, errorText };
}
