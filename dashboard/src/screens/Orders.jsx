import React from "react";
import { useT } from "../app/i18n.jsx";

export default function Orders() {
  const t = useT();
  return <div className="page-head"><h1>{t("nav.orders")}</h1></div>;
}
