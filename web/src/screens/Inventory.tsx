import { useQuery } from "@tanstack/react-query";
import { useMemo, useState } from "react";
import { getListPalletsQueryKey, getListStationsQueryKey, listPallets, listStations } from "@/api/generated/movera";
import type { LocationRef } from "@/api/generated/model";
import { fmtDateTime, useI18n } from "@/app/i18n";
import Icon from "@/components/Icon";
import { Grow, PageHead } from "@/components/Page";
import { robotLabel } from "@/components/Status";
import { Badge, badgeVariants } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle, Empty } from "@/components/ui/card";
import { Input } from "@/components/ui/form";
import { Table, Td, Th } from "@/components/ui/table";

type Cell = string | number | null | undefined;

export function toCsv(rows: Cell[][]) {
  const esc = (v: Cell) => {
    const s = v == null ? "" : String(v);
    return /[",;\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
  };
  return rows.map((r) => r.map(esc).join(";")).join("\n");
}

function download(name: string, rows: Cell[][]) {
  const blob = new Blob(["﻿" + toCsv(rows)], { type: "text/csv;charset=utf-8" });
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
}

export default function Inventory() {
  const { t, lang } = useI18n();
  const [q, setQ] = useState("");
  const stationsQ = useQuery({ queryKey: getListStationsQueryKey(), queryFn: ({ signal }) => listStations({ signal }),
                               refetchInterval: 5000 });
  const palletsQ = useQuery({ queryKey: getListPalletsQueryKey(), queryFn: ({ signal }) => listPallets(undefined, { signal }),
                              refetchInterval: 5000 });
  const stations = useMemo(() => stationsQ.data?.items || [], [stationsQ.data]);
  const pallets = useMemo(() => palletsQ.data?.items || [], [palletsQ.data]);
  const where = (l: LocationRef) => (l.kind === "robot" ? t("loc.robot", { robot: robotLabel(l.robot) }) : l.kind === "unknown"
    ? t("loc.unknown") : l.station);
  const needle = q.trim().toLowerCase();
  const ps = useMemo(() => {
    const match = (...vals: Cell[]) => !needle || vals.some((v) => v && String(v).toLowerCase().includes(needle));
    return pallets.filter((p) => match(p.id, p.sku, p.lot, p.location.station, p.location.erp_location, p.location.robot));
  }, [pallets, needle]);
  const ss = useMemo(() => {
    const match = (...vals: Cell[]) => !needle || vals.some((v) => v && String(v).toLowerCase().includes(needle));
    return stations.filter((s) => match(s.name, s.erp_location, s.pallet));
  }, [stations, needle]);
  const onRobots = pallets.filter((p) => p.location.kind === "robot" || p.location.kind === "unknown");
  return (
    <>
      <PageHead>
        <h1>{t("inv.title")}</h1>
        <Grow />
        <Input type="search" placeholder={t("inv.search")} aria-label={t("inv.search")} value={q} onChange={(e) => setQ(e.target.value)} />
      </PageHead>
      <Card>
        <CardHeader><Icon name="robot" /><CardTitle className="flex-1">{t("inv.on_robots")}</CardTitle></CardHeader>
        {onRobots.length ? (
          <CardContent className="flex flex-wrap gap-2">{onRobots.map((p) => (
            <a key={p.id} className={badgeVariants({ tone: "warn" })} href="#/alarms"><Icon name="pallet" size={14} />{p.id} · {where(p.location)}</a>
          ))}</CardContent>
        ) : <Empty>{t("inv.none_on_robots")}</Empty>}
      </Card>
      <Card>
        <CardHeader><CardTitle className="flex-1">{t("inv.pallets")} ({ps.length})</CardTitle>
          <Button size="sm" onClick={() => download("paletler.csv", [
            ["id", "sku", "lot", "weight_kg", "station", "erp_location", "robot", "since"],
            ...ps.map((p) => [p.id, p.sku, p.lot, p.weight_kg, p.location.station, p.location.erp_location, p.location.robot, p.since])])}>
            <Icon name="download" size={16} />{t("common.download_csv")}</Button></CardHeader>
        <Table>
          <thead><tr><Th>{t("inv.pallet")}</Th><Th>{t("inv.sku")}</Th><Th>{t("inv.lot")}</Th><Th>{t("inv.weight")}</Th>
            <Th>{t("inv.location")}</Th><Th>{t("inv.erp")}</Th><Th>{t("inv.moved")}</Th></tr></thead>
          <tbody>{ps.map((p) => (
            <tr key={p.id}><Td className="font-mono">{p.id}</Td><Td>{p.sku || "—"}</Td><Td>{p.lot || "—"}</Td>
              <Td className="num">{p.weight_kg ?? "—"}</Td>
              <Td>{p.location.kind === "station" ? where(p.location)
                : <Badge tone="warn"><Icon name="warn" size={14} />{where(p.location)}</Badge>}</Td>
              <Td>{p.location.erp_location || "—"}</Td><Td>{fmtDateTime(p.since, lang)}</Td></tr>
          ))}</tbody>
        </Table>
      </Card>
      <Card>
        <CardHeader><CardTitle className="flex-1">{t("inv.stations")} ({ss.length})</CardTitle>
          <Button size="sm" onClick={() => download("istasyonlar.csv", [
            ["station", "erp_location", "type", "pallet", "reserved_by"],
            ...ss.map((s) => [s.name, s.erp_location, s.type, s.pallet, s.reserved_by])])}>
            <Icon name="download" size={16} />{t("common.download_csv")}</Button></CardHeader>
        <Table>
          <thead><tr><Th>{t("inv.station")}</Th><Th>{t("inv.erp")}</Th><Th>{t("inv.zone")}</Th>
            <Th>{t("inv.pallet")}</Th><Th>{t("inv.reserved")}</Th></tr></thead>
          <tbody>{ss.map((s) => (
            <tr key={s.name}><Td className="font-mono">{s.name}</Td><Td>{s.erp_location || "—"}</Td><Td>{t(`zone.${s.type}`)}</Td>
              <Td>{s.pallet || "—"}</Td><Td>{s.reserved_by ? <a href={`#/orders/${s.reserved_by}`}>{s.reserved_by}</a> : "—"}</Td></tr>
          ))}</tbody>
        </Table>
      </Card>
    </>
  );
}
