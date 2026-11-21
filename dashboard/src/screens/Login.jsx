import React, { useState } from "react";
import { useAuth } from "../app/auth.jsx";
import { useI18n } from "../app/i18n.jsx";

export default function Login() {
  const { t, lang, setLang } = useI18n();
  const { login } = useAuth();
  const [form, setForm] = useState({ username: "", password: "" });
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState(false);
  const submit = async (e) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await login(form.username.trim(), form.password);
    } catch (err) {
      setError(err.status === 429 ? "login.locked" : err.status === 401 ? "login.failed" : "login.unavailable");
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="login">
      <form className="card" onSubmit={submit} aria-labelledby="login-title">
        <div className="brand"><span>YK</span><div><h1 id="login-title">{t("app.title")}</h1>
          <div className="muted">{t("login.title")}</div></div></div>
        <label className="field">{t("login.user")}
          <input autoComplete="username" required autoFocus value={form.username}
                 onChange={(e) => setForm({ ...form, username: e.target.value })} />
        </label>
        <label className="field">{t("login.password")}
          <input type="password" autoComplete="current-password" required value={form.password}
                 onChange={(e) => setForm({ ...form, password: e.target.value })} />
        </label>
        {error && <div className="badge b-err" role="alert" style={{ alignSelf: "flex-start" }}>{t(error)}</div>}
        <button className="btn btn-primary" disabled={busy}>{t("login.submit")}</button>
        <div className="row" style={{ justifyContent: "space-between" }}>
          <small className="faint">{t("login.hint")}</small>
          <div className="seg">
            <button type="button" aria-pressed={lang === "tr"} onClick={() => setLang("tr")}>TR</button>
            <button type="button" aria-pressed={lang === "en"} onClick={() => setLang("en")}>EN</button>
          </div>
        </div>
      </form>
    </div>
  );
}
