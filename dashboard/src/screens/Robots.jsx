import React from "react";
import { useT } from "../app/i18n.jsx";

export default function Robots() {
  const t = useT();
  return <div className="page-head"><h1>{t("nav.robots")}</h1></div>;
}
