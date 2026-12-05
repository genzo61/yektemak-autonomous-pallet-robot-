// TanStack Router (hash gecmisi: panel statik sunulur, eski #/orders/T12 baglantilari calismaya devam eder).
import {
  createHashHistory, createRootRoute, createRoute, createRouter, lazyRouteComponent, Outlet, redirect,
  type RouterHistory,
} from "@tanstack/react-router";
import Shell from "@/shell/Shell";
import Overview from "@/screens/Overview";

export const ROUTES = ["/overview", "/orders", "/alarms", "/robots", "/inventory", "/integration", "/analytics", "/insights", "/maintenance"] as const;

const rootRoute = createRootRoute({
  component: () => (
    <Shell>
      <Outlet />
    </Shell>
  ),
});

const indexRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/",
  beforeLoad: () => {
    throw redirect({ to: "/overview" });
  },
});
// Bilinmeyen yollar genel bakisa yonlenir
const fallbackRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "$",
  beforeLoad: () => {
    throw redirect({ to: "/overview" });
  },
});
const overviewRoute = createRoute({ getParentRoute: () => rootRoute, path: "/overview", component: Overview });
// Sik kullanilmayan ekranlar ayri parca olarak yuklenir (ilk acilis hizli)
const ordersRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/orders",
  component: lazyRouteComponent(() => import("@/screens/Orders")),
});
const orderRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/orders/$id",
  component: lazyRouteComponent(() => import("@/screens/Orders"), "OrdersWithDetail"),
});
const lazyScreen = (path: (typeof ROUTES)[number], load: () => Promise<{ default: () => React.ReactNode }>) =>
  createRoute({ getParentRoute: () => rootRoute, path, component: lazyRouteComponent(load) });

export const routeTree = rootRoute.addChildren([
  indexRoute,
  overviewRoute,
  ordersRoute,
  orderRoute,
  lazyScreen("/alarms", () => import("@/screens/Alarms")),
  lazyScreen("/robots", () => import("@/screens/Robots")),
  lazyScreen("/inventory", () => import("@/screens/Inventory")),
  lazyScreen("/integration", () => import("@/screens/Integration")),
  lazyScreen("/analytics", () => import("@/screens/Analytics")),
  lazyScreen("/insights", () => import("@/screens/Insights")),
  lazyScreen("/maintenance", () => import("@/screens/Maintenance")),
  fallbackRoute,
]);

export function makeRouter(history: RouterHistory = createHashHistory()) {
  return createRouter({ routeTree, history, defaultPreload: "intent" });
}

declare module "@tanstack/react-router" {
  interface Register {
    router: ReturnType<typeof makeRouter>;
  }
}
