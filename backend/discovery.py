"""Explicit public GitHub inspection and transactional staging setup."""

import base64
import json
import re
import time
from http.client import HTTPException as TransportError
from urllib.request import Request, build_opener

from fastapi import HTTPException
from pydantic import Field
from sqlalchemy import select

from frontend.public import sentinel_discover as inventory

from . import github, projects
from .database import Project


def discover(source):
    if source.provider != "github":
        raise HTTPException(422, "Choose a GitHub repository.")
    base = f"https://api.github.com/repos/{source.target}/git/"
    deadline = time.monotonic() + 9

    def get(path, limit):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError
        request = Request(
            base + path,
            headers={
                "User-Agent": "SentinelAI-Discovery",
                "Accept": "application/vnd.github+json",
            },
        )
        with build_opener(github.NoRedirect).open(
            request, timeout=min(remaining, 5)
        ) as response:
            data = response.read(limit + 1)
        if len(data) > limit:
            raise ValueError
        return json.loads(data)

    try:
        tree = get("trees/HEAD?recursive=1", 4 * 1024 * 1024)
        files = {
            item["path"]: item
            for item in tree["tree"]
            if item.get("mode") in ("100644", "100755") and item["type"] == "blob"
        }

        def read(path):
            row = files[path]
            if row["size"] > inventory.LIMIT or not re.fullmatch(
                "[0-9a-f]{40}", row["sha"]
            ):
                return None
            data = get("blobs/" + row["sha"], 220000)
            if data["encoding"] != "base64" or data["sha"] != row["sha"]:
                raise ValueError
            content = base64.b64decode(data["content"])
            return content if len(content) <= inventory.LIMIT else None

        result = inventory.detect(files, read)
        result["partial"] |= bool(tree.get("truncated"))
        return result
    except (
        OSError,
        TransportError,
        ValueError,
        TypeError,
        KeyError,
        AttributeError,
        RecursionError,
    ):
        raise HTTPException(
            422,
            "GitHub inventory unavailable or too large. Use the local scanner for private or restricted repositories.",
        ) from None


class Plan(projects.Payload):
    services: list[projects.NewProject] = Field(min_length=1, max_length=12)


def setup(db, user, body):
    projects.require_member(user, True)
    db.refresh(user, with_for_update=True)
    projects.require_member(user, True)
    if user.suspended:
        raise HTTPException(403, "Account suspended.")
    names = {
        name.casefold()
        for name in db.scalars(select(Project.name).where(Project.owner_id == user.id))
    }
    if len(names) + len(body.services) > (user.project_limit or 50):
        raise HTTPException(409, "This plan exceeds your service quota.")
    for item in body.services:
        if item.website or item.records:
            raise HTTPException(422, "Connect live sources after setup.")
        if item.name.casefold() in names:
            raise HTTPException(409, "Choose unique service names.")
        names.add(item.name.casefold())
    created = []
    for item in body.services:
        created.append(
            projects.insert_project(
                db, user, item, created[0]["id"] if created else None, "staging"
            )
        )
    db.commit()
    return created
