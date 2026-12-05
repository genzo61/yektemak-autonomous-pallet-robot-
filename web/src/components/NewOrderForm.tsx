import { type FormEvent, useEffect, useState } from "react";
import { ApiError } from "@/api/fetcher";
import { createOperatorOrder } from "@/api/generated/movera";
import type { Order, OperatorOrderCreate } from "@/api/generated/model";
import { useI18n } from "@/app/i18n";
import { useLive } from "@/app/live";
import { robotLabel } from "./Status";
import { Badge } from "./ui/badge";
import { Button } from "./ui/button";
import { Field, FieldError, Input, NativeSelect } from "./ui/form";
import { useAction } from "./useAction";

type Form = { pick: string; drop: string; robot: string; priority: number | string; deadline: string; weight: string };

// Elle siparis (operator+). Govde uretilen Zod semasiyla (OpenAPI) dogrulanir; kodlu API reddi ilgili alanin
// altinda gosterilir.
export default function NewOrderForm({ initial = {}, onCreated, onCancel }: {
  initial?: Partial<Form>; onCreated?: (o: Order) => void; onCancel?: () => void }) {
  const { t } = useI18n();
  const { state, stale } = useLive();
  const { run, busy, errorText } = useAction();
  const defined = Object.fromEntries(Object.entries(initial).filter(([, v]) => v !== undefined)) as Partial<Form>;
  const [f, setF] = useState<Form>({ pick: "", drop: "", robot: "", priority: 5, deadline: "", weight: "", ...defined });
  const [err, setErr] = useState<{ field: string | null; text: string } | null>(null);
  useEffect(() => {
    setF((x) => ({ ...x, ...defined }));
  }, [initial.pick, initial.drop]); // eslint-disable-line react-hooks/exhaustive-deps
  const stations = (state?.stations || []).filter((s) => s.type !== "charge");
  const tag = (s: { reserved_by?: string | null; pallet?: string | null }) =>
    s.reserved_by ? t("new.reserved") : s.pallet ? t("new.full") : t("new.free");
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setErr(null);
    const body: OperatorOrderCreate = { pick: f.pick, drop: f.drop, priority: Number(f.priority) };
    if (f.robot) body.robot = f.robot;
    if (f.deadline) body.deadline = new Date(f.deadline).toISOString();
    if (f.weight) body.pallet = { weight_kg: Number(f.weight) };
    // Uretilen Zod semalari (tam zod) ilk gonderimde ayri parca olarak yuklenir
    const { CreateOperatorOrderBody } = await import("@/api/generated/movera.zod");
    const check = CreateOperatorOrderBody.safeParse(body);
    if (!check.success) {
      const issue = check.error.issues[0];
      setErr({ field: issue.path.join(".") || null, text: t("err.INVALID_FIELD") });
      return;
    }
    try {
      const o = await run(() => createOperatorOrder(body), (o) => t("new.created", { id: o.id }));
      onCreated?.(o);
    } catch (ex) {
      setErr({ field: ex instanceof ApiError ? ex.field || null : null, text: errorText(ex) });
    }
  };
  const fieldErr = (name: string) =>
    err && (err.field === name || (name === "pallet.weight_kg" && err.field?.startsWith("pallet")))
      ? <FieldError>{err.text}</FieldError> : null;
  return (
    <form className="flex flex-col gap-2.5" onSubmit={submit} aria-label={t("new.title")}>
      <p className="m-0 text-muted-foreground">{t("new.hint")}</p>
      <div className="grid grid-cols-2 gap-3 max-lg:grid-cols-1">
        <Field>{t("new.pick")}
          <NativeSelect required value={f.pick} onChange={(e) => setF({ ...f, pick: e.target.value })}>
            <option value="">{t("new.choose")}</option>
            {stations.map((s) => <option key={s.name} value={s.name} disabled={!s.pallet || !!s.reserved_by}>{s.name} · {tag(s)}</option>)}
          </NativeSelect>
          {fieldErr("pick")}
        </Field>
        <Field>{t("new.drop")}
          <NativeSelect required value={f.drop} onChange={(e) => setF({ ...f, drop: e.target.value })}>
            <option value="">{t("new.choose")}</option>
            {stations.map((s) => <option key={s.name} value={s.name} disabled={!!s.pallet || !!s.reserved_by}>{s.name} · {tag(s)}</option>)}
          </NativeSelect>
          {fieldErr("drop")}
        </Field>
        <Field>{t("new.robot")}
          <NativeSelect value={f.robot} onChange={(e) => setF({ ...f, robot: e.target.value })}>
            <option value="">{t("new.robot_auto")}</option>
            {(state?.robots || []).map((r) => <option key={r.name} value={r.name}>{robotLabel(r.name)}</option>)}
          </NativeSelect>
          {fieldErr("robot")}
        </Field>
        <Field>{t("new.priority")}
          <Input type="number" min={0} max={9} value={f.priority} onChange={(e) => setF({ ...f, priority: e.target.value })} />
          {fieldErr("priority")}
        </Field>
        <Field>{t("new.deadline")}
          <Input type="datetime-local" value={f.deadline} onChange={(e) => setF({ ...f, deadline: e.target.value })} />
          {fieldErr("deadline")}
        </Field>
        <Field>{t("new.weight")}
          <Input type="number" min={0} step="1" value={f.weight} onChange={(e) => setF({ ...f, weight: e.target.value })} />
          {fieldErr("pallet.weight_kg")}
        </Field>
      </div>
      {err && !err.field && <Badge tone="err" role="alert" className="self-start">{err.text}</Badge>}
      <div className="flex flex-wrap items-center justify-end gap-2">
        {onCancel && <Button type="button" onClick={onCancel}>{t("common.cancel")}</Button>}
        <Button variant="primary" disabled={busy || stale || !f.pick || !f.drop}>{t("new.submit")}</Button>
      </div>
    </form>
  );
}
