"""Promo pricing and dispatch scheduling engine for Kopi Nusantara Roastery.

Usage: python src/roastery_rule_engine.py [input_csv] [output_csv] [--no-search]
"""

import csv
import math
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Tuple

PRICE_PER_KG = 120_000
DAILY_LIMIT_KG = 150.0

CUSTOMER_KAFE = "Kafe"
CUSTOMER_RETAIL = "Retail"
VALID_CUSTOMER_TYPES = (CUSTOMER_KAFE, CUSTOMER_RETAIL)
VALID_ZONES = (0, 1, 2)

STATUS_DISPATCH = "DISPATCH_TODAY"
STATUS_BACKLOG = "BACKLOG_TOMORROW"
STATUS_PENDING = "PENDING"

REQUIRED_COLUMNS = (
    "order_id",
    "customer_name",
    "customer_type",
    "weight_kg",
    "zone",
    "is_same_day",
)

# Rows: zone 0 intra-city, 1 inter-city, 2 out of province.
# Columns: light <= 5 kg, medium 6-20 kg, cargo > 20 kg.
SHIPPING_MATRIX: List[List[int]] = [
    [15_000, 25_000, 40_000],
    [30_000, 55_000, 85_000],
    [60_000, 110_000, 175_000],
]

DEFAULT_INPUT = Path(__file__).resolve().parent.parent / "data" / "raw_orders_roastery.csv"
DEFAULT_OUTPUT = Path(__file__).resolve().parent.parent / "output" / "final_dispatch_schedule.csv"


@dataclass
class Order:
    """Single customer order with input attributes and computed results."""

    order_id: str
    customer_name: str
    customer_type: str
    weight_kg: float
    zone: int
    is_same_day: bool
    input_sequence: int = 0
    rule_id: str = ""
    base_price: int = 0
    discount_rate: float = 0.0
    discount_amount: int = 0
    shipping_rate: int = 0
    shipping_subsidy_rate: float = 0.0
    shipping_cost: int = 0
    final_total: int = 0
    priority_score: float = 0.0
    dispatch_status: str = STATUS_PENDING

    @property
    def is_kafe(self) -> bool:
        return self.customer_type == CUSTOMER_KAFE

    @property
    def shipping_subsidy_amount(self) -> int:
        return self.shipping_rate - self.shipping_cost


def _parse_same_day(raw_value: str) -> bool:
    """Parse a same-day flag; accepts 1/0, true/false, yes/no."""
    normalized = raw_value.strip().lower()
    if normalized in ("1", "true", "yes", "y"):
        return True
    if normalized in ("0", "false", "no", "n"):
        return False
    raise ValueError(f"is_same_day '{raw_value}' is not a boolean flag")


def _parse_row(row: Dict[str, str], seen_ids: set) -> Order:
    """Convert one CSV row into an Order or raise ValueError with the reason."""
    order_id = (row.get("order_id") or "").strip().upper()
    customer_name = (row.get("customer_name") or "").strip()
    customer_type = (row.get("customer_type") or "").strip()

    if not order_id:
        raise ValueError("order_id is empty")
    if order_id in seen_ids:
        raise ValueError(f"duplicate order_id '{order_id}'")
    if not customer_name:
        raise ValueError("customer_name is empty")
    if customer_type not in VALID_CUSTOMER_TYPES:
        shown = customer_type if customer_type else "<empty>"
        raise ValueError(f"customer_type {shown} is not one of {VALID_CUSTOMER_TYPES}")

    try:
        weight_kg = float(row.get("weight_kg") or "")
    except ValueError:
        raise ValueError(f"weight_kg '{row.get('weight_kg')}' is not numeric") from None
    if not math.isfinite(weight_kg):
        raise ValueError(f"weight_kg '{row.get('weight_kg')}' is not a finite number")
    if weight_kg <= 0:
        raise ValueError(f"weight_kg {weight_kg:g} must be greater than 0")

    try:
        zone = int((row.get("zone") or "").strip())
    except ValueError:
        raise ValueError(f"zone '{row.get('zone')}' is not an integer") from None
    if zone not in VALID_ZONES:
        raise ValueError(f"zone {zone} is outside the valid range 0-2")

    is_same_day = _parse_same_day(row.get("is_same_day") or "")

    return Order(
        order_id=order_id,
        customer_name=customer_name,
        customer_type=customer_type,
        weight_kg=weight_kg,
        zone=zone,
        is_same_day=is_same_day,
    )


def load_and_validate_orders(filepath) -> List[Order]:
    """Load orders from CSV, skipping and logging invalid rows.

    Raises ValueError when a required column is missing from the header.
    """
    orders: List[Order] = []
    seen_ids: set = set()
    skipped_count = 0

    # utf-8-sig strips the BOM that Excel adds to CSV exports.
    with open(filepath, newline="", encoding="utf-8-sig") as csv_file:
        reader = csv.DictReader(csv_file)
        header = reader.fieldnames or []
        missing_columns = [col for col in REQUIRED_COLUMNS if col not in header]
        if missing_columns:
            raise ValueError(f"Missing required columns: {', '.join(missing_columns)}")

        for line_number, row in enumerate(reader, start=2):
            try:
                order = _parse_row(row, seen_ids)
            except ValueError as error:
                skipped_count += 1
                row_id = (row.get("order_id") or "").strip() or "<no id>"
                print(f"[WARN] line {line_number} skipped ({row_id}): {error}")
                continue
            order.input_sequence = len(orders)
            seen_ids.add(order.order_id)
            orders.append(order)

    print(f"[INFO] {len(orders)} valid orders loaded, {skipped_count} rows skipped")
    return orders


def get_weight_category(weight_kg: float) -> int:
    """Map weight to a shipping matrix column: 0 light, 1 medium, 2 cargo."""
    if weight_kg <= 5:
        return 0
    if weight_kg <= 20:
        return 1
    return 2


def resolve_pricing_rule(order: Order) -> Tuple[str, float, float]:
    """Return (rule_id, discount_rate, shipping_subsidy_rate) per decision table R1-R6."""
    weight = order.weight_kg
    if order.is_kafe:
        if weight >= 20:
            if order.zone in (0, 1):
                return "R1", 0.15, 1.0
            return "R2", 0.15, 0.5
        if weight >= 6:
            return "R3", 0.08, 0.0
        return "R6", 0.0, 0.0

    if weight >= 5:
        if order.zone == 0:
            return "R4", 0.05, 1.0
        return "R5", 0.0, 0.0
    return "R6", 0.0, 0.0


def evaluate_pricing_rules(order: Order, shipping_matrix: List[List[int]]) -> None:
    """Apply decision table R1-R6 and set pricing fields on the order in place."""
    rule_id, discount_rate, subsidy_rate = resolve_pricing_rule(order)
    shipping_rate = shipping_matrix[order.zone][get_weight_category(order.weight_kg)]

    order.rule_id = rule_id
    order.discount_rate = discount_rate
    order.shipping_subsidy_rate = subsidy_rate
    order.base_price = round(order.weight_kg * PRICE_PER_KG)
    order.discount_amount = round(order.base_price * discount_rate)
    order.shipping_rate = shipping_rate
    order.shipping_cost = round(shipping_rate * (1 - subsidy_rate))
    order.final_total = order.base_price - order.discount_amount + order.shipping_cost


def compute_priority_score(order: Order) -> float:
    """Return the dispatch priority score of an order."""
    # Business formula: same-day * 100 + Kafe (B2B) * 50 + weight_kg * 1.
    return int(order.is_same_day) * 100 + int(order.is_kafe) * 50 + order.weight_kg


def _ranks_before(left: Order, right: Order) -> bool:
    """Return True if left ranks ahead of right (score desc, input order asc)."""
    if left.priority_score != right.priority_score:
        return left.priority_score > right.priority_score
    return left.input_sequence <= right.input_sequence


def merge_sort_by_priority(orders: List[Order]) -> List[Order]:
    """Stable merge sort by priority_score, descending."""
    if len(orders) <= 1:
        return list(orders)

    middle = len(orders) // 2
    left_half = merge_sort_by_priority(orders[:middle])
    right_half = merge_sort_by_priority(orders[middle:])

    merged: List[Order] = []
    left_index = right_index = 0
    while left_index < len(left_half) and right_index < len(right_half):
        if _ranks_before(left_half[left_index], right_half[right_index]):
            merged.append(left_half[left_index])
            left_index += 1
        else:
            merged.append(right_half[right_index])
            right_index += 1
    merged.extend(left_half[left_index:])
    merged.extend(right_half[right_index:])
    return merged


def calculate_priority_and_quota(
    orders: List[Order], daily_limit_kg: float = DAILY_LIMIT_KG
) -> List[Order]:
    """Score and rank orders in place, then assign dispatch status by daily quota.

    Uses first-fit allocation; returns the same list in ranked order.
    """
    for order in orders:
        order.priority_score = compute_priority_score(order)

    ranked_orders = merge_sort_by_priority(orders)
    orders[:] = ranked_orders

    # First-fit quota: an order that does not fit goes to backlog, and the scan
    # continues so lighter lower-ranked orders can still fill the remaining kg.
    remaining_kg = daily_limit_kg
    for order in orders:
        if order.weight_kg <= remaining_kg:
            order.dispatch_status = STATUS_DISPATCH
            # Rounding keeps decimal weights (e.g. 149.9 + 0.1) from drifting past the limit.
            remaining_kg = round(remaining_kg - order.weight_kg, 6)
        else:
            order.dispatch_status = STATUS_BACKLOG
    return orders


EXPORT_COLUMNS = (
    "dispatch_rank",
    "order_id",
    "customer_name",
    "customer_type",
    "weight_kg",
    "zone",
    "is_same_day",
    "rule_id",
    "base_price",
    "discount_amount",
    "shipping_cost",
    "final_total",
    "priority_score",
    "dispatch_status",
)


def _format_number(value: float) -> str:
    """Render whole numbers without a trailing .0."""
    return str(int(value)) if float(value).is_integer() else f"{value:g}"


def export_dispatch_schedule(orders: List[Order], output_filepath) -> Path:
    """Write orders to CSV in current list order and return the output path."""
    output_path = Path(output_filepath)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    with open(output_path, "w", newline="", encoding="utf-8") as csv_file:
        writer = csv.writer(csv_file)
        writer.writerow(EXPORT_COLUMNS)
        for rank, order in enumerate(orders, start=1):
            writer.writerow([
                rank,
                order.order_id,
                order.customer_name,
                order.customer_type,
                _format_number(order.weight_kg),
                order.zone,
                int(order.is_same_day),
                order.rule_id,
                order.base_price,
                order.discount_amount,
                order.shipping_cost,
                order.final_total,
                _format_number(order.priority_score),
                order.dispatch_status,
            ])
    return output_path


def build_search_index(orders: List[Order]) -> List[Order]:
    """Return a copy of orders sorted by order_id (insertion sort)."""
    indexed = list(orders)
    for i in range(1, len(indexed)):
        current = indexed[i]
        j = i - 1
        while j >= 0 and indexed[j].order_id > current.order_id:
            indexed[j + 1] = indexed[j]
            j -= 1
        indexed[j + 1] = current
    return indexed


def binary_search_order(indexed_orders: List[Order], order_id: str) -> Optional[Order]:
    """Find an order by order_id in a list sorted by order_id."""
    low, high = 0, len(indexed_orders) - 1
    while low <= high:
        middle = (low + high) // 2
        middle_id = indexed_orders[middle].order_id
        if middle_id == order_id:
            return indexed_orders[middle]
        if middle_id < order_id:
            low = middle + 1
        else:
            high = middle - 1
    return None


def format_rupiah(amount: int) -> str:
    """Format an amount as rupiah, e.g. Rp1.250.000."""
    return "Rp" + f"{amount:,}".replace(",", ".")


def format_order_audit(order: Order) -> str:
    """Return a multi-line audit view of a single order."""
    subsidy_label = f"{order.shipping_subsidy_rate:.0%}"
    lines = [
        f"Order ID        : {order.order_id}",
        f"Customer        : {order.customer_name} ({order.customer_type})",
        f"Weight / Zone   : {_format_number(order.weight_kg)} kg / zone {order.zone}",
        f"Same day        : {'yes' if order.is_same_day else 'no'}",
        f"Rule applied    : {order.rule_id}",
        f"Base price      : {format_rupiah(order.base_price)}",
        f"Discount        : -{format_rupiah(order.discount_amount)} ({order.discount_rate:.0%})",
        f"Shipping        : {format_rupiah(order.shipping_cost)}"
        f" (rate {format_rupiah(order.shipping_rate)}, subsidy {subsidy_label})",
        f"Final total     : {format_rupiah(order.final_total)}",
        f"Priority score  : {_format_number(order.priority_score)}",
        f"Dispatch status : {order.dispatch_status}",
    ]
    return "\n".join(lines)


def interactive_order_search(orders: List[Order]) -> None:
    """Run a terminal lookup loop by order_id until 'q' or EOF."""
    indexed_orders = build_search_index(orders)
    print("\nOrder lookup. Enter an order_id, or 'q' to quit.")
    while True:
        try:
            query = input("order_id> ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            break
        if not query:
            continue
        if query.lower() in ("q", "quit", "exit"):
            break
        match = binary_search_order(indexed_orders, query.upper())
        if match is None:
            print(f"Order '{query}' not found.\n")
        else:
            print(format_order_audit(match) + "\n")


def print_dispatch_summary(orders: List[Order], daily_limit_kg: float = DAILY_LIMIT_KG) -> None:
    """Print the ranked schedule and capacity and margin totals."""
    header = (
        f"{'#':>2}  {'ORDER ID':<13} {'CUSTOMER':<26} {'TYPE':<6} {'KG':>5} "
        f"{'Z':>1} {'SD':>2} {'RULE':<4} {'FINAL TOTAL':>14} {'SCORE':>5}  STATUS"
    )
    print("\n" + header)
    print("-" * len(header))
    for rank, order in enumerate(orders, start=1):
        print(
            f"{rank:>2}  {order.order_id:<13} {order.customer_name[:26]:<26} "
            f"{order.customer_type:<6} {_format_number(order.weight_kg):>5} {order.zone:>1} "
            f"{int(order.is_same_day):>2} {order.rule_id:<4} "
            f"{format_rupiah(order.final_total):>14} {_format_number(order.priority_score):>5}  "
            f"{order.dispatch_status}"
        )

    dispatched = [o for o in orders if o.dispatch_status == STATUS_DISPATCH]
    backlog = [o for o in orders if o.dispatch_status == STATUS_BACKLOG]
    dispatched_kg = sum(o.weight_kg for o in dispatched)
    total_discount = sum(o.discount_amount for o in orders)
    total_subsidy = sum(o.shipping_subsidy_amount for o in orders)
    gross_revenue = sum(o.final_total for o in orders)

    print("-" * len(header))
    print(f"Dispatch today   : {len(dispatched)} orders, {_format_number(dispatched_kg)} / "
          f"{_format_number(daily_limit_kg)} kg ({dispatched_kg / daily_limit_kg:.1%} capacity)")
    print(f"Backlog tomorrow : {len(backlog)} orders, "
          f"{_format_number(sum(o.weight_kg for o in backlog))} kg")
    print(f"Total discount   : {format_rupiah(total_discount)}")
    print(f"Shipping subsidy : {format_rupiah(total_subsidy)}")
    print(f"Invoice total    : {format_rupiah(gross_revenue)}")


def run_pipeline(input_path, output_path, daily_limit_kg: float = DAILY_LIMIT_KG) -> List[Order]:
    """Run the full batch pipeline and return the ranked orders."""
    orders = load_and_validate_orders(input_path)
    for order in orders:
        evaluate_pricing_rules(order, SHIPPING_MATRIX)
    calculate_priority_and_quota(orders, daily_limit_kg)
    saved_path = export_dispatch_schedule(orders, output_path)
    print_dispatch_summary(orders, daily_limit_kg)
    print(f"\n[INFO] Dispatch schedule written to {saved_path}")
    return orders


def main(argv: Optional[List[str]] = None) -> int:
    """CLI entry point. Returns a process exit code."""
    args = list(sys.argv[1:] if argv is None else argv)
    search_enabled = "--no-search" not in args
    positional = [arg for arg in args if not arg.startswith("--")]
    input_path = Path(positional[0]) if len(positional) > 0 else DEFAULT_INPUT
    output_path = Path(positional[1]) if len(positional) > 1 else DEFAULT_OUTPUT

    try:
        orders = run_pipeline(input_path, output_path)
    except (FileNotFoundError, ValueError) as error:
        print(f"[ERROR] {error}")
        return 1

    if search_enabled:
        interactive_order_search(orders)
    return 0


if __name__ == "__main__":
    sys.exit(main())
