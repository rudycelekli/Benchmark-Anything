"""MCP server scoped to a trusted operator's public export."""

from pathlib import Path

from .bundles import PublicBundle, read_bundle
from .contracts import digest


def make_server(public_directory: Path):
    from mcp.server.fastmcp import FastMCP

    bundle = read_bundle(public_directory, "public")
    assert isinstance(bundle, PublicBundle)
    if any(task.split == "protected" for task in bundle.tasks):
        raise ValueError("MCP cannot serve protected tasks")
    server = FastMCP("BenchmarkAnything")
    tasks = {task.id: task for task in bundle.tasks}

    @server.tool()
    def describe_suite() -> dict:
        """Return the suite contract and export digest."""
        return {"suite": bundle.suite.model_dump(mode="json"), "sha256": digest(bundle)}

    @server.tool()
    def list_tasks() -> list[dict]:
        """List public task identifiers and families."""
        return [
            {"id": task.id, "domain": task.domain, "family": task.family, "split": task.split}
            for task in tasks.values()
        ]

    @server.tool()
    def get_task(task_id: str) -> dict:
        """Return the public instructions and input file map for a task."""
        if task_id not in tasks:
            raise ValueError("unknown public task ID")
        return tasks[task_id].model_dump(mode="json")

    return server


def main() -> None:
    import argparse

    parser = argparse.ArgumentParser(prog="python -m benchmark_anything.mcp")
    parser.add_argument("public_directory", type=Path)
    args = parser.parse_args()
    make_server(args.public_directory).run(transport="stdio")


if __name__ == "__main__":
    main()
