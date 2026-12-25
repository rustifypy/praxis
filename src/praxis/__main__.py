"""Launch the portal: `praxis`, or `python -m praxis`. A launcher, not a CLI, and not
replaceable by uvicorn — `api.server.TOKEN` is minted at import and nothing else prints it.
"""

import webbrowser


def main() -> None:
    from pydantic import ValidationError

    from .core import db, preferences

    # A model that is not set up is not a reason to stop: the wizard's first step asks for one.
    # A setting the environment overrides with a value out of bounds is, since nothing in the
    # portal can change it.
    try:
        preferences.current()
    except ValidationError as exc:
        refused = [f"    {'.'.join(map(str, e['loc'])).upper()}: {e['msg']}" for e in exc.errors()]
        print("\nPraxis cannot start:", *refused, sep="\n", flush=True)
        raise SystemExit(1) from None

    if stale := db.refusal():
        print("\nPraxis cannot start:", stale, sep="\n", flush=True)
        raise SystemExit(1)

    import uvicorn

    from .api.server import TOKEN
    from .api.server import app as web_app
    from .core.config import settings

    port = settings.web_port
    url = f"http://{settings.web_host}:{port}/?token={TOKEN}"

    print(f"\nPraxis portal is running at:\n    {url}")
    print("Press Ctrl-C to stop.\n", flush=True)

    webbrowser.open(url)
    uvicorn.run(web_app, host=settings.web_host, port=port, log_level="warning")


if __name__ == "__main__":
    main()
