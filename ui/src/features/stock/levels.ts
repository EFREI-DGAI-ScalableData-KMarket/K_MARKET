export const LOW_STOCK_THRESHOLD = 10;

export type StockLevel = 'none' | 'out' | 'low' | 'ok';

export function stockLevel(quantity: number | null): StockLevel {
  if (quantity === null) return 'none';
  if (quantity === 0) return 'out';
  if (quantity <= LOW_STOCK_THRESHOLD) return 'low';
  return 'ok';
}
