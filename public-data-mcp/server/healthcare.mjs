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


const NPI_API_BASE = 'https://npiregistry.cms.hhs.gov/api/';
const USER_AGENT = 'PublicDataDesk-NPI-Scraper/1.0';
const MAX_CMS_LIMIT = 200;
const MAX_CMS_SKIP = 1000; // CMS API v2.1 caps skip at 1000 (1,200 results per single query)

function cleanStr(val) {
    if (val === null || val === undefined) return null;
    const s = String(val).trim();
    if (!s || s === '--' || s === 'null' || s === 'undefined') return null;
    return s;
}

function formatAddress(addr) {
    if (!addr) return null;
    const parts = [cleanStr(addr.address_1), cleanStr(addr.address_2)].filter(Boolean);
    return parts.length ? parts.join(', ') : null;
}

function formatPostal(zip) {
    const z = cleanStr(zip);
    if (!z) return null;
    if (z.length === 9 && /^\d{9}$/.test(z)) {
        return `${z.slice(0, 5)}-${z.slice(5)}`;
    }
    return z;
}

function formatPhone(phone) {
    const p = cleanStr(phone);
    if (!p) return null;
    const digits = p.replace(/\D/g, '');
    if (digits.length === 10) {
        return `${digits.slice(0, 3)}-${digits.slice(3, 6)}-${digits.slice(6)}`;
    }
    return p;
}

function normalizeProvider(raw) {
    const npi = cleanStr(raw.number);
    const enumType = cleanStr(raw.enumeration_type) || 'NPI-1';
    const isOrg = enumType === 'NPI-2';
    const basic = raw.basic || {};
    const addresses = Array.isArray(raw.addresses) ? raw.addresses : [];
    const taxonomies = Array.isArray(raw.taxonomies) ? raw.taxonomies : [];
    const otherNames = Array.isArray(raw.other_names) ? raw.other_names : [];
    const identifiers = Array.isArray(raw.identifiers) ? raw.identifiers : [];
    const endpoints = Array.isArray(raw.endpoints) ? raw.endpoints : [];
    const practiceLocations = Array.isArray(raw.practiceLocations) ? raw.practiceLocations : [];

    const locAddr = addresses.find((a) => a.address_purpose === 'LOCATION') || addresses[0] || null;
    const mailAddr = addresses.find((a) => a.address_purpose === 'MAILING') || null;
    const primaryTax = taxonomies.find((t) => t.primary) || taxonomies[0] || null;

    const firstName = cleanStr(basic.first_name);
    const middleName = cleanStr(basic.middle_name);
    const lastName = cleanStr(basic.last_name);
    const credential = cleanStr(basic.credential);
    const orgName = cleanStr(basic.organization_name);

    const dbaEntry = otherNames.find((o) => o.organization_name || o.last_name);
    const dbaName = dbaEntry
        ? cleanStr(dbaEntry.organization_name) ||
          [cleanStr(dbaEntry.first_name), cleanStr(dbaEntry.last_name)].filter(Boolean).join(' ') ||
          null
        : null;

    const individualName = [cleanStr(basic.name_prefix), firstName, middleName, lastName, cleanStr(basic.name_suffix)]
        .filter(Boolean)
        .join(' ');
    const displayName = isOrg ? orgName || dbaName || npi : individualName || orgName || npi;

    const authOfficialName = [
        cleanStr(basic.authorized_official_name_prefix),
        cleanStr(basic.authorized_official_first_name),
        cleanStr(basic.authorized_official_middle_name),
        cleanStr(basic.authorized_official_last_name),
        cleanStr(basic.authorized_official_name_suffix),
    ]
        .filter(Boolean)
        .join(' ') || null;

    const practicePhone = formatPhone(locAddr?.telephone_number);
    const practiceFax = formatPhone(locAddr?.fax_number);
    const mailingPhone = formatPhone(mailAddr?.telephone_number);
    const mailingFax = formatPhone(mailAddr?.fax_number);
    const authorizedOfficialPhone = formatPhone(basic.authorized_official_telephone_number);

    const statusCode = cleanStr(basic.status);
    const status = statusCode === 'A' ? 'Active' : statusCode === 'D' ? 'Deactivated' : statusCode;

    return {
        npi,
        enumerationType: enumType,
        entityType: isOrg ? 'Organization' : 'Individual',
        status,
        statusCode,
        displayName,
        organizationName: orgName,
        dbaName,
        firstName,
        middleName,
        lastName,
        credential,
        gender: cleanStr(basic.sex || basic.gender),
        soleProprietor: cleanStr(basic.sole_proprietor),
        organizationalSubpart: cleanStr(basic.organizational_subpart),
        primarySpecialty: cleanStr(primaryTax?.desc),
        primaryTaxonomyCode: cleanStr(primaryTax?.code),
        primaryLicenseNumber: cleanStr(primaryTax?.license),
        primaryLicenseState: cleanStr(primaryTax?.state),
        allTaxonomies: taxonomies.map((t) => ({
            code: cleanStr(t.code),
            description: cleanStr(t.desc),
            license: cleanStr(t.license),
            state: cleanStr(t.state),
            primary: Boolean(t.primary),
        })),
        practiceAddress: formatAddress(locAddr),
        practiceCity: cleanStr(locAddr?.city),
        practiceState: cleanStr(locAddr?.state),
        practicePostalCode: formatPostal(locAddr?.postal_code),
        practiceCountry: cleanStr(locAddr?.country_code),
        practicePhone,
        practiceFax,
        mailingAddress: formatAddress(mailAddr),
        mailingCity: cleanStr(mailAddr?.city),
        mailingState: cleanStr(mailAddr?.state),
        mailingPostalCode: formatPostal(mailAddr?.postal_code),
        mailingPhone,
        mailingFax,
        authorizedOfficialName: authOfficialName,
        authorizedOfficialTitle: cleanStr(basic.authorized_official_title_or_position),
        authorizedOfficialCredential: cleanStr(basic.authorized_official_credential),
        authorizedOfficialPhone,
        endpoints: endpoints.map((e) => ({
            type: cleanStr(e.endpointType),
            endpoint: cleanStr(e.endpoint),
            description: cleanStr(e.endpointDescription),
            affiliation: cleanStr(e.affiliationName),
            use: cleanStr(e.useDescription),
        })),
        otherIdentifiers: identifiers.map((id) => ({
            code: cleanStr(id.code),
            description: cleanStr(id.desc),
            identifier: cleanStr(id.identifier),
            state: cleanStr(id.state),
            issuer: cleanStr(id.issuer),
        })),
        additionalPracticeLocationsCount: practiceLocations.length,
        enumerationDate: cleanStr(basic.enumeration_date),
        lastUpdated: cleanStr(basic.last_updated),
        certificationDate: cleanStr(basic.certification_date),
        nppesProfileUrl: npi ? `https://npiregistry.cms.hhs.gov/provider-view/${npi}` : null,
        source: 'CMS NPPES NPI Registry API v2.1',
    };
}

async function fetchNpiPage(params, maxRetries = 3) {
    const url = NPI_API_BASE + '?' + new URLSearchParams({ version: '2.1', ...params }).toString();
    let lastError;
    for (let attempt = 1; attempt <= maxRetries; attempt++) {
        let retry = true;
        try {
            const res = await fetch(url, {
                headers: { Accept: 'application/json', 'User-Agent': USER_AGENT },
                signal: AbortSignal.timeout(15000),
            });
            if (!res.ok) {
                retry = res.status === 429 || res.status >= 500;
                throw new Error('CMS NPI Registry API returned HTTP ' + res.status + '.');
            }
            const data = await res.json();
            if (Array.isArray(data.Errors) && data.Errors.length) {
                retry = false;
                throw new Error('CMS NPI Registry API: ' + data.Errors.map((e) => e.description || JSON.stringify(e)).join('; '));
            }
            return data;
        } catch (err) {
            lastError = err;
            if (!retry || attempt === maxRetries) break;
            await new Promise((r) => setTimeout(r, 500 * attempt));
        }
    }
    throw lastError;
}

function values(v) {
    if (v === null || v === undefined) return [];
    return [...new Set((Array.isArray(v) ? v : String(v).split(',')).map((x) => String(x).trim()).filter(Boolean))];
}

const TAXONOMY_ALIASES = {
    cardiology: ['Cardiovascular Disease', 'Cardiology*'],
    cardiologist: ['Cardiovascular Disease', 'Cardiology*'],
    cardiologists: ['Cardiovascular Disease', 'Cardiology*'],
    dentist: ['Dentist'],
    dentists: ['Dentist'],
    dermatologist: ['Dermatology'],
    dermatologists: ['Dermatology'],
};

function buildQueryList(input) {
    if (values(input.npiNumbers).length) {
        const numbers = values(input.npiNumbers);
        for (const n of numbers) if (!/^\d{10}$/.test(n)) throw new Error('Each NPI number must contain exactly 10 digits.');
        return numbers.map((number) => ({ number }));
    }
    const states = values(input.states ?? input.state).map((s) => s.toUpperCase());
    for (const s of states) if (!/^[A-Z]{2}$/.test(s)) throw new Error('Use two-letter state codes, such as AK or TX.');
    const taxonomies = [...new Set(values(input.taxonomies ?? input.taxonomy).flatMap((t) => TAXONOMY_ALIASES[t.toLowerCase()] || [t]))];
    const cities = values(input.cities ?? input.city);
    const postalCodes = values(input.postalCodes);
    const orgNames = values(input.organizationNames);
    const firstName = cleanStr(input.firstName);
    const lastName = cleanStr(input.lastName);
    const name = cleanStr(input.name);
    let enumType = ['NPI-1', 'NPI-2'].includes(input.enumerationType) ? input.enumerationType : null;
    const names = [];

    if (name) {
        const parts = name.split(/\s+/);
        if (enumType !== 'NPI-2' && !orgNames.length) {
            if (parts.length === 1) names.push({ last_name: name, enumeration_type: 'NPI-1' });
            else names.push({ first_name: parts[0], last_name: parts[parts.length - 1], enumeration_type: 'NPI-1' });
        }
        if (enumType !== 'NPI-1' && !firstName && !lastName) {
            names.push({ organization_name: name.endsWith('*') ? name : name + '*', enumeration_type: 'NPI-2' });
        }
    } else {
        names.push({});
        if (orgNames.length) {
            names.length = 0;
            for (const org of orgNames) names.push({ organization_name: org });
        }
    }

    const queries = [];
    for (const state of states.length ? states : [null])
    for (const taxonomy of taxonomies.length ? taxonomies : [null])
    for (const city of cities.length ? cities : [null])
    for (const postal of postalCodes.length ? postalCodes : [null])
    for (const nm of names) {
        const q = { ...nm };
        if (enumType) q.enumeration_type = enumType;
        if (state) q.state = state;
        if (taxonomy) q.taxonomy_description = taxonomy;
        if (city) q.city = city;
        if (postal) q.postal_code = postal;
        if (state || city || postal) q.address_purpose = 'LOCATION';
        if (firstName) q.first_name = firstName;
        if (lastName) q.last_name = lastName;
        if (Object.keys(q).some((k) => k !== 'enumeration_type')) queries.push(q);
    }
    if (queries.length > 500) throw new Error('Too many filter combinations. Use fewer states, cities, specialties, or names in one run.');
    return queries;
}

function patternMatch(actual, pattern) {
    const a = String(actual || '').trim().toUpperCase();
    const p = String(pattern || '').trim().toUpperCase();
    return p.endsWith('*') ? a.startsWith(p.slice(0, -1)) : a === p;
}


try {
    let input = (await Actor.getInput()) || {};
    if (!Object.keys(input).length || (Object.keys(input).length === 1 && 'helloWorld' in input)) {
        input = { states: ['AK'], taxonomies: ['Cardiovascular Disease'], enumerationType: 'NPI-1', maxResults: 20 };
    }
    const queries = buildQueryList(input);
    if (!queries.length) throw new Error('Enter at least one filter: state, city, specialty, provider name, or NPI number.');
    const maxResults = Math.min(Math.max(Number(input.maxResults) || 20, 1), 10000);
    const onlyActive = input.onlyActive !== false;
    const requirePhone = Boolean(input.requirePhone);
    const seen = new Set();
    let totalPushed = 0, totalApiRequests = 0, filteredOut = 0;
    let stoppedByChargeLimit = false;
    const warnings = [];

    for (const q of queries) {
        if (totalPushed >= maxResults || stoppedByChargeLimit) break;
        const exact = Boolean(q.number);
        for (let skip = 0; skip <= MAX_CMS_SKIP && totalPushed < maxResults; ) {
            const remaining = maxResults - totalPushed;
            // Keep full pages consistent when local filtering removes records.
            const limit = exact ? 1 : Math.min(MAX_CMS_LIMIT, Math.max(remaining, 50));
            const params = { ...q, limit: String(limit), ...(exact ? {} : { skip: String(skip) }) };
            let data;
            try {
                data = await fetchNpiPage(params);
                totalApiRequests++;
            } catch (e) {
                const unknownTaxonomy = /No taxonomy codes found/i.test(e.message);
                if (unknownTaxonomy && queries.length > 1) {
                    warnings.push(q.taxonomy_description + ': ' + e.message);
                    break;
                }
                throw e;
            }
            const rows = Array.isArray(data.results) ? data.results : [];
            const batch = [];
            for (const raw of rows) {
                if (totalPushed + batch.length >= maxResults) break;
                let rec = normalizeProvider(raw);
                if (!rec.npi || seen.has(rec.npi)) continue;
                if (!exact) {
                    const locations = [...(raw.addresses || []), ...(raw.practiceLocations || [])].filter((a) => a.address_purpose === 'LOCATION');
                    if (q.state || q.city || q.postal_code) {
                        const match = locations.find((a) =>
                            (!q.state || patternMatch(a.state, q.state)) &&
                            (!q.city || patternMatch(a.city, q.city)) &&
                            (!q.postal_code || patternMatch(String(a.postal_code || '').slice(0, q.postal_code.replace('*', '').length), q.postal_code.replace('*', ''))));
                        if (!match) { filteredOut++; continue; }
                        if (formatAddress(match) !== rec.practiceAddress || cleanStr(match.city) !== rec.practiceCity || cleanStr(match.state) !== rec.practiceState) {
                            rec = {
                                ...rec,
                                practiceAddress: formatAddress(match),
                                practiceCity: cleanStr(match.city),
                                practiceState: cleanStr(match.state),
                                practicePostalCode: formatPostal(match.postal_code),
                                practiceCountry: cleanStr(match.country_code),
                                practicePhone: formatPhone(match.telephone_number),
                                practiceFax: formatPhone(match.fax_number),
                            };
                        }
                    }
                }
                seen.add(rec.npi);
                if (onlyActive && rec.statusCode && rec.statusCode !== 'A') { filteredOut++; continue; }
                if (requirePhone && !rec.practicePhone && !rec.mailingPhone && !rec.authorizedOfficialPhone) { filteredOut++; continue; }
                batch.push(rec);
            }
            if (batch.length) {
                const charge = await Actor.pushData(batch, 'provider-record');
                totalPushed += batch.length;
                if (charge?.eventChargeLimitReached) { stoppedByChargeLimit = true; break; }
            }
            if (exact || rows.length < limit) break;
            skip += rows.length;
            if (skip > MAX_CMS_SKIP) {
                warnings.push('Reached the CMS limit of 1,200 results for one query. Split the search by city or ZIP code to retrieve more providers.');
                break;
            }
        }
    }
    for (const w of warnings) log.warning(w);
    if (!totalPushed && warnings.length && warnings.length === queries.length) throw new Error(warnings.join(' | '));
    const summary = {
        totalRecordsPushed: totalPushed, uniqueNpisSeen: seen.size, filteredOut,
        apiRequests: totalApiRequests, stoppedByChargeLimit, warnings,
        source: 'CMS NPPES NPI Registry API v2.1',
    };
    await Actor.setValue('OUTPUT', summary);
    await Actor.setStatusMessage('Saved ' + totalPushed + ' healthcare provider records.');
    log.info('CMS NPI Registry scrape complete.', summary);
    await Actor.exit();
} catch (err) {
    log.error('CMS NPI Registry scrape failed: ' + err.message);
    await Actor.fail(err.message);
}

return { items, summary, warnings };
}
