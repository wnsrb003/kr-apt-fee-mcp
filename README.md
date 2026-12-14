# 🏢 kr-apt-fee-mcp — Korean apartment management fees for AI agents

[![Glama score](https://glama.ai/mcp/servers/wnsrb003/kr-apt-fee-mcp/badges/score.svg)](https://glama.ai/mcp/servers/wnsrb003/kr-apt-fee-mcp)
[![MCPize](https://img.shields.io/badge/MCPize-hosted%20%C2%B7%20free%20tier-6e56cf)](https://mcpize.com/mcp/kr-apt-fee-mcp)
[![Python 3.12+](https://img.shields.io/badge/python-3.12%2B-3776ab)](pyproject.toml)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)

**Run it hosted with no install:** <https://mcpize.com/mcp/kr-apt-fee-mcp> (MCPize handles auth and billing) — or use the public endpoint below, which needs no account.

Public Streamable-HTTP endpoint (no key needed to try, free Render instance — first call after 15 min idle takes ~1 min to wake):

```bash
claude mcp add --transport http --scope user kr-apt-fee https://kr-apt-fee-mcp.onrender.com/mcp
```

Claude Desktop / Cursor (stdio, local):

```json
{
  "mcpServers": {
    "kr-apt-fee": {
      "command": "uv",
      "args": ["run", "--directory", "/path/to/kr-apt-fee-mcp", "python", "-m", "kr_apt_fee_mcp.server"],
      "env": {"KAFMCP_TRANSPORT": "stdio", "DATA_GO_KR_API_KEY": "…"}
    }
  }
}
```

- Browse the tools and the quality score on [Glama](https://glama.ai/mcp/servers/wnsrb003/kr-apt-fee-mcp), or test the tools online with [MCP Inspector](https://glama.ai/mcp/inspector).
- Full local setup: [§4 Run it](#4-run-it) · live K-apt data key: [§5 Getting live data](#5-getting-live-data-5분-무료자동승인).

An MCP server that answers the questions Korean renters, buyers and residents actually type:

> "은마아파트 관리비 ㎡당 얼마야? 주변보다 비싸?"
> "이 단지 84㎡ 살면 한 달 관리비 얼마 나와?"
> "전세 살다 나가는데 장기수선충당금 돌려받을 수 있어? 얼마야?"

It reads the K-apt (공동주택관리정보시스템) public-data APIs through 공공데이터포털 and returns
itemised 공용관리비 + 개별사용료 + 장기수선충당금, ₩/㎡ and per-household figures, a comparison against
neighbouring complexes, and the 장기수선충당금 settlement a tenant can claim at move-out — with the
legal basis and a claim checklist.

| Tool | What it answers | Basis |
|---|---|---|
| `search_apartment_complex` | 단지명·지역 → K-apt 단지코드(`kaptCode`), 세대수·준공일·면적 | 국토교통부 공동주택 단지 목록 (15057332) + 기본정보 (15058453) |
| `get_apt_maintenance_fee` | 월별 공용관리비 항목 + 개별사용료 + 장기수선충당금, ₩/㎡, 세대당, 추이·계절 | 공용관리비 (15057937) · 개별사용료 (15059469) · 장기수선충당금 (15059160) |
| `calculate_long_term_repair_refund` | 퇴거 시 돌려받을 장기수선충당금 (일할/월할) + 법적 근거 + 체크리스트 | 공동주택관리법 제30조 · 시행령 제31조 |
| `compare_apt_maintenance_fees` | 단지 1~5개 순위·중위값 대비 지수·최고/최저 격차, 한 단지의 계절별 비교 | 위 관리비 API 3종 |
| `get_fee_item_glossary` | 항목이 무엇이고 누가 부담하는지 (공용·개별·장기수선) | 공개 항목 분류 (정적) |

Initial cost is **0원**: the datasets are free with auto-approval, the server fits MCPize's free
plan (one secret: `DATA_GO_KR_API_KEY`), and x402 settlements go to your Base wallet in USDC.

---

## 1. What comes back

Every tool returns the same envelope, so an agent can branch on `verdict` and `data_mode` without
parsing prose:

```json
{
  "tool": "get_apt_maintenance_fee",
  "query": {"kapt_code": "A10021295", "month": "202610", "months": 1, "exclusive_area_m2": 84.97},
  "verdict": "ok",
  "data_mode": "live",
  "as_of": "2026-12-10T14:52:03+09:00",
  "summary": "202610: 공용관리비 231,000,000원 + 개별사용료 69,000,000원 + 장기수선충당금 7,000,000원 = 307,000,000원 (단지 전체), 3,300.0원/㎡, 세대당 307,000원.",
  "summary_ko": "같은 내용의 한국어 요약",
  "result": {
    "complex": {"kapt_name": "경희궁의아침4단지", "households": 120, "billed_area_m2": 27557.1,
                 "exclusive_area_m2": 16020.9, "approval_date": "20040517", "heating_type": "개별난방"},
    "labels": {"common_cost": {"labor": "인건비", "guard": "경비비", "...": "..."}},
    "months": [
      {
        "month": "202610",
        "common_cost": {"labor": 129000000, "guard": 40000000, "cleaning": 20000000, "...": 0},
        "common_cost_total_krw": 231000000,
        "individual_use": {"heating": 35000000, "hot_water": 8000000, "water": 6000000, "electricity": 20000000},
        "individual_use_total_krw": 69000000,
        "repair_reserve": {"monthly_levy": 7000000, "monthly_spent": 2000000, "balance": 300000000,
                            "rate_percent": 2.5},
        "total_fee_krw": 307000000,
        "per_m2": {"common_cost_exclusive_area": 3300.0, "common_cost_billed_area": 2310.0,
                    "total_fee_exclusive_area": 4385.7, "repair_levy_exclusive_area": 100.0},
        "per_household": {"common_cost_krw": 231000.0, "individual_use_krw": 69000.0,
                           "repair_levy_krw": 7000.0, "total_fee_krw": 307000.0},
        "shares_percent": {"common_cost": 75.2, "individual_use": 22.5, "repair_reserve": 2.3},
        "estimate": {"exclusive_area_m2": 84.97, "estimated_monthly_total_krw": 271229, "...": "..."}
      }
    ],
    "trend": {"stats": {"...": "..."}, "change": {"...": "..."}, "by_season": {"winter": {}}}
  },
  "next_steps": ["...", "..."],
  "warnings": [],
  "sources": {
    "common_cost":   {"source": "common_cost", "status": "live", "operations_ok": 10, "operations_failed": 0},
    "individual_cost": {"source": "individual_cost", "status": "live", "operations_ok": 4, "operations_failed": 0},
    "repair_reserve": {"source": "repair_reserve", "status": "live", "operations_ok": 4, "operations_failed": 0},
    "apartment_basis": {"source": "apartment_basis", "status": "live", "rows": 1}
  },
  "disclaimer": "공개된 공동주택 관리비 정보를 조회·계산한 참고 자료입니다. …"
}
```

`verdict` values

| tool | verdict | meaning |
|---|---|---|
| `search_apartment_complex` | `found` / `not_found` / `unavailable` | 단지를 찾음 / 조건에 맞는 단지 없음 / 목록을 못 읽음 |
| `get_apt_maintenance_fee` | `ok` / `partial` / `unavailable` | 정상 / 일부 항목 실패 / 자료 없음 |
| `calculate_long_term_repair_refund` | `ok` / `needs_input` / `unavailable` | 계산 완료 / 값 부족 / 근거 없음 |
| `compare_apt_maintenance_fees` | `ok` / `partial` / `unavailable` | 정상 / 일부 단지 누락 / 비교 불가 |

`data_mode` is `live`, `sample`, `mixed`, `unavailable` or `calculation` (user-supplied input only).

---

## 2. Where the data comes from — and where it honestly does not

K-apt has **no single "관리비" endpoint**. Each cost category is its own operation under
`https://apis.data.go.kr/1613000/…`. The operation names below were verified against the data.go.kr
gateway: a name that does not exist answers `returnReasonCode 12`, while a real but unapproved
operation answers `30` — so this list is evidence, not a guess.

| Block | Service | Operations |
|---|---|---|
| 단지 목록 | `AptListService4` | `getSidoAptList4` · `getSigunguAptList4` · `getLegaldongAptList4` · `getRoadnameAptList4` · `getTotalAptList4` |
| 기본정보 | `AptBasisInfoServiceV5` | `getAphusBassInfoV5` · `getAphusDtlInfoV5` |
| 공용관리비 | `AptCmnuseManageCostServiceV3` | 인건비 `…Labor…` · 제사무비 `…Ofcrk…` · 제세공과금 `…Taxdue…` · 피복비 `…Clothing…` · 차량유지비 `…VhcleMntnc…` · 그 밖의 부대비용 `…Etc…` · 청소비 `…Cleaning…` · 경비비 `…Guard…` · 소독비 `…Disinfection…` · 승강기유지비 `…ElevatorMntnc…` |
| 개별사용료 | `AptIndvdlzManageCostServiceV3` | 난방비 `…Heat…` · 급탕비 `…HotWater…` · 수도료 `…Water…` · 전기료 `…Electricity…` |
| 장기수선충당금 | `AptRepairsCostServiceV3` | 월부과액 `…MonthFee…` · 월사용액 `…MonthRetalFee…` · 충당금잔액 `…ReserveBalance…` · 적립요율 `…AccumulationTariff…` |

**Sample mode.** MCPize's free plan allows one secret. Until the five K-apt datasets are approved
for that key, data.go.kr rejects every call with code `30`. Rather than return an error page, the
server answers from a **bundled synthetic dataset** (6 complexes × 10 months) and labels every such
answer `data_mode: "sample"` with `fallback_reason` and a warning. Sample complexes are named
"샘플 …(예시)" and carry `sample: true`. **They are not K-apt published values** — use them to
demonstrate the flow, not to quote a building's real fee.

What is *not* published, and is therefore derived (the answer says so):

* K-apt publishes **complex totals**, not per-household amounts. `per_household` divides by 세대수.
* ㎡당 단가 is computed twice — over 관리비부과면적 (`kaptMarea`) and over 주거전용면적합 (`privArea`).
  K-apt's own statistics use the exclusive area; using the billed area inflates the denominator and
  understates the unit price, so both are shown instead of picking one silently.
* 개별사용료 (전기·수도·가스·난방) follows **usage**, not area. The estimate uses the complex average
  per household for that part and says so; only 공용관리비 and 장기수선충당금 are apportioned by area.
* 공용관리비 exposed by the API covers ten categories. If a complex's 고지서 shows categories the API
  does not separate (e.g. 위탁관리수수료), the total here can differ from the printed bill.

Field names can change between service versions. When a declared field (e.g. `cleaningCost`) is
missing, the parser sums the row's other numeric fields and marks `field_mapping: "inferred"` in the
per-item detail, so an agent can see the amount was inferred rather than read.

---

## 3. 장기수선충당금 정산 — the calculation, spelled out

A tenant pays 장기수선충당금 inside the monthly 관리비, but the money belongs to the owner's long-term
repair plan. At move-out the tenant can claim it back from the landlord.

The monthly amount is resolved in this order:

1. `monthly_levy_krw` — the figure on the 고지서 (most reliable).
2. `monthly_levy_per_m2` × `exclusive_area_m2`.
3. `kapt_code` + `exclusive_area_m2` → 단지 월부과액 ÷ (전용면적합 or 부과면적) → ₩/㎡ → × 면적.
4. `kapt_code` without an area → the complex's average 전용면적 per household (flagged).

The period is then prorated **per calendar month**:

```
정산액 = Σ (해당 월 거주일수 ÷ 그 달 일수) × 월 부과액
```

The monthly lines are rounded to the won and summed, so a tenant can add the lines up and reach the
total. A lease starting on 3월 20일 pays 12/31 of March — not half a month. If a rate changed during
the stay, the period is split at the change date (including a change mid-month). `months_stayed`
switches to a plain 월할 calculation for leases that settle by month.

Legal basis returned with every settlement (`공동주택관리법` 제30조, 시행령 제31조, 민법 제741조) and a
7-step claim checklist live in the response. This is arithmetic and a pointer to the law — **not legal
advice**; the lease and its 특약 decide the actual outcome.

---

## 4. Run it

```bash
uv sync                      # dev environment
uv run pytest -q             # 300+ tests, no network
uv run ruff check src tests

KR_APT_DATA_MODE=sample uv run python -m kr_apt_fee_mcp.server   # http://localhost:8080/mcp
uv run python scripts/smoke_live.py                              # real streamable-http smoke test
```

Health and discovery:

```bash
curl -s localhost:8080/health
# {"status":"healthy","service":"kr-apt-fee-mcp","version":"0.1.0","sources":{...}}
curl -s localhost:8080/.well-known/mcp/server-card.json
```

### Environment

| Variable | Default | Meaning |
|---|---|---|
| `DATA_GO_KR_API_KEY` | – | 공공데이터포털 인증키 (the only secret needed) |
| `KR_APT_DATA_MODE` | `auto` | `auto` \| `live` \| `sample` \| `fixture` |
| `KR_APT_HTTP_TIMEOUT` | `20` | seconds per upstream call |
| `KR_APT_CACHE_TTL` | `21600` | response cache (6h) |
| `KR_APT_MAX_CONCURRENCY` | `6` | parallel upstream calls |
| `KR_APT_MAX_TREND_MONTHS` | `12` | cap for `months` |
| `PORT` | `8080` | HTTP port |
| `KAFMCP_TRANSPORT` | `http` | `http` (Streamable HTTP at `/mcp`) or `stdio` |

Modes: `auto` uses live data when a key exists and silently-but-visibly falls back to sample with
`data_mode:"sample"` + `fallback_reason`; `live` never serves sample numbers (missing approval shows
as `unavailable`); `sample` never touches the network; `fixture` is the deterministic test mode.

### Claude Desktop / any MCP client

```json
{
  "mcpServers": {
    "kr-apt-fee": {
      "command": "uv",
      "args": ["--directory", "/path/to/kr-apt-fee-mcp", "run", "python", "-m", "kr_apt_fee_mcp.server"],
      "env": {"DATA_GO_KR_API_KEY": "…", "KAFMCP_TRANSPORT": "stdio"}
    }
  }
}
```

### MCPize

`mcpize.yaml` already describes the service; set `DATA_GO_KR_API_KEY` as the single secret and deploy.
`/health` is the health check; tools are served at `/mcp`.

---

## 5. Getting live data (5분, 무료·자동승인)

1. Log in to [data.go.kr](https://www.data.go.kr) and search each dataset:
   * [15057332](https://www.data.go.kr/data/15057332/openapi.do) 공동주택 단지 목록제공 서비스
   * [15058453](https://www.data.go.kr/data/15058453/openapi.do) 공동주택 기본 정보제공 서비스
   * [15057937](https://www.data.go.kr/data/15057937/openapi.do) 공동주택관리비(공용관리비)정보제공서비스
   * [15059469](https://www.data.go.kr/data/15059469/openapi.do) 공동주택관리비(개별사용료)정보제공서비스
   * [15059160](https://www.data.go.kr/data/15059160/openapi.do) 공동주택관리비(장기수선충당금)정보서비스
2. Click **활용신청** on each (개발단계·운영단계 모두 자동승인).
3. Copy the 일반 인증키(Decoding) into `DATA_GO_KR_API_KEY`. One key covers all five datasets —
   that is why the server needs only one secret.

Traffic: 5,000 calls/day per key. One month of `get_apt_maintenance_fee` costs 18 calls (10 + 4 + 4);
a 3-month trend costs 54. The cache keeps repeated asks free.

---

## 6. Limits worth telling a user

* K-apt covers **의무관리대상** complexes (300세대 이상 etc.); small buildings and non-members are absent.
* A month's data appears after the month closes — the latest month is usually the previous one.
* Amounts are the complex's published totals; the 관리사무소 부과내역서 is the authoritative bill.
* Fees differ by 관리방식·노후도·난방방식; a ㎡당 comparison is a screen, not a verdict on value.
* The tool never guesses a `kaptCode`: run `search_apartment_complex` first.

---

## 7. Layout

```
src/kr_apt_fee_mcp/
  kapt.py      API registry, response parsing, per-category fetch, error codes
  calc.py      month/date windows, ₩/㎡, estimation, proration, comparison
  samples.py   bundled synthetic dataset loader
  tools.py     the five tools and the answer envelope
  server.py    FastMCP wiring, /health, server card
tests/         300+ unit/integration tests (no network; a fake gateway for the live path)
docs/          API research notes
scripts/       sample-data generator, streamable-http smoke test
```

MIT licensed. Read-only: no user data is stored, nothing is written upstream.
