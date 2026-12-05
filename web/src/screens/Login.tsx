import { type FormEvent, useState } from "react";
import { ApiError } from "@/api/fetcher";
import { useAuth } from "@/app/auth";
import { useI18n } from "@/app/i18n";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Field, Input } from "@/components/ui/form";
import { Segmented, SegmentedItem } from "@/components/ui/toggle";

export default function Login() {
  const { t, lang, setLang } = useI18n();
  const { login } = useAuth();
  const [form, setForm] = useState({ username: "", password: "" });
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setError(null);
    const body = { username: form.username.trim(), password: form.password };
    setBusy(true);
    try {
      await login(body.username, body.password);
    } catch (err) {
      const status = err instanceof ApiError ? err.status : 0;
      setError(status === 429 ? "login.locked" : status === 401 ? "login.failed" : "login.unavailable");
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="login-bg grid min-h-full place-items-center p-5">
      <Card className="w-[min(420px,100%)]">
        <form className="flex flex-col gap-3.5 p-[26px]" onSubmit={submit} aria-labelledby="login-title">
          <div className="flex items-center gap-3">
            <span className="brand-mark grid size-[42px] place-items-center rounded-[11px] font-extrabold text-white">MV</span>
            <div><h1 id="login-title">{t("app.title")}</h1><div className="text-muted-foreground">{t("login.title")}</div></div>
          </div>
          <Field>{t("login.user")}
            <Input autoComplete="username" required autoFocus value={form.username}
                   onChange={(e) => setForm({ ...form, username: e.target.value })} />
          </Field>
          <Field>{t("login.password")}
            <Input type="password" autoComplete="current-password" required value={form.password}
                   onChange={(e) => setForm({ ...form, password: e.target.value })} />
          </Field>
          {error && <Badge tone="err" role="alert" className="self-start">{t(error)}</Badge>}
          <Button variant="primary" disabled={busy}>{t("login.submit")}</Button>
          <div className="flex items-center justify-between gap-2">
            <small className="text-faint">{t("login.hint")}</small>
            <Segmented>
              <SegmentedItem aria-pressed={lang === "tr"} onClick={() => setLang("tr")}>TR</SegmentedItem>
              <SegmentedItem aria-pressed={lang === "en"} onClick={() => setLang("en")}>EN</SegmentedItem>
            </Segmented>
          </div>
        </form>
      </Card>
    </div>
  );
}
