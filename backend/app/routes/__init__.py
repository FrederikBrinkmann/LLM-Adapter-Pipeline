from . import (
    account,
    admin,
    auth,
    connectors,
    demo_target,
    followup,
    jobs,
    mailboxes,
    members,
    misc,
    review,
    usecases,
)

ROUTERS = [
    misc.router,
    auth.router,
    account.router,
    admin.router,
    members.router,
    usecases.router,
    connectors.router,
    mailboxes.router,
    jobs.router,
    review.router,
    followup.router,
    demo_target.router,
]

__all__ = ["ROUTERS"]
