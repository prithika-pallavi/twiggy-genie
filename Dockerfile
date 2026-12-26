# One image for everything. Node builds the website, then Python serves the API, the MCP server and that website.

FROM node:22-slim AS website
WORKDIR /frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

FROM python:3.13-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 HOST=0.0.0.0
WORKDIR /app/backend
COPY backend/requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY backend/ ./
COPY --from=website /frontend/dist /app/frontend/dist

# Do not run as root.
RUN useradd --create-home twiggy && chown -R twiggy /app
USER twiggy

EXPOSE 8000
CMD ["python", "run.py"]
