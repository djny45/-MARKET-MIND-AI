import { readFileSync } from 'node:fs';
import vm from 'node:vm';

const workflow = JSON.parse(readFileSync(new URL('./market-mind-data-health-monitor.json', import.meta.url), 'utf8'));
const fixtures = JSON.parse(readFileSync(new URL('./market-mind-data-health-monitor.fixtures.json', import.meta.url), 'utf8'));
if (workflow.active !== false) throw new Error('Workflow must remain inactive during validation.');
const triggerNode = workflow.nodes.find(node => node.type === 'n8n-nodes-base.manualTrigger');
const requestNode = workflow.nodes.find(node => node.type === 'n8n-nodes-base.httpRequest' && node.name === 'Read MARKET-MIND-AI Terminal');
if (!triggerNode) throw new Error('A manual trigger is required.');
if (workflow.nodes.some(node => node.type === 'n8n-nodes-base.scheduleTrigger' || node.type === 'n8n-nodes-base.cron')) {
  throw new Error('Scheduled execution must not be enabled in the unconfigured export.');
}
if (requestNode?.parameters?.method !== 'GET' ||
    !String(requestNode.parameters.url || '').includes('/api/terminal/five-market?refresh=true')) {
  throw new Error('Health monitor must use the read-only five-market terminal endpoint.');
}
if (!workflow.connections?.['Manual Trigger']?.main?.[0]?.some(edge => edge.node === 'Read MARKET-MIND-AI Terminal') ||
    !workflow.connections?.['Read MARKET-MIND-AI Terminal']?.main?.[0]?.some(edge => edge.node === 'Validate Five-Market Snapshot')) {
  throw new Error('Manual trigger → GET → validation node chain is incomplete.');
}
const codeNode = workflow.nodes.find(node => node.type === 'n8n-nodes-base.code' && node.name === 'Validate Five-Market Snapshot');
if (!codeNode || typeof codeNode.parameters?.jsCode !== 'string') throw new Error('Health-monitor Code node is missing.');
// Execute only the inspected, pure validation Code node in an isolated VM context.
// It receives fixture data only; no network, credentials, filesystem or n8n runtime is exposed.
const execute = vm.runInNewContext(`(function($input) {\n${codeNode.parameters.jsCode}\n})`, Object.create(null), { timeout: 1000 });
let failures = 0;
for (const fixture of fixtures.tests) {
  const output = execute({ all: () => [{ json: fixture.snapshot }] });
  const actual = output?.[0]?.json?.status;
  if (actual !== fixture.expected_status) {
    failures += 1;
    console.error(`FAIL ${fixture.name}: expected ${fixture.expected_status}, got ${actual}`);
  } else {
    console.log(`PASS ${fixture.name}: ${actual}`);
  }
}
for (const [name, input] of [
  ['empty-input', []],
  ['multiple-input-items', [{ json: fixtures.tests[0].snapshot }, { json: fixtures.tests[0].snapshot }]],
  ['null-snapshot', [{ json: null }]]
]) {
  const output = execute({ all: () => input });
  const actual = output?.[0]?.json?.status;
  if (actual !== 'invalid') {
    failures += 1;
    console.error(`FAIL ${name}: expected invalid, got ${actual}`);
  } else {
    console.log(`PASS ${name}: invalid`);
  }
}
if (failures) process.exitCode = 1;
else console.log(`All ${fixtures.tests.length + 3} workflow Code-node checks passed.`);
