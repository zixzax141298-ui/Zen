import assert from "node:assert/strict";
import test from "node:test";
import {
  buildZenUpstreamRequestOptions,
  buildZenUpstreamUrl,
} from "../../src/lib/server/zen-proxy";

test("forwards the original query string to the configured API resource", () => {
  const url = buildZenUpstreamUrl(
    "v1/executions",
    "https://control.example.test/api/",
    "?cursor=next%2Fpage&limit=25",
  );
  assert.equal(
    url.toString(),
    "https://control.example.test/api/v1/executions?cursor=next%2Fpage&limit=25",
  );
});

test("rejects insecure non-local upstream origins", () => {
  assert.throws(
    () => buildZenUpstreamUrl("v1/session", "http://control.example.test/", ""),
    /HTTPS required/,
  );
});

test("allows HTTP only for explicit loopback development origins", () => {
  const url = buildZenUpstreamUrl(
    "v1/session",
    "http://127.0.0.1:8080/",
    "",
  );
  assert.equal(url.origin, "http://127.0.0.1:8080");
});

test("rejects non-HTTP protocols even on loopback", () => {
  assert.throws(
    () => buildZenUpstreamUrl("v1/session", "ftp://localhost/", ""),
    /HTTPS required/,
  );
});

test("rejects credentials embedded in the upstream URL", () => {
  assert.throws(
    () =>
      buildZenUpstreamUrl(
        "v1/session",
        "https://user:secret@control.example.test/",
        "",
      ),
    /credentials/,
  );
});

test("proxy request options disable redirects and forward only the session cookie", () => {
  const options = buildZenUpstreamRequestOptions("session=opaque");
  assert.equal(options.method, "GET");
  assert.equal(options.cache, "no-store");
  assert.equal(options.redirect, "error");
  assert.deepEqual(options.headers, {
    accept: "application/json",
    cookie: "session=opaque",
  });
});

test("proxy request options omit an absent cookie", () => {
  const options = buildZenUpstreamRequestOptions(null);
  assert.deepEqual(options.headers, { accept: "application/json" });
});
