# Default is the reviewed immutable CI base; Compose still requires an explicit pin.
ARG PYTHON_IMAGE=python@sha256:168d3a5d10f2152f8e8d77b6843ac82c22a846cfefeef7afdf9aa630404e82a7
FROM ${PYTHON_IMAGE}
WORKDIR /app
COPY search.py machine_identity.py search_features.py unit_tools.py date_tools.py cli.py mcp_server.py index_cli.py index_manage.py index_recovery.py index_bundle.py /app/
COPY web /app/web
# Normalize only the bundled public assets; archive extraction can create 0700 directories.
RUN find /app/web -type d -exec chmod 0755 {} + && find /app/web -type f -exec chmod 0644 {} +
USER 65532:65532
EXPOSE 8787
ENTRYPOINT ["python","-B","/app/search.py","--host","0.0.0.0"]
