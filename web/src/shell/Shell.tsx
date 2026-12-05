import { Link } from "@tanstack/react-router";
import { type ReactNode, useEffect, useRef, useState } from "react";
import { useAuth, type Role } from "@/app/auth";
import { useI18n } from "@/app/i18n";
import { useLive } from "@/app/live";
import { useTheme } from "@/app/theme";
import Icon from "@/components/Icon";
import { Button } from "@/components/ui/button";
import { Segmented, SegmentedItem } from "@/components/ui/toggle";
import { cn } from "@/lib/utils";
import Bands from "./Bands";
import { EstopButton } from "./Estop";

const NAV: [string, string, string, Role?][] = [
  ["/overview", "overview", "nav.overview"], ["/orders", "orders", "nav.orders"], ["/alarms", "alarm", "nav.alarms"],
  ["/robots", "robot", "nav.robots"], ["/inventory", "inventory", "nav.inventory"],
  ["/integration", "integration", "nav.integration", "admin"], ["/analytics", "analytics", "nav.analytics"],
  ["/insights", "insights", "nav.insights"], ["/maintenance", "wrench", "nav.maintenance"],
];

function ConnChip() {
  const { t } = useI18n();
  const { status, state, ageMs, stale } = useLive();
  let dot = "bg-ok";
  let text = t("conn.live");
  if (status !== "bagli") {
    dot = "bg-err";
    text = status === "baglaniyor" ? t("conn.connecting") : t("conn.down");
  } else if (!state) {
    dot = "bg-warn";
    text = t("conn.waiting");
  } else if (stale) {
    dot = "bg-err";
    text = t("conn.down");
  } else if ((ageMs ?? 0) > 1500) {
    dot = "bg-warn";
    text = t("conn.delayed", { s: ((ageMs ?? 0) / 1000).toFixed(1) });
  }
  return (
    <span className="inline-flex items-center gap-2 rounded-full border bg-surface-2 px-2.5 py-1.5 text-[0.85rem]" role="status">
      <span className={cn("size-[9px] rounded-full", dot)} aria-hidden="true" />{text}
    </span>
  );
}

function UserMenu() {
  const { t, lang, setLang } = useI18n();
  const { user, logout } = useAuth();
  const [theme, setTheme] = useTheme();
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const close = (e: MouseEvent) => ref.current && !ref.current.contains(e.target as Node) && setOpen(false);
    document.addEventListener("mousedown", close);
    return () => document.removeEventListener("mousedown", close);
  }, []);
  return (
    <div className="relative" ref={ref}>
      <Button variant="ghost" aria-haspopup="menu" aria-expanded={open} onClick={() => setOpen(!open)}>
        <Icon name="user" /><span className="max-lg:hidden">{user?.user} · {t(`role.${user?.role}`)}</span>
      </Button>
      {open && (
        <div className="absolute right-0 top-[calc(100%+6px)] z-30 flex min-w-[220px] flex-col rounded-md border bg-popover p-1.5 shadow-xl"
             role="menu">
          <div className="flex items-center gap-2 px-2 py-1.5">
            <span className="flex-1 text-muted-foreground">{t("user.theme")}</span>
            <Segmented>
              <SegmentedItem aria-pressed={theme === "dark"} onClick={() => setTheme("dark")}><Icon name="moon" size={16} /> {t("user.dark")}</SegmentedItem>
              <SegmentedItem aria-pressed={theme === "light"} onClick={() => setTheme("light")}><Icon name="sun" size={16} /> {t("user.light")}</SegmentedItem>
            </Segmented>
          </div>
          <div className="flex items-center gap-2 px-2 py-1.5">
            <span className="flex-1 text-muted-foreground">{t("user.language")}</span>
            <Segmented>
              <SegmentedItem aria-pressed={lang === "tr"} onClick={() => setLang("tr")}>TR</SegmentedItem>
              <SegmentedItem aria-pressed={lang === "en"} onClick={() => setLang("en")}>EN</SegmentedItem>
            </Segmented>
          </div>
          <Button variant="ghost" className="justify-start" role="menuitem" onClick={logout}><Icon name="logout" />{t("user.logout")}</Button>
        </div>
      )}
    </div>
  );
}

export default function Shell({ children }: { children?: ReactNode }) {
  const { t } = useI18n();
  const { can } = useAuth();
  const { state, stale } = useLive();
  const openAlarms = (state?.alarms || []).filter((a) => a.resolved == null).length;
  const site = state?.scenario === "port" ? t("app.port") : t("app.factory");
  return (
    <div className="grid h-full grid-cols-[92px_1fr] grid-rows-[auto_auto_1fr] max-lg:grid-cols-1 max-lg:grid-rows-[auto_auto_1fr_auto]">
      <nav className="row-span-3 flex flex-col gap-1 border-r bg-surface px-2 py-2.5 max-lg:order-last max-lg:row-span-1 max-lg:flex-row max-lg:overflow-x-auto max-lg:border-r-0 max-lg:border-t max-lg:p-1"
           aria-label="Ana menü">
        <div className="mb-2 grid h-[52px] place-items-center max-lg:hidden">
          <span className="brand-mark grid size-[34px] place-items-center rounded-[9px] font-extrabold tracking-tighter text-white">MV</span>
        </div>
        {NAV.filter(([, , , role]) => !role || can(role)).map(([path, icon, key]) => (
          <Link key={path} to={path}
                className="relative flex min-h-[60px] flex-col items-center gap-[3px] rounded-sm px-1 py-2 text-center text-[0.72rem] text-muted-foreground no-underline hover:bg-surface-2 hover:text-foreground max-lg:min-w-[72px] max-lg:flex-1"
                activeProps={{ className: "bg-surface-3 !text-foreground before:absolute before:-left-2 before:inset-y-3 before:w-[3px] before:rounded before:bg-primary", "aria-current": "page" }}
                activeOptions={{ exact: false }}>
            <Icon name={icon} size={22} />
            {t(key)}
            {path === "/alarms" && openAlarms > 0 && (
              <span className="absolute right-3 top-1 h-[18px] min-w-[18px] rounded-full bg-err px-[5px] text-[0.7rem] font-bold leading-[18px] text-white"
                    aria-label={`${openAlarms}`}>{openAlarms}</span>
            )}
          </Link>
        ))}
      </nav>
      <header className="flex min-h-16 flex-wrap items-center gap-3.5 border-b bg-surface px-[18px] py-2.5">
        <div className="flex flex-col leading-tight">
          <h1>{t("app.title")}</h1>
          <small className="text-[0.78rem] text-muted-foreground">{site}{state?.profile ? ` · ${state.profile}` : ""}</small>
        </div>
        <ConnChip />
        {state?.mode && (
          <span className="rounded-full border px-2.5 py-1 text-[0.82rem] text-muted-foreground max-lg:hidden">
            {t("mode.label")}: <b className="text-foreground">{t(`mode.${state.mode}`)}</b>
          </span>
        )}
        <span className="flex-1" />
        <UserMenu />
        <EstopButton />
      </header>
      <Bands />
      <main className="relative min-h-0 overflow-auto" id="main">
        {stale && <div className="stale-veil pointer-events-none absolute inset-0 z-[5] bg-[color-mix(in_srgb,var(--bg)_45%,transparent)] backdrop-grayscale-[0.8]" aria-hidden="true" />}
        <div className="mx-auto flex max-w-[1800px] flex-col gap-4 p-[18px] max-sm:p-3">{children}</div>
      </main>
    </div>
  );
}
