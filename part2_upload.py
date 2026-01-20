import argparse
import json
import logging
import time
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

import pandas as pd

import config


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Stage 2: upload output.xlsx into a Hosted Feature Layer in ArcGIS Online. "
            "Supports appending and updating features as required."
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
        default="output.xlsx",
        help="Path to output .xlsx/.csv produced in part 1 (default: output.xlsx).",
    )
    parser.add_argument(
        "--item-id",
        default=config.DEFAULT_ITEM_ID,
        help="ArcGIS Online item id of the Hosted Feature Layer.",
    )
    parser.add_argument(
        "--layer-index",
        type=int,
        default=config.DEFAULT_LAYER_INDEX,
        help="Layer index inside the item (default: 0).",
    )
    parser.add_argument(
        "--mode",
        choices=["append", "update", "both"],
        default="append",
        help="Whether to append, update, or do both (default: append).",
    )
    parser.add_argument(
        "--no-clear-existing",
        action="store_true",
        help="Do not delete existing features before append/both.",
    )
    parser.add_argument(
        "--update-field",
        default=None,
        help=(
            "Field name used to match existing features for updates. "
            "If provided, updates are matched by this field and OBJECTID is resolved automatically."
        ),
    )
    parser.add_argument(
        "--update-fields",
        default=None,
        help=(
            "Comma-separated list of field names used to match existing features for updates. "
            "Use this for composite keys, e.g. 'd_date,t_region,t_city'."
        ),
    )
    parser.add_argument(
        "--update-by-order",
        action="store_true",
        help=(
            "Update existing features by OBJECTID order using the input row order. "
            "Use when existing rows are empty and no reliable key is available."
        ),
    )
    parser.add_argument(
        "--mapping-file",
        default=None,
        help=(
            "Optional JSON file with field mapping: {\"source_col\": \"layer_field\"}. "
            "If not provided, columns are used as-is."
        ),
    )
    parser.add_argument(
        "--strict-mapping",
        action="store_true",
        help="If set, only mapped fields are sent to the layer.",
    )
    parser.add_argument(
        "--chunk-size",
        type=int,
        default=config.DEFAULT_CHUNK_SIZE,
        help="Batch size for edit_features (default: 200).",
    )
    parser.add_argument(
        "--max-retries",
        type=int,
        default=config.DEFAULT_MAX_RETRIES,
        help="Max retries for edit operations (default: 3).",
    )
    parser.add_argument(
        "--retry-wait",
        type=float,
        default=config.DEFAULT_RETRY_WAIT,
        help="Seconds to wait between retries (default: 1.5).",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Do not modify the layer; only log intended actions.",
    )
    return parser.parse_args()


def read_input(path: str) -> pd.DataFrame:
    if path.lower().endswith(".csv"):
        return pd.read_csv(path)
    return pd.read_excel(path)


def load_mapping(path: Optional[str]) -> Dict[str, str]:
    if not path:
        return {}
    mapping_path = Path(path)
    if not mapping_path.exists():
        raise FileNotFoundError(f"Mapping file not found: {mapping_path}")
    with mapping_path.open("r", encoding="utf-8") as handle:
        raw = json.load(handle)
    if not isinstance(raw, dict):
        raise ValueError("Mapping file must be a JSON object of {source: target} pairs.")
    return {str(k): str(v) for k, v in raw.items()}




def normalize_value(value: Any) -> Any:
    if pd.isna(value):
        return None
    if isinstance(value, pd.Timestamp):
        return value.to_pydatetime()
    return value


def build_attributes(
    row: pd.Series,
    mapping: Dict[str, str],
    strict_mapping: bool,
) -> Dict[str, Any]:
    attrs: Dict[str, Any] = {}
    for col, value in row.items():
        if strict_mapping and col not in mapping:
            continue
        target = mapping.get(col, col)
        attrs[target] = normalize_value(value)
    return attrs


def find_coordinate_value(row: pd.Series, candidates: List[str]) -> Optional[float]:
    for name in candidates:
        if name in row.index:
            value = row[name]
            if pd.isna(value):
                continue
            try:
                return float(value)
            except (TypeError, ValueError):
                continue
    return None


def build_geometry(row: pd.Series) -> Optional[Dict[str, Any]]:
    lat = find_coordinate_value(row, ["lat", "latitude", "y"])
    lon = find_coordinate_value(row, ["long", "lon", "longitude", "x"])
    if lat is None or lon is None:
        return None
    return {"x": lon, "y": lat, "spatialReference": {"wkid": 4326}}


def translate_field_name(field: str, layer_fields: List[str]) -> str:
    if field in layer_fields:
        return field
    lowered = field.lower()
    if lowered == "d_date":
        return "date_1" if "date_1" in layer_fields else field
    if lowered == "t_region":
        return "Область" if "Область" in layer_fields else field
    if lowered == "t_city":
        return "city" if "city" in layer_fields else field
    if lowered.startswith("i_value_"):
        suffix = lowered.replace("i_value_", "")
        candidate = f"value_{suffix}"
        return candidate if candidate in layer_fields else field
    return field


def infer_mapping(columns: List[str], layer_fields: List[str]) -> Dict[str, str]:
    mapping: Dict[str, str] = {}
    for col in columns:
        if col in layer_fields:
            mapping[col] = col
            continue
        lowered = str(col).strip().lower()
        if lowered == "дата":
            mapping[col] = "date_1" if "date_1" in layer_fields else col
            continue
        if lowered == "область":
            mapping[col] = "Область" if "Область" in layer_fields else col
            continue
        if lowered == "місто":
            mapping[col] = "city" if "city" in layer_fields else col
            continue
        if lowered.startswith("значення"):
            suffix = lowered.replace("значення", "").strip()
            if suffix.isdigit():
                candidate = f"value_{suffix}"
                mapping[col] = candidate if candidate in layer_fields else col
            continue
        if lowered in {"long", "lon", "longitude", "x"}:
            mapping[col] = "long" if "long" in layer_fields else col
            continue
        if lowered in {"lat", "latitude", "y"}:
            mapping[col] = "lat" if "lat" in layer_fields else col
            continue
    return mapping


def chunked(items: List[Dict[str, Any]], size: int = 200) -> Iterable[List[Dict[str, Any]]]:
    for i in range(0, len(items), size):
        yield items[i : i + size]


def make_key(attributes: Dict[str, Any], fields: List[str]) -> str:
    return "|".join(str(attributes.get(field)) for field in fields)


def resolve_object_ids(
    layer,
    update_fields: List[str],
) -> Dict[str, Any]:
    object_id_field = layer.properties.objectIdField
    query = layer.query(
        where="1=1",
        out_fields=",".join(update_fields + [object_id_field]),
        return_geometry=False,
        return_all_records=True,
    )
    resolved: Dict[str, Any] = {}
    for feature in query.features:
        key = make_key(feature.attributes, update_fields)
        oid = feature.attributes.get(object_id_field)
        if key in resolved and oid is not None:
            # Keep the smallest OBJECTID deterministically if duplicates exist
            prev = resolved[key]
            try:
                if oid < prev:
                    resolved[key] = oid
            except Exception:
                # Fallback: keep the first, just log
                logging.warning("Duplicate key encountered for update_fields=%s; keeping first. key=%s", update_fields, key)
        else:
            resolved[key] = oid
    return resolved


def edit_with_retry(
    layer: Any,
    *,
    adds: Optional[List[Dict[str, Any]]] = None,
    updates: Optional[List[Dict[str, Any]]] = None,
    max_retries: int = 3,
    retry_wait: float = 1.5,
) -> Dict[str, Any]:
    last_err: Optional[Exception] = None
    for attempt in range(1, max_retries + 1):
        try:
            return layer.edit_features(adds=adds, updates=updates)
        except Exception as exc:
            last_err = exc
            logging.warning(
                "edit_features failed (attempt %s/%s): %s",
                attempt,
                max_retries,
                exc,
            )
            if attempt < max_retries:
                time.sleep(retry_wait)
    # Exhausted retries
    assert last_err is not None
    raise last_err


def main() -> None:
    from arcgis.features import FeatureLayer  # noqa: F401
    from arcgis.gis import GIS

    args = parse_args()

    # Configure logging
    level = getattr(logging, args.log_level.upper(), logging.INFO)
    logging.basicConfig(
        level=level,
        format="%(asctime)s %(levelname)s %(message)s",
    )

    df = read_input(args.input)
    mapping = load_mapping(args.mapping_file)
    logging.info("Input rows: %s, columns: %s", len(df), list(df.columns))

    gis = GIS("https://www.arcgis.com", anonymous=True)
    item = gis.content.get(args.item_id)
    if item is None:
        raise ValueError(f"Item not found: {args.item_id}")

    if not hasattr(item, "layers") or not item.layers:
        raise ValueError("Item has no layers. Ensure the item is a Hosted Feature Layer.")

    try:
        layer: FeatureLayer = item.layers[args.layer_index]
    except IndexError as exc:
        raise ValueError(f"Layer index out of range: {args.layer_index}") from exc

    resources = item.resources.list()
    logging.debug("Item resources: %s", len(resources))

    layer_fields = [field["name"] for field in layer.properties.fields]

    if mapping:
        mapping = {source: translate_field_name(target, layer_fields) for source, target in mapping.items()}
    else:
        mapping = infer_mapping(list(df.columns), layer_fields)
        if not mapping:
            args.strict_mapping = False
    logging.info("Effective mapping size: %s (strict=%s)", len(mapping), args.strict_mapping)

    features = []
    for _, row in df.iterrows():
        attributes = build_attributes(row, mapping, args.strict_mapping)
        geometry = build_geometry(row)
        feature: Dict[str, Any] = {"attributes": attributes}
        if geometry:
            feature["geometry"] = geometry
        features.append(feature)

    update_fields: List[str] = []
    if args.update_fields:
        update_fields = [field.strip() for field in args.update_fields.split(",") if field.strip()]
    elif args.update_field:
        update_fields = [args.update_field]
    if update_fields:
        update_fields = [translate_field_name(field, layer_fields) for field in update_fields]
    object_id_field = layer.properties.objectIdField

    if args.mode in {"update", "both"} and not update_fields and not args.update_by_order:
        raise ValueError(
            "--update-field/--update-fields or --update-by-order is required for update or both modes."
        )

    updates: List[Dict[str, Any]] = []
    adds: List[Dict[str, Any]] = []

    if args.update_by_order:
        oid_query = layer.query(
            where="1=1",
            out_fields=object_id_field,
            return_geometry=False,
            return_all_records=True,
        )
        object_ids = sorted(
            feature.attributes.get(object_id_field) for feature in oid_query.features
        )
        if len(object_ids) != len(features):
            raise ValueError(
                f"Row count mismatch: input {len(features)} vs layer {len(object_ids)}."
            )
        for oid, feature in zip(object_ids, features):
            feature["attributes"][object_id_field] = oid
            updates.append(feature)
    elif update_fields:
        object_ids = resolve_object_ids(layer, update_fields)
        for feature in features:
            key = make_key(feature["attributes"], update_fields)
            if key in object_ids:
                feature["attributes"][object_id_field] = object_ids[key]
                updates.append(feature)
            else:
                adds.append(feature)
    else:
        adds = features

    if args.mode == "append":
        adds = features
        updates = []
    elif args.mode == "update":
        adds = []

    total_adds = 0
    total_updates = 0

    if args.dry_run:
        logging.info("DRY-RUN: would add %s, update %s", len(adds), len(updates))
        logging.info("DRY-RUN: skipping remote operations")
        print(
            f"Completed. Added: {len(adds)}, Updated: {len(updates)}. "
            f"Layer: {layer.properties.name} (Item {args.item_id})"
        )
        return

    if adds and not args.no_clear_existing:
        # Best-effort delete with retry for robustness
        for attempt in range(1, args.max_retries + 1):
            try:
                layer.delete_features(where="1=1")
                break
            except Exception as exc:
                logging.warning(
                    "delete_features failed (attempt %s/%s): %s",
                    attempt,
                    args.max_retries,
                    exc,
                )
                if attempt < args.max_retries:
                    time.sleep(args.retry_wait)
                else:
                    raise

    if adds:
        for batch in chunked(adds, size=args.chunk_size):
            result = edit_with_retry(
                layer,
                adds=batch,
                updates=None,
                max_retries=args.max_retries,
                retry_wait=args.retry_wait,
            )
            total_adds += len(batch)
            if not result or "addResults" not in result:
                raise RuntimeError("Append failed: no results returned from edit_features.")
            for r in result.get("addResults", []):
                if not r.get("success", False):
                    logging.error("Add error: %s", r)

    if updates:
        for batch in chunked(updates, size=args.chunk_size):
            result = edit_with_retry(
                layer,
                adds=None,
                updates=batch,
                max_retries=args.max_retries,
                retry_wait=args.retry_wait,
            )
            total_updates += len(batch)
            if not result or "updateResults" not in result:
                raise RuntimeError("Update failed: no results returned from edit_features.")
            for r in result.get("updateResults", []):
                if not r.get("success", False):
                    logging.error("Update error: %s", r)

    print(
        f"Completed. Added: {total_adds}, Updated: {total_updates}. "
        f"Layer: {layer.properties.name} (Item {args.item_id})"
    )


if __name__ == "__main__":
    main()
