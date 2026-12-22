from . import admin, auth, connectors, followup, jobs, mailboxes, misc, review, usecases

ROUTERS = [
    misc.router,
    auth.router,
    admin.router,
    usecases.router,
    connectors.router,
    mailboxes.router,
    jobs.router,
    review.router,
    followup.router,
]

__all__ = ["ROUTERS"]
