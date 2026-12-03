# Roastery Promo & Dispatch Engine

**Translating SME business rules into an auditable, algorithmic pricing and dispatch engine.**

![Python](https://img.shields.io/badge/Python-3.8%2B-3776AB?logo=python&logoColor=white)
![Dependencies](https://img.shields.io/badge/dependencies-none-2E7D32)
![Domain](https://img.shields.io/badge/domain-Digital%20Business%20%26%20Operations-6D4C41)
![Data](https://img.shields.io/badge/data-synthetic-9E9E9E)

| | |
| :--- | :--- |
| **Project type** | Independent portfolio project (self-directed) |
| **Skills demonstrated** | Business requirement analysis, decision table design, algorithm design in Python (2D array, struct, sorting, searching, file processing) |
| **Domain** | Digital Business & Operations Management |
| **Tech stack** | Python standard library (`csv`, `dataclasses`, `typing`), CSV batch I/O, Mermaid.js |
| **Context** | Simulated business case with a synthetic dataset (*Kopi Nusantara Roastery*) |
| **Case study** | [Full write-up on Notion](https://app.notion.com/p/42995901f6718072975cf2d266ec4fc2) |

> All prices, shipping rates and capacity limits are design parameters for a simulated case, not operational data from a real company.

---

## Key Results

| Metric | Outcome |
| :--- | :--- |
| **100% margin protection** | No order can combine a wholesale discount with full free shipping to out-of-province destinations. Every promo is checked against the shipping matrix. |
| **150 kg/day automated capacity allocation** | On the sample batch, 12 orders fill exactly 150 of 150 kg (100% utilisation); 10 orders (167 kg) move to backlog. |
| **6-rule business engine** | Rules R1 to R6 cover every combination of customer segment, order weight and delivery zone, verified by 23 unit tests. |
| **Resilient batch** | 3 corrupted POS rows out of 25 are logged and skipped; the remaining 22 orders process without a runtime error. |

---

## 1. Business Problem

Kopi Nusantara Roastery distributes roasted coffee beans and café supplies to two segments: **café partners (B2B)** and **home customers (B2C)**. As daily order volume grew, manual administration caused three operational losses:

1. **Margin erosion.** Cashiers stacked wholesale discounts with free shipping on out-of-province orders without checking cargo cost.
2. **Late critical orders.** The warehouse worked first-in, first-out. Same-day orders from café partners waited behind regular retail orders.
3. **No capacity rule.** With a 150 kg daily limit and no priority ranking, the warehouse had no consistent way to decide what ships today and what moves to backlog.

**Solution.** A batch rule engine that reads the daily POS export, rejects corrupted rows, prices each order against an explicit Decision Table and a shipping-rate matrix, ranks orders by priority score, allocates the 150 kg quota, and exports a dispatch schedule the warehouse can execute directly.

---

## 2. Architecture

**Pipeline:** Ingest CSV → Validate → Price & shipping → Priority scoring → Quota allocation → Export schedule → Per-order audit

| Component | Implementation | Purpose |
| :--- | :--- | :--- |
| `Order` | `@dataclass` | Holds input fields (`order_id`, `customer_name`, `customer_type`, `weight_kg`, `zone`, `is_same_day`) and computed fields (`rule_id`, `base_price`, `discount_amount`, `shipping_cost`, `final_total`, `priority_score`, `dispatch_status`). |
| `SHIPPING_MATRIX` | 3×3 list (2D array) | Shipping rate by zone (row) and weight category (column). Rates live in data, not in branching logic. |
| `load_and_validate_orders()` | `csv` + exception handling | Skips and logs rows with invalid weight, zone, customer type or duplicate IDs, so bad POS data never stops the batch. |
| `evaluate_pricing_rules()` | `if-elif-else` over R1–R6 | Applies discount and shipping subsidy, mutating the `Order` in place. |
| `calculate_priority_and_quota()` | Explicit merge sort + first-fit allocation | Stable descending sort by priority score, then assigns dispatch status against the 150 kg limit. |
| `export_dispatch_schedule()` | `csv.DictWriter` | Writes `output/final_dispatch_schedule.csv`. |
| `interactive_order_search()` | Binary search on an `order_id` index | Case-insensitive lookup that shows the applied rule, price breakdown and dispatch status. |

The engine uses the standard library only and runs on a clean Python install.

---

## 3. Business Rules

### A. Shipping rate matrix (IDR)

Base product price: **Rp120,000 per kg** (uniform simulated price, for audit clarity).

| Zone | Col 0: Light (1–5 kg) | Col 1: Medium (6–20 kg) | Col 2: Cargo (> 20 kg) |
| :--- | ---: | ---: | ---: |
| **Row 0: Zone 0** (in-city) | Rp15,000 | Rp25,000 | Rp40,000 |
| **Row 1: Zone 1** (inter-city) | Rp30,000 | Rp55,000 | Rp85,000 |
| **Row 2: Zone 2** (out-of-province) | Rp60,000 | Rp110,000 | Rp175,000 |

### B. Promo and shipping subsidy Decision Table

| Rule | Segment | Weight | Zone | Product discount | Shipping subsidy | Business rationale |
| :---: | :--- | :--- | :--- | :---: | :---: | :--- |
| **R1** | `Kafe` (B2B) | ≥ 20 kg | 0 or 1 | **15%** | **100% (free)** | Retain wholesale partners at short and medium range |
| **R2** | `Kafe` (B2B) | ≥ 20 kg | 2 | **15%** | **50%** | Protect margin against out-of-province cargo rates |
| **R3** | `Kafe` (B2B) | 6–19 kg | All | **8%** | 0% | Reward mid-size B2B purchases |
| **R4** | `Retail` (B2C) | ≥ 5 kg | 0 | **5%** | **100% (free)** | Grow local basket size |
| **R5** | `Retail` (B2C) | ≥ 5 kg | 1 or 2 | 0% | 0% | Avoid shipping losses on retail margin |
| **R6** | `Kafe` / `Retail` | < 6 kg (Kafe) / < 5 kg (Retail) | All | 0% | 0% | Standard order, no promo |

### C. Calculation order per order

```text
base_price      = weight_kg × 120,000
discount_amount = base_price × product_discount
shipping_cost   = SHIPPING_MATRIX[zone][weight_category] × (1 − shipping_subsidy)
final_total     = base_price − discount_amount + shipping_cost
```

### D. Priority score and warehouse quota

```text
priority_score = (is_same_day × 100) + (is_kafe × 50) + (weight_kg × 1)
```

Orders are sorted from highest to lowest score. The engine accumulates `weight_kg` down the list. Orders that fit within the cumulative **150 kg** limit get `DISPATCH_TODAY`; the rest get `BACKLOG_TOMORROW`.

**First-fit rule.** When an order does not fit the remaining quota, it goes to backlog and the scan continues, so lighter orders further down can still use the leftover capacity. Total dispatched weight never exceeds 150 kg. In the sample batch, `KNR-2611-008` (30 kg, score 80) moves to backlog, while `KNR-2611-003` (12 kg) and `KNR-2611-011` (2 kg) fill the remaining 14 kg.

---

## 4. System Flowchart

```mermaid
flowchart TD
    A([Start]) --> B[/"Read: raw_orders_roastery.csv"/]
    B --> C["Load 2D Shipping Matrix"]
    C --> D{"Next Row Exists?"}
    D -- Yes --> E{"Is Data Valid?<br/>weight > 0 & zone in 0..2"}
    E -- No --> F["Log Corrupted Row & Skip"]
    F --> D
    E -- Yes --> G["Instantiate Order Object"]
    G --> H["Evaluate Decision Table R1-R6"]
    H --> I["Calculate Final Total & Priority Score"]
    I --> D
    D -- No --> J["Sort Orders Descending by Priority Score"]
    J --> K["Allocate Daily Warehouse Quota: Max 150 kg"]
    K --> L[/"Export: final_dispatch_schedule.csv"/]
    L --> M{"Search Order ID?"}
    M -- Yes --> N["Execute Search & Display Order Audit"]
    N --> M
    M -- No --> O([End])
```

---

## 5. Getting Started (Windows)

**Requirements:** Python 3.8 or newer. No packages to install.

Open Command Prompt (CMD):

```cmd
cd /d D:\Portfolio\roastery-promo-engine
python --version
python src/roastery_rule_engine.py
```

The run prints the skipped-row log and a schedule summary, writes `output/final_dispatch_schedule.csv`, then opens the order search prompt. Type an `order_id` to audit an order, or `q` to quit.

Optional arguments:

```cmd
python src/roastery_rule_engine.py [input_csv] [output_csv] [--no-search]
```

Use `--no-search` to run the batch without the interactive prompt.

Run the test suite:

```cmd
python -m unittest discover -s tests -v
```

Expected result: `Ran 23 tests ... OK`.

If `python` is not recognised, use the Windows launcher: `py src/roastery_rule_engine.py`.

---

## 6. Sample Output

Worked examples, calculated from the rules above:

| Input | Rule | Base price | Discount | Shipping | Final total | Priority |
| :--- | :---: | ---: | ---: | ---: | ---: | ---: |
| Kafe, 25 kg, Zone 2, same-day | R2 | Rp3,000,000 | Rp450,000 (15%) | Rp87,500 (50% of Rp175,000) | **Rp2,637,500** | 175 |
| Kafe, 10 kg, Zone 1, regular | R3 | Rp1,200,000 | Rp96,000 (8%) | Rp55,000 | **Rp1,159,000** | 60 |
| Retail, 5 kg, Zone 0, regular | R4 | Rp600,000 | Rp30,000 (5%) | Rp0 (free, rate Rp15,000) | **Rp570,000** | 5 |

Terminal output on `data/raw_orders_roastery.csv` (abridged):

```text
[WARN] line 8 skipped (KNR-2611-007): weight_kg -5 must be greater than 0
[WARN] line 15 skipped (KNR-2611-014): zone 9 is outside the valid range 0-2
[WARN] line 21 skipped (KNR-2611-020): customer_type <empty> is not one of ('Kafe', 'Retail')
[INFO] 22 valid orders loaded, 3 rows skipped

 #  ORDER ID      CUSTOMER                   TYPE      KG Z SD RULE    FINAL TOTAL SCORE  STATUS
------------------------------------------------------------------------------------------------
 1  KNR-2611-010  Kedai Ombak Senggigi       Kafe      35 2  1 R2      Rp3.657.500   185  DISPATCH_TODAY
 2  KNR-2611-001  Kedai Kopi Lereng Merapi   Kafe      25 0  1 R1      Rp2.550.000   175  DISPATCH_TODAY
 3  KNR-2611-021  Kopi Kampung Lawas         Kafe      22 1  1 R1      Rp2.244.000   172  DISPATCH_TODAY
...
11  KNR-2611-008  Kopi Sudut Braga           Kafe      30 1  0 R1      Rp3.060.000    80  BACKLOG_TOMORROW
...
16  KNR-2611-003  Ruang Seduh Bintaro        Kafe      12 1  0 R3      Rp1.379.800    62  DISPATCH_TODAY
...
22  KNR-2611-011  Agus Prasetyo              Retail     2 0  0 R6        Rp255.000     2  DISPATCH_TODAY
------------------------------------------------------------------------------------------------
Dispatch today   : 12 orders, 150 / 150 kg (100.0% capacity)
Backlog tomorrow : 10 orders, 167 kg
Total discount   : Rp4.327.200
Shipping subsidy : Rp642.500
Invoice total    : Rp34.545.300
```

Order audit:

```text
order_id> KNR-2611-010
Order ID        : KNR-2611-010
Customer        : Kedai Ombak Senggigi (Kafe)
Weight / Zone   : 35 kg / zone 2
Same day        : yes
Rule applied    : R2
Base price      : Rp4.200.000
Discount        : -Rp630.000 (15%)
Shipping        : Rp87.500 (rate Rp175.000, subsidy 50%)
Final total     : Rp3.657.500
Priority score  : 185
Dispatch status : DISPATCH_TODAY
```

Output file columns (`output/final_dispatch_schedule.csv`):

```text
dispatch_rank,order_id,customer_name,customer_type,weight_kg,zone,is_same_day,rule_id,base_price,discount_amount,shipping_cost,final_total,priority_score,dispatch_status
```

---

## 7. Execution Screenshots

<!-- Save screenshots in docs/screenshots/ with the file names below -->

| Screenshot | What it shows |
| :--- | :--- |
| ![Validation log](docs/screenshots/01_validation_log.png) | Three corrupted rows detected and skipped, batch continues |
| ![Dispatch summary](docs/screenshots/02_dispatch_summary.png) | Orders ranked by priority score with the 150 kg cut-off |
| ![Order search](docs/screenshots/03_order_search.png) | Audit view for one `order_id`: rule applied, price breakdown, status |
| ![Unit tests](docs/screenshots/04_unit_tests.png) | Test suite passing |

---

## 8. Project Structure

```text
roastery-promo-engine/
├── data/
│   └── raw_orders_roastery.csv       # 25-row synthetic POS export, incl. 3 corrupted rows
├── docs/
│   └── screenshots/                  # Terminal screenshots for this README
├── output/
│   ├── .gitkeep
│   └── final_dispatch_schedule.csv   # Generated dispatch schedule
├── src/
│   ├── __init__.py
│   └── roastery_rule_engine.py       # Rule engine
├── tests/
│   ├── __init__.py
│   └── test_roastery_rule_engine.py  # 23 unit tests: R1–R6, validation, 150 kg quota
├── .gitignore
├── requirements.txt                  # Intentionally empty: standard library only
└── README.md
```

---

## 9. Assumptions & Limitations

- Weight is recorded in whole kilograms. Under this assumption R1 to R6 cover every segment, weight and zone combination with no overlap.
- Shipping-rate thresholds and promo thresholds are separate. A 20 kg order is charged the Medium rate but already qualifies for the wholesale discount in R1/R2.
- Valid zones are 0, 1 and 2. Rows with a zone outside that range, weight ≤ 0, an empty customer type or a duplicate `order_id` are logged as corrupted and skipped.
- Orders with equal priority scores keep their input order (stable merge sort).
- A single order heavier than 150 kg cannot fit the daily quota and is set to `BACKLOG_TOMORROW`.
- First-fit allocation fills the quota greedily by priority. It does not search for the weight combination that maximises dispatched revenue.
- Order search builds a separate index sorted by `order_id` so binary search stays valid while the schedule remains sorted by priority.
- Out of scope: inventory management, multiple SKUs with different prices, multiple warehouses, real-time POS integration.

---

## 10. Roadmap

- [ ] Move the shipping matrix and Decision Table to a config file (JSON/CSV) so the business team can update rates without touching code.
- [ ] Evaluate an optimisation-based allocation (knapsack) to raise utilisation of the 150 kg quota.
- [ ] Daily summary report: total margin, capacity utilisation, backlog count.
- [ ] Carry backlog orders into the next day's run with an ageing bonus on priority score.
- [ ] Expose the 150 kg daily limit as a command-line argument.

---

## Author

**M. Badaruddin**  
Independent portfolio project, built to apply the *Fundamental Algoritma* course by Coding Studio (certificate issued 15 November 2026, [verify](https://member.codingstudio.id/certificate/D6Y2KMRFUR)).

Case study: [Notion](https://app.notion.com/p/42995901f6718072975cf2d266ec4fc2)
