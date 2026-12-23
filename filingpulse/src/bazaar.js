// PayAI Bazaar / x402 v2 discovery declarations (extensions.bazaar).
// Shape follows the x402 v2 bazaar extension spec and what @x402/extensions
// declareDiscoveryExtension + bazaarResourceServerExtension emit after enrichment:
//   extensions.bazaar = { info: { input: { type:"http", method:"GET", queryParams, pathParams? }, output }, schema, routeTemplate? }

const SERVICE = {
  serviceName: "FilingPulse",
  tags: ["sec", "edgar", "insider-trading", "form-4", "finance"]
};

const intParam = (description, example) => ({ type: "integer", description, examples: [example] });

const DISCOVERY = {
  recentInsider: {
    queryParams: { days: 7, limit: 15, buysOnly: false },
    querySchema: {
      properties: {
        days: { ...intParam("Look-back window in days (1-30)", 7), minimum: 1, maximum: 30 },
        limit: { ...intParam("Max filings returned (1-100)", 15), minimum: 1, maximum: 100 },
        buysOnly: { type: "boolean", description: "Only return open-market insider purchases", examples: [false] }
      }
    },
    outputExample: {
      source: "SEC EDGAR Form 4",
      window: { days: 7 },
      returned: 1,
      filings: [
        {
          accessionNumber: "0002162082-26-000010",
          filingDate: "2026-12-23",
          issuer: { cik: "0001089872", name: "GAIA, INC", ticker: "GAIA" },
          owner: { name: "Carson, LLC", role: "10% Owner" },
          summary: { openMarketBuyShares: 70000, openMarketBuyUsd: 86184, hasOpenMarketBuy: true }
        }
      ]
    }
  },
  tickerInsider: {
    routeTemplate: "/v1/insider/ticker/:ticker",
    pathExample: { ticker: "AAPL" },
    queryParams: { limit: 10 },
    querySchema: {
      properties: { limit: { ...intParam("Max Form 4 filings to parse (1-20)", 10), minimum: 1, maximum: 20 } }
    },
    outputExample: {
      ticker: "AAPL",
      company: { name: "Apple Inc.", cik: "0000320193" },
      filingsAnalyzed: 10,
      totalBuyUsd: 0,
      totalSellUsd: 1250000,
      netFlowUsd: -1250000,
      filings: []
    }
  },
  clusterBuys: {
    queryParams: { days: 7, minInsiders: 1, minTotalUsd: 5000, scanLimit: 25 },
    querySchema: {
      properties: {
        days: { ...intParam("Look-back window in days", 7), minimum: 1, maximum: 30 },
        minInsiders: { ...intParam("Minimum distinct insiders buying per ticker", 1), minimum: 1 },
        minTotalUsd: { ...intParam("Minimum total open-market buy USD", 5000), minimum: 0 },
        scanLimit: { ...intParam("Max recent Form 4 filings to scan", 25), minimum: 1, maximum: 100 }
      }
    },
    outputExample: {
      signalCount: 1,
      signals: [
        {
          ticker: "GAIA",
          issuerName: "GAIA, INC",
          distinctInsidersBuying: 2,
          isMultiInsiderCluster: true,
          totalBuyUsd: 186184,
          convictionScore: 82,
          insiders: [{ name: "Carson, LLC", role: "10% Owner", buyUsd: 86184 }]
        }
      ]
    }
  },
  materialEvents: {
    routeTemplate: "/v1/filings/events/:ticker",
    pathExample: { ticker: "AAPL" },
    queryParams: { limit: 20 },
    querySchema: {
      properties: { limit: { ...intParam("Max events returned (1-50)", 20), minimum: 1, maximum: 50 } }
    },
    outputExample: {
      ticker: "AAPL",
      events: [
        {
          form: "8-K",
          filingDate: "2026-12-18",
          items: ["2.02", "9.01"],
          itemDescriptions: ["Results of Operations and Financial Condition", "Financial Statements and Exhibits"],
          filingUrl: "https://www.sec.gov/Archives/edgar/data/320193/..."
        }
      ]
    }
  },
  companyIntelBundle: {
    routeTemplate: "/v1/bundle/company-intel/:ticker",
    pathExample: { ticker: "AAPL" },
    queryParams: {},
    querySchema: { properties: {} },
    outputExample: {
      ticker: "AAPL",
      profile: { name: "Apple Inc.", cik: "0000320193" },
      insiderFlow: { totalBuyUsd: 0, totalSellUsd: 1250000 },
      materialEvents: [],
      convictionSummary: "Neutral"
    }
  }
};

function buildSchema(d) {
  const inputProps = {
    type: { type: "string", const: "http" },
    method: { type: "string", enum: ["GET"] },
    queryParams: { type: "object", ...d.querySchema }
  };
  if (d.routeTemplate) {
    inputProps.pathParams = {
      type: "object",
      properties: {
        ticker: {
          type: "string",
          description: "US stock ticker symbol (e.g. AAPL, MSFT, TSLA)",
          pattern: "^[A-Za-z0-9.-]{1,10}$",
          examples: [d.pathExample.ticker]
        }
      },
      required: ["ticker"]
    };
  }
  return {
    $schema: "https://json-schema.org/draft/2020-12/schema",
    type: "object",
    properties: {
      input: {
        type: "object",
        properties: inputProps,
        required: ["type", "method"],
        additionalProperties: false
      },
      output: {
        type: "object",
        properties: { type: { type: "string" }, example: { type: "object" } },
        required: ["type"]
      }
    },
    required: ["input"]
  };
}

/** Returns the extensions.bazaar declaration for an endpoint config key, or null. */
export function buildBazaarExtension(endpointKey) {
  const d = DISCOVERY[endpointKey];
  if (!d) return null;
  const input = { type: "http", method: "GET", queryParams: d.queryParams };
  const ext = {
    info: { input, output: { type: "json", example: d.outputExample } },
    schema: buildSchema(d)
  };
  if (d.routeTemplate) {
    input.pathParams = { ...d.pathExample };
    ext.routeTemplate = d.routeTemplate;
  }
  return ext;
}

/** Returns { resource, extensions } to merge into the 402 body. */
export function buildBazaarDiscovery(endpointKey, endpointCfg, resourceUrl) {
  const bazaar = buildBazaarExtension(endpointKey);
  if (!bazaar) return {};
  let url = resourceUrl;
  try {
    const u = new URL(resourceUrl);
    url = `${u.origin}${u.pathname}`;
  } catch {
    // keep as-is
  }
  return {
    resource: {
      url,
      description: endpointCfg.description,
      mimeType: "application/json",
      ...SERVICE
    },
    extensions: { bazaar }
  };
}

export const BAZAAR_ENDPOINT_KEYS = Object.keys(DISCOVERY);
