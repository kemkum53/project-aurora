import { Fragment, type ReactNode } from "react";

import { tr } from "@ui/i18n";

/** A translated sentence with elements in its placeholders: rich("{name} wants to pair", { name: <b>Kitchen</b> }). */
export function rich(key: string, nodes: Record<string, ReactNode>, vars: Record<string, unknown> = {}): ReactNode {
  const marks: Record<string, string> = {};
  Object.keys(nodes).forEach((k) => { marks[k] = `\u0001${k}\u0001`; });
  const parts = tr(key, { ...vars, ...marks }).split("\u0001");
  return parts.map((p, i) => <Fragment key={i}>{i % 2 ? nodes[p] : p}</Fragment>);
}
