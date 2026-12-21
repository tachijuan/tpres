export const meta = {
  name: 'milestone',
  description:
    'Implement + verify one tpres milestone with a bounded fix-loop (args: milestone id, e.g. "M1" or {milestone: "M1"})',
  whenToUse:
    'Once per milestone in docs/PLAN.md order, after the owner review gate. The orchestrator commits on PASS.',
  phases: [
    { title: 'Implement', detail: 'implementer agent works the milestone items' },
    { title: 'Verify', detail: 'fresh-context verifier gates the milestone' },
  ],
}

const m = String(args && args.milestone ? args.milestone : args || '').toUpperCase().trim()
if (!/^M\d+$/.test(m)) {
  throw new Error(`milestone workflow expects an id like "M1" (got: ${JSON.stringify(args)})`)
}

const VERDICT_SCHEMA = {
  type: 'object',
  properties: {
    passed: { type: 'boolean', description: 'true only if every milestone item passes verification' },
    failedItems: {
      type: 'array',
      items: { type: 'string' },
      description: 'items that FAILED verification, with the smallest fix noted',
    },
    summary: { type: 'string', description: 'one-paragraph verdict summary' },
  },
  required: ['passed', 'summary'],
}

const ENV_RULES =
  'Environment: repo root /Users/juan/code/tpres. Use .venv/bin/python, .venv/bin/pytest, ' +
  '.venv/bin/ruff (Python 3.11) — never bare python3/pip. Do NOT git commit (the orchestrator commits).'

phase('Implement')
const implementation = await agent(
  `You are the implementer for tpres milestone ${m}. Follow the role rules in ` +
    `.claude/agents/implementer.md exactly.\n` +
    `Read docs/REQUIREMENTS.md, docs/ARCHITECTURE.md, and the ${m} section of docs/PLAN.md. ` +
    `Implement every unchecked item of ${m}; check them off as you complete them. ` +
    `Add unit tests and tests/acceptance/${m}_* acceptance scripts per the role rules.\n` +
    ENV_RULES,
  { label: `implement:${m}`, phase: 'Implement' }
)

phase('Verify')
let verdict = await agent(
  `You are the verifier for tpres milestone ${m}. Follow .claude/agents/verifier.md exactly.\n` +
    `Run the full suite, ruff (check + format --check), and every tests/acceptance/${m}* script. ` +
    `Spot-check every checked-off ${m} item in docs/PLAN.md against the actual code. ` +
    `Write docs/verify/${m}.md with the per-item table and overall verdict.\n` +
    ENV_RULES,
  { label: `verify:${m}`, phase: 'Verify', schema: VERDICT_SCHEMA }
)

let attempts = 0
while (verdict && !verdict.passed && attempts < 2) {
  attempts++
  log(`${m} failed verification (round ${attempts}) — entering fix loop`)
  await agent(
    `You are the implementer fixing verification failures for tpres milestone ${m}. ` +
      `Follow .claude/agents/implementer.md. Read docs/verify/${m}.md and fix every FAILED item ` +
      `(smallest change that satisfies the requirement). Re-run tests and acceptance scripts until green.\n` +
      `Verifier findings:\n${JSON.stringify(verdict, null, 2)}\n` +
      ENV_RULES,
    { label: `fix:${m}:r${attempts}`, phase: 'Implement' }
  )
  verdict = await agent(
    `Re-verify tpres milestone ${m} after fix round ${attempts}. Follow .claude/agents/verifier.md. ` +
      `Re-run everything from scratch (do not trust the previous report) and rewrite docs/verify/${m}.md.\n` +
      ENV_RULES,
    { label: `reverify:${m}:r${attempts}`, phase: 'Verify', schema: VERDICT_SCHEMA }
  )
}

return {
  milestone: m,
  passed: Boolean(verdict && verdict.passed),
  fixRounds: attempts,
  verdict: verdict || { passed: false, summary: 'verifier died without a verdict' },
  implementationReport: implementation,
}