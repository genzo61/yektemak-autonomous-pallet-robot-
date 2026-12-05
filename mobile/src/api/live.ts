// Canli WebSocket (/api/v2/ws) zarfi: docs/api/asyncapi.yaml. Mobil sadece ihtiyac duydugu alanlari tipler.
import * as z from "zod/mini";

export interface LiveRobot {
  name: string;
  state: string;
  estop?: boolean;
  battery?: number;
  x?: number;
  y?: number;
  loaded?: boolean;
  pallet?: string | null;
  task_id?: string | null;
  step?: string;
  last_seen?: number;
}

export interface LiveAlarm {
  id: number;
  level: string;
  kind?: string;
  message?: string;
  robot?: string | null;
  created_at?: number;
  resolved?: number | string | null;
}

export interface LiveStation {
  name: string;
  type: string;
  pallet?: string | null;
  reserved_by?: string | null;
}

export interface LiveState {
  t?: number;
  mode?: string;
  robots?: LiveRobot[];
  alarms?: LiveAlarm[];
  stations?: LiveStation[];
  [key: string]: unknown;
}

const Obj = z.record(z.string(), z.unknown());

export const LiveMessageSchema = z.discriminatedUnion("type", [
  z.object({ type: z.literal("hello"), data: z.object({ user: z.string(), role: z.string() }) }),
  z.object({ type: z.literal("fleet.state"), data: Obj }),
  z.object({ type: z.literal("robot.plan"), robot: z.string(), data: z.nullable(Obj) }),
  z.object({ type: z.literal("fleet.metrics"), data: Obj }),
  z.object({ type: z.literal("fleet.perception"), data: Obj }),
  z.object({ type: z.literal("fleet.light_status"), data: Obj }),
  z.object({ type: z.literal("fleet.event"), data: Obj }),
]);
export type LiveMessage = z.infer<typeof LiveMessageSchema>;

export function parseLiveMessage(raw: string): LiveMessage | null {
  let json: unknown;
  try {
    json = JSON.parse(raw);
  } catch {
    return null;
  }
  const r = LiveMessageSchema.safeParse(json);
  return r.success ? r.data : null;
}
