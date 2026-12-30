// Drive the actual T3 workflow body against scripted host replies. Real
// scheduling, schema validation and crash recovery need a T3 server.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { stripTypeScriptTypes } from "node:module";
import { runInNewContext } from "node:vm";

const code = stripTypeScriptTypes(readFileSync(0, "utf8"));
const input = { project: "room", question: "Which source is current?" };
const assignment = { route: "assign", message: "Read log", own: "Check date" };
const finding = { finding: "newer", source: "row 1" };
const verdict = { disposition: "use", message: "Use the log", basis: "dated today" };
const evidence = { "evidence-1": finding, "basis-1": finding };
const initial = { "decision-1": assignment, ...evidence, "weigh-1": verdict };

function run(replies, overrides = {}, chat = false) {
  const calls = new Map();
  let body;
  const T3 = {
    workflow(name, options, action) {
      assert.equal(name, "zstack-research");
      assert.equal(options.version, 6);
      assert.equal(options.triggers, undefined);
      body = action;
    },
    *agent(name, config) {
      assert.ok(!calls.has(name), name);
      if (!config.thread) {
        assert.equal(config.project, name === "decision-1" ? "intake" : "room");
        assert.equal(config.model.instanceId, "codex");
        assert.equal(config.runtimeMode, "approval-required");
      }
      calls.set(name, config);
      assert.ok(Object.hasOwn(replies, name), name);
      return { thread: config.thread ?? name, value: replies[name] };
    },
    *stop(reason) { throw new Error(reason); },
    *wait(name) { return { value: replies[name] }; },
    *step(name, _, value) { calls.set(name, value); return value; },
  };
  const Effect = {
    fn: f => f,
    succeed: x => x,
    *all(items) {
      const values = [];
      for (const item of items) values.push(yield* item);
      return values;
    },
  };
  const Schema = { Struct() {}, Array() {}, optional() {}, Literals() {} };
  const source = chat ? code.replace("const scope = {", "const scope = {chat:{},") : code;
  runInNewContext(source, { T3, Effect, Schema, Option: { isNone: o => o.value === undefined } });
  const state = body({ ...input, ...overrides }).next();
  assert.ok(state.done);
  return { calls, answer: state.value.answer };
}

assert.throws(() => run({}, { project: "other" }), /未启用/);
assert.throws(() => run({ "decision-1": { ...assignment, route: "hold", message: "withdrawn" } }), /withdrawn/);
const clarification = { route: "hold", message: "Which note?", own: "" };
const resumed = run({
  "decision-1": clarification,
  "next-1": { question: "Check note 4", request: "second" },
  "decision-2": assignment, "evidence-2": finding, "basis-2": finding, "weigh-2": verdict,
  "next-2": { question: "What about it?", request: "third" }, "decision-3": clarification,
  "next-3": { question: "Recheck its date", request: "fourth" },
  "decision-4": { ...assignment, route: "continue" }, "evidence-4": finding, "basis-4": finding, "weigh-4": verdict,
}, { dialogue: true, request: "first" }, true);
assert.equal(resumed.calls.get("reply-1").disposition, "needs_context");
assert.equal(resumed.calls.get("reply-3").disposition, "needs_context");
assert.ok(resumed.calls.get("decision-2").brief.includes("Which note?"));
assert.ok(!resumed.calls.has("evidence-1") && !resumed.calls.has("basis-3"));
assert.equal(resumed.calls.get("decision-2").project, "room");
assert.equal(resumed.calls.get("basis-2").thread, "decision-2");
assert.equal(resumed.calls.get("decision-4").thread, resumed.calls.get("basis-2").thread);
assert.equal(resumed.calls.get("evidence-4").thread, "evidence-2");
assert.equal(resumed.answer, verdict.message);
assert.throws(() => run({ "decision-1": { ...assignment, route: "continue" } }), /原任务/);
assert.throws(() => run({ "decision-1": { ...assignment, own: " " } }), /独立依据/);
assert.throws(() => run({ ...initial, "evidence-1": { ...finding, source: "" } }), /原件出处/);
assert.throws(() => run({ ...initial, "weigh-1": { ...verdict, basis: "" } }), /尚未裁决/);

const follow = run({
  ...initial, "next-1": { question: "when?" },
  "decision-2": { route: "direct", message: "Today", own: "" }, "next-2": { question: "Apply correction" },
  "decision-3": { ...assignment, route: "continue" }, "evidence-3": finding, "basis-3": finding,
  "weigh-3": { ...verdict, disposition: "resolve", message: "Check version" },
  "independent-3": { ...finding, finding: "old" },
  "settle-3": { ...verdict, disposition: "reject", message: "Wrong version" },
  "next-3": { question: "" },
}, { dialogue: true });
assert.equal(follow.calls.get("weigh-1").thread, "basis-1");
assert.equal(follow.calls.get("decision-2").thread, "basis-1");
assert.ok(follow.calls.get("basis-1").brief.includes(input.question));
assert.ok(!follow.calls.get("basis-1").brief.includes(assignment.message));
assert.ok(follow.calls.get("evidence-1").brief.includes(input.question));
assert.ok(!follow.calls.has("evidence-2"));
assert.equal(follow.calls.get("evidence-3").thread, "evidence-1");
assert.ok(!follow.calls.get("independent-3").thread);
assert.ok(!follow.calls.get("independent-3").brief.includes(verdict.message));
assert.equal(follow.calls.get("reply-3").disposition, "reject");
assert.equal(follow.answer, "Wrong version");

const catalog = ["second.csv", "first.csv"];
const direct = run({ "decision-1": { route: "direct", message: "lookup", own: "" },
                     "lookup-1": "From register" }, { catalog, question: "First item?" });
assert.equal(direct.answer, "From register");
assert.ok(!direct.calls.has("evidence-1"));

const audit = run({
  ...initial, "next-1": { question: "Review independently" },
  "decision-2": { ...assignment, route: "audit" }, "evidence-2": finding, "basis-2": finding,
  "weigh-2": { ...verdict, disposition: "uncertain" }, "next-2": { question: "Look up a change" },
  "decision-3": { ...assignment, route: "continue" }, "evidence-3": finding, "basis-3": finding,
  "weigh-3": verdict,
}, { dialogue: true });
assert.ok(!audit.calls.get("evidence-2").thread);
assert.equal(audit.calls.get("evidence-3").thread, "evidence-1");
assert.ok(!audit.calls.get("evidence-2").brief.includes(verdict.message));

for (const replace of ["lead", "owner", "both"]) {
  const { calls } = run({
    ...initial, "next-1": { question: "When?" },
    "decision-2": { route: "direct", message: "Today", own: "" },
    "next-2": { question: "Apply correction", replace },
    "decision-3": { ...assignment, route: "continue" },
    "evidence-3": finding, "basis-3": finding, "weigh-3": verdict,
  }, { dialogue: true });
  const changed = replace !== "owner";
  assert.equal(calls.get("decision-3").thread, changed ? undefined : "basis-1");
  assert.equal(calls.get("basis-3").thread, changed ? "decision-3" : "basis-1");
  assert.equal(calls.get("weigh-3").thread, calls.get("basis-3").thread);
  if (changed) {
    assert.ok(calls.get("decision-3").brief.includes(verdict.message));
    assert.ok(calls.get("decision-3").brief.includes("Today"), "lost last direct answer");
  }
  assert.equal(calls.get("evidence-3").thread, replace === "lead" ? "evidence-1" : undefined);
  if (replace !== "lead") assert.ok(calls.get("evidence-3").brief.includes(finding.source));
}
assert.ok(direct.calls.get("lookup-1").brief.includes(JSON.stringify(catalog)), "lost catalog order");
assert.ok(direct.calls.get("lookup-1").brief.includes("lookup"));
const afterLookup = run({
  "decision-1": { route: "direct", message: "lookup", own: "" }, "lookup-1": "Batch-7",
  "next-1": { replace: "lead", question: "Which batch was that?" },
  "decision-2": { route: "direct", message: "Batch-7", own: "" },
}, { dialogue: true, catalog });
assert.ok(afterLookup.calls.get("decision-2").brief.includes("Batch-7"));
assert.ok(afterLookup.calls.get("decision-2").brief.includes(JSON.stringify(catalog)));
assert.ok(!afterLookup.calls.get("decision-2").thread);
