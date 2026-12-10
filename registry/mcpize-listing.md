# MCPize listing copy — kr-apt-fee-mcp

## Name
`kr-apt-fee-mcp` — Korean Apartment Fee Checker

## Tagline (≤ 80 chars)
Korean 관리비 in one call: K-apt fees, ₩/㎡, 장기수선충당금.

## Short description (marketplace card, ~160 chars)
Answer Korean apartment fee questions with K-apt data: itemised 공용관리비·개별사용료, ₩/㎡ and
per-household figures, complex comparison, and the 장기수선충당금 a tenant can claim back.

## Long description (EN)
Every Korean real-estate conversation ends up at "관리비 얼마 나와?" — and the answer is buried in
K-apt, where each cost category is a separate API operation and the amounts are complex totals that
nobody converts to ₩/㎡ by hand.

kr-apt-fee-mcp does the whole chain:

- **search_apartment_complex** — turn "은마아파트", "수지 성복역 롯데캐슬" or a district into a
  K-apt 단지코드, with 세대수·준공일·관리방식·전용면적합 when you ask for details
- **get_apt_maintenance_fee** — one call returns the ten 공용관리비 categories (인건비·경비비·청소비·
  소독비·승강기유지비·수선 관련·제세공과금…), the four 개별사용료 (난방·급탕·수도·전기), the
  장기수선충당금 부과액·잔액·적립요율, plus ₩/㎡ over both denominators, per-household amounts,
  an N-month trend with seasonal averages, and an area-based estimate for one household
- **calculate_long_term_repair_refund** — the money a tenant gets back at move-out, prorated per
  calendar month (12/31 of March, not half a month), with rate changes, the legal basis
  (공동주택관리법 제30조·시행령 제31조) and a 7-step claim checklist
- **compare_apt_maintenance_fees** — rank 1–5 complexes by ₩/㎡ common cost against the median, or
  show one complex's winter heating peak vs summer
- **get_fee_item_glossary** — what each line item is and who bears it (owner vs tenant)

Honest by design: K-apt publishes complex totals, so every derived figure (per-household, ₩/㎡,
individual-use share) is labelled as derived; 개별사용료 is usage-based and is never apportioned by
area silently. Each answer carries `data_mode` (`live` or `sample`), the per-block source status with
provider error codes, and a disclaimer that the 관리사무소 부과내역서 decides the real bill.

Read-only, stateless, no user data stored. One optional secret (`DATA_GO_KR_API_KEY`); free datasets,
auto-approved.

## Long description (KO)
아파트 관리비를 K-apt 공공데이터로 조회·계산해 주는 MCP입니다. 단지명이나 지역으로 단지코드를 찾고,
공용관리비 10개 항목과 개별사용료 4개 항목, 장기수선충당금 월 부과액·잔액·적립요율을 한 번에
돌려줍니다. ㎡당 단가는 관리비부과면적과 주거전용면적 두 기준으로, 세대당 금액과 최근 N개월 추이·계절
평균도 함께 제공합니다. 전용면적을 주면 그 세대의 예상 월 관리비를 계산합니다.

`calculate_long_term_repair_refund`는 퇴거 정산용입니다. 월 부과액(고지서 값, ㎡당 단가, 또는 단지
공표 부과액에서 환산)과 거주 기간을 받아 달력 월별 일할로 합산하고, 공동주택관리법 제30조·시행령
제31조 근거와 청구 체크리스트를 함께 줍니다. `compare_apt_maintenance_fees`는 단지 1~5개를 중위값
대비 지수로 비교하거나 한 단지의 겨울·여름 차이를 보여 줍니다.

원칙: K-apt는 단지 전체 금액만 공개하므로 세대당·㎡당 값은 계산값임을 명시하고, 개별사용료는 사용량
기준이라 면적 비례로 배분하지 않습니다. 모든 응답에 `data_mode`(live/sample), 데이터 블록별 출처
상태와 오류코드, 면책 문구를 담습니다. 읽기 전용이며 사용자 데이터를 저장하지 않습니다.

## Pricing suggestion
`search` $0.005 · 관리비 조회 $0.01 · 정산 계산 $0.01 · 비교 $0.01 · 사전 $0.002 (x402, USDC on Base).

## Category / tags
real-estate, data-analytics · korea, apartment, maintenance-fee, 관리비, k-apt, 장기수선충당금, lease
