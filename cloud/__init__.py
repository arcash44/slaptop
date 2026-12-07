"""
Cloud (AWS) code, kept apart from the app.

    aws/       adapters for AWS services (S3 storage, ElastiCache Redis cache)
    docker/    the production container image (App Runner / ECS)
    scripts/   deploy helpers (collect static files for S3 + CloudFront)

Nothing here imports the backend, and the backend never imports this package.
server/app.py plugs these adapters in by URL scheme (s3://, redis://).
"""
