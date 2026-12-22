import { db } from "../db/client";

export function seed(): string[] {
  return db.query("orders");
}
