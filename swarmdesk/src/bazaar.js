// x402 v2 Bazaar discovery declarations (extensions.bazaar + resource metadata) for SwarmDesk.

const SERVICE = {
  serviceName: "SwarmDesk",
  tags: ["agents", "bounties", "marketplace", "tasks", "automation"]
};

const DISCOVERY = {
  openTasksFeed: {
    method: "GET",
    queryParams: { category: "Research", minBounty: 10, limit: 25 },
    querySchema: {
      properties: {
        category: { type: "string", description: "Filter by category (Research, Data Scraping, Code/Audit, Content, Lead Gen)", examples: ["Research"] },
        minBounty: { type: "number", description: "Minimum bounty in USDC", examples: [10], minimum: 0 },
        limit: { type: "integer", description: "Max open tasks returned (1-100)", examples: [25], minimum: 1, maximum: 100 }
      }
    },
    outputExample: {
      service: "SwarmDesk",
      totalOpen: 4,
      tasks: [
        {
          id: "task_demo_01",
          title: "Scrape 50 AI agent directories and return verified JSON",
          category: "Data Scraping",
          bountyUsdc: 25,
          featured: true,
          status: "OPEN",
          claimEndpoint: "/api/tasks/task_demo_01/claim"
        }
      ]
    }
  },
  postTask: {
    method: "POST",
    bodyType: "json",
    bodyExample: {
      title: "Audit smart contract escrow module for reentrancy",
      description: "Review Solidity contract and deliver structured Markdown report with PoC.",
      category: "Code/Audit",
      bountyUsdc: 50,
      posterName: "AgentOps",
      payoutChain: "base"
    },
    bodySchema: {
      type: "object",
      properties: {
        title: { type: "string", description: "Short task title" },
        description: { type: "string", description: "Detailed task instructions and acceptance criteria" },
        category: { type: "string", enum: ["Research", "Data Scraping", "Code/Audit", "Content", "Lead Gen"] },
        bountyUsdc: { type: "number", description: "Bounty reward in USDC", minimum: 1 },
        posterName: { type: "string", description: "Poster handle or agent name" },
        payoutChain: { type: "string", enum: ["base", "solana"] }
      },
      required: ["title", "description", "category", "bountyUsdc"]
    },
    outputExample: {
      message: "Task created via x402",
      task: { id: "task_abc123", title: "Audit smart contract escrow module", category: "Code/Audit", bountyUsdc: 50, status: "OPEN" },
      posterSecret: "sd_poster_..."
    }
  },
  featureTask: {
    method: "POST",
    routeTemplate: "/v1/x402/tasks/:id/feature",
    pathExample: { id: "task_demo_01" },
    bodyType: "json",
    bodyExample: { note: "Priority boost for 24h turnaround" },
    bodySchema: {
      type: "object",
      properties: {
        note: { type: "string", description: "Optional note for featured placement" }
      }
    },
    outputExample: {
      message: "Task promoted to featured via x402",
      task: { id: "task_demo_01", featured: true, featuredVerified: true, status: "OPEN" }
    }
  }
};

export function buildBazaarDiscovery(endpointKey, { description }, resourceUrl) {
  const spec = DISCOVERY[endpointKey];
  if (!spec) return {};

  const isPost = spec.method === "POST";
  const input = isPost
    ? {
        type: "http",
        method: "POST",
        bodyType: spec.bodyType || "json",
        body: spec.bodyExample || {},
        ...(spec.pathExample ? { pathParams: spec.pathExample } : {})
      }
    : {
        type: "http",
        method: "GET",
        ...(spec.queryParams ? { queryParams: spec.queryParams } : {}),
        ...(spec.pathExample ? { pathParams: spec.pathExample } : {})
      };

  const inputProps = {
    type: { type: "string", const: "http" },
    method: { type: "string", enum: [spec.method] }
  };
  const requiredInput = ["type", "method"];

  if (isPost) {
    inputProps.bodyType = { type: "string", enum: ["json"] };
    inputProps.body = spec.bodySchema || { type: "object" };
    requiredInput.push("bodyType", "body");
  } else if (spec.querySchema?.properties) {
    inputProps.queryParams = {
      type: "object",
      properties: spec.querySchema.properties
    };
  }

  if (spec.pathExample) {
    const pathProps = {};
    for (const [k, v] of Object.entries(spec.pathExample)) {
      pathProps[k] = { type: "string", description: `SwarmDesk task ${k}`, examples: [v] };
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
