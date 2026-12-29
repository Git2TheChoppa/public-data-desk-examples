#!/usr/bin/env node
// Run a Public Data Desk Apify Actor and print its dataset as JSON.
// Built by Public Data Desk <hello@publicdatadesk.com>. Node.js 18+, no dependencies.
//
//   export APIFY_TOKEN=...
//   node examples/apify-quickstart.mjs --dry-run
//   node examples/apify-quickstart.mjs
//   node examples/apify-quickstart.mjs --actor sec-xbrl-company-fundamentals --input '{"tickers":["AAPL"]}'

const API = 'https://api.apify.com/v2';
const DEFAULT_ACTOR = 'sec-edgar-filings-monitor';
const DEFAULT_INPUT = {
  tickers: ['AAPL'],
  formTypes: ['4'],
  maxFilingsPerCompany: 2,
  parseForm4Transactions: true,
  includeKeyFinancials: false,
};
const TERMINAL = new Set(['SUCCEEDED', 'FAILED', 'TIMED-OUT', 'ABORTED']);

function parseArgs(argv) {
  const opts = { actor: DEFAULT_ACTOR, limit: '100', 'max-charge': '0.10', timeout: '600', dryRun: false };
  for (let i = 0; i < argv.length; i++) {
    const arg = argv[i];
    if (arg === '--dry-run') opts.dryRun = true;
    else if (arg === '--help' || arg === '-h') opts.help = true;
    else if (['--actor', '--input', '--limit', '--max-charge', '--timeout'].includes(arg)) {
      if (i + 1 >= argv.length) throw new Error(`Missing value for ${arg}`);
      opts[arg.slice(2)] = argv[++i];
    } else throw new Error(`Unknown argument: ${arg}`);
  }
  return opts;
}

async function request(method, path, token, payload) {
  const response = await fetch(API + path, {
    method,
    headers: {
      Authorization: `Bearer ${token}`,
      'Content-Type': 'application/json',
      'User-Agent': 'Public Data Desk <hello@publicdatadesk.com>',
    },
    body: payload === undefined ? undefined : JSON.stringify(payload),
    signal: AbortSignal.timeout(90_000),
  });
  if (!response.ok) throw new Error(`Apify API returned HTTP ${response.status} for ${method} ${path}`);
  return response.json();
}

async function main() {
  const opts = parseArgs(process.argv.slice(2));
  if (opts.help) {
    console.log('Usage: node examples/apify-quickstart.mjs [--actor NAME] [--input JSON] [--limit 100] [--max-charge 0.10] [--timeout 600] [--dry-run]');
    return;
  }
  if (!/^[a-z0-9][a-z0-9-]*$/.test(opts.actor)) throw new Error('--actor must be an Actor name such as sec-edgar-filings-monitor');
  if (opts.input === undefined && opts.actor !== DEFAULT_ACTOR) throw new Error('--input is required when running another Actor');
  const input = opts.input === undefined ? DEFAULT_INPUT : JSON.parse(opts.input);
  if (input === null || typeof input !== 'object' || Array.isArray(input)) throw new Error('--input must be a JSON object');
  const limit = Number(opts.limit);
  const timeout = Number(opts.timeout);
  const maxCharge = Number(opts['max-charge']);
  if (!Number.isInteger(limit) || limit < 1 || limit > 1000) throw new Error('--limit must be an integer between 1 and 1000');
  if (!Number.isInteger(timeout) || timeout < 1) throw new Error('--timeout must be a positive integer');
  if (!Number.isFinite(maxCharge) || maxCharge <= 0) throw new Error('--max-charge must be a positive number');

  const params = new URLSearchParams({ maxItems: String(limit), maxTotalChargeUsd: opts['max-charge'], timeout: String(timeout) });
  const path = `/acts/alaska-offgrid~${opts.actor}/runs?${params}`;
  if (opts.dryRun) {
    console.log(JSON.stringify({ method: 'POST', url: API + path, input }, null, 2));
    return;
  }

  const token = process.env.APIFY_TOKEN;
  if (!token) throw new Error('Set APIFY_TOKEN first (Apify Console > Settings > API & Integrations).');

  // Do not retry the start request: a retry could start a second paid run.
  let run = (await request('POST', path, token, input)).data;
  console.error(`Started Apify run ${run.id}`);
  while (!TERMINAL.has(run.status)) {
    run = (await request('GET', `/actor-runs/${run.id}?waitForFinish=30`, token)).data;
    if (!TERMINAL.has(run.status)) await new Promise((resolve) => setTimeout(resolve, 1000));
  }
  if (run.status !== 'SUCCEEDED') throw new Error(`Apify run ${run.id} finished with status ${run.status}`);

  const items = await request('GET', `/datasets/${run.defaultDatasetId}/items?clean=true&format=json&limit=${limit}`, token);
  console.log(JSON.stringify(items, null, 2));
}

main().catch((error) => {
  console.error(`Error: ${error.message}`);
  process.exitCode = 1;
});
