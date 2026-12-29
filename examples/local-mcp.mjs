#!/usr/bin/env node
// Search the local Public Data Desk stdio MCP server. Free; no API key required.
// Built by Public Data Desk <hello@publicdatadesk.com>. Node.js 18+.
// Usage: node examples/local-mcp.mjs /absolute/path/to/public-data-desk-x402 [query]

import { spawn } from 'node:child_process';
import { existsSync } from 'node:fs';
import { resolve } from 'node:path';
import { createInterface } from 'node:readline';

const [repo, query = 'stablecoin'] = process.argv.slice(2);
if (!repo || repo === '--help' || repo === '-h') {
  console.error('Usage: node examples/local-mcp.mjs /absolute/path/to/public-data-desk-x402 [query]');
  process.exit(repo === '--help' || repo === '-h' ? 0 : 2);
}
const entry = resolve(repo, 'mcp/dist/src/index.js');
if (!existsSync(entry)) {
  console.error(`MCP server not found at ${entry}. Build it first: clone https://github.com/Git2TheChoppa/public-data-desk-x402.git, then run npm ci && npm run build in its mcp/ directory.`);
  process.exit(1);
}

const child = spawn(process.execPath, [entry], { stdio: ['pipe', 'pipe', 'inherit'] });
const pending = new Map();
let nextId = 1;

function fail(error) {
  for (const { reject } of pending.values()) reject(error);
  pending.clear();
}

const timer = setTimeout(() => {
  fail(new Error('Timed out waiting for the local MCP server.'));
  child.kill();
}, 30_000);

child.on('error', (error) => fail(error));
child.stdin.on('error', (error) => fail(error));
child.on('exit', (code) => {
  if (pending.size) fail(new Error(`Local MCP server exited early (code ${code}).`));
});

createInterface({ input: child.stdout }).on('line', (line) => {
  if (!line.trim()) return;
  try {
    const message = JSON.parse(line);
    const waiter = pending.get(message.id);
    if (!waiter) return;
    pending.delete(message.id);
    if (message.error) waiter.reject(new Error(message.error.message));
    else waiter.resolve(message.result);
  } catch {
    fail(new Error('Local MCP server wrote a non-JSON line to stdout.'));
  }
});

function rpc(method, params) {
  const id = nextId++;
  return new Promise((resolvePromise, reject) => {
    pending.set(id, { resolve: resolvePromise, reject });
    child.stdin.write(JSON.stringify({ jsonrpc: '2.0', id, method, params }) + '\n');
  });
}

async function call(name, args) {
  const result = await rpc('tools/call', { name, arguments: args });
  const text = result.content?.find((item) => item.type === 'text')?.text ?? '{}';
  if (result.isError) throw new Error(text);
  return JSON.parse(text);
}

try {
  await rpc('initialize', {
    protocolVersion: '2025-06-18',
    capabilities: {},
    clientInfo: { name: 'public-data-desk-example', version: '1.0.0' },
  });
  child.stdin.write(JSON.stringify({ jsonrpc: '2.0', method: 'notifications/initialized' }) + '\n');
  const search = await call('search_endpoints', { query, limit: 3 });
  console.log(JSON.stringify({ search: search.results }, null, 2));
  if (search.results?.length) {
    const first = search.results[0];
    // No payment_signature is sent: this only retrieves the free payment quote.
    const quote = await call('call_x402_endpoint', { url: first.url, query: first.example_query_params ?? undefined });
    console.log(JSON.stringify({
      quote: {
        url: first.url,
        status: quote.status,
        source: quote.source ?? 'hosted',
        payment_required: quote.payment_required ?? false,
        price_usdc: quote.endpoint?.price_usdc,
      },
    }, null, 2));
    if (quote.error || (!quote.payment_required && quote.ok === false)) process.exitCode = 1;
  }
} catch (error) {
  console.error(`Error: ${error.message}`);
  process.exitCode = 1;
} finally {
  clearTimeout(timer);
  child.stdin.end();
  child.kill();
}
