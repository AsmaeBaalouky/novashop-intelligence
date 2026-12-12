# Olist — data quality report (real data)

| Layer | Check | Severity | Rows | Status |
|---|---|---|---:|---|
| raw | Orders reviewed several times | warn | 551 | ⚠️ handled |
| raw | review_id reused across orders | warn | 814 | ⚠️ handled |
| raw | 'delivered' orders without a delivery date | warn | 8 | ⚠️ handled |
| raw | Handed to carrier BEFORE being purchased (impossible timestamps) | warn | 166 | ⚠️ handled |
| raw | Products without category | warn | 610 | ⚠️ handled |
| raw | Products with a missing or 0 g weight | warn | 6 | ⚠️ handled |
| raw | Categories missing from the translation table | warn | 2 | ⚠️ handled |
| raw | Extra GPS points per zip prefix (collapsed to a median) | warn | 981,148 | ⚠️ handled |
| raw | GPS points outside Brazil | warn | 42 | ⚠️ handled |
| raw | Orders without any payment | warn | 1 | ⚠️ handled |
| raw | Payments of 0 BRL | warn | 9 | ⚠️ handled |
| raw | Zip codes that lost their leading zero (e.g. 1037 instead of 01037) | warn | 25,022 | ⚠️ handled |
| raw | customer_id rows that are NOT distinct people (customer_id is per order) | warn | 3,345 | ⚠️ handled |
| staging | order_id is unique | error | 0 | ✅ pass |
| staging | At most one review per order | error | 0 | ✅ pass |
| staging | Items -> orders | error | 0 | ✅ pass |
| staging | Items -> products | error | 0 | ✅ pass |
| staging | Items -> sellers | error | 0 | ✅ pass |
| staging | Prices > 0, freight >= 0 | error | 0 | ✅ pass |
| staging | Every kept GPS point is inside Brazil | error | 0 | ✅ pass |
| staging | Zip prefixes have 5 digits | error | 0 | ✅ pass |
| marts | Fact table is order-grain | error | 0 | ✅ pass |
| marts | Paid amount = items + freight (±5 %) for at least 99 % of orders | error | 0 | ✅ pass |
| marts | Customer-seller distance within Brazil's size | error | 0 | ✅ pass |
