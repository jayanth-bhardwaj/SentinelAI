"""Fetch only public Actions measurements. No redirects or server account credentials."""

import json
from http.client import HTTPException as HTTPError
from urllib.error import HTTPError as ResponseError
from urllib.request import HTTPRedirectHandler, Request, build_opener

from fastapi import HTTPException
from pydantic import ValidationError

from frontend.public.sentinel_connect import github_samples

from .projects import Connector, Report


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def public_runs(connector):
    if not connector or connector.get("provider") != "github":
        raise HTTPException(422, "Configure a GitHub repository first.")
    source = Connector.model_validate(connector)
    request = Request(
        f"https://api.github.com/repos/{source.target}/actions/runs?status=completed&per_page=30",
        headers={
            "User-Agent": "SentinelAI-Public-Actions",
            "Accept": "application/vnd.github+json",
        },
    )
    try:
        with build_opener(NoRedirect).open(request, timeout=8) as response:
            data = json.loads(response.read(4 * 1024 * 1024))
        runs = data["workflow_runs"]
        if len(runs) > 30 or any(
            job["repository"]["private"] is not False
            or job["repository"]["full_name"].lower() != source.target
            for job in runs
        ):
            raise ValueError
        samples = github_samples(data)
        if not samples:
            raise HTTPException(
                422,
                "No qualifying completed runs found. Check whether GitHub Actions has run for this repository.",
            )
        return Report(
            **source.model_dump(), records=sorted(samples, key=lambda s: s["timestamp"])
        )
    except ResponseError as exc:
        exc.close()
        if exc.code in {403, 429}:
            raise HTTPException(
                429,
                "GitHub rate limit or access restriction. Try later or use the local connector.",
            ) from None
        raise HTTPException(
            422,
            "Public repository unavailable. Use the local connector for private repositories.",
        ) from None
    except (
        OSError,
        HTTPError,
        KeyError,
        TypeError,
        ValueError,
        AttributeError,
        OverflowError,
        ValidationError,
    ):
        raise HTTPException(
            502, "Could not verify public GitHub runs. Try the local connector."
        ) from None
