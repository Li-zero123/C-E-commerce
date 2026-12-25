FROM python:3.13-slim
COPY --from=ghcr.io/astral-sh/uv:0.14.0 /uv /usr/local/bin/uv
WORKDIR /app
COPY pyproject.toml uv.lock ./
COPY src ./src
RUN uv sync --locked --no-dev --no-editable
COPY apps ./apps
COPY .streamlit ./.streamlit
ENV PATH="/app/.venv/bin:$PATH" HOME=/tmp
USER 10001
CMD ["uvicorn", "ecom_agent.api.main:app", "--host", "0.0.0.0", "--no-access-log"]
