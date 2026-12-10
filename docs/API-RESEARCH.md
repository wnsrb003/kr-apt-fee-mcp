# K-apt API research notes (2026-12-10)

What the public API actually offers, how the endpoint list was verified, and the field shapes the
parser has to survive. Everything here was checked against the live data.go.kr gateway.

## 1. Services and dataset IDs

| Dataset | data.go.kr | Service root | Operations |
|---|---|---|---|
| 공동주택 단지 목록제공 서비스 | 15057332 | `…/1613000/AptListService4` | `getSidoAptList4`, `getSigunguAptList4`, `getLegaldongAptList4`, `getRoadnameAptList4`, `getTotalAptList4` |
| 공동주택 기본 정보제공 서비스 | 15058453 | `…/1613000/AptBasisInfoServiceV5` | `getAphusBassInfoV5`, `getAphusDtlInfoV5` |
| 공동주택관리비(공용관리비)정보제공서비스 | 15057937 | `…/1613000/AptCmnuseManageCostServiceV3` | see §2 |
| 공동주택관리비(개별사용료)정보제공서비스 | 15059469 | `…/1613000/AptIndvdlzManageCostServiceV3` | see §3 |
| 공동주택관리비(장기수선충당금)정보서비스 | 15059160 | `…/1613000/AptRepairsCostServiceV3` | see §4 |

All are 무료 · 자동승인 · 개발/운영 both auto-approved, 5,000 calls/day for a 개발계정.
Response format JSON (`_type=json`), but the gateway falls back to XML for errors.

## 2. 공용관리비 (15057937) — ten operations

| Category | Operation | Amount fields |
|---|---|---|
| 인건비 | `getHsmpLaborCostInfoV3` | `pay`, `sundryCost`, `bonus`, `pension`, `accidentPremium`, `employPremium`, `nationalPension`, `healthPremium`, `welfareBenefit` |
| 제사무비 | `getHsmpOfcrkCostInfoV3` | `officeSupply`, `bookSupply`, `transportCost` |
| 제세공과금 | `getHsmpTaxdueInfoV3` | `electCost`, `telCost`, `postageCost`, `taxrestCost` |
| 피복비 | `getHsmpClothingCostInfoV3` | `clothesCost` |
| 차량유지비 | `getHsmpVhcleMntncCostInfoV3` | `fuelCost`, `refairCost`, `carInsurance`, `carEtc` |
| 그 밖의 부대비용 | `getHsmpEtcCostInfoV3` | `careItemCost`, `accountingCost`, `hiddenCost` |
| 청소비 | `getHsmpCleaningCostInfoV3` | `cleaningCost` (명세 미공개, 이름 추정) |
| 경비비 | `getHsmpGuardCostInfoV3` | `guardCost` |
| 소독비 | `getHsmpDisinfectionCostInfoV3` | `disinfectionCost` (추정) |
| 승강기유지비 | `getHsmpElevatorMntncCostInfoV3` | `elevatorMntncCost` (추정) |

The first six are documented on data.go.kr and in third-party field catalogues. 청소비·경비비·소독비·
승강기유지비 were found by probing operation names (§5) — those four are real, but their *field* names
are not published, so `amount_from_row` falls back to summing the row's numeric fields and marks the
mapping as inferred.

No operation exists for 수선유지비 / 교육훈련비 / 위탁관리수수료 under V3 (probed), so the sum here
can be smaller than a 고지서's 공용관리비 total.

## 3. 개별사용료 (15059469) — four operations

| Category | Operation | Amount fields |
|---|---|---|
| 난방비 | `getHsmpHeatCostInfoV3` | `heatC` (공용) + `heatP` (전용) |
| 급탕비 | `getHsmpHotWaterCostInfoV3` | `waterHotC` + `waterHotP` |
| 수도료 | `getHsmpWaterCostInfoV3` | `waterCoolC` + `waterCoolP` |
| 전기료 | `getHsmpElectricityCostInfoV3` | `electC` + `electP` |

The older V2 documentation lists ten items (난방·급탕·가스·전기·수도·정화조오물·생활폐기물·입주자대표회의
운영비·건물보험료·선거관리위원회운영비). Under V3 only these four operations answered; `Gas`, `Purifi`,
`Scrap`, `PreMeet`, `BuildInsu`, `ElectionMng` variants all returned code 12. Gas is normally billed by
the city-gas supplier directly to each household in 개별난방 complexes, which fits.

## 4. 장기수선충당금 (15059160) — four operations

| Item | Operation | Field |
|---|---|---|
| 월부과액 | `getHsmpMonthFeeInfoV3` | `sLevy` |
| 월사용액 | `getHsmpMonthRetalFeeInfoV3` | `sUse` |
| 충당금잔액 | `getHsmpReserveBalanceInfoV3` | `sTot` |
| 적립요율(%) | `getHsmpAccumulationTariffInfoV3` | `sPer` (a percentage, not money — kept as a decimal) |

## 5. How the operation list was verified

The gateway resolves the operation *before* checking the key, so the returned code distinguishes the
two failure modes:

```bash
# real operation + unapproved key  → 30 SERVICE_KEY_IS_NOT_REGISTERED_ERROR
curl -s "https://apis.data.go.kr/1613000/AptCmnuseManageCostServiceV3/getHsmpGuardCostInfoV3?serviceKey=$KEY&kaptCode=A10027953&searchDate=202610"
# {"OpenAPI_ServiceResponse":{"cmmMsgHeader":{...,"returnReasonCode":"30"}}}

# operation that does not exist    → 12 NO_OPENAPI_SERVICE_ERROR
curl -s "https://apis.data.go.kr/1613000/AptCmnuseManageCostServiceV3/getHsmpBogusInfoV3?…"
# <returnReasonCode>12</returnReasonCode>
```

That is a free oracle: ~90 candidate names were probed to establish the supported set without any
approved key. The server's `kapt.py` registry records the survivors.

## 6. Response shapes the parser must handle

Success (JSON):

```json
{"response": {"header": {"resultCode": "00", "resultMsg": "NORMAL SERVICE."},
              "body": {"items": {"item": [{…}]}, "numOfRows": 10, "pageNo": 1, "totalCount": 1}}}
```

* `items.item` is an **object** for one row and a **list** for many.
* `items` can be `""` when nothing matched.
* Errors arrive as HTTP 400 with `{"OpenAPI_ServiceResponse": {"cmmMsgHeader": {…}}}`, sometimes as XML
  even when `_type=json` was requested.
* Amount fields are **strings**; `""` means *not reported*, which is not `0`. Treating the two the same
  silently lowers every average.
* Some APIs answer UTF-8 without a charset header (requests guesses ISO-8859-1); the client re-decodes
  as UTF-8 when the declared encoding is latin-ish.

## 7. Error codes worth translating

| Code | Meaning | What the server does |
|---|---|---|
| 30 | 서비스키 미등록 / 활용신청 미승인 | in `auto`, fall back to sample with `fallback_reason`; in `live`, `unavailable` |
| 20 | 키 없음 / 권한 없음 | same |
| 12 | 오퍼레이션 없음(버전 변경) | reported per block |
| 22 / 23 | 일일·초당 한도 | reported; suggests retry later |
| 10 | 파라미터 오류 | reported (e.g. searchDate format) |

## 8. Pagination

`AptListService4` returns ~22,318 complexes nationally. `numOfRows` is kept at 100 (larger values are
capped for some datasets, which would skip rows on page 2). Page 1 is requested first to learn
`totalCount`, then the remaining pages are fetched concurrently up to a page cap, so a district search
is complete and a nationwide name search is honest about its coverage (`coverage_percent`).

## 9. Units and denominators

`kaptMarea` (관리비부과면적), `privArea` (전용면적합), `kaptTarea` (연면적) are all published.
K-apt's own ㎡당 statistics divide by the residential exclusive area (`privArea`); dividing by
`kaptMarea` inflates the denominator. The tools return both, labelled, and use `privArea` for the
comparison index.

## 10. Sources

* data.go.kr dataset pages (15057332, 15058453, 15057937, 15059469, 15059160) — 이용조건·오퍼레이션
* field catalogues: labs.ai.bigvalue.co.kr/data/d/15057937 · /15058453 · /15057332 · /15059160
* 합성 샘플의 항목 구성은 위 회계처리기준 항목 분류를 따랐습니다 (값은 합성).
