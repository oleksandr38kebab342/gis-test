import argparse
import subprocess
import sys
from pathlib import Path


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run part1 then part2 with a chosen input file."
    )
    parser.add_argument(
        "--input-file",
        default="Вихідні дані.xlsx",
        help="Input file name for part 1 (default: Вихідні дані.xlsx).",
    )
    return parser.parse_args()


def run_part1(input_file: str) -> None:
    script = Path(__file__).with_name("part1_transform.py")
    input_path = Path(__file__).with_name(input_file)
    output_path = Path(__file__).with_name("output.xlsx")

    command = [
        sys.executable,
        str(script),
        "--input",
        str(input_path),
        "--output",
        str(output_path),
    ]
    subprocess.check_call(command)


def run_part2() -> None:
    script = Path(__file__).with_name("part2_upload.py")
    output_path = Path(__file__).with_name("output.xlsx")

    command = [
        sys.executable,
        str(script),
        "--input",
        str(output_path),
        "--strict-mapping",
    ]
    subprocess.check_call(command)


def main() -> None:
    args = parse_args()
    run_part1(args.input_file)
    run_part2()


if __name__ == "__main__":
    main()
