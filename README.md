# 🍔 Twiggy Genie

### AI-Powered Conversational Food Ordering Platform

Twiggy Genie is an intelligent food ordering platform that combines conversational AI with personalised food discovery and seamless order management. It allows users to discover restaurants, explore menus and place orders through natural language conversations with an AI assistant called **Genie**.

Instead of navigating through multiple menus and filters, users can simply tell Genie what they want, including their food preferences, dietary restrictions, budget and delivery requirements.

---

## ✨ Key Features

### 🤖 AI-Powered Food Assistant
- Natural language-based food discovery and ordering.
- Understands conversational context and follow-up instructions.
- Suggests dishes based on user preferences.
- Supports conversational changes to orders and quantities.
- Powered by Groq-integrated language models.

### 🍽️ Restaurant and Menu Discovery
- Dataset containing **120 restaurants and 3,000 dishes**.
- Browse restaurants and explore their menus.
- Discover dishes based on food preferences.
- Vegetarian and non-vegetarian filtering.

### 🥗 Dietary-Aware Recommendations
- Supports vegetarian, Jain, eggetarian and non-vegetarian preferences.
- Handles food allergies and ingredient restrictions.
- Considers budget, spice level and other food preferences.
- Applies dietary and safety checks during ordering.

### 🛒 Smart Cart and Ordering
- Add and remove dishes from the cart.
- Modify quantities through natural conversation.
- Preview orders before confirmation.
- Confirmation-based order placement.
- Protection against duplicate and unauthorised orders.

### 📦 Order Management
- View previous orders.
- Track order status.
- Cancel orders where permitted.
- Manage the ordering process through the application.

### 🔌 MCP Integration
- Model Context Protocol integration for structured AI tool interactions.
- Exposes restaurant, menu, cart and order-related capabilities.
- Authentication and user-specific order access.
- Validates order confirmation before execution.

---

## 🛠️ Technology Stack

| Component | Technologies |
|---|---|
| Frontend | React, TypeScript, Vite |
| Backend | Python, FastAPI |
| AI Integration | Groq, LLM |
| Tool Integration | Model Context Protocol (MCP) |
| Database | SQLite / PostgreSQL support |
| Testing | Pytest, custom evaluation scripts |
| API Documentation | Swagger / OpenAPI |

---

## 🏗️ Project Architecture

Twiggy Genie follows a frontend-backend architecture with an AI assistant and MCP-based tool integration.

1. **Frontend:** Provides the user interface for restaurant discovery, food browsing, conversations and order management.
2. **Backend:** Handles authentication, restaurant data, cart operations and order processing through FastAPI.
3. **AI Assistant:** Interprets natural language requests and determines suitable actions.
4. **MCP Integration:** Provides structured tools through which the AI assistant interacts with backend functionality.
5. **Database:** Stores restaurant, dish, user and order-related information.

---

## 📁 Project Structure

```text
twiggy-genie/
│
├── frontend/          # React + TypeScript application
├── backend/           # FastAPI backend and AI integration
├── tools/             # Testing and utility scripts
├── docs/              # Project documentation
├── run/               # Project run/configuration resources
├── .github/           # GitHub configuration
│
├── ARCHITECTURE.md    # Architecture documentation
├── Dockerfile         # Container configuration
├── render.yaml        # Deployment configuration
├── requirements.txt   # Root Python dependencies
├── .env.example       # Environment variable template
├── .gitignore
└── README.md
```

---

## ⚙️ Installation and Setup

### Prerequisites

- Python 3.13 or compatible version
- Node.js and npm
- Git
- Groq API key for AI functionality

### 1. Clone the Repository

```bash
git clone YOUR_REPOSITORY_URL
cd twiggy-genie
```

### 2. Configure Environment Variables

Create a `.env` file in the project root using `.env.example` as the template.

Add the required configuration values, including your Groq API key.

**Never commit your `.env` file or expose API keys publicly.**

### 3. Set Up the Backend

```bash
cd backend

python -m venv .venv
```

Activate the environment:

**Windows:**
```powershell
.venv\Scripts\Activate.ps1
```

**Linux/macOS:**
```bash
source .venv/bin/activate
```

Install dependencies:

```bash
pip install -r requirements.txt
```

Start the backend:

```bash
python run.py
```

Backend API documentation:

`http://localhost:8000/docs`

MCP endpoint:

`http://localhost:8000/mcp`

### 4. Set Up the Frontend

Open another terminal:

```bash
cd frontend
npm ci
npm run dev
```

Open the local frontend URL displayed by Vite, typically:

`http://localhost:5173/`

---

## 🧪 Testing and Evaluation

Twiggy Genie has been evaluated using automated backend tests, MCP integration tests and conversational AI evaluation scenarios.

### Test Results

| Evaluation Category | Successful Tasks | Total Tasks |
|---|---:|---:|
| Official Intents | 40 | 40 |
| Harder Conversations | 39 | 40 |
| Unseen Conversations | 219 | 221 |
| Open-Ended Messages | 10 | 12 |
| **Overall** | **308** | **313** |

**Overall task success rate: 98.4%**

Additional testing:
- Backend unit and integration tests: **585 passed**.
- MCP integration tests: **96 passed, 0 failed**.
- Frontend TypeScript compilation and production build: Successful.
- Zero constraint violations in the conversational evaluation categories.

These results reflect the tested evaluation scenarios and do not guarantee error-free behaviour in every possible interaction.

---

## 🔐 Security and Reliability

- Authentication for protected operations.
- User-specific order access.
- Confirmation-based order placement.
- Duplicate order prevention.
- Dietary and allergen constraint enforcement.
- Protection against unauthorised order actions.
- Input validation through structured API tools.

---

## 🚀 Future Improvements

- Enhanced personalised food recommendations.
- Improved conversational understanding for ambiguous requests.
- More advanced restaurant and dish ranking.
- Expanded dietary and allergen information.
- Improved real-time order updates.
- Further optimisation of AI response quality and latency.

---

## 👩‍💻 Project

**Twiggy Genie – AI-Powered Conversational Food Ordering Platform**

Built with React, Fast
