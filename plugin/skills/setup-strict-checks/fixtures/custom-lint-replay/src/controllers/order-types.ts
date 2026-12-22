import type { Db } from "../db/client";

export function label(_client: Db): string {
  return "order";
}
