import assert from "node:assert/strict";
import test from "node:test";
import { removeFinancialFields } from "../../src/lib/server/customer-payload";

test("removes monetary fields from customer payloads", () => {
  const result = removeFinancialFields({
    usage: { executionSeconds: 42, cpuCoreSeconds: 12, unitPrice: 0.01 },
    invoice: { amountDue: 1200, currency: "USD" },
    tenants: [{ id: "tenant-a", budgetLimit: 500, resourceCount: 3 }],
  });
  assert.deepEqual(result, {
    usage: { executionSeconds: 42, cpuCoreSeconds: 12 },
    tenants: [{ id: "tenant-a", resourceCount: 3 }],
  });
});

test("preserves non-financial resource telemetry", () => {
  const input = { memoryMiBSeconds: 1024, storageMiB: 256, networkBytes: 8192, status: "RUNNING" };
  assert.deepEqual(removeFinancialFields(input), input);
});

test("filters financial fields recursively inside arrays", () => {
  assert.deepEqual(removeFinancialFields([{ id: "a", nested: { estimated_cost: 9, count: 2 } }]), [{ id: "a", nested: { count: 2 } }]);
});

test("filters plural and camelCase financial field variants", () => {
  const input = {
    totalCosts: 12,
    prices: [1, 2],
    serviceFee: 3,
    tax: 4,
    taxes: 5,
    discount: 6,
    discounts: 7,
    nested: { total_costs: 8, service_fee: 9, taxRate: 10, discountAmount: 11, executionSeconds: 42 },
  };
  assert.deepEqual(removeFinancialFields(input), {
    nested: { executionSeconds: 42 },
  });
});
