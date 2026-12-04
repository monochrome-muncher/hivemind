"""Production entry point: build the app from settings and serve it.

Store and embeddings are imported lazily, so unit tests injecting fakes never import them.
"""

from __future__ import annotations

import logging

import uvicorn
from fastapi import FastAPI

from hivemind.api.deps import HivemindApp, create_app
from hivemind.config import (
    SearchConfig,
    Settings,
    bind_host,
    bind_port,
    configure_logging,
    load_settings,
)
from hivemind.ports import Authenticator, Embedder, Extractor, Store
from hivemind.services.wiring import build_services_for, log_startup

logger = logging.getLogger(__name__)


def create_app_for_config(
    settings: Settings,
    *,
    store: Store | None = None,
    embedder: Embedder | None = None,
    authenticator: Authenticator | None = None,
    extractor: Extractor | None = None,
    search_config: SearchConfig | None = None,
) -> HivemindApp:
    """Build a HivemindApp from settings; tests pass fakes, anything unset is built (SPEC §8.2, ADR
    0007)."""
    store = store if store is not None else _build_store(settings)
    embedder = embedder if embedder is not None else _build_embedder(settings)
    authenticator = authenticator if authenticator is not None else _build_authenticator(settings)
    extractor = extractor if extractor is not None else _build_extractor(settings)
    services = build_services_for(
        settings,
        store,
        embedder,
        extractor=extractor,
        authenticator=authenticator,
        search_config=search_config,
    )
    return HivemindApp(
        services=services,
        store=store,
        embedder=embedder,
        authenticator=authenticator,
        require_stored_keys=settings.require_stored_keys,
        idle_agent_days=settings.idle_agent_days,
    )


def create_app_from_settings(
    settings: Settings,
    *,
    store: Store | None = None,
    embedder: Embedder | None = None,
    authenticator: Authenticator | None = None,
    extractor: Extractor | None = None,
    search_config: SearchConfig | None = None,
) -> FastAPI:
    """Build the FastAPI app from settings (for tests and tooling)."""
    return create_app(
        create_app_for_config(
            settings,
            store=store,
            embedder=embedder,
            authenticator=authenticator,
            extractor=extractor,
            search_config=search_config,
        )
    )


def run() -> None:
    """Console entry point (``hivemind-api``): serve the REST surface."""
    settings = load_settings()
    configure_logging(settings.log_level)
    log_startup(logger, "hivemind-api", settings)
    fastapi_app = create_app_from_settings(settings)
    uvicorn.run(
        fastapi_app,
        host=bind_host(),
        port=bind_port(8000),
    )


def _build_store(settings: Settings) -> Store:
    from hivemind.store import build_store

    return build_store(settings)


def _build_embedder(settings: Settings) -> Embedder:
    from hivemind.embeddings import build_embedder

    return build_embedder(settings)


def _build_authenticator(settings: Settings) -> Authenticator:
    """The production Authenticator; keys live in the credentials table (ADR 0012)."""
    from hivemind.store import build_authenticator

    return build_authenticator(settings)


def _build_extractor(settings: Settings) -> Extractor | None:
    """The production Extractor, or ``None`` when its endpoint is unset (ADR 0016)."""
    from hivemind.extractor import build_extractor

    return build_extractor(settings)
