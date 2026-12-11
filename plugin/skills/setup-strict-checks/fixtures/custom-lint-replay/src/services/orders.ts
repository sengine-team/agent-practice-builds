import { db } from "../db/client";

export function placeOrder(): string[] {
  return db.query("orders");
}
