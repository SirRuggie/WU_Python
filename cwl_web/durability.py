"""Dashboard lifecycle for the shared Mongo recovery owner."""

import asyncio
import logging
from contextlib import suppress

from utils.cwl_dashboard_state import DashboardDurabilityError, DashboardDurabilityAttention


async def writer_lifecycle(app):
    """Registered first so worker lifecycles stop before the writer is drained."""
    try:
        yield
    finally:
        await app["store"].close_writer()


async def lifecycle(app):
    durability = app["store"].durability
    if durability is None:
        yield
        return

    async def renew():
        degraded = False
        while True:
            await asyncio.sleep(20)
            try:
                if durability.poisoned:
                    await app["store"].run_writer(app["store"].recover_durability)
                else:
                    await app["store"].run_writer(durability.heartbeat)
                if degraded:
                    logging.getLogger(__name__).info(
                        "Dashboard durable storage recovered; saved receipts reconciled."
                    )
                degraded = False
            except DashboardDurabilityAttention:
                # The owner logs the permanent fence once at CRITICAL. Keep the
                # renew task alive, but do not relabel it as automatic recovery.
                degraded = True
            except DashboardDurabilityError:
                if not degraded:
                    logging.getLogger(__name__).warning(
                        "Dashboard storage is recovering; saves are temporarily unavailable."
                    )
                degraded = True

    async def maintain_parts():
        while True:
            await asyncio.sleep(300)
            # A separate ordered job runs between whole save/recovery operations.
            # Cleanup owns its bounded deadline and never fences a failed pass.
            try:
                await app["store"].run_writer(durability.cleanup_parts)
            except Exception as error:
                logging.getLogger(__name__).warning(
                    "Dashboard part maintenance unavailable (%s)", type(error).__name__
                )

    worker = asyncio.create_task(renew())
    maintenance = asyncio.create_task(maintain_parts())
    try:
        yield
    finally:
        role_backup = app.get("pool_role_backup_task")
        if role_backup is not None:
            with suppress(Exception):
                await role_backup
        maintenance.cancel()
        with suppress(asyncio.CancelledError):
            await maintenance
        worker.cancel()
        with suppress(asyncio.CancelledError):
            await worker
