import React from "react";
import { useT } from "../app/i18n.jsx";

export default function Analytics() {
  const t = useT();
  return <div className="page-head"><h1>{t("nav.analytics")}</h1></div>;
}
