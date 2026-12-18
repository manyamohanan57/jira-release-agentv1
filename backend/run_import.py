import argparse
from pathlib import Path

from app.config import DEFAULT_DATASET_PATH
from app.jira.importer import import_dataset, verify_dataset


def main() -> None:
    parser = argparse.ArgumentParser(description="Import dataset.json into Jira Cloud.")
    parser.add_argument(
        "--dataset",
        type=Path,
        default=DEFAULT_DATASET_PATH,
        help="Path to dataset.json",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Optional limit on number of records to import (for testing).",
    )
    parser.add_argument("--verify-only", action="store_true", help="Verify the full import without modifying Jira.")
    args = parser.parse_args()

    if args.verify_only:
        summary = verify_dataset(dataset_path=args.dataset)
        print("Import verification:", summary)
        if not summary["verified"]:
            raise SystemExit(1)
        return
    summary = import_dataset(dataset_path=args.dataset, limit=args.limit)
    print("Import complete:", summary)


if __name__ == "__main__":
    main()
