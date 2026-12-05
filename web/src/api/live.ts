// Canli WebSocket (/api/v2/ws) yukleri: docs/api/events.schema.json ve asyncapi.yaml. Zarf Zod (zod/mini, kucuk paket) ile dogrulanir,
// yukler serbest bicimli JSON oldugu icin tipler gevsektir (bilinmeyen alanlar korunur).
import * as z from "zod/mini";

export type LocationRef = {
  kind: "station" | "robot" | "unknown";
  station?: string | null;
  erp_location?: string | null;
  robot?: string | null;
};

export interface Gnss { mode: string; sigma?: number | null; sats?: number; zone?: string | null }
export interface Autopilot { connected?: boolean; armed?: boolean; ekf_ok?: boolean; fence?: boolean; mode?: string;
  pos_err?: number | null }

export interface StateRobot {
  name: string;
  state: string;
  estop?: boolean;
  battery?: number;
  x?: number;
  y?: number;
  yaw?: number;
  loaded?: boolean;
  pallet?: string | null;
  task_id?: string | null;
  tasks_done?: number;
  step?: string;
  home?: string;
  last_seen?: number;
  payload_kg?: number;
  gnss?: Gnss | null;
  autopilot?: Autopilot | null;
}

export interface StateTask {
  id: string;
  kind: string;
  state: string;
  pick?: string;
  drop?: string;
  target?: string;
  robot?: string | null;
  created_at?: number;
  finished_at?: number | null;
}

export interface StateStation {
  name: string;
  type: string;
  x?: number;
  y?: number;
  yaw?: number;
  pallet?: string | null;
  reserved_by?: string | null;
}

export interface StateAlarm {
  id: number;
  kind?: string;
  level: string;
  message?: string;
  robot?: string | null;
  pallet_id?: string | null;
  task_id?: string | null;
  created_at?: number;
  created?: string;
  resolved?: number | string | null;
  resolved_at?: number | null;
  resolution?: string;
  by?: string | null;
}

export interface StatePallet { id: string; location?: string | null }
export interface LogLine { t: number; text: string; level: string; robot?: string | null }
export interface Dims { robot_length: number; robot_width: number; load_length: number; load_width: number }

export interface FleetState {
  t?: number;
  auto?: boolean;
  mode?: string;
  scenario?: string;
  profile?: string;
  map?: string;
  dispatch_enabled?: boolean;
  dispatch_paused_reason?: string | null;
  has_gnss?: boolean;
  base_down?: boolean;
  environment?: { weather?: string; actors?: boolean } | null;
  robots?: StateRobot[];
  tasks?: StateTask[];
  stations?: StateStation[];
  alarms?: StateAlarm[];
  pallets?: StatePallet[];
  events?: LogLine[];
  locks?: Record<string, string>;
  holds?: Record<string, { by?: string }>;
  zones?: Record<string, { label: string; rect: [number, number, number, number] }>;
  dims?: Dims;
  stats?: Record<string, number>;
  [key: string]: unknown;
}

export interface FleetMetrics { completed?: number; mean_mission_s?: number; distance_m?: Record<string, number> }
export interface LightStatus { active?: string[]; charging?: string[]; charge_queue?: string[] }
export interface Detection { id: string; range: number }
export interface FleetPerception { detections?: Record<string, Detection[]> }
export interface Plan { pts: [number, number][]; t: number }

const Obj = z.record(z.string(), z.unknown());

export const LiveMessage = z.discriminatedUnion("type", [
  z.object({ type: z.literal("hello"), data: z.object({ user: z.string(), role: z.string() }) }),
  z.object({ type: z.literal("fleet.state"), data: Obj }),
  z.object({
    type: z.literal("robot.plan"),
    robot: z.string(),
    data: z.nullable(z.object({ pts: z.array(z.tuple([z.number(), z.number()])) })),
  }),
  z.object({ type: z.literal("fleet.metrics"), data: Obj }),
  z.object({ type: z.literal("fleet.perception"), data: Obj }),
  z.object({ type: z.literal("fleet.light_status"), data: Obj }),
  z.object({ type: z.literal("fleet.event"), data: Obj }),
]);
export type LiveMessage = z.infer<typeof LiveMessage>;

export function parseLiveMessage(raw: string): LiveMessage | null {
  let json: unknown;
  try {
    json = JSON.parse(raw);
  } catch {
    return null;
  }
  const r = LiveMessage.safeParse(json);
  return r.success ? r.data : null;
}
