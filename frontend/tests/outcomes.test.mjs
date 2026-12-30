import assert from "node:assert/strict";
import test from "node:test";
import { isError, isLiveSource } from "../src/outcomes.ts";

test("expected request outcomes stay visible without raising failure counts", () => {
  const rows = [
    { status: 401, expected: "signed_out" },
    { status: 402, expected: "card_declined" },
    { status: 401 },
    { status: 502 },
  ];
  assert.deepEqual(rows.filter(isError), rows.slice(2));
  assert.equal(isError({ status: 402 }), true);
  assert.equal(isError({ level: "critical" }), true);
  assert.equal(isError({ level: "error" }), true);
  assert.equal(isError({ level: "warning" }), false);
});

test("live order events and connected providers are distinct from imports", () => {
  assert.equal(isLiveSource("business"), true);
  assert.equal(isLiveSource("pgsql", "pgsql"), true);
  assert.equal(isLiveSource("pgsql-log", "pgsql"), false);
  assert.equal(isLiveSource("file"), false);
});
