# Data quality report

| Layer | Check | Severity | Offending rows | Status |
|---|---|---|---:|---|
| raw | Duplicated order rows caused by ingestion replays | warn | 695 | ⚠️ handled |
| raw | Timestamps exported in the legacy dd/mm/YYYY format | warn | 234 | ⚠️ handled |
| raw | Order lines with non-positive price or quantity (quarantined) | warn | 176 | ⚠️ handled |
| raw | Reviews edited by customers (several versions per order) | warn | 594 | ⚠️ handled |
| raw | Customers without region | warn | 254 | ⚠️ handled |
| staging | order_id is unique | error | 0 | ✅ pass |
| staging | Every order timestamp is parsed | error | 0 | ✅ pass |
| staging | Every order belongs to a known customer | error | 0 | ✅ pass |
| staging | Every order line belongs to a known order | error | 0 | ✅ pass |
| staging | Every order line references a known product | error | 0 | ✅ pass |
| staging | Prices and quantities are strictly positive | error | 0 | ✅ pass |
| staging | Discounts are within [0, 90%] | error | 0 | ✅ pass |
| staging | One review per order | error | 0 | ✅ pass |
| staging | Scores within 1-5 | error | 0 | ✅ pass |
| staging | Every product has a cost (imputed if missing) | error | 0 | ✅ pass |
| staging | One payment per order | error | 0 | ✅ pass |
| marts | Paid amount reconciles with basket + shipping (finance reconciliation) | error | 0 | ✅ pass |
| marts | No negative revenue | error | 0 | ✅ pass |
| marts | No orders in the future | error | 0 | ✅ pass |
| marts | Retention rates are proportions | error | 0 | ✅ pass |
