const FINANCIAL_FIELD_NAMES = new Set([
  "amount", "price", "cost", "charge", "charges", "invoice", "invoices",
  "revenue", "profit", "margin", "currency", "budget", "payment", "payments",
  "subtotal", "total_due", "unit_price", "unit_cost", "billing", "billing_total",
  "financial", "financials", "pricing",
]);
function isFinancialField(key: string): boolean {
  const normalized = key.replace(/([a-z0-9])([A-Z])/g, "$1_$2").toLowerCase();
  return FINANCIAL_FIELD_NAMES.has(normalized) ||
    /(^|_)(amount|price|cost|charge|invoice|revenue|profit|margin|currency|budget|payment|subtotal|billing|financial|pricing)(_|$)/.test(normalized);
}
/** Remove known monetary fields recursively before customer data leaves the server proxy. */
export function removeFinancialFields(value: unknown): unknown {
  if (Array.isArray(value)) return value.map(removeFinancialFields);
  if (value && typeof value === "object") {
    return Object.fromEntries(
      Object.entries(value as Record<string, unknown>)
        .filter(([key]) => !isFinancialField(key))
        .map(([key, item]) => [key, removeFinancialFields(item)]),
    );
  }
  return value;
}
