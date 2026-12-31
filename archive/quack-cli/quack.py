"""Minimal zero-dependency task-note CLI."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

DEFAULT_DB = Path("quack_tasks.json")


def load_tasks(db_path: Path = DEFAULT_DB) -> list[dict]:
    """Load tasks from the JSON store."""
    if not db_path.exists():
        return []
    return json.loads(db_path.read_text(encoding="utf-8"))


def save_tasks(tasks: list[dict], db_path: Path = DEFAULT_DB) -> None:
    """Persist tasks to the JSON store."""
    db_path.write_text(json.dumps(tasks, indent=2), encoding="utf-8")


def add_task(title: str, db_path: Path = DEFAULT_DB) -> dict:
    """Add a new task and return it."""
    tasks = load_tasks(db_path)
    task = {"id": len(tasks) + 1, "title": title, "done": False}
    tasks.append(task)
    save_tasks(tasks, db_path)
    return task


def complete_task(task_id: int, db_path: Path = DEFAULT_DB) -> dict:
    """Mark a task as completed by 1-based ID."""
    tasks = load_tasks(db_path)
    for task in tasks:
        if task["id"] == task_id:
            task["done"] = True
            save_tasks(tasks, db_path)
            return task
    raise ValueError(f"Task {task_id} not found")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="quack", description="Quick task CLI")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_add = sub.add_parser("add", help="Add a task")
    p_add.add_argument("title", help="Task title")

    sub.add_parser("list", help="List all tasks")

    p_done = sub.add_parser("done", help="Mark a task done")
    p_done.add_argument("id", type=int, help="Task ID")

    args = parser.parse_args(argv)
    if args.cmd == "add":
        task = add_task(args.title)
        print(f"Added #{task['id']}: {task['title']}")
    elif args.cmd == "list":
        tasks = load_tasks()
        if not tasks:
            print("No tasks yet.")
        for task in tasks:
            mark = "x" if task["done"] else " "
            print(f"[{mark}] {task['id']}: {task['title']}")
    elif args.cmd == "done":
        task = complete_task(args.id)
        print(f"Completed #{task['id']}: {task['title']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
