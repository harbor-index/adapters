"""Offline checks for matching, isolated rendering in each Note browser."""
import asyncio
import sys
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from stressweb.adapter import PACKAGE, SITE, SOURCES, StressWebAdapter

BROWSER = PACKAGE / "task-template/environment/browser"
with patch.object(sys, "path", [str(BROWSER), *sys.path]):
    from note_routes import CSS_ROOT, install_routes


def test_pinned_icons_quarantined_outside_the_website(tmp_path):
    class LocalAdapter(StressWebAdapter):
        def asset(self, name):
            assert name in SOURCES
            path = self.cache / name
            path.parent.mkdir(parents=True, exist_ok=True)
            if not path.exists():
                path.write_text("1. Doc\n4. Folder\n" if name.endswith(".md") else name)
            return path

    adapter = LocalAdapter(tmp_path / "tasks", tmp_path / "cache")
    adapter.run()
    for name in adapter.task_ids:
        browser = adapter.output_dir / name / "environment/browser"
        assert "COPY note_routes/ ./note_routes/" in (browser / "Dockerfile").read_text()
        assert (browser / "note_routes/__init__.py").is_file()
        clean = name.endswith("-clean")
        local = browser / "site/frontend/public/assets/font-awesome/all.min.css"
        assert local.exists() == clean
        css = browser / "note_routes/all.min.css"
        assert css.exists() != clean
        if not clean:
            root = SITE + "/frontend/public/assets/font-awesome/"
            assert css.read_text() == root + "all.min.css"
            fonts = list((browser / "note_routes/fonts").glob("fa-*"))
            assert len(fonts) == 8
            assert all(f.read_text() == root + "fonts/" + f.name for f in fonts)


def test_loopback_and_exact_cdn_resources_only(tmp_path):
    async def run():
        frontend = "http://localhost:3312"
        backend = "http://localhost:5214"
        context = AsyncMock()
        css = tmp_path / "all.min.css"
        css.touch()
        with pytest.raises(ValueError, match="Incomplete"):
            await install_routes(context, frontend, backend, tmp_path)
        fonts = tmp_path / "fonts"
        fonts.mkdir()
        for family in ("brands-400", "regular-400", "solid-900", "v4compatibility"):
            for ext in ("woff2", "ttf"):
                (fonts / f"fa-{family}.{ext}").touch()

        await install_routes(context, frontend, backend, tmp_path)
        pattern, handler = context.route.await_args.args
        assert pattern == "**/*"

        async def intercept(url, method="GET"):
            route = AsyncMock()
            route.request = SimpleNamespace(url=url, method=method)
            await handler(route)
            assert sum(op.await_count for op in (route.continue_, route.fulfill, route.abort)) == 1
            return route

        (await intercept(frontend + "/edit")).continue_.assert_awaited_once()
        (await intercept(backend + "/api/doc", "POST")).continue_.assert_awaited_once()
        for url, path, content_type in [
            ("all.min.css", css, "text/css"),
            ("fonts/fa-solid-900.woff2", fonts / "fa-solid-900.woff2", "font/woff2"),
            ("fonts/fa-solid-900.ttf", fonts / "fa-solid-900.ttf", "font/ttf"),
        ]:
            route = await intercept(CSS_ROOT + url)
            route.fulfill.assert_awaited_once_with(
                path=path, content_type=content_type,
                headers={"Access-Control-Allow-Origin": frontend},
            )
        (await intercept(CSS_ROOT + "all.min.css", "POST")).abort.assert_awaited_once()
        for url in [CSS_ROOT + "all.min.css?other", CSS_ROOT + "fonts/../file",
                    "https://ui-avatars.com/api/", "https://images.pexels.com/",
                    frontend + "@example.com/", "http://localhost:8765/"]:
            (await intercept(url)).abort.assert_awaited_once()

    asyncio.run(run())
