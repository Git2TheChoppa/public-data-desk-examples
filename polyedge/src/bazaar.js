// x402 v2 Bazaar discovery declarations (extensions.bazaar + resource metadata) for PolyEdge.

const SERVICE = {
  serviceName: "PolyEdge",
  tags: ["polymarket", "prediction-markets", "arbitrage", "defi", "trading"]
};

const intParam = (description, example) => ({ type: "integer", description, examples: [example] });

const DISCOVERY = {
  arbs: {
    queryParams: { limit: 25, kind: "all" },
    querySchema: {
      properties: {
        limit: { ...intParam("Max arbitrage opportunities returned (1-100)", 25), minimum: 1, maximum: 100 },
        kind: { type: "string", description: "Optional filter by opportunity kind (all, neg-risk, binary)", examples: ["all"] }
      }
    },
    outputExample: {
      generatedAt: "2026-12-23T18:00:00.000Z",
      returned: 2,
      opportunities: [
        {
          eventSlug: "2026-fed-rate-decision",
          kind: "neg-risk-long",
          sumAsk: 0.962,
          grossEdgePct: 3.8,
          netEdgePct: 2.4,
          executableUsd: 420.5
        }
      ]
    }
  },
  movers: {
    queryParams: { limit: 25 },
    querySchema: {
      properties: {
        limit: { ...intParam("Max moving markets returned (1-100)", 25), minimum: 1, maximum: 100 }
      }
    },
    outputExample: {
      generatedAt: "2026-12-23T18:00:00.000Z",
      biggestMovers: [
        {
          slug: "will-bitcoin-hit-150k",
          question: "Will Bitcoin hit $150k?",
          yesPrice: 0.42,
          oneDayPriceChange: 0.11,
          volume24hr: 1850000
        }
      ],
      volumeLeaders: []
    }
  },
  marketEdge: {
    routeTemplate: "/v1/markets/:slug",
    pathExample: { slug: "will-bitcoin-hit-150k" },
    queryParams: {},
    querySchema: { properties: {} },
    outputExample: {
      slug: "will-bitcoin-hit-150k",
      question: "Will Bitcoin hit $150k?",
      yesPrice: 0.42,
      spread: 0.01,
      volume24hr: 1850000,
      orderBook: { bestBid: 0.415, bestAsk: 0.425 }
    }
  }
};

export function buildBazaarDiscovery(endpointKey, { description }, resourceUrl) {
  const spec = DISCOVERY[endpointKey];
  if (!spec) return {};

  const input = {
    type: "http",
    method: "GET",
    ...(spec.queryParams && Object.keys(spec.queryParams).length > 0 ? { queryParams: spec.queryParams } : {}),
    ...(spec.pathExample ? { pathParams: spec.pathExample } : {})
  };

  const inputProps = {
    type: { type: "string", const: "http" },
    method: { type: "string", enum: ["GET"] }
  };

  if (spec.querySchema?.properties && Object.keys(spec.querySchema.properties).length > 0) {
    inputProps.queryParams = {
      type: "object",
      properties: spec.querySchema.properties
    };
  }

  const requiredInput = ["type", "method"];
  if (spec.pathExample) {
    const pathProps = {};
    for (const [k, v] of Object.entries(spec.pathExample)) {
      pathProps[k] = { type: "string", description: `Polymarket ${k}`, examples: [v] };
    }
    inputProps.pathParams = {
      type: "object",
      properties: pathProps,
      required: Object.keys(spec.pathExample)
    };
    requiredInput.push("pathParams");
  }

  const bazaar = {
    info: {
      input,
      output: {
        type: "json",
        example: spec.outputExample
      }
    },
    schema: {
      $schema: "https://json-schema.org/draft/2020-12/schema",
      type: "object",
      properties: {
        input: {
          type: "object",
          properties: inputProps,
          required: requiredInput,
          additionalProperties: false
        },
        output: {
          type: "object",
          properties: {
            type: { type: "string" },
            example: { type: "object" }
          },
          required: ["type"]
        }
      },
      required: ["input"]
    },
    ...(spec.routeTemplate ? { routeTemplate: spec.routeTemplate } : {})
  };

  return {
    resource: {
      url: resourceUrl,
      description,
      mimeType: "application/json",
      serviceName: SERVICE.serviceName,
      tags: SERVICE.tags
    },
    extensions: { bazaar }
  };
}

export const BAZAAR_ENDPOINT_KEYS = Object.keys(DISCOVERY);
