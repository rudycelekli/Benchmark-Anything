"""A deterministic, pilot-specific baseline that consumes only the public task JSON."""

import json
import re
import sys


def propose(task):
    files = task["inputs"]
    match task["family"]:
        case "config-change":
            port = int(re.search(r"server\.port to (\d+)", task["prompt"])[1])
            config = json.loads(files["config.json"])
            config["server"]["port"] = port
            return {"config.json": json.dumps(config, indent=2)}
        case "documentation-sync":
            services = json.loads(files["services.json"])
            lines = [f"- {name}: {services[name]}" for name in sorted(services)]
            return {"PORTS.md": "# Ports\n" + "\n".join(lines) + "\n"}
        case "aggregation":
            values = json.loads(files["values.json"])
            summary = {"count": len(values), "sum": sum(values), "minimum": min(values)}
            return {"summary.json": json.dumps(summary)}
        case "normalization":
            values = json.loads(files["records.json"])
            return {
                "normalized.json": json.dumps(sorted({value.strip().lower() for value in values}))
            }
        case "archive-and-index":
            path = next(name for name in files if name.startswith("intake/"))
            archive = path.replace("intake/", "archive/", 1)
            return {
                path: None,
                archive: files[path],
                "index.json": json.dumps({"files": [archive]}),
            }
        case _:
            return {}


if __name__ == "__main__":
    print(json.dumps({"changes": propose(json.load(sys.stdin))}))
