# 🍽️ Twiggy Genie

### Your AI-Powered Food Ordering Companion

[![Live Website](https://img.shields.io/badge/Live%20Website-Visit%20Twiggy%20Genie-brightgreen?style=for-the-badge)](https://twiggy-genie-backend-azzo.onrender.com)
[![API Docs](https://img.shields.io/badge/API-Swagger%20Docs-blue?style=for-the-badge)](https://twiggy-genie-backend-azzo.onrender.com/docs)

**Twiggy Genie** is an AI-powered food ordering platform designed to make discovering restaurants, exploring dishes, and placing food orders easier through an interactive web experience and an intelligent food assistant.

🌐 **Try it live:** https://twiggy-genie-backend-azzo.onrender.com

---

## ✨ Features

- **Restaurant Discovery:** Explore a collection of restaurants and food options.
- **Dish Exploration:** Browse dishes across different restaurants.
- **AI-Powered Genie:** Interact with an intelligent assistant powered by Groq to help with food-related queries.
- **Food Ordering:** Explore the ordering experience and manage items through the cart.
- **Backend API:** FastAPI-powered backend for application functionality.
- **MCP Integration:** Provides an MCP server endpoint for tool-based AI integration.

## 🛠️ Technology Stack

| Component | Technology |
|---|---|
| Frontend | React, TypeScript, Vite |
| Backend | Python, FastAPI |
| AI Integration | Groq |
| Database | SQLite / PostgreSQL |
| Tool Integration | Model Context Protocol (MCP) |
| Deployment | Render |
| Version Control | Git & GitHub |

## 🚀 Live Deployment

| Service | Link |
|---|---|
| 🌐 Website | [Twiggy Genie](https://twiggy-genie-backend-azzo.onrender.com) |
| 📘 API Documentation | [Swagger UI](https://twiggy-genie-backend-azzo.onrender.com/docs) |
| 🔌 MCP Server | [MCP Endpoint](https://twiggy-genie-backend-azzo.onrender.com/mcp) |

The application is deployed on Render.

**Note:** The free hosting tier may introduce a delay when the service wakes after inactivity.

## 💻 Run Locally

### Prerequisites

- Python 3.10+
- Node.js and npm
- Git

### 1. Clone the repository

```bash
git clone https://github.com/prithika-pallavi/twiggy-genie.git
cd twiggy-genie
```

### 2. Configure environment variables

Create your environment configuration using the provided example:

```bash
cp .env.example .env
```

Add the required configuration values, including your Groq API key.

```env
GROQ_API_KEY=your_groq_api_key
```

Keep your API keys private. Never commit your `.env` file.

### 3. Start the backend

```bash
cd backend
pip install -r requirements.txt
```

Start the FastAPI application using the project's configured entry point.

### 4. Start the frontend

Open another terminal:

```bash
cd frontend
npm install
npm run dev
```

The frontend development server will provide a local URL in the terminal.

## 📁 Project Structure

```text
twiggy-genie/
│
├── backend/       # FastAPI backend
├── frontend/      # React + TypeScript frontend
├── docs/          # Project documentation
├── run/           # Run configurations
├── tools/         # Supporting tools
├── workflows/     # Project workflows
│
├── Dockerfile
├── render.yaml
├── requirements.txt
└── README.md
```

## 🔐 Environment & Security

- Store API keys in environment variables.
- Do not expose secret credentials in the frontend.
- Keep `.env` files out of version control.
- Configure production environment variables through the hosting platform.

## 👩‍💻 Project

**Twiggy Genie** is developed as an AI-powered food ordering solution combining modern web development, backend engineering, and intelligent assistant capabilities.

### Repository

[GitHub – prithika-pallavi/twiggy-genie](https://github.com/prithika-pallavi/twiggy-genie)

---

⭐ If you find Twiggy Genie interesting, consider starring the repository!
