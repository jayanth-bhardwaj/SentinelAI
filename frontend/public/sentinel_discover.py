"""Inventory a trusted checkout locally. Only output recognized technology labels."""

import json
import os
import re
from pathlib import Path

MANIFESTS = {
    "requirements.txt",
    "pyproject.toml",
    "package.json",
    "compose.yaml",
    "compose.yml",
    "docker-compose.yml",
    "docker-compose.yaml",
}
LIMIT = 131072
SKIP = {
    "node_modules",
    "dist",
    "vendor",
    "build",
    "venv",
    "__pycache__",
    "target",
    "coverage",
}


def eligible(path):
    return all(
        not part.startswith(".") and part not in SKIP for part in path.split("/")
    )


def detect(paths, read):
    tags = set()
    manifests = []
    for path in paths:
        if re.fullmatch(r"\.github/workflows/[\w.-]+\.ya?ml", path):
            tags.add("GitHub Actions")
        if not eligible(path):
            continue
        name = path.split("/")[-1].lower()
        if name in MANIFESTS:
            manifests.append(path)
        if name == "dockerfile" or name.endswith(".dockerfile") or "compose.y" in name:
            tags.add("Docker")
        if name in {"worker.py", "worker.ts", "worker.js", "tasks.py"}:
            tags.add("Worker")
        if name in {
            "orders.py",
            "orders.ts",
            "orders.js",
            "payments.py",
            "payments_webhook.py",
        }:
            tags.add("Orders")
    manifests.sort(key=lambda p: (p.count("/"), p))
    partial = len(manifests) > 6
    for path in manifests[:6]:
        raw = read(path)
        if raw is None:
            partial = True
            continue
        text = raw.decode("utf-8", errors="replace").lower()
        name = path.split("/")[-1]
        if name == "package.json":
            try:
                data = json.loads(text)
                if not all(
                    isinstance(data.get(group, {}), dict)
                    for group in ("dependencies", "devdependencies")
                ):
                    raise ValueError
                text = " ".join(
                    k
                    for group in ("dependencies", "devdependencies")
                    for k in data.get(group, {})
                )
            except (ValueError, AttributeError, RecursionError):
                partial = True
                continue
        else:
            text = re.sub(r"#[^\n]*", "", text)
        for tag, pattern in {
            "FastAPI": "fastapi",
            "Django": "django",
            "Flask": "flask",
            "React": "react",
            "Vue": "vue",
            "Express": "express",
            "PostgreSQL": "postgres(?:ql)?|psycopg2?|asyncpg",
            "MySQL": "mysql|pymysql|mysqlclient",
            "Worker": "celery|bullmq",
            "OpenTelemetry": "opentelemetry",
        }.items():
            if re.search(r"\b(?:" + pattern + r")\b", text):
                tags.add(tag)
    return {"technologies": sorted(tags), "partial": partial}


def local(root):
    root = Path(root).resolve(strict=True)
    paths = []
    for base, dirs, files in os.walk(root):
        folder = Path(base)
        dirs[:] = [
            d
            for d in dirs
            if d not in SKIP
            and (not d.startswith(".") or d == ".github")
            and not (folder / d).is_symlink()
        ]
        for name in files:
            if name.startswith(".") or (folder / name).is_symlink():
                continue
            paths.append((folder / name).relative_to(root).as_posix())
            if len(paths) > 30000:
                raise SystemExit("Choose a smaller checkout (30,000 files maximum).")

    def read(path):
        p = root / path
        if not p.is_file() or p.is_symlink() or not p.resolve().is_relative_to(root):
            return None
        with p.open("rb") as f:
            data = f.read(LIMIT + 1)
        return data if len(data) <= LIMIT else None

    return detect(paths, read)


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checkout")
    print(json.dumps(local(parser.parse_args().checkout)))
