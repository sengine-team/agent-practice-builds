import { placeOrder } from "../services/orders";

export function submit(): string[] {
  return placeOrder();
}
