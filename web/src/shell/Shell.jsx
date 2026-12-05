import React, { useEffect, useRef, useState } from "react";
import { useAuth } from "../app/auth.jsx";
import { useI18n } from "../app/i18n.jsx";
import { useLive } from "../app/live.js";
import { useTheme } from "../app/theme.js";
import Icon from "../components/Icon.jsx";
import Bands from "./Bands.jsx";
import { EstopButton } from "./Estop.jsx";

const NAV = [
  ["/overview", "overview", "nav.overview"], ["/orders", "orders", "nav.orders"], ["/alarms", "alarm", "nav.alarms"],
  ["/robots", "robot", "nav.robots"], ["/inventory", "inventory", "nav.inventory"],
  ["/integration", "integration", "nav.integration", "admin"], ["/analytics", "analytics", "nav.analytics"],
];

function ConnChip() {
  const { t } = useI18n();
  const { status, state, ageMs, stale } = useLive();
  let cls = "", text = t("conn.live");
  if (status !== "bagli") { cls = "down"; text = status === "baglaniyor" ? t("conn.connecting") : t("conn.down"); }
  else if (!state) { cls = "stale"; text = t("conn.waiting"); }
  else if (stale) { cls = "down"; text = t("conn.down"); }
  else if (ageMs > 1500) { cls = "stale"; text = t("conn.delayed", { s: (ageMs / 1000).toFixed(1) }); }
  return <span className={`conn ${cls}`} role="status"><span className="dot" aria-hidden="true" />{text}</span>;
}

function UserMenu() {
  const { t, lang, setLang } = useI18n();
  const { user, logout } = useAuth();
  const [theme, setTheme] = useTheme();
  const [open, setOpen] = useState(false);
  const ref = useRef(null);
  useEffect(() => {
    const close = (e) => ref.current && !ref.current.contains(e.target) && setOpen(false);
    document.addEventListener("mousedown", close);
    return () => document.removeEventListener("mousedown", close);
  }, []);
  return (
    <div className="user-menu" ref={ref}>
      <button className="btn btn-ghost" aria-haspopup="menu" aria-expanded={open} onClick={() => setOpen(!open)}>
        <Icon name="user" /><span className="hide-sm">{user?.user} · {t(`role.${user?.role}`)}</span>
      </button>
      {open && (
        <div className="menu" role="menu">
          <div className="row" style={{ padding: "6px 8px" }}>
            <span className="muted" style={{ flex: 1 }}>{t("user.theme")}</span>
            <div className="seg">
              <button aria-pressed={theme === "dark"} onClick={() => setTheme("dark")}><Icon name="moon" size={16} /> {t("user.dark")}</button>
              <button aria-pressed={theme === "light"} onClick={() => setTheme("light")}><Icon name="sun" size={16} /> {t("user.light")}</button>
            </div>
          </div>
          <div className="row" style={{ padding: "6px 8px" }}>
            <span className="muted" style={{ flex: 1 }}>{t("user.language")}</span>
            <div className="seg">
              <button aria-pressed={lang === "tr"} onClick={() => setLang("tr")}>TR</button>
              <button aria-pressed={lang === "en"} onClick={() => setLang("en")}>EN</button>
            </div>
          </div>
          <button className="btn btn-ghost" role="menuitem" onClick={logout}><Icon name="logout" />{t("user.logout")}</button>
        </div>
      )}
    </div>
  );
}

export default function Shell({ route, children }) {
  const { t } = useI18n();
  const { can } = useAuth();
  const { state, stale } = useLive();
  const openAlarms = (state?.alarms || []).filter((a) => a.resolved == null).length;
  const site = state?.scenario === "port" ? t("app.port") : t("app.factory");
  return (
    <div className="shell">
      <nav className="nav" aria-label="Ana menü">
        <div className="logo"><span>MV</span></div>
        {NAV.filter(([, , , role]) => !role || can(role)).map(([path, icon, key]) => (
          <a key={path} href={`#${path}`} className={route.path === path ? "active" : ""}
             aria-current={route.path === path ? "page" : undefined}>
            <Icon name={icon} size={22} />
            {t(key)}
            {path === "/alarms" && openAlarms > 0 && <span className="count" aria-label={`${openAlarms}`}>{openAlarms}</span>}
          </a>
        ))}
        <div className="spacer" />
      </nav>
      <header className="topbar">
        <div className="site">
          <h1>{t("app.title")}</h1>
          <small>{site}{state?.profile ? ` · ${state.profile}` : ""}</small>
        </div>
        <ConnChip />
        {state?.mode && <span className="chip-mode hide-sm">{t("mode.label")}: <b>{t(`mode.${state.mode}`)}</b></span>}
        <span className="grow" />
        <UserMenu />
        <EstopButton />
      </header>
      <Bands />
      <main className="main" id="main">
        {stale && <div className="stale-veil" aria-hidden="true" />}
        <div className="content">{children}</div>
      </main>
    </div>
  );
}
