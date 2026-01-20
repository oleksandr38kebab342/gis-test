import argparse
import logging
import re
from typing import List

import pandas as pd

VALUE_COL_REGEX = re.compile(r"^(Значення|Value)\s*(\d+)$", re.IGNORECASE)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Transform Google Spreadsheet-style table by expanding rows based on "
            "columns 'Значення 1..10' (or 'Value 1..10')."
        )
    )
    parser.add_argument(
        "--log-level",
        default="INFO",
        choices=["CRITICAL", "ERROR", "WARNING", "INFO", "DEBUG"],
        help="Logging level (default: INFO).",
    )
    parser.add_argument(
        "--input",
        required=True,
        help="Path to input .xlsx/.csv file (exported from Google Sheets).",
    )
    parser.add_argument(
        "--output",
        required=True,
        help="Path to output .xlsx/.csv file.",
    )
    parser.add_argument(
        "--sheet",
        default=None,
        help="Optional sheet name (for .xlsx).",
    )
    parser.add_argument(
        "--keep-zero-rows",
        action="store_true",
        help="Keep rows where all value columns are 0 (default: drop).",
    )
    return parser.parse_args()


def detect_value_columns(columns: List[str]) -> List[str]:
    numbered = []
    for col in columns:
        match = VALUE_COL_REGEX.match(str(col).strip())
        if match:
            numbered.append((int(match.group(2)), col))
    numbered.sort(key=lambda item: item[0])
    return [col for _, col in numbered]


def normalize_value(value) -> int:
    if pd.isna(value):
        return 0
    try:
        number = float(str(value).replace(",", "."))
    except ValueError:
        return 0
    return int(number) if number > 0 else 0


def expand_row(row: pd.Series, value_cols: List[str], keep_zero_rows: bool) -> List[dict]:
    values = [normalize_value(row[col]) for col in value_cols]
    max_value = max(values) if values else 0

    if max_value <= 0:
        if not keep_zero_rows:
            return []
        output_row = row.to_dict()
        for col in value_cols:
            output_row[col] = 0
        return [output_row]

    expanded = []
    for i in range(1, max_value + 1):
        output_row = row.to_dict()
        for col, original_value in zip(value_cols, values):
            output_row[col] = 1 if original_value >= i else 0
        expanded.append(output_row)

    return expanded


def transform_table(df: pd.DataFrame, keep_zero_rows: bool) -> pd.DataFrame:
    value_cols = detect_value_columns(list(df.columns))
    if not value_cols:
        raise ValueError("Не знайдено колонок 'Значення 1..10' або 'Value 1..10'.")
    logging.info("Detected value columns: %s", value_cols)

    expanded_rows = []
    for _, row in df.iterrows():
        expanded_rows.extend(expand_row(row, value_cols, keep_zero_rows))

    return pd.DataFrame(expanded_rows, columns=list(df.columns))


def read_input(path: str, sheet: str | None) -> pd.DataFrame:
    if path.lower().endswith(".csv"):
        return pd.read_csv(path)
    data = pd.read_excel(path, sheet_name=sheet)
    if isinstance(data, dict):
        if not data:
            raise ValueError("Файл Excel не містить жодного аркуша.")
        first_sheet = next(iter(data.values()))
        return first_sheet
    return data


def write_output(df: pd.DataFrame, path: str) -> None:
    if path.lower().endswith(".csv"):
        df.to_csv(path, index=False)
    else:
        df.to_excel(path, index=False)


def main() -> None:
    args = parse_args()
    level = getattr(logging, args.log_level.upper(), logging.INFO)
    logging.basicConfig(level=level, format="%(asctime)s %(levelname)s %(message)s")
    df = read_input(args.input, args.sheet)
    logging.info("Input rows: %s, columns: %s", len(df), list(df.columns))
    result = transform_table(df, keep_zero_rows=args.keep_zero_rows)
    logging.info("Output rows: %s", len(result))
    write_output(result, args.output)


if __name__ == "__main__":
    main()
