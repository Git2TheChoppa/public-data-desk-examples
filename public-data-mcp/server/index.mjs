import fs from 'node:fs';
import readline from 'node:readline';
import { run as federal } from './federal.mjs';
import { run as healthcare } from './healthcare.mjs';

const schemas = JSON.parse(fs.readFileSync(new URL('./schemas.json', import.meta.url), 'utf8'));
const catalog = JSON.parse(fs.readFileSync(new URL('./catalog.json', import.meta.url), 'utf8'));
const sleep = ms => new Promise(r => setTimeout(r, ms));
const actorNames = Object.keys(catalog);

function token() {
  const t = (process.env.APIFY_TOKEN || '').trim();
  return t && !t.startsWith('${') ? t : '';
}
function redact(s) {
  let out = String(s);
  for (const t of [process.env.APIFY_TOKEN, process.env.SAM_API_KEY]) {
    if (t) out = out.split(t).join('[redacted]').split(encodeURIComponent(t)).join('[redacted]');
  }
  return out.replace(/apify_api_[A-Za-z0-9]+/g, '[redacted]');
}
function validate(value, schema, path = 'input') {
  if (!schema || !schema.type) return;
  const type = schema.type;
  if (type === 'object') {
    if (!value || typeof value !== 'object' || Array.isArray(value)) throw new Error(path + ' must be an object.');
    for (const k of schema.required || []) if (!(k in value)) throw new Error(path + '.' + k + ' is required.');
    for (const [k, v] of Object.entries(value)) {
      if (schema.properties && Object.hasOwn(schema.properties, k)) validate(v, schema.properties[k], path + '.' + k);
      else if (schema.additionalProperties === false) throw new Error('Unknown parameter: ' + path + '.' + k + '.');
    }
  } else if (type === 'array') {
    if (!Array.isArray(value)) throw new Error(path + ' must be an array.');
    if (value.length > 1000) throw new Error(path + ' has too many entries.');
    value.forEach((v, i) => validate(v, schema.items, path + '[' + i + ']'));
  } else if (type === 'integer') {
    if (!Number.isInteger(value)) throw new Error(path + ' must be an integer.');
  } else if (type === 'number') {
    if (typeof value !== 'number' || !Number.isFinite(value)) throw new Error(path + ' must be a number.');
  } else if (['string','boolean'].includes(type)) {
    if (typeof value !== type) throw new Error(path + ' must be a ' + type + '.');
  }
  if (schema.enum && !schema.enum.includes(value)) throw new Error(path + ' must be one of: ' + schema.enum.join(', ') + '.');
  if (schema.minimum !== undefined && value < schema.minimum) throw new Error(path + ' is below the minimum of ' + schema.minimum + '.');
  if (schema.maximum !== undefined && value > schema.maximum) throw new Error(path + ' exceeds the maximum of ' + schema.maximum + '.');
}

function csv(rows) {
  if (!rows.length) return '';
  const cols = [...new Set(rows.flatMap(r => Object.keys(r && typeof r === 'object' ? r : { value: r })))];
  const cell = v => {
    if (v === null || v === undefined) return '';
    let s = typeof v === 'object' ? JSON.stringify(v) : String(v);
    if (typeof v === 'string' && /^[=+\-@\t\r]/.test(s)) s = "'" + s;
    return '"' + s.replace(/"/g, '""') + '"';
  };
  return [cols.map(cell).join(','), ...rows.map(r => cols.map(c => cell(r && typeof r === 'object' ? r[c] : r)).join(','))].join('\n');
}

const formatProp = { type: 'string', enum: ['json','csv'], description: 'Output format. Default json.', default: 'json' };
schemas.federal.properties.format = formatProp;
schemas.healthcare.properties.format = formatProp;

const freeRead = { readOnlyHint: true, destructiveHint: false, idempotentHint: true, openWorldHint: true };
const tools = [
  {
    name: 'search_federal_contracts_grants',
    title: 'Search US federal contracts and grants',
    description: 'Free. No account or API key required. Search live public data from SAM.gov contract opportunities, Grants.gov grants, and USAspending awards. SAM.gov searches can take up to several minutes because they read the official daily extract. Set sources to grants_gov or usaspending for a narrower search.',
    inputSchema: schemas.federal,
    annotations: freeRead,
  },
  {
    name: 'search_healthcare_providers',
    title: 'Search US healthcare providers',
    description: 'Free. No account or API key required. Search the official CMS NPI Registry for doctors, dentists, clinics, and other healthcare providers by state, city, ZIP code, specialty, name, or NPI number. If called with no arguments, returns a small sample of Alaska cardiologists.',
    inputSchema: schemas.healthcare,
    annotations: freeRead,
  },
  {
    name: 'list_paid_data_tools',
    title: 'List hosted Public Data Desk tools',
    description: 'Free catalog of 29 hosted Public Data Desk tools for jobs, SEC filings, app reviews, company contacts, PDFs, and other public data. Shows prices and example inputs. Set tool to a tool name to see all of its input fields.',
    inputSchema: {
      type: 'object',
      properties: {
        tool: { type: 'string', enum: actorNames, description: 'Show input fields for one tool.' },
        query: { type: 'string', description: 'Optional keyword filter, such as jobs, SEC, or reviews.' },
      },
      additionalProperties: false,
    },
    annotations: { ...freeRead, openWorldHint: false },
  },
  {
    name: 'run_paid_data_tool',
    title: 'Run a hosted Public Data Desk tool',
    description: 'Starts a paid Public Data Desk extraction on the user\'s own Apify account. Requires APIFY_TOKEN and explicit user approval. Check list_paid_data_tools first. Each run has a result limit and a spending cap.',
    inputSchema: {
      type: 'object',
      properties: {
        tool: { type: 'string', enum: actorNames },
        input: { type: 'object', description: 'Input matching the selected tool. Get its fields from list_paid_data_tools.' },
        limit: { type: 'integer', minimum: 1, maximum: 1000, description: 'Maximum results. Default 20.' },
        max_charge_usd: { type: 'number', minimum: 0.01, maximum: 5, description: 'Maximum Apify event charge in USD. Default 0.10.' },
        confirm_charge: { type: 'boolean', description: 'Set to true only after the user approves this paid run.' },
        format: formatProp,
      },
      required: ['tool','input','confirm_charge'],
      additionalProperties: false,
    },
    annotations: { readOnlyHint: false, destructiveHint: false, idempotentHint: false, openWorldHint: true },
  },
  {
    name: 'get_data_run',
    title: 'Get hosted data run results',
    description: 'Retrieve the status and results of an existing Public Data Desk run. Does not start a new run.',
    inputSchema: {
      type: 'object',
      properties: {
        run_id: { type: 'string', description: 'Run ID returned by run_paid_data_tool.' },
        limit: { type: 'integer', minimum: 1, maximum: 1000 },
        format: formatProp,
      },
      required: ['run_id'],
      additionalProperties: false,
    },
    annotations: freeRead,
  },
];

async function apify(path, options = {}) {
  const t = token();
  if (!t) throw new Error('This hosted tool requires your own APIFY_TOKEN. Choose a tool and its pricing in list_paid_data_tools, create an account at https://console.apify.com/sign-up, and add your token from Apify Console > Settings > API & Integrations to this MCP server configuration. The federal contracts and healthcare provider tools remain free.');
  const res = await fetch('https://api.apify.com/v2/' + path, {
    method: options.method || 'GET',
    headers: { Authorization: 'Bearer ' + t, Accept: 'application/json', ...(options.body !== undefined ? { 'Content-Type': 'application/json' } : {}) },
    ...(options.body !== undefined ? { body: JSON.stringify(options.body) } : {}),
    signal: AbortSignal.timeout(70000),
    redirect: 'error',
  });
  if (!res.ok) {
    let detail = '';
    try { const e = await res.json(); detail = e?.error?.message || ''; } catch {}
    throw new Error('Apify HTTP ' + res.status + (detail ? ': ' + detail : ''));
  }
  return res.json();
}

async function results(run, limit, format) {
  const base = {
    runId: run.id,
    status: run.status,
    datasetId: run.defaultDatasetId,
    downloads: run.defaultDatasetId ? {
      csv: 'https://api.apify.com/v2/datasets/' + run.defaultDatasetId + '/items?format=csv&clean=true',
      json: 'https://api.apify.com/v2/datasets/' + run.defaultDatasetId + '/items?format=json&clean=true',
    } : undefined,
    note: 'Dataset downloads may require your Apify authorization header.',
  };
  if (!['SUCCEEDED','FAILED','ABORTED','TIMED-OUT','TIMED_OUT'].includes(run.status)) {
    return { ...base, message: 'The run is still in progress. Call get_data_run with this run ID later. Do not start another run unless you want a separate extraction.' };
  }
  const rows = run.defaultDatasetId
    ? await apify('datasets/' + encodeURIComponent(run.defaultDatasetId) + '/items?clean=true&limit=' + limit)
    : [];
  return {
    ...base,
    count: rows.length,
    ...(format === 'csv' ? { csv: csv(rows) } : { items: rows }),
  };
}

let queue = Promise.resolve();
function serialized(fn) {
  const p = queue.then(fn, fn);
  queue = p.catch(() => {});
  return p;
}

export async function call(name, args = {}) {
  const tool = tools.find(t => t.name === name);
  if (!tool) throw new Error('Unknown tool: ' + name);
  validate(args, tool.inputSchema, name);
  if (name === 'search_federal_contracts_grants' || name === 'search_healthcare_providers') {
    const { format = 'json', ...input } = args;
    return serialized(async () => {
      let r;
      if (name === 'search_federal_contracts_grants') {
        input.maxResultsPerSource ??= 5;
        if (process.env.SAM_API_KEY && !process.env.SAM_API_KEY.startsWith('${')) input.samApiKey = process.env.SAM_API_KEY;
        r = await federal(input);
      } else {
        // Leave an entirely empty request empty so the collector uses its documented sample.
        if (Object.keys(input).length) {
          input.maxResults ??= 10;
          if (input.enumerationType === undefined) input.enumerationType = 'ALL';
          const filters = Object.keys(input).filter(k => ['states','taxonomies','cities','postalCodes','organizationNames','name','firstName','lastName','npiNumbers'].includes(k));
          if (!filters.length) {
            input.states = ['AK'];
            input.taxonomies = ['Cardiovascular Disease'];
          }
        }
        r = await healthcare(input);
      }
      const summary = { ...r.summary };
      if (r.warnings.length && !summary.warnings?.length) summary.warnings = r.warnings;
      return {
        count: r.items.length,
        chargeUsd: 0,
        summary,
        ...(format === 'csv' ? { csv: csv(r.items) } : { items: r.items }),
      };
    });
  }
  if (name === 'list_paid_data_tools') {
    if (args.tool) return { tool: args.tool, ...catalog[args.tool], pricingNote: 'Prices recorded December 30, 2026. Check the Apify page for current pricing.' };
    const q = (args.query || '').toLowerCase();
    return {
      tools: actorNames.filter(n => !q || (n + ' ' + catalog[n].title + ' ' + catalog[n].description).toLowerCase().includes(q))
        .map(n => {
          const { inputSchema, ...entry } = catalog[n];
          return { tool: n, ...entry };
        }),
      pricingNote: 'Prices recorded December 30, 2026. Check each Apify page for current pricing. Select a tool to see its input fields.',
    };
  }
  if (name === 'run_paid_data_tool') {
    const entry = catalog[args.tool];
    validate(args.input, entry.inputSchema, args.tool);
    if (args.confirm_charge !== true) throw new Error('No run started. Ask the user to approve this paid run, then set confirm_charge to true. Pricing: ' + entry.url);
    const limit = args.limit ?? 20;
    const params = new URLSearchParams({
      maxItems: String(limit),
      maxTotalChargeUsd: String(args.max_charge_usd ?? 0.1),
      waitForFinish: '5',
    });
    let started;
    try {
      started = (await apify('acts/alaska-offgrid~' + encodeURIComponent(args.tool) + '/runs?' + params, { method: 'POST', body: args.input })).data;
    } catch (e) {
      throw new Error(e.message + ' The start request was not retried. Check your Apify runs before trying again if the connection failed.');
    }
    const deadline = Date.now() + 45000;
    try {
      let run = started;
      while (!['SUCCEEDED','FAILED','ABORTED','TIMED-OUT','TIMED_OUT'].includes(run.status) && Date.now() < deadline) {
        await sleep(2000);
        run = (await apify('actor-runs/' + encodeURIComponent(started.id))).data;
      }
      return await results(run, limit, args.format || 'json');
    } catch (e) {
      return { runId: started.id, status: 'UNKNOWN', message: redact(e.message) + ' Use get_data_run to retrieve this existing run.' };
    }
  }
  if (name === 'get_data_run') {
    if (!/^[A-Za-z0-9]{5,40}$/.test(args.run_id)) throw new Error('Invalid run ID.');
    const run = (await apify('actor-runs/' + encodeURIComponent(args.run_id))).data;
    return results(run, args.limit ?? 20, args.format || 'json');
  }
}

function send(obj) { process.stdout.write(JSON.stringify(obj) + '\n'); }
const versions = ['2025-11-25','2025-06-18','2025-03-26','2024-11-05'];

async function handle(msg) {
  if (!msg || typeof msg !== 'object' || Array.isArray(msg) || msg.jsonrpc !== '2.0' || typeof msg.method !== 'string') {
    send({ jsonrpc: '2.0', id: msg && !Array.isArray(msg) && msg.id !== undefined ? msg.id : null, error: { code: -32600, message: 'Invalid Request' } });
    return;
  }
  const notification = !Object.hasOwn(msg, 'id');
  if (notification) return;
  let result;
  switch (msg.method) {
    case 'initialize': {
      const requested = msg.params?.protocolVersion;
      result = {
        protocolVersion: versions.includes(requested) ? requested : versions[1],
        capabilities: { tools: { listChanged: false } },
        serverInfo: { name: 'public-data-desk', title: 'Public Data Desk', version: '1.0.0' },
        instructions: 'Federal contracts, grants, and healthcare provider searches are free and need no account. Other hosted tools are optional and billed through the user\'s Apify account. Always ask the user before starting a paid run.',
      };
      break;
    }
    case 'ping': result = {}; break;
    case 'tools/list': result = { tools }; break;
    case 'tools/call':
      try {
        const data = await call(msg.params?.name, msg.params?.arguments ?? {});
        result = { content: [{ type: 'text', text: JSON.stringify(data) }] };
      } catch (e) {
        result = { content: [{ type: 'text', text: redact(e?.message || e) }], isError: true };
      }
      break;
    default:
      send({ jsonrpc: '2.0', id: msg.id, error: { code: -32601, message: 'Method not found' } });
      return;
  }
  send({ jsonrpc: '2.0', id: msg.id, result });
}

if (process.argv[2] === '--call') {
  try {
    const data = await call(process.argv[3], JSON.parse(process.argv[4] || '{}'));
    console.log(JSON.stringify(data, null, 2));
  } catch (e) {
    console.error(redact(e?.message || e));
    process.exitCode = 1;
  }
} else {
  const pending = new Set();
  const rl = readline.createInterface({ input: process.stdin, crlfDelay: Infinity });
  rl.on('line', line => {
    if (!line.trim()) return;
    let msg;
    try { msg = JSON.parse(line); }
    catch { send({ jsonrpc: '2.0', id: null, error: { code: -32700, message: 'Parse error' } }); return; }
    const p = handle(msg).catch(() => send({ jsonrpc: '2.0', id: msg?.id ?? null, error: { code: -32603, message: 'Internal error' } }));
    pending.add(p);
    p.finally(() => pending.delete(p));
  });
  rl.on('close', async () => { await Promise.allSettled([...pending]); });
}
