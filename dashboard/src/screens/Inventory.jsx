import React from "react";
import { useT } from "../app/i18n.jsx";

export default function Inventory() {
  const t = useT();
  return <div className="page-head"><h1>{t("nav.inventory")}</h1></div>;
}
