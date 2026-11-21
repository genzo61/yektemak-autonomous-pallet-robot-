import React from "react";
import { useT } from "../app/i18n.jsx";

export default function Overview() {
  const t = useT();
  return <div className="page-head"><h1>{t("nav.overview")}</h1></div>;
}
