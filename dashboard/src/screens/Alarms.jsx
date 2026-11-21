import React from "react";
import { useT } from "../app/i18n.jsx";

export default function Alarms() {
  const t = useT();
  return <div className="page-head"><h1>{t("nav.alarms")}</h1></div>;
}
