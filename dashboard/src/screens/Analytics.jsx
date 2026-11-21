import React, { useCallback, useEffect, useState } from "react";
import { api } from "../app/api.js";
import { useI18n } from "../app/i18n.jsx";
import { Bars, DataTable, HBars } from "../charts/Bars.jsx";
import { robotLabel } from "../components/Status.jsx";

const WINDOWS = [6, 24, 72, 168];

export function series(data, t, lang) {
  const hourFmt = (iso) => new Date(iso).toLocaleTimeString(lang === "en" ? "en-GB" : "tr-TR", { hour: "2-digit" });
  return {
    throughput: (data?.throughput || []).map((h) => ({ label: hourFmt(h.hour), value: h.done })),
    utilization: (data?.robots || []).map((r) => ({ label: robotLabel(r.name), value: r.utilization,
                                                    text: `%${Math.round(r.utilization * 100)}` })),
    failures: Object.entries(data?.failure_codes || {}).map(([k, v]) => ({ label: t(`fail.${k}`), value: v })),
  };
}


export default function Analytics() {
  const { t, lang } = useI18n();
  const [hours, setHours] = useState(24);
  const [data, setData] = useState(null);
  const load = useCallback(() => api.get(`/analytics?hours=${hours}`).then(setData).catch(() => {}), [hours]);
  useEffect(() => { load(); const iv = setInterval(load, 30000); return () => clearInterval(iv); }, [load]);
  const s = series(data, t, lang);
  const secs = (v) => (v == null ? "—" : v < 120 ? t("an.sec", { n: Math.round(v) }) : t("an.min", { n: (v / 60).toLocaleString(lang === "en" ? "en-GB" : "tr-TR", { maximumFractionDigits: 1 }) }));
  const tbl = (title) => ({ title: `${t("an.table")} · ${title}`, a: t("an.hour"), b: t("an.count") });
  return (
    <>
      <div className="page-head">
        <h1>{t("an.title")}</h1>
        <span className="grow" />
        <span className="muted">{t("an.window")}</span>
        <div className="seg" role="group" aria-label={t("an.window")}>
          {WINDOWS.map((h) => <button key={h} aria-pressed={hours === h} onClick={() => setHours(h)}>{t("an.h", { n: h })}</button>)}
        </div>
      </div>
      {!data ? <div className="empty">{t("common.loading")}</div> : (
        <>
          <section className="kpis">
            <div className="kpi"><div><b className="num">{data.done}</b><span>{t("an.done")}</span></div></div>
            <div className={`kpi${data.failed ? " alert" : ""}`}><div><b className="num">{data.failed}</b><span>{t("an.failed")}</span></div></div>
            <div className="kpi"><div><b className="num">{data.cancelled}</b><span>{t("an.cancelled")}</span></div></div>
            <div className="kpi"><div><b className="num">{secs(data.duration_s.mean)}</b>
              <span>{t("an.mean")} · {t("an.p50")} {secs(data.duration_s.p50)} · {t("an.p90")} {secs(data.duration_s.p90)}</span></div></div>
          </section>
          <section className="card">
            <div className="card-h"><h2>{t("an.throughput")}</h2></div>
            <div className="card-b"><Bars data={s.throughput} title={t("an.throughput")} labelEvery={Math.ceil(s.throughput.length / 12)} /></div>
            <DataTable rows={s.throughput} headers={tbl(t("an.throughput"))} />
          </section>
          <div className="split" style={{ gridTemplateColumns: "1fr 1fr" }}>
            <section className="card">
              <div className="card-h"><h2>{t("an.utilization")}</h2></div>
              <div className="card-b"><HBars data={s.utilization} max={1} title={t("an.utilization")}
                                            format={(v) => `%${Math.round(v * 100)}`} /></div>
              <DataTable rows={s.utilization} headers={{ ...tbl(t("an.utilization")), a: t("orders.robot"), b: "%" }} />
            </section>
            <section className="card">
              <div className="card-h"><h2>{t("an.failures")}</h2></div>
              {s.failures.length ? (
                <>
                  <div className="card-b"><HBars data={s.failures} err title={t("an.failures")} /></div>
                  <DataTable rows={s.failures} headers={{ ...tbl(t("an.failures")), a: t("orders.failure") }} />
                </>
              ) : <div className="empty">{t("an.no_failures")}</div>}
            </section>
          </div>
        </>
      )}
    </>
  );
}
