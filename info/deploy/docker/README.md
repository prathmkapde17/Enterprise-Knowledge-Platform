# Container build contract

The canonical Dockerfile is at the repository root so local development and Cloud Build use the same build context. It must be multi-stage, compile `web/` with the committed Node lock file, package the compiled SPA into the Python runtime image, install the locked Python dependencies, run as a non-root user and support `APP_ROLE=api`, `APP_ROLE=worker` and `APP_ROLE=migration`.

The image must honor Cloud Run's `PORT` value for the API process. The worker and migration process must not start an HTTP listener. See Sections 17.3-17.7 of the LLD.
