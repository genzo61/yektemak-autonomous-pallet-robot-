import React from "react";
import { useT } from "../app/i18n.jsx";

export default function Integration() {
  const t = useT();
  return <div className="page-head"><h1>{t("nav.integration")}</h1></div>;
}
