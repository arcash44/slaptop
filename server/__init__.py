"""
Runs the app: the one place the backend and the cloud adapters meet.

    app.py         the ASGI entrypoint uvicorn serves (locally and on AWS)
    settings.py    process settings: host, port, workers, logging
    log_setup.py   logging to stdout (JSON on AWS, for CloudWatch)
    health.py      /healthz for load balancers
    run.sh         local development server (./run.sh at the project root calls it)
"""
