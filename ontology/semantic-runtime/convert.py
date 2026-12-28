"""Local stdin/stdout bridge to the pinned official Ossie converter."""
import argparse
import json
import os
from pathlib import Path
import sys

import jsonschema

SOURCE_ROOT = Path(os.environ.get("OSSIE_SOURCE_DIR", Path(__file__).resolve().parent / "ossie"))
sys.path.insert(0, str(SOURCE_ROOT / "converters" / "cube" / "src"))
from ossie_cube import convert_ossie_to_cube  # noqa: E402


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--validate-only", action="store_true")
    parser.add_argument("--base-cube")
    args = parser.parse_args()
    # Missing/corrupt packaged Schema is a runtime fault, not a bad user model.
    schema = json.loads((SOURCE_ROOT / "core-spec" / "ossie-schema.json").read_text())
    try:
        model = json.load(sys.stdin)
        jsonschema.Draft202012Validator(schema).validate(model)
        if args.validate_only:
            result = {"diagnostics": []}
        else:
            files, issues = convert_ossie_to_cube(
                json.dumps(model, ensure_ascii=False, sort_keys=True, allow_nan=False),
                dialect="ANSI_SQL",
                base_cube=args.base_cube,
            )
            result = {"files": files, "diagnostics": [
                {"code": item.issue_type.value, "element": item.element_name, "message": item.detail}
                for item in issues]}
        print(json.dumps(result, ensure_ascii=False))
    except Exception as exc:
        print(json.dumps({"error": {"code": "semantic_model_invalid", "message": str(exc)}}, ensure_ascii=False))
        sys.exit(1)


if __name__ == "__main__":
    main()
