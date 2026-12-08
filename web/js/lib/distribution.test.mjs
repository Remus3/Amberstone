// RM-2164: the distribution flag reader. Run: node --test web/js/lib/distribution.test.mjs
import test from "node:test";
import assert from "node:assert/strict";
import { isDistribution, unlessDistribution } from "./distribution.js";

const page = (dataset) => ({ body: { dataset } });

test("a personal-tool page (no attribute) is not a distribution", () => {
  assert.equal(isDistribution(page({})), false);
  assert.equal(isDistribution(page({ distribution: "0" })), false);
  assert.equal(isDistribution(page({ distribution: "" })), false);
});

test("only data-distribution=1 marks a distributed build", () => {
  assert.equal(isDistribution(page({ distribution: "1" })), true);
  assert.equal(isDistribution(page({ distribution: "true" })), false);
});

test("a missing document or body never throws and reads as personal", () => {
  assert.equal(isDistribution(null), false);
  assert.equal(isDistribution(undefined), false);
  assert.equal(isDistribution({}), false);
  assert.equal(isDistribution({ body: {} }), false);
});

test("unlessDistribution passes the value through on the personal tool", () => {
  assert.equal(unlessDistribution("L6 hit", page({})), "L6 hit");
  assert.equal(unlessDistribution("L6 hit", page({ distribution: "1" })), null);
});
