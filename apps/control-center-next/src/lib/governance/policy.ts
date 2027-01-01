export type PrincipalRole = "agent" | "operator";

export type PolicyAction =
  | "workspace.read"
  | "network.egress"
  | "sandbox.create"
  | "secret.read";

export interface IdentityContext {
  principalId: string;
  tenantId: string;
  workspaceId: string | null;
  role: PrincipalRole;
}

export interface ResourceContext {
  tenantId: string;
  workspaceId: string | null;
  resourceId?: string;
  destination?: string;
}

export interface PolicyGrant {
  principalId: string;
  tenantId: string;
  action: PolicyAction;
  workspaceId?: string | null;
  resourceId?: string;
  destination?: string;
}

export interface PolicyRequest {
  principal: IdentityContext | null;
  action: PolicyAction;
  resource: ResourceContext | null;
  grants?: readonly PolicyGrant[];
}

export type PolicyDecision = {
  decision: "ALLOW" | "DENY";
  ruleId: string;
  reason: string;
  policyVersion: "zen-policy-v1";
};

const deny = (ruleId: string, reason: string): PolicyDecision => ({
  decision: "DENY",
  ruleId,
  reason,
  policyVersion: "zen-policy-v1",
});

const allow = (ruleId: string, reason: string): PolicyDecision => ({
  decision: "ALLOW",
  ruleId,
  reason,
  policyVersion: "zen-policy-v1",
});

const isNonEmpty = (value: unknown): value is string =>
  typeof value === "string" && value.trim().length > 0;

const hasExactGrant = (
  grants: readonly PolicyGrant[],
  principal: IdentityContext,
  action: PolicyAction,
  resource: ResourceContext,
): boolean =>
  grants.some(
    (grant) =>
      grant !== null &&
      typeof grant === "object" &&
      grant.principalId === principal.principalId &&
      grant.tenantId === principal.tenantId &&
      grant.tenantId === resource.tenantId &&
      grant.action === action &&
      (grant.workspaceId ?? null) === resource.workspaceId &&
      (action !== "secret.read" || grant.resourceId === resource.resourceId) &&
      (action !== "network.egress" || grant.destination === resource.destination),
  );

/**
 * Pure, fail-closed policy evaluator.
 *
 * This module makes an authorization decision only. It does not authenticate
 * identities, enforce decisions in a runtime, or persist audit records.
 */
export function evaluatePolicy(request: PolicyRequest): PolicyDecision {
  const { principal, action, resource, grants = [] } = request;

  if (!principal) {
    return deny("POL-IDENTITY-MISSING", "Authenticated principal context is required.");
  }

  if (
    !isNonEmpty(principal.principalId) ||
    !isNonEmpty(principal.tenantId) ||
    (principal.workspaceId !== null && !isNonEmpty(principal.workspaceId)) ||
    (principal.role !== "agent" && principal.role !== "operator")
  ) {
    return deny("POL-IDENTITY-INVALID", "Principal identity or scope is invalid.");
  }

  if (!resource || !isNonEmpty(resource.tenantId)) {
    return deny("POL-RESOURCE-CONTEXT-MISSING", "A valid resource tenant context is required.");
  }

  if (resource.workspaceId !== null && !isNonEmpty(resource.workspaceId)) {
    return deny("POL-RESOURCE-SCOPE-INVALID", "Resource workspace scope is invalid.");
  }

  if (principal.tenantId !== resource.tenantId) {
    return deny("POL-TENANT-MISMATCH", "Principal and resource belong to different tenants.");
  }

  if (!Array.isArray(grants)) {
    return deny("POL-GRANT-CONTEXT-INVALID", "Grant context must be a valid list.");
  }

  if (
    action !== "workspace.read" &&
    action !== "network.egress" &&
    action !== "sandbox.create" &&
    action !== "secret.read"
  ) {
    return deny("POL-ACTION-UNSUPPORTED", "Requested action is not supported by this policy version.");
  }

  if (action === "workspace.read") {
    if (!resource.workspaceId || !principal.workspaceId) {
      return deny("POL-WORKSPACE-SCOPE-REQUIRED", "Workspace reads require an explicit matching workspace scope.");
    }
    if (principal.workspaceId !== resource.workspaceId) {
      return deny("POL-WORKSPACE-MISMATCH", "Principal is not scoped to the requested workspace.");
    }
    return allow("POL-WORKSPACE-SAME-TENANT-SCOPE", "Principal and workspace share the same tenant and workspace scope.");
  }

  if (principal.workspaceId !== resource.workspaceId) {
    return deny("POL-WORKSPACE-MISMATCH", "Principal and resource workspace scopes must match exactly.");
  }

  if (action === "sandbox.create") {
    if (principal.role !== "operator") {
      return deny("POL-AGENT-NO-PROVISION", "Only an operator may provision a sandbox.");
    }
    return allow("POL-OPERATOR-PROVISION-SAME-TENANT", "Operator may provision a sandbox inside the operator tenant scope.");
  }

  if (action === "network.egress") {
    if (!isNonEmpty(resource.destination)) {
      return deny("POL-NETWORK-DESTINATION-REQUIRED", "Network egress requires an explicit destination.");
    }
    if (!hasExactGrant(grants, principal, action, resource)) {
      return deny("POL-NETWORK-DENY-DEFAULT", "No exact principal, tenant, workspace and destination grant exists.");
    }
    return allow("POL-NETWORK-EXPLICIT-GRANT", "An exact scoped network destination grant is present.");
  }

  if (!isNonEmpty(resource.resourceId)) {
    return deny("POL-SECRET-RESOURCE-REQUIRED", "Secret access requires an explicit resource identifier.");
  }
  if (!hasExactGrant(grants, principal, action, resource)) {
    return deny("POL-SECRET-EXPLICIT-GRANT", "No exact principal, tenant, workspace and secret resource grant exists.");
  }
  return allow("POL-SECRET-EXPLICIT-GRANT", "An exact scoped secret resource grant is present.");
}
