# Audio Transcription: Video, MP3 & Podcast to Text: API examples (Python, Node.js, n8n, MCP)

Ready-to-run examples for the **Audio Transcription: Video, MP3 & Podcast to Text** Actor on Apify: [alaska-offgrid/podcast-audio-transcriber](https://apify.com/alaska-offgrid/podcast-audio-transcriber). It returns Whisper transcription of audio/video files and podcast RSS feeds, with timestamps and SRT/VTT as clean JSON, CSV or Excel.

Built by **Public Data Desk**. These examples call a paid Apify Actor from our own portfolio; you pay Apify per result. Pay per audio minute (see the Store page).

## Files

| File | What it is |
| --- | --- |
| [`python/quickstart.py`](python/quickstart.py) | Python quickstart using `apify-client` |
| [`node/quickstart.mjs`](node/quickstart.mjs) | Node.js 18+ quickstart using `apify-client` |
| [`n8n/workflow.json`](n8n/workflow.json) | Importable n8n workflow (manual + daily schedule) that returns one item per row |
| [`mcp/mcp-config.json`](mcp/mcp-config.json) | MCP config that exposes this Actor as a tool to Claude, Cursor and other MCP clients |

## Input used in these examples

```json
{
  "urls": [
    "https://hackerpublicradio.org/hpr_mp3_rss.php"
  ],
  "maxEpisodesPerFeed": 1,
  "quality": "fast",
  "language": "en",
  "includeSegments": true,
  "includeSrt": true
}
```

Full input reference: [Actor input schema](https://apify.com/alaska-offgrid/podcast-audio-transcriber/input-schema).

## Output

One row per file or episode: `title`, `language`, `durationSeconds`, `minutesBilled`, `wordCount`, full `text`, timestamped `segments[]`, and `srt`/`vtt` when requested. Direct file links and podcast RSS feeds only (no YouTube/Spotify links).

Example (trimmed):

```json
{
  "title": "HPR4788: Electrical Power Frequency Standards",
  "status": "ok",
  "language": "en",
  "durationSeconds": 1931,
  "wordCount": 4263,
  "text": "This is Hacker Public Radio episode ...",
  "segments": [{"start": 5.62, "end": 10.1, "text": "This is Hacker Public Radio episode 4,780,"}]
}
```

## curl (no SDK)

```bash
curl -X POST "https://api.apify.com/v2/acts/alaska-offgrid~podcast-audio-transcriber/run-sync-get-dataset-items" \
  -H "Authorization: Bearer $APIFY_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"urls":["https://hackerpublicradio.org/hpr_mp3_rss.php"],"maxEpisodesPerFeed":1,"quality":"fast","language":"en","includeSegments":true,"includeSrt":true}'
```

Synchronous runs are limited to about 5 minutes by Apify. For longer jobs, start the run with `POST /v2/acts/alaska-offgrid~podcast-audio-transcriber/runs` and poll it.

## Use from an AI agent (MCP)

Point your MCP client at `https://mcp.apify.com?tools=alaska-offgrid/podcast-audio-transcriber` with your Apify token (see [`mcp/mcp-config.json`](mcp/mcp-config.json)). The agent can then call the Actor as a tool. Agents without an Apify account can use Apify's prepaid agent tokens; see the [Apify MCP docs](https://docs.apify.com/platform/integrations/mcp).

## Keywords

audio transcription, podcast transcript, mp3 to text, whisper transcription api, srt subtitles, apify, n8n, mcp, ai agents.
