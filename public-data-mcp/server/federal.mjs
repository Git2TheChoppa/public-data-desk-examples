export async function run(input) {
  const items = [];
  let summary = {};
  const warnings = [];
  const Actor = {
    getInput: async () => input,
    pushData: async (x) => { items.push(...(Array.isArray(x) ? x : [x])); return {}; },
    setValue: async (k, v) => { summary = v; },
    setStatusMessage: async () => {},
    init: async () => {},
    exit: async () => {},
    fail: (m) => { throw new Error(m); },
  };
  const log = {
    info() {}, debug() {},
    warning(...a) { warnings.push(a.map(String).join(' ')); },
    warn(...a) { warnings.push(a.map(String).join(' ')); },
    error(...a) { warnings.push(a.map(String).join(' ')); },
  };


const UA = 'PublicDataDesk/1.0 (+https://publicdatadesk.org)';
const SAM_EXTRACT = 'https://s3.amazonaws.com/falextracts/Contract%20Opportunities/datagov/ContractOpportunitiesFullCSV.csv';
const SAM_API = 'https://api.sam.gov/opportunities/v2/search';
const SET_ASIDES = {
    SBA: 'Total Small Business Set-Aside',
    SBP: 'Partial Small Business Set-Aside',
    '8A': '8(a) Set-Aside',
    '8AN': '8(a) Sole Source',
    HZC: 'HUBZone Set-Aside',
    HZS: 'HUBZone Sole Source',
    SDVOSBC: 'Service-Disabled Veteran-Owned Small Business Set-Aside',
    SDVOSBS: 'Service-Disabled Veteran-Owned Small Business Sole Source',
    WOSB: 'Women-Owned Small Business Set-Aside',
    WOSBSS: 'Women-Owned Small Business Sole Source',
    EDWOSB: 'Economically Disadvantaged WOSB Set-Aside',
    EDWOSBSS: 'Economically Disadvantaged WOSB Sole Source',
    LAS: 'Local Area Set-Aside',
    IEE: 'Indian Economic Enterprise',
    ISBEE: 'Indian Small Business Economic Enterprise',
    BICiv: 'Buy Indian Set-Aside',
    VSA: 'Veteran-Owned Small Business Set-Aside',
    VSS: 'Veteran-Owned Small Business Sole Source',
};
const ALIASES = {
    dod: 'defense', 'dept of defense': 'defense', 'department of defense': 'defense',
    va: 'veterans affairs', 'v.a.': 'veterans affairs',
    hhs: 'health and human services', doe: 'energy', usda: 'agriculture',
    dhs: 'homeland security', dot: 'transportation', doj: 'justice', doi: 'interior',
    gsa: 'general services administration', nasa: 'nasa',
    epa: 'environmental protection agency', sba: 'small business administration',
    nsf: 'national science foundation', nih: 'national institutes of health',
};

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const day = (offset = 0) => new Date(Date.now() + offset * 86400000).toISOString().slice(0, 10);
const list = (v) => (Array.isArray(v) ? v : String(v ?? '').split(',')).map((x) => String(x).trim()).filter(Boolean);
const val = (v) => (v === null || v === undefined || String(v).trim() === '' ? null : String(v).trim());
const num = (v) => {
    if (v === null || v === undefined || v === '') return null;
    const n = Number(String(v).replace(/[$,]/g, ''));
    return Number.isFinite(n) ? n : null;
};
function clean(raw, limit = 2000) {
    if (!raw) return '';
    return String(raw)
        .replace(/<style[\s\S]*?<\/style>/gi, ' ')
        .replace(/<script[\s\S]*?<\/script>/gi, ' ')
        .replace(/<\/?[a-z][^>]*>/gi, ' ')
        .replace(/&nbsp;|&#160;/gi, ' ').replace(/&ndash;|&#8211;/gi, '-').replace(/&mdash;|&#8212;/gi, ', ').replace(/&lt;/gi, '<').replace(/&gt;/gi, '>')
        .replace(/&quot;/gi, '"').replace(/&#39;|&apos;/gi, "'").replace(/&amp;/gi, '&')
        .replace(/[\u2014]/g, ', ')
        .replace(/\s+/g, ' ').trim().slice(0, limit);
}
function date(v) {
    const s = val(v);
    if (!s) return null;
    if (/^\d{4}-\d{2}-\d{2}/.test(s)) return s.slice(0, 10);
    const m = s.match(/^(\d{1,2})\/(\d{1,2})\/(\d{4})/);
    if (m) return m[3] + '-' + m[1].padStart(2, '0') + '-' + m[2].padStart(2, '0');
    const t = Date.parse(s.replace(/\s+[A-Z]{2,4}$/, ''));
    return Number.isFinite(t) ? new Date(t).toISOString().slice(0, 10) : null;
}
function validDate(v, name) {
    const s = String(v).trim();
    if (!/^\d{4}-\d{2}-\d{2}$/.test(s) || new Date(s + 'T00:00:00Z').toISOString().slice(0, 10) !== s)
        throw new Error(name + ' must be a valid date in YYYY-MM-DD format.');
    return s;
}
const mdy = (s) => s.slice(5, 7) + '/' + s.slice(8, 10) + '/' + s.slice(0, 4);

let secret = '';
function safeError(e) {
    let s = String(e?.message || e);
    if (secret) {
        s = s.split(secret).join('[redacted]').split(encodeURIComponent(secret)).join('[redacted]');
    }
    return s.replace(/api_key=[^&\s"']+/gi, 'api_key=[redacted]');
}

async function request(url, options = {}) {
    const label = new URL(url).host + new URL(url).pathname;
    let last;
    for (let attempt = 0; attempt < 3; attempt++) {
        try {
            const headers = { 'User-Agent': UA, Accept: 'application/json', ...(options.headers || {}) };
            const init = { method: options.method || 'GET', headers, signal: options.signal || AbortSignal.timeout(20000) };
            if (options.body !== undefined) {
                init.method = 'POST';
                headers['Content-Type'] = 'application/json';
                init.body = JSON.stringify(options.body);
            }
            const res = await fetch(url, init);
            if (!res.ok) {
                await res.body?.cancel().catch(() => {});
                const err = new Error('HTTP ' + res.status + ' from ' + label);
                err.status = res.status;
                throw err;
            }
            if (options.stream) return res;
            return await res.json();
        } catch (e) {
            last = e;
            // Do not retry SAM keyed requests automatically: the user's daily quota may be small.
            const retry = !options.noRetry && !options.signal?.aborted &&
                (!e.status || e.status === 429 || e.status >= 500);
            if (!retry || attempt === 2) break;
            await sleep(700 * (attempt + 1));
        }
    }
    throw new Error(safeError(last));
}

function configure(input) {
    let keywords = Array.isArray(input.keywords)
        ? input.keywords.map((x) => String(x).trim()).filter(Boolean)
        : list(input.keywords);
    if (input.keyword && String(input.keyword).trim()) keywords.push(String(input.keyword).trim());
    keywords = [...new Set(keywords)];
    const naics = [...new Set([...list(input.naicsCode), ...list(input.naicsCodes)])];
    for (const n of naics) if (!/^\d{2,6}$/.test(n)) throw new Error('NAICS codes must contain 2 to 6 digits: ' + n);
    const setAsides = [...new Set(list(input.setAside).concat(list(input.setAsides)))].map((x) => {
        const exact = Object.keys(SET_ASIDES).find((k) => k.toUpperCase() === x.toUpperCase());
        if (exact) return exact;
        if (x.toUpperCase() === 'ANY') return 'ANY';
        if (/^small business$/i.test(x)) return 'SBA';
        if (/^hubzone$/i.test(x)) return 'HZC';
        if (/^sdvosb$/i.test(x)) return 'SDVOSBC';
        throw new Error('Unknown set-aside code: ' + x + '. Use a SAM.gov code such as SBA, WOSB, SDVOSBC, HZC, or 8A.');
    });
    if (setAsides.includes('ANY')) {
        setAsides.splice(0, setAsides.length, ...Object.keys(SET_ASIDES));
    }
    let since = null;
    if (val(input.postedSince)) since = validDate(input.postedSince, 'postedSince');
    else {
        const raw = input.postedWithinDays ?? 30;
        const days = Number(raw);
        if (!Number.isInteger(days) || days < 0 || days > 3650) throw new Error('postedWithinDays must be an integer from 0 to 3650.');
        if (days > 0) since = day(-days);
    }
    if (since && since > day()) throw new Error('postedSince cannot be in the future.');
    return {
        keywords, naics, setAsides, since,
        agencies: [...new Set([...list(input.agency), ...list(input.agencies)])],
        state: String(input.stateCode || '').trim().toUpperCase(),
        max: Math.max(1, Math.min(500, Number(input.maxResultsPerSource) || 10)),
        details: input.includeDetails !== false,
        active: input.samActiveOnly !== false,
        includeAwards: input.samIncludeAwardNotices === true,
        sort: input.samSort || '-modifiedDate',
        min: Math.max(0, Number(input.minAwardAmount) || 0),
    };
}

function agencyMatch(text, agencies) {
    if (!agencies.length) return true;
    const hay = String(text || '').toLowerCase().replace(/\bdept\b\.?/g, 'department');
    return agencies.some((a) => {
        const q = a.toLowerCase().replace(/\bdept\b\.?/g, 'department').trim();
        if (hay.includes(q)) return true;
        if (ALIASES[q] && hay.includes(ALIASES[q])) return true;
        return false;
    });
}
function keywordMatch(text, keywords) {
    if (!keywords.length) return { matched: '' };
    const hay = String(text || '').toLowerCase();
    for (const k of keywords) {
        const terms = k.toLowerCase().split(/\s+/).filter(Boolean);
        if (terms.every((t) => hay.includes(t))) return { matched: k };
    }
    return null;
}
function matches(rec, c, extra = {}) {
    if (c.since && (!rec.postedDate || rec.postedDate < c.since)) return false;
    if (c.naics.length && !rec.naicsCodes.some((n) => c.naics.some((p) => String(n).startsWith(p)))) return false;
    if (!agencyMatch([rec.agency, rec.subAgency, extra.agency || ''].join(' '), c.agencies)) return false;
    if (c.setAsides.length && !extra.serverSetAside && !c.setAsides.includes(rec.setAsideCode)) return false;
    if (c.state && extra.stateApplicable !== false && String(rec.placeOfPerformance?.state || '').toUpperCase() !== c.state) return false;
    return true;
}
function record(fields) {
    return {
        source: null, recordType: null, id: '', solicitationOrAwardNumber: null, title: '',
        agency: null, subAgency: null, status: null, postedDate: null, dueOrEndDate: null,
        amountUsd: null, awardFloorUsd: null, awardCeilingUsd: null, recipientName: null,
        recipientUei: null, naicsCodes: [], pscOrCfda: [], setAside: null, setAsideCode: null,
        placeOfPerformance: null, contacts: [], description: '', url: '', matchedKeyword: '',
        ...fields, scrapedAt: new Date().toISOString(),
    };
}
function newest(a, b) {
    return String(b.postedDate || '').localeCompare(String(a.postedDate || '')) ||
        String(b._time || '').localeCompare(String(a._time || ''));
}
function sorter(c) {
    if (c.sort === 'responseDate') return (a, b) => String(a.dueOrEndDate || '9999').localeCompare(String(b.dueOrEndDate || '9999')) || newest(a, b);
    return newest;
}
function finalize(rows) {
    return rows.map((r) => { delete r._time; return r; });
}
// Keep only the best records while scanning, with constant memory use.
class Top {
    constructor(max, compare) { this.max = max; this.compare = compare; this.rows = []; this.ids = new Set(); }
    add(r) {
        if (!r.id || this.ids.has(r.id)) return;
        this.ids.add(r.id);
        let lo = 0, hi = this.rows.length;
        while (lo < hi) {
            const mid = (lo + hi) >>> 1;
            if (this.compare(r, this.rows[mid]) < 0) hi = mid; else lo = mid + 1;
        }
        if (lo < this.max) {
            this.rows.splice(lo, 0, r);
            if (this.rows.length > this.max) this.rows.pop();
        }
    }
}

function decodeField(s) {
    // The public SAM extract is mostly UTF-8, with some Windows-1252 fields.
    if (!/[^\x00-\x7f]/.test(s)) return s;
    const b = Buffer.from(s, 'latin1');
    try { return new TextDecoder('utf-8', { fatal: true }).decode(b); }
    catch { return new TextDecoder('windows-1252').decode(b); }
}

async function* csvRows(response) {
    let field = '', row = [], quoted = false, quotePending = false, atStart = true;
    const reader = response.body.getReader();
    let headers = null;
    try {
        while (true) {
            const { done, value } = await reader.read();
            const chunk = done ? '' : Buffer.from(value).toString('latin1');
            let segment = 0;
            for (let i = 0; i < chunk.length; i++) {
                const ch = chunk.charCodeAt(i);
                if (quotePending) {
                    quotePending = false;
                    if (ch === 34) {
                        field += '"';
                        segment = i + 1;
                        continue;
                    }
                    quoted = false;
                }
                if (ch === 34) {
                    if (quoted) {
                        field += chunk.slice(segment, i);
                        segment = i + 1;
                        quotePending = true;
                    } else if (atStart && field === '' && segment === i) {
                        quoted = true;
                        atStart = false;
                        segment = i + 1;
                    }
                    continue;
                }
                if (!quoted && (ch === 44 || ch === 10 || ch === 13)) {
                    field += chunk.slice(segment, i);
                    segment = i + 1;
                    row.push(field);
                    field = '';
                    atStart = true;
                    if (ch !== 44) {
                        if (!(row.length === 1 && row[0] === '')) {
                            if (!headers) headers = row.map((h) => decodeField(h).replace(/^\u00ef\u00bb\u00bf|^\ufeff/, ''));
                            else {
                                const obj = {};
                                for (let j = 0; j < headers.length; j++) obj[headers[j]] = row[j] ?? '';
                                yield obj;
                            }
                        }
                        row = [];
                    }
                } else {
                    atStart = false;
                }
            }
            field += chunk.slice(segment);
            if (done) break;
        }
        if (field || row.length) {
            row.push(field);
            if (headers) {
                const obj = {};
                for (let j = 0; j < headers.length; j++) obj[headers[j]] = row[j] ?? '';
                yield obj;
            }
        }
    } finally {
        await reader.cancel().catch(() => {});
    }
}

function samAllowed(r, c, active) {
    if (c.active && String(active || '').toLowerCase() === 'no') return false;
    if (c.active && r.dueOrEndDate && r.dueOrEndDate < day()) return false;
    if (!c.includeAwards && /award notice/i.test(r.status || '')) return false;
    if (c.min && r.amountUsd !== null && r.amountUsd < c.min) return false;
    return true;
}

async function samExtract(c, notes) {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), 180000);
    const top = new Top(c.max, sorter(c));
    let scanned = 0, bytes = 0, complete = false;
    const started = Date.now();
    let previous = null, descending = true;
    try {
        const res = await request(SAM_EXTRACT, { stream: true, signal: controller.signal, headers: { Accept: '*/*' } });
        const modified = res.headers.get('last-modified');
        for await (const raw of csvRows(res)) {
            scanned++;
            const posted = date(raw.PostedDate);
            // Allow same-day variations; stop only when the file has passed the requested date window.
            if (previous && posted && posted > previous) {
                const gap = (Date.parse(posted) - Date.parse(previous)) / 86400000;
                if (gap > 2) descending = false;
            }
            if (posted) previous = posted;
            if (c.since && posted && posted < c.since) {
                if (descending && (Date.parse(c.since) - Date.parse(posted)) / 86400000 > 3) {
                    complete = true;
                    break;
                }
                continue;
            }
            const type = val(raw.Type);
            if (!c.includeAwards && /award notice/i.test(type || '')) continue;
            const deadline = date(raw.ResponseDeadLine);
            if (c.active && (String(raw.Active).toLowerCase() !== 'yes' || (deadline && deadline < day()))) continue;
            if (c.setAsides.length && !c.setAsides.includes(String(raw.SetASideCode || '').trim())) {
                // The code is case-insensitive in user input; normalize before comparing.
                const code = Object.keys(SET_ASIDES).find((k) => k.toLowerCase() === String(raw.SetASideCode || '').trim().toLowerCase());
                if (!code || !c.setAsides.includes(code)) continue;
            }
            const naics = list(String(raw.NaicsCode || '').replace(/[;|]/g, ','));
            if (c.naics.length && !naics.some((n) => c.naics.some((p) => n.startsWith(p)))) continue;
            if (c.state && String(raw.PopState || '').trim().toUpperCase() !== c.state) continue;
            const agencyText = [raw['Department/Ind.Agency'], raw['Sub-Tier'], raw.Office].map((x) => decodeField(x || '')).join(' ');
            if (!agencyMatch(agencyText, c.agencies)) continue;
            const title = decodeField(raw.Title || '');
            const desc = decodeField(raw.Description || '');
            const km = keywordMatch([title, desc, raw['Sol#'], raw.NaicsCode].join(' '), c.keywords);
            if (!km) continue;
            const d = (k) => val(decodeField(raw[k] || ''));
            const code0 = d('SetASideCode');
            const code = Object.keys(SET_ASIDES).find((k) => k.toLowerCase() === String(code0 || '').toLowerCase()) || code0;
            const contacts = [];
            if (c.details) {
                for (const [prefix, kind] of [['PrimaryContact', 'primary'], ['SecondaryContact', 'secondary']]) {
                    const contact = { type: kind, name: d(prefix + 'Fullname'), email: d(prefix + 'Email'), phone: d(prefix + 'Phone') };
                    if (contact.name || contact.email || contact.phone) contacts.push(contact);
                }
            }
            const id = d('NoticeId');
            const r = record({
                source: 'sam_gov', recordType: /award notice/i.test(type || '') ? 'award_notice' : 'contract_opportunity',
                id: id || '', solicitationOrAwardNumber: d('Sol#') || d('AwardNumber'),
                title: clean(title, 500), agency: d('Department/Ind.Agency'),
                subAgency: d('Sub-Tier'), status: type, postedDate: posted, dueOrEndDate: deadline,
                amountUsd: num(raw['Award$']), recipientName: d('Awardee'),
                naicsCodes: naics, pscOrCfda: list(d('ClassificationCode')),
                setAside: SET_ASIDES[code] || (code === 'NONE' ? null : d('SetASide')),
                setAsideCode: code === 'NONE' ? null : code,
                placeOfPerformance: d('PopCity') || d('PopState') || d('PopCountry')
                    ? { city: d('PopCity'), state: d('PopState'), zip: d('PopZip'), country: d('PopCountry') } : null,
                contacts, description: clean(desc), url: 'https://sam.gov/opp/' + encodeURIComponent(id || '') + '/view',
                matchedKeyword: km.matched, _time: d('PostedDate') || '',
            });
            if (samAllowed(r, c, raw.Active)) top.add(r);
        }
        if (!complete) complete = true;
        return { rows: finalize(top.rows), details: { mode: 'public_daily_extract', scanned, lastModified: modified, complete } };
    } catch (e) {
        if (top.rows.length && controller.signal.aborted) {
            notes.push('SAM.gov extract scan reached its time limit; results are partial.');
            return { rows: finalize(top.rows), details: { mode: 'public_daily_extract', scanned, complete: false } };
        }
        throw e;
    } finally {
        clearTimeout(timer);
        controller.abort();
    }
}

function place(p) {
    if (!p) return null;
    const get = (x) => x && typeof x === 'object' ? val(x.code || x.name) : val(x);
    return { city: get(p.city), state: get(p.state), zip: val(p.zip), country: get(p.country) };
}

async function samApi(c, notes) {
    const top = new Top(c.max, sorter(c));
    const oldest = day(-364);
    let from = c.since || oldest;
    if (from < oldest) {
        from = oldest;
        notes.push('The keyed SAM.gov API supports at most one year per search; the start date was limited to the past 364 days.');
    }
    const limit = 1000;
    let scanned = 0, requests = 0;
    for (let page = 0; page < 5; page++) {
        const params = new URLSearchParams({
            api_key: secret, postedFrom: mdy(from), postedTo: mdy(day()),
            limit: String(limit), offset: String(page),
        });
        if (c.state) params.set('state', c.state);
        if (c.naics.length === 1 && c.naics[0].length === 6) params.set('ncode', c.naics[0]);
        if (c.setAsides.length === 1) params.set('typeOfSetAside', c.setAsides[0]);
        if (c.agencies.length === 1) params.set('organizationName', ALIASES[c.agencies[0].toLowerCase()] || c.agencies[0]);
        let data;
        try {
            data = await request(SAM_API + '?' + params, { noRetry: true });
        } catch (e) {
            if (!requests) throw new Error('SAM.gov API request failed. Check your API key and remaining daily quota. ' + safeError(e));
            notes.push('SAM.gov API pagination stopped: ' + safeError(e));
            return { rows: finalize(top.rows), details: { mode: 'official_api', scanned, requests, complete: false } };
        }
        requests++;
        const rows = Array.isArray(data.opportunitiesData) ? data.opportunitiesData : [];
        for (const x of rows) {
            scanned++;
            const orgs = String(x.fullParentPathName || '').split('.').filter(Boolean);
            const code0 = val(x.setAsideCode || x.typeOfSetAside);
            const code = Object.keys(SET_ASIDES).find((k) => k.toLowerCase() === String(code0 || '').toLowerCase()) || code0;
            const description = x.description && !/^https?:\/\//i.test(x.description) ? clean(x.description) : '';
            const km = keywordMatch([x.title, description, x.solicitationNumber, x.naicsCode].join(' '), c.keywords);
            if (!km) continue;
            const rawNaics = [x.naicsCode, ...(Array.isArray(x.naicsCodes) ? x.naicsCodes : [])].filter(Boolean).map(String);
            const r = record({
                source: 'sam_gov', recordType: /award notice/i.test(x.type || '') ? 'award_notice' : 'contract_opportunity',
                id: String(x.noticeId || ''), solicitationOrAwardNumber: val(x.solicitationNumber),
                title: clean(x.title, 500), agency: val(x.department) || val(orgs[0]),
                subAgency: val(x.subTier) || val(orgs[1]), status: val(x.type),
                postedDate: date(x.postedDate), dueOrEndDate: date(x.responseDeadLine || x.reponseDeadLine),
                amountUsd: num(x.award?.amount), recipientName: val(x.award?.awardee?.name),
                recipientUei: val(x.award?.awardee?.ueiSAM), naicsCodes: [...new Set(rawNaics)],
                pscOrCfda: val(x.classificationCode) ? [String(x.classificationCode)] : [],
                setAside: SET_ASIDES[code] || val(x.setAside || x.typeOfSetAsideDescription),
                setAsideCode: code === 'NONE' ? null : code, placeOfPerformance: place(x.placeOfPerformance),
                contacts: c.details && Array.isArray(x.pointOfContact) ? x.pointOfContact.map((p) => ({
                    type: val(p.type) || 'primary', name: val(p.fullName || p.fullname), email: val(p.email), phone: val(p.phone),
                })).filter((p) => p.name || p.email || p.phone) : [],
                description, url: 'https://sam.gov/opp/' + encodeURIComponent(x.noticeId || '') + '/view',
                matchedKeyword: km.matched, _time: String(x.postedDate || ''),
            });
            if (samAllowed(r, c, x.active) && matches(r, c, { agency: orgs.join(' ') })) top.add(r);
        }
        if (rows.length < limit || (page + 1) * limit >= Number(data.totalRecords ?? Infinity))
            return { rows: finalize(top.rows), details: { mode: 'official_api', scanned, requests, complete: true } };
    }
    notes.push('SAM.gov API scan stopped after 5 requests to conserve your daily quota. Narrow the filters or use the public daily extract for a broader search.');
    return { rows: finalize(top.rows), details: { mode: 'official_api', scanned, requests, complete: false } };
}

async function grants(c, input, notes) {
    if (c.naics.length || c.setAsides.length || c.state) {
        const reason = 'Grants.gov opportunities do not publish NAICS codes, contract set-asides, or a single place-of-performance state. This source was skipped because one of those filters is active.';
        notes.push(reason);
        return { rows: [], details: { skipped: true, reason } };
    }
    const statuses = Array.isArray(input.grantsStatuses) && input.grantsStatuses.length ? input.grantsStatuses : ['posted'];
    const top = new Top(c.max, newest);
    const queries = c.keywords.length ? c.keywords : [''];
    let scanned = 0, complete = true;
    const size = 1000;
    for (const kw of queries) {
        for (let start = 0; start < 10000; start += size) {
            const res = await request('https://api.grants.gov/v1/api/search2', {
                body: { keyword: kw, oppStatuses: statuses.join('|'), rows: size, startRecordNum: start, sortBy: 'openDate|desc' },
            });
            if (res.errorcode) throw new Error('Grants.gov search failed: ' + String(res.msg || res.errorcode));
            const hits = res.data?.oppHits || [];
            const parentAgencies = new Map();
            for (const group of res.data?.agencies || []) {
                parentAgencies.set(group.value, group.label);
                for (const sub of group.subAgencyOptions || []) parentAgencies.set(sub.value, group.label);
            }
            let allOld = hits.length > 0;
            for (const h of hits) {
                scanned++;
                const posted = date(h.openDate);
                if (!c.since || !posted || posted >= c.since) allOld = false;
                if (c.since && (!posted || posted < c.since)) continue;
                const due = date(h.closeDate);
                if (c.active && due && due < day()) continue;
                const r = record({
                    source: 'grants_gov', recordType: 'grant_opportunity', id: String(h.id || ''),
                    solicitationOrAwardNumber: val(h.number), title: clean(h.title, 500),
                    agency: val(h.agency || h.agencyCode), subAgency: val(h.agencyCode),
                    status: val(h.oppStatus), postedDate: posted, dueOrEndDate: due,
                    pscOrCfda: Array.isArray(h.cfdaList) ? h.cfdaList.map(String) : [],
                    url: 'https://www.grants.gov/search-results-detail/' + encodeURIComponent(h.id),
                    matchedKeyword: kw,
                });
                const agencyCode = String(h.agencyCode || '');
                const parent = parentAgencies.get(agencyCode) || parentAgencies.get(agencyCode.split('-')[0]) || '';
                if (matches(r, c, { agency: parent + ' ' + agencyCode })) top.add(r);
            }
            if (hits.length < size || start + hits.length >= Number(res.data?.hitCount || 0) || allOld) break;
            if (start + size >= 10000) complete = false;
            // Minimum funding requires grant details. Gather enough recent candidates to filter.
        }
    }
    let candidates = top.rows;
    if ((c.details || c.min > 0) && candidates.length) {
        let next = 0;
        await Promise.all(Array.from({ length: Math.min(5, candidates.length) }, async () => {
            while (next < candidates.length) {
                const r = candidates[next++];
                try {
                    const res = await request('https://api.grants.gov/v1/api/fetchOpportunity', { body: { opportunityId: Number(r.id) } });
                    const d = res.data || {};
                    const s = d.synopsis || d.forecast || {};
                    r.awardFloorUsd = num(s.awardFloor);
                    r.awardCeilingUsd = num(s.awardCeiling);
                    r.amountUsd = r.awardCeilingUsd ?? num(s.estimatedFunding) ?? r.awardFloorUsd;
                    r.description = clean(s.synopsisDesc || s.forecastDesc || '');
                    const contact = {
                        type: 'grant_contact', name: clean(s.agencyContactName || s.agencyName || '', 300) || null,
                        email: val(s.agencyContactEmail), phone: val(s.agencyContactPhone),
                    };
                    if (contact.name || contact.email || contact.phone) r.contacts = [contact];
                } catch (e) {
                    log.warning('Grants.gov detail unavailable for ' + r.id + ': ' + safeError(e));
                }
            }
        }));
        if (c.min > 0) {
            candidates = candidates.filter((r) => r.amountUsd !== null && r.amountUsd >= c.min);
            notes.push('The minimum funding filter for Grants.gov is applied to the newest matching grants after retrieving their details.');
        }
    }
    if (!complete) notes.push('Grants.gov scan reached its pagination limit. Add keywords to narrow the search.');
    return { rows: finalize(candidates), details: { scanned, complete } };
}

async function resolveAgencies(c, notes) {
    if (!c.agencies.length) return null;
    const out = [];
    let topAgencies = null;
    try {
        topAgencies = (await request('https://api.usaspending.gov/api/v2/references/toptier_agencies/')).results || [];
    } catch (e) {
        notes.push('USAspending agency directory was unavailable; agency filtering will use returned award records.');
    }
    for (const a of c.agencies) {
        const found = (topAgencies || []).filter((x) => {
            const q = a.toLowerCase();
            const expanded = ALIASES[q] || q;
            const name = String(x.agency_name || '').toLowerCase();
            if (q === 'department of defense' || q === 'dept of defense' || q === 'dod') return name === 'department of defense';
            return String(x.abbreviation || '').toLowerCase() === q || name.includes(expanded);
        });
        if (found.length && found.length <= 20) {
            for (const x of found) out.push({ type: 'awarding', tier: 'toptier', name: x.agency_name });
        } else if (/^department of the (army|navy|air force)$/i.test(a)) {
            const name = a.replace(/\b[a-z]/g, (ch, i) => ch).trim();
            const part = name.split(/\s+/).pop().toLowerCase();
            out.push({ type: 'awarding', tier: 'subtier', name: 'Department of the ' + part[0].toUpperCase() + part.slice(1) });
        } else {
            return null;
        }
    }
    return out;
}

async function usa(c, input, notes) {
    const categories = [];
    const type = input.usaspendingAwardTypes || 'contracts';
    if (!['contracts', 'grants', 'all'].includes(type)) throw new Error('Invalid USAspending award category.');
    if (type === 'contracts' || type === 'all') categories.push('contracts');
    if (type === 'grants' || type === 'all') categories.push('grants');
    const explicitStart = val(input.usaspendingStartDate) ? validDate(input.usaspendingStartDate, 'usaspendingStartDate') : null;
    let start = explicitStart || day(-30);
    if (c.since && c.since > start) start = explicitStart && !input.postedSince && input.postedWithinDays === undefined ? explicitStart : c.since;
    const end = val(input.usaspendingEndDate) ? validDate(input.usaspendingEndDate, 'usaspendingEndDate') : day();
    if (start > end) throw new Error('USAspending start date is after its end date.');
    const agencies = await resolveAgencies(c, notes);
    const top = new Top(c.max, newest);
    let scanned = 0, complete = true;
    const queries = c.keywords.length ? c.keywords : [''];

    for (const category of categories) {
        if (category === 'grants' && (c.naics.length || c.setAsides.length)) {
            notes.push('USAspending grant awards were skipped because NAICS and set-aside filters apply to contracts.');
            continue;
        }
        for (const kw of queries) {
            let scannedMatches = 0;
            for (let page = 1; page <= 10; page++) {
                const filters = {
                    award_type_codes: category === 'contracts' ? ['A', 'B', 'C', 'D'] : ['02', '03', '04', '05'],
                    time_period: [{ start_date: start, end_date: end, date_type: 'new_awards_only' }],
                };
                if (kw) filters.keywords = [kw];
                if (c.min > 0) filters.award_amounts = [{ lower_bound: c.min }];
                if (c.state) filters.place_of_performance_locations = [{ country: 'USA', state: c.state }];
                if (c.naics.length) filters.naics_codes = { require: c.naics };
                if (c.setAsides.length) filters.set_aside_type_codes = c.setAsides;
                if (agencies) filters.agencies = agencies;
                const fields = ['Award ID', 'Recipient Name', 'Recipient UEI', 'Award Amount', 'Start Date', 'End Date',
                    'Awarding Agency', 'Awarding Sub Agency', 'Description', 'Place of Performance State Code',
                    'Place of Performance Country Code', 'Base Obligation Date'];
                if (category === 'contracts') fields.push('NAICS', 'Contract Award Type');
                else fields.push('CFDA Number', 'Assistance Listings');
                const limit = agencies || !c.agencies.length ? Math.min(100, Math.max(c.max, 10)) : 100;
                const res = await request('https://api.usaspending.gov/api/v2/search/spending_by_award/', {
                    body: { fields, filters, limit, page, sort: 'Base Obligation Date', order: 'desc' },
                });
                const rows = res.results || [];
                for (const x of rows) {
                    scanned++;
                    const id = val(x.generated_internal_id || x['Award ID'] || x.internal_id) || '';
                    const st = val(x['Place of Performance State Code']);
                    const country = val(x['Place of Performance Country Code']);
                    const naics = val(x.NAICS?.code || x['NAICS Code']);
                    const single = c.setAsides.length === 1 ? c.setAsides[0] : null;
                    const r = record({
                        source: 'usaspending', recordType: category === 'contracts' ? 'federal_award' : 'grant_award',
                        id, solicitationOrAwardNumber: val(x['Award ID']),
                        title: clean(x.Description || ('Federal Award ' + (x['Award ID'] || id)), 180),
                        agency: val(x['Awarding Agency']), subAgency: val(x['Awarding Sub Agency']),
                        status: val(x['Contract Award Type']) || 'Awarded',
                        postedDate: date(x['Base Obligation Date'] || x['Start Date']),
                        dueOrEndDate: date(x['End Date']), amountUsd: num(x['Award Amount']),
                        recipientName: val(x['Recipient Name']), recipientUei: val(x['Recipient UEI']),
                        naicsCodes: naics ? [naics] : [],
                        pscOrCfda: val(x['CFDA Number']) ? [String(x['CFDA Number'])] : [],
                        setAside: single ? SET_ASIDES[single] : c.setAsides.length ? 'Matches selected set-aside filters' : null,
                        setAsideCode: single,
                        placeOfPerformance: st || country ? { city: null, state: st, zip: null, country } : null,
                        description: clean(x.Description),
                        url: x.generated_internal_id ? 'https://www.usaspending.gov/award/' + encodeURIComponent(x.generated_internal_id) : 'https://www.usaspending.gov/search',
                        matchedKeyword: kw,
                    });
                    const check = { ...c, since: c.since && explicitStart && !input.postedSince && input.postedWithinDays === undefined ? null : c.since };
                    // An agency resolved to a top-level department is filtered by the official API.
                    if (agencies) check.agencies = [];
                    if (!matches(r, check, { serverSetAside: c.setAsides.length > 0 })) continue;
                    top.add(r);
                    scannedMatches++;
                }
                if (!res.page_metadata?.hasNext || rows.length < limit) break;
                if (top.rows.length >= c.max) {
                    const oldest = top.rows[top.rows.length - 1].postedDate || '';
                    const last = rows.length ? date(rows[rows.length - 1]['Base Obligation Date']) || '' : '';
                    if (last && last <= oldest) break;
                }
                if (page === 10) complete = false;
            }
        }
    }
    if (!complete) notes.push('USAspending scan reached its pagination limit. Narrow the filters to search more precisely.');
    return { rows: finalize(top.rows), details: { scanned, complete, startDate: start, endDate: end } };
}

async function main() {
    const input = (await Actor.getInput()) || {};
    const c = configure(input);
    secret = String(input.samApiKey || '').trim();
    const sources = Array.isArray(input.sources) && input.sources.length ? [...new Set(input.sources)] : ['sam_gov', 'grants_gov', 'usaspending'];
    for (const s of sources) if (!['sam_gov', 'grants_gov', 'usaspending'].includes(s)) throw new Error('Unknown source: ' + s);
    const errors = [], notes = [], details = {};
    const bySource = { sam_gov: 0, grants_gov: 0, usaspending: 0 };

    const fetched = await Promise.all(sources.map(async (s) => {
        try {
            let result;
            if (s === 'sam_gov') result = secret ? await samApi(c, notes) : await samExtract(c, notes);
            if (s === 'grants_gov') result = await grants(c, input, notes);
            if (s === 'usaspending') result = await usa(c, input, notes);
            details[s] = result.details;
            log.info(s + ' returned ' + result.rows.length + ' records.');
            return { s, rows: result.rows };
        } catch (e) {
            const message = safeError(e);
            errors.push({ source: s, message });
            log.error(s + ' failed: ' + message);
            return { s, rows: [] };
        }
    }));
    let total = 0, limitReached = false;
    outer: for (const { s, rows } of fetched) {
        for (const r of rows) {
            const charge = await Actor.pushData(r, 'record-scraped');
            total++;
            bySource[s]++;
            if (charge?.eventChargeLimitReached) {
                limitReached = true;
                log.info('Maximum charge reached; stopping.');
                break outer;
            }
        }
    }
    for (const n of notes) log.info(n);
    await Actor.setValue('OUTPUT', {
        totalRecords: total, bySource, errors, notes, details,
        chargeLimitReached: limitReached, completedAt: new Date().toISOString(),
    });
    const message = 'Saved ' + total + ' federal records.' + (errors.length ? ' ' + errors.length + ' source(s) reported an error; see OUTPUT.' : '');
    await Actor.setStatusMessage(message);
    if (!total && errors.length) throw new Error('No records collected. ' + errors.map((e) => e.source + ': ' + e.message).join('; '));
}

await main();

return { items, summary, warnings };
}
