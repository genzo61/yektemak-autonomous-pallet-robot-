import React, { useCallback, useEffect, useMemo, useState } from "react";
import { api } from "../app/api.js";
import { fmtDateTime, useI18n } from "../app/i18n.jsx";
import Icon from "../components/Icon.jsx";
import { robotLabel } from "../components/Status.jsx";

export function toCsv(rows) {
  const esc = (v) => {
    const s = v == null ? "" : String(v);
    return /[",;\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
  };
  return rows.map((r) => r.map(esc).join(";")).join("\n");
}

function download(name, rows) {
  const blob = new Blob(["﻿" + toCsv(rows)], { type: "text/csv;charset=utf-8" });
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
}

export default function Inventory() {
  const { t, lang } = useI18n();
  const [stations, setStations] = useState([]);
  const [pallets, setPallets] = useState([]);
  const [q, setQ] = useState("");
  const load = useCallback(() => {
    api.get("/stations").then((r) => setStations(r.items)).catch(() => {});
    api.get("/pallets").then((r) => setPallets(r.items)).catch(() => {});
  }, []);
  useEffect(() => { load(); const iv = setInterval(load, 5000); return () => clearInterval(iv); }, [load]);
  const where = (l) => (l.kind === "robot" ? t("loc.robot", { robot: robotLabel(l.robot) }) : l.kind === "unknown"
    ? t("loc.unknown") : l.station);
  const needle = q.trim().toLowerCase();
  const match = (...vals) => !needle || vals.some((v) => v && String(v).toLowerCase().includes(needle));
  const ps = useMemo(() => pallets.filter((p) => match(p.id, p.sku, p.lot, p.location.station, p.location.erp_location, p.location.robot)),
    [pallets, needle]);   // eslint-disable-line react-hooks/exhaustive-deps
  const ss = useMemo(() => stations.filter((s) => match(s.name, s.erp_location, s.pallet)), [stations, needle]);   // eslint-disable-line
  const onRobots = pallets.filter((p) => p.location.kind === "robot" || p.location.kind === "unknown");
  return (
    <>
      <div className="page-head">
        <h1>{t("inv.title")}</h1>
        <span className="grow" />
        <input className="input" type="search" placeholder={t("inv.search")} aria-label={t("inv.search")}
               value={q} onChange={(e) => setQ(e.target.value)} />
      </div>
      <section className="card">
        <div className="card-h"><Icon name="robot" /><h2 className="grow">{t("inv.on_robots")}</h2></div>
        {onRobots.length ? (
          <div className="card-b row">{onRobots.map((p) => (
            <a key={p.id} className="badge b-warn" href="#/alarms"><Icon name="pallet" size={14} />{p.id} · {where(p.location)}</a>
          ))}</div>
        ) : <div className="empty">{t("inv.none_on_robots")}</div>}
      </section>
      <section className="card">
        <div className="card-h"><h2 className="grow">{t("inv.pallets")} ({ps.length})</h2>
          <button className="btn btn-sm" onClick={() => download("paletler.csv", [
            ["id", "sku", "lot", "weight_kg", "station", "erp_location", "robot", "since"],
            ...ps.map((p) => [p.id, p.sku, p.lot, p.weight_kg, p.location.station, p.location.erp_location, p.location.robot, p.since])])}>
            <Icon name="download" size={16} />{t("common.download_csv")}</button></div>
        <div className="table-wrap"><table className="tbl">
          <thead><tr><th>{t("inv.pallet")}</th><th>{t("inv.sku")}</th><th>{t("inv.lot")}</th><th>{t("inv.weight")}</th>
            <th>{t("inv.location")}</th><th>{t("inv.erp")}</th><th>{t("inv.moved")}</th></tr></thead>
          <tbody>{ps.map((p) => (
            <tr key={p.id}><td className="mono">{p.id}</td><td>{p.sku || "—"}</td><td>{p.lot || "—"}</td>
              <td className="num">{p.weight_kg ?? "—"}</td>
              <td>{p.location.kind === "station" ? where(p.location)
                : <span className="badge b-warn"><Icon name="warn" size={14} />{where(p.location)}</span>}</td>
              <td>{p.location.erp_location || "—"}</td><td>{fmtDateTime(p.since, lang)}</td></tr>
          ))}</tbody>
        </table></div>
      </section>
      <section className="card">
        <div className="card-h"><h2 className="grow">{t("inv.stations")} ({ss.length})</h2>
          <button className="btn btn-sm" onClick={() => download("istasyonlar.csv", [
            ["station", "erp_location", "type", "pallet", "reserved_by"],
            ...ss.map((s) => [s.name, s.erp_location, s.type, s.pallet, s.reserved_by])])}>
            <Icon name="download" size={16} />{t("common.download_csv")}</button></div>
        <div className="table-wrap"><table className="tbl">
          <thead><tr><th>{t("inv.station")}</th><th>{t("inv.erp")}</th><th>{t("inv.zone")}</th>
            <th>{t("inv.pallet")}</th><th>{t("inv.reserved")}</th></tr></thead>
          <tbody>{ss.map((s) => (
            <tr key={s.name}><td className="mono">{s.name}</td><td>{s.erp_location || "—"}</td><td>{t(`zone.${s.type}`)}</td>
              <td>{s.pallet || "—"}</td><td>{s.reserved_by ? <a href={`#/orders/${s.reserved_by}`}>{s.reserved_by}</a> : "—"}</td></tr>
          ))}</tbody>
        </table></div>
      </section>
    </>
  );
}
