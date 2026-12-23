# DartLab Genome: push-sum on weakly connected digraphs (POIDH Base #1617)

Reproduction package for the report [`DISCUSSION_12_REPORT.md`](DISCUSSION_12_REPORT.md), submitted to
[POIDH Base #1617](https://poidh.xyz/base/bounty/1617) (on-chain ID 631), discussion thread
[ivxxbeats/DartLab-Genome Discussion #12](https://github.com/ivxxbeats/DartLab-Genome/discussions/12).

Target: `ivxxbeats/DartLab-Genome` tag `v0.1.0-preview`, commit `31a25e2038fe7c1e89965b9f1e69ca21f9af3a29`,
`engines/six-engine-preview/push_sum.py`.

## Files

| File | Purpose |
|---|---|
| `DISCUSSION_12_REPORT.md` | Full report: method, hand cases, random study, recommendations |
| `pushsum_weak_connectivity.py` | Main study (standard library only, seed 20261223). Writes `results.json` |
| `results.json` | Raw results of the main study |
| `sink_breakdown.py` | Follow-up that splits the same 300 graphs by number of sink SCCs |
| `sink_breakdown.txt` | Output of the follow-up |
| `make_chart.py` | Builds `dartlab_1617_summary.png` from `results.json` (matplotlib) |
| `dartlab_1617_summary.png` | Summary chart |
| `REPLAY.txt` | SHA-256 of `results.json` from independent replays |

## Run

```bash
git clone --branch v0.1.0-preview https://github.com/ivxxbeats/DartLab-Genome
export DARTLAB_ENGINES_DIR="$PWD/DartLab-Genome/engines/six-engine-preview"
python3 pushsum_weak_connectivity.py      # several minutes: exact rational limits
python3 sink_breakdown.py                # seconds
python3 make_chart.py                    # optional, needs matplotlib
sha256sum results.json
```
