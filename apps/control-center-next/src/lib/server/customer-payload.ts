const FINANCIAL_FIELD_NAMES = new Set([
  "amount", "amounts", "price", "prices", "cost", "costs", "charge", "charges",
  "invoice", "invoices", "revenue", "revenues", "profit", "profits", "margin",
  "margins", "currency", "currencies", "budget", "budgets", "payment", "payments",
  "subtotal", "subtotals", "total_due", "unit_price", "unit_cost", "billing",
  "billing_total", "financial", "financials", "pricing", "fee", "fees", "tax",
  "taxes", "discount", "discounts",
]);

const FINANCIAL_FIELD_PATTERN =
  /(^|_)(amounts?|prices?|costs?|charges?|invoices?|revenues?|profits?|margins?|currencies?|budgets?|payments?|subtotals?|total_due|unit_price|unit_cost|billing(?:_total)?|financials?|pricing|fees?|tax(?:es)?|discounts?)(_|$)/;

/** Match snake_case, camelCase and plural variants of financial field names. */
function isFinancialField(key: string): boolean {
  const normalized = key.replace(/([a-z0-9])([A-Z])/g, "$1_$2").toLowerCase();
  return FINANCIAL_FIELD_NAMES.has(normalized) || FINANCIAL_FIELD_PATTERN.test(normalized);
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
