import assert from "node:assert/strict";
import test from "node:test";
import { evaluatePolicy, type IdentityContext, type PolicyGrant, type PolicyRequest } from "../../src/lib/governance/policy";

const agent: IdentityContext = {
  principalId: "agent-01",
  tenantId: "tenant-a",
  workspaceId: "workspace-a",
  role: "agent",
};
const operator: IdentityContext = { ...agent, principalId: "operator-01", workspaceId: null, role: "operator" };
const workspace = { tenantId: "tenant-a", workspaceId: "workspace-a" };
const base = (overrides: Partial<PolicyRequest> = {}): PolicyRequest => ({
  principal: agent,
  action: "workspace.read",
  resource: workspace,
  ...overrides,
});

test("allows workspace read within the same tenant and workspace", () => {
  assert.equal(evaluatePolicy(base()).decision, "ALLOW");
});
test("denies workspace read across tenants", () => {
  assert.equal(evaluatePolicy(base({ resource: { ...workspace, tenantId: "tenant-b" } })).ruleId, "POL-TENANT-MISMATCH");
});
test("denies workspace read across workspaces", () => {
  assert.equal(evaluatePolicy(base({ resource: { ...workspace, workspaceId: "workspace-b" } })).ruleId, "POL-WORKSPACE-MISMATCH");
});
test("denies workspace read without principal workspace scope", () => {
  assert.equal(evaluatePolicy(base({ principal: { ...agent, workspaceId: null } })).ruleId, "POL-WORKSPACE-SCOPE-REQUIRED");
});
test("denies workspace read without resource workspace scope", () => {
  assert.equal(evaluatePolicy(base({ resource: { tenantId: "tenant-a", workspaceId: null } })).ruleId, "POL-WORKSPACE-SCOPE-REQUIRED");
});
test("denies missing identity", () => {
  assert.equal(evaluatePolicy(base({ principal: null })).ruleId, "POL-IDENTITY-MISSING");
});
test("denies empty principal identifier", () => {
  assert.equal(evaluatePolicy(base({ principal: { ...agent, principalId: " " } })).ruleId, "POL-IDENTITY-INVALID");
});
test("denies empty tenant identifier", () => {
  assert.equal(evaluatePolicy(base({ principal: { ...agent, tenantId: "" } })).ruleId, "POL-IDENTITY-INVALID");
});
test("denies missing resource context", () => {
  assert.equal(evaluatePolicy(base({ resource: null })).ruleId, "POL-RESOURCE-CONTEXT-MISSING");
});
test("denies empty resource tenant", () => {
  assert.equal(evaluatePolicy(base({ resource: { tenantId: " ", workspaceId: null } })).ruleId, "POL-RESOURCE-CONTEXT-MISSING");
});
test("denies agent sandbox provisioning", () => {
  assert.equal(evaluatePolicy(base({ action: "sandbox.create" })).ruleId, "POL-AGENT-NO-PROVISION");
});
test("allows operator sandbox provisioning in its tenant", () => {
  assert.equal(evaluatePolicy(base({ principal: operator, action: "sandbox.create", resource: { tenantId: "tenant-a", workspaceId: null } })).decision, "ALLOW");
});
test("denies operator sandbox provisioning across tenants", () => {
  assert.equal(evaluatePolicy(base({ principal: operator, action: "sandbox.create", resource: { tenantId: "tenant-b", workspaceId: null } })).ruleId, "POL-TENANT-MISMATCH");
});
test("denies network egress by default", () => {
  assert.equal(evaluatePolicy(base({ action: "network.egress", resource: { ...workspace, destination: "api.example.test" } })).ruleId, "POL-NETWORK-DENY-DEFAULT");
});
test("allows network egress with exact scoped grant", () => {
  const grant: PolicyGrant = { principalId: agent.principalId, tenantId: agent.tenantId, workspaceId: agent.workspaceId, action: "network.egress", destination: "api.example.test" };
  assert.equal(evaluatePolicy(base({ action: "network.egress", resource: { ...workspace, destination: "api.example.test" }, grants: [grant] })).decision, "ALLOW");
});
test("denies network grant for another principal", () => {
  const grant: PolicyGrant = { principalId: "agent-02", tenantId: agent.tenantId, workspaceId: agent.workspaceId, action: "network.egress", destination: "api.example.test" };
  assert.equal(evaluatePolicy(base({ action: "network.egress", resource: { ...workspace, destination: "api.example.test" }, grants: [grant] })).decision, "DENY");
});
test("denies network grant for another destination", () => {
  const grant: PolicyGrant = { principalId: agent.principalId, tenantId: agent.tenantId, workspaceId: agent.workspaceId, action: "network.egress", destination: "other.example.test" };
  assert.equal(evaluatePolicy(base({ action: "network.egress", resource: { ...workspace, destination: "api.example.test" }, grants: [grant] })).decision, "DENY");
});
test("denies network egress without destination", () => {
  assert.equal(evaluatePolicy(base({ action: "network.egress" })).ruleId, "POL-NETWORK-DESTINATION-REQUIRED");
});
test("denies secret read by default", () => {
  assert.equal(evaluatePolicy(base({ action: "secret.read", resource: { ...workspace, resourceId: "secret-db" } })).ruleId, "POL-SECRET-EXPLICIT-GRANT");
});
test("allows secret read with exact scoped grant", () => {
  const grant: PolicyGrant = { principalId: agent.principalId, tenantId: agent.tenantId, workspaceId: agent.workspaceId, action: "secret.read", resourceId: "secret-db" };
  assert.equal(evaluatePolicy(base({ action: "secret.read", resource: { ...workspace, resourceId: "secret-db" }, grants: [grant] })).decision, "ALLOW");
});
test("denies secret grant for another secret resource", () => {
  const grant: PolicyGrant = { principalId: agent.principalId, tenantId: agent.tenantId, workspaceId: agent.workspaceId, action: "secret.read", resourceId: "secret-other" };
  assert.equal(evaluatePolicy(base({ action: "secret.read", resource: { ...workspace, resourceId: "secret-db" }, grants: [grant] })).decision, "DENY");
});
test("denies secret read without resource identifier", () => {
  assert.equal(evaluatePolicy(base({ action: "secret.read" })).ruleId, "POL-SECRET-RESOURCE-REQUIRED");
});
test("denies cross-workspace explicit grants", () => {
  const grant: PolicyGrant = { principalId: agent.principalId, tenantId: agent.tenantId, workspaceId: "workspace-b", action: "secret.read", resourceId: "secret-db" };
  assert.equal(evaluatePolicy(base({ action: "secret.read", resource: { ...workspace, resourceId: "secret-db" }, grants: [grant] })).decision, "DENY");
});
test("denies an unsupported action at runtime", () => {
  assert.equal(evaluatePolicy(base({ action: "unknown.action" as PolicyRequest["action"] })).ruleId, "POL-ACTION-UNSUPPORTED");
});
test("returns a stable policy version", () => {
  assert.equal(evaluatePolicy(base()).policyVersion, "zen-policy-v1");
});
test("decision is deterministic for the same request", () => {
  assert.deepEqual(evaluatePolicy(base()), evaluatePolicy(base()));
});

test("denies workspace-scoped principal from using tenant-wide resource scope", () => {
  assert.equal(evaluatePolicy(base({ action: "network.egress", resource: { tenantId: "tenant-a", workspaceId: null, destination: "api.example.test" } })).ruleId, "POL-WORKSPACE-MISMATCH");
});
test("denies malformed grant context instead of throwing", () => {
  assert.equal(evaluatePolicy(base({ action: "network.egress", resource: { ...workspace, destination: "api.example.test" }, grants: null as unknown as PolicyGrant[] })).ruleId, "POL-GRANT-CONTEXT-INVALID");
});
test("ignores malformed individual grant entries safely", () => {
  assert.equal(evaluatePolicy(base({ action: "secret.read", resource: { ...workspace, resourceId: "secret-db" }, grants: [null as unknown as PolicyGrant] })).decision, "DENY");
});
