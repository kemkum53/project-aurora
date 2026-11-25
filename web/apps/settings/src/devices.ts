import type { Adp, Arms } from "./api";

export type AnyDevice = { id: string; name: string; online: boolean; kind: string; place?: string; sw?: string; seen?: number | null };

/** Every device Aurora knows: ADP devices plus arms still on the old protocol (an ADP device may also stand in the arm list). */
export function allDevices(adp: Adp, arms: Arms): AnyDevice[] {
  const list: AnyDevice[] = (adp.devices || []).filter((d) => !d.revoked).map((d) => ({ id: d.device_id, name: d.name, online: d.online,
    kind: d.kind, place: d.place, sw: (d.sw || "").replace(/^aurora-[a-z]+ /, "v"), seen: d.last_seen_s }));
  const ids = new Set(list.map((d) => d.id));
  return list.concat((arms.arms || []).filter((a) => !ids.has(a.id)).map((a) => ({ id: a.id, name: a.name, online: a.online, kind: a.kind })));
}
