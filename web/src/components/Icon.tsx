import {
  ArrowLeftRight, Bot, ChartColumn, Check, Circle, CircleAlert, Clock, Cpu, Download, Info, Layers, LayoutGrid, List,
  LogOut, type LucideIcon, Maximize, Minus, Moon, OctagonX, Package, Pause, Play, Plus, RefreshCw, Route, Satellite,
  Sun, TriangleAlert, User, X, Zap, Globe, Sparkles, Wrench,
} from "lucide-react";

// Uygulama ikon adlari -> lucide (shadcn/ui ikon seti)
const ICONS: Record<string, LucideIcon> = {
  overview: LayoutGrid, orders: List, alarm: TriangleAlert, robot: Bot, inventory: Package, integration: ArrowLeftRight,
  analytics: ChartColumn, stop: OctagonX, play: Play, pause: Pause, bolt: Zap, dot: Circle, x: X, check: Check,
  info: Info, warn: TriangleAlert, err: CircleAlert, plus: Plus, minus: Minus, fit: Maximize, user: User, sun: Sun,
  moon: Moon, globe: Globe, logout: LogOut, pallet: Layers, clock: Clock, refresh: RefreshCw, download: Download,
  satellite: Satellite, chip: Cpu, route: Route, insights: Sparkles, wrench: Wrench, list: List,
};

export type IconName = keyof typeof ICONS;

export default function Icon({ name, size = 20, title, className }: { name: string; size?: number; title?: string;
  className?: string }) {
  const C = ICONS[name] || Circle;
  return (
    <C size={size} className={className} aria-hidden={title ? undefined : true} role={title ? "img" : undefined}
       aria-label={title} />
  );
}
