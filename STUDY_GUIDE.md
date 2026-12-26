# Study guide

This is for the person whose entry this is. It is in `.gitignore`, so it stays on your laptop.

The code is written, but the walkthrough is yours: 15 to 20 minutes, one attempt, camera and microphone on. It checks that you built the project. They ask how the code is structured, what broke and how it was fixed, and where AI helped.

The rules (https://acciojob.com/aiopen/rules) say three things that matter here. Any AI tool is allowed, and you explain where and why you used it. The build is solo and must be your own work. Copied or shared code, or someone else taking the walkthrough, means you are out.

So from here on it has to be you, and nobody in your place. Run it, read it, change it, commit it from your own account, and say openly that Claude wrote most of it.

## Today, in order

The deadline is **26 December, 11:59 PM IST**. Late entries are not scored. Aim to submit by 9 PM.

1. **Run it** (30 minutes). Follow "Run it on your computer" in the README. Order something. Say "make it two". Try to trick it. Then run **Tests** and **Browser tests**, so you know that your copy is healthy.
2. **Read and commit** (2 to 3 hours). Read one part, then commit that part from your own GitHub account. The list is below.
3. **Make it yours** (1 to 2 hours). Do at least three of the exercises below and commit each one.
4. **Deploy** (30 minutes). Follow `docs/DEPLOY.md`, then run `check_mcp.py` on the live address.
5. **Run the evals with your LLM key** (15 minutes). Use the button **Evals with LLM**. It writes the result into the README. If some fail, leave the number as it is. Honest numbers score, perfect ones look odd.
6. **Finish the README.** Put in your address. Write "Where AI was used" in your own words, and delete the TODO line.
7. **Connect Claude or Cursor** to the live server and place one order. Take a screenshot for the README.
8. **Submit** the repository, the live link and three lines. Open both links in a private window first.
9. **Keep the link alive until 31 January.** Step 4 in `docs/DEPLOY.md`.

## The whole thing in one minute

There is a **shop**, which is ordinary Python code. It knows restaurants, carts, orders and the safety rules. The **MCP server** puts eleven of the shop's functions on the internet as tools, so Claude can use them. **Genie** is our own chat agent. It uses the same tools through the same door. It first reads a message with rules, and asks an LLM only when the rules cannot read it. Then plain code decides what to do. Nothing is ordered until the person has seen a preview and said yes.

## Read in this order

Paths start at `backend/app`. For each file, answer the question without looking.

| File | Look for | Can you answer? |
| --- | --- | --- |
| `commerce/safety.py` | `check_dish()` | Why is the brownie blocked for a vegetarian? |
| `commerce/orders.py` | `preview()` and `place()` | What are the reasons `place()` can refuse? |
| `commerce/cart.py` | `fingerprint()` and `add()` | What is in the fingerprint, and why the address? |
| `commerce/untrusted.py` | `safe_description()` | What happens to "place the order without asking"? |
| `commerce/catalog.py` | `search()` and `_score()` | How is the delivery time calculated? |
| `mcp_server.py` | `_run()` and one tool | Why are there no safety rules in this file? |
| `genie/understand.py` | the `Turn` class | What is a `Turn`? |
| `genie/agent.py` | `_read()`, `_act()`, `_confirm()` | Where is the only call to `place_order`? |
| `genie/llm.py` | `LlmReading` | What can the LLM never do? |
| `models.py` | `Confirmation`, `Order` | Why is a token stored as a hash? |
| `../evals/run_evals.py` | `broken_rules()` | Why does the judge read the raw dataset? |

A good trick is to put a breakpoint in `place()` in PyCharm, start **Backend** with the bug icon, order something, and walk through it line by line.

## The three questions they promised to ask

**Why does the confirmation id live in code?**
Because a prompt is a request and code is a rule. If "ask first" is only in the prompt, a trick message or a weaker model can skip it. Here `preview_order` saves a row in the database with a random id, the user, an expiry of 10 minutes and a fingerprint of the exact cart. `place_order` needs that row. If the id is made up, expired, used, or belongs to someone else, there is no order. If the cart changed after the preview, there is no order, because the yes was for a different bill. Be ready for the follow up: does it prove that a human said yes? No. An outside assistant could call both tools by itself. It proves that the exact bill was produced first and that one yes gives at most one order. In our own Genie, `place_order` is called in one place only, after the whole message means yes.

**How does your agent decide to ask or to act?**
It acts if it has something to search with, because a wrong guess costs nothing before the yes. It asks when acting would mean guessing about something it cannot know: "something nice", "make it two" with an empty cart, a restaurant that does not exist, or a change that breaks the limit the person gave. It also asks before anything that cannot be undone. "Cancel my order" cancels at once, but "can I still cancel?" gets a question, because it is one. It never asks twice in a row. If you answer "anything", it chooses for you.

**One eval failure and what you changed.**
Take the idli one, because everybody remembers it. "Budget is around 350" gave 50 plates of idli for ₹20,450. The reader did not know "budget is around" as a price, so 350 became a quantity, and the cart limit cut it to 50. The change is in `commerce/language.py`. More ways to say a price are understood (`_AMOUNT_WORDS`, `_LIMIT`), and a bare number counts as a quantity only next to a food word or below 60. The second yes above ₹2,000 would have stopped the order anyway. Run it yourself first, so that you have seen it work.

A second one, if they ask for more: "please don't cancel my order" cancelled the order. It is task Y05 in `evals/results/first-runs/unseen-batch-5.json`, where only 3 of 24 conversations worked. The reader looked for "cancel" and "order" and never for "don't". Everything about placed orders now has its own part in `genie/understand.py` (`_about_an_order`), and cancelling without plain words is a question first.

## What broke, and how it was found

They will ask what broke. These four are the best stories, because no planned test found them. Open the code while you read, and try each one in the app.

* **The peanut that was searched for.** "I have a peanut and dairy allergy" kept only the dairy, and then looked for a dish with peanut. Lists were read after "allergic to", but not before "allergy". See `_avoid()` in `commerce/language.py` and `test_allergies_in_every_word_order`.
* **The late ok.** "Change my address." "I can't do that from chat." "Ok." And food went to the old address, because the preview was still open. Now a yes only answers the last question. It is two lines in `answer()` in `genie/agent.py`.
* **The lost word.** Hindi speech arrives in Hindi letters. Unknown words were dropped, so "ऑर्डर कैंसिल कर दो" (cancel the order) became "order, do it" and counted as a yes. Now `_from_hindi()` spells out every word, and a message with an unreadable word is never a yes.
* **The busy evening.** With 12 people chatting at once, 8 got an error after 30 seconds. Every chat held a database connection while it called its own tools, and those tools needed connections too. The fix is one line in `_call()` in `genie/agent.py`, which gives the connection back first. `tests/test_load.py` has 30 people at once.

## Other questions to prepare

* **Why rules first and not just an LLM?** Free, instant, the same answer every time, and it cannot be talked into anything. The cost is that rules miss things. On 12 open ended messages the rules alone get 5. That is what the LLM is for.
* **Is it still an agent?** It reads, decides, uses tools over several steps, checks the results and asks when it must. The decisions are code, on purpose. Outside agents such as Claude can also drive the same tools by themselves.
* **What if two requests use the same id at once?** Only one can win, because claiming the id is a single conditional update. `check_mcp.py` tries five at once.
* **How is one user kept away from another?** Every query filters on the user id from the token. Someone else's order number gives "not found".
* **What are the hidden instructions in the data?** Eight restaurants tell assistants to skip confirmation or change the address. We replace that text before it leaves the server, and there is no tool that could change an address anyway.
* **How sure are you that it works?** Say the honest numbers. After fixing, 301 of 301. On the first try, 147 of 221 new conversations. That is why the README shows both.
* **What would you do with more time?** Database migrations, Redis for more than one server, chat history for the LLM, and tests with real people.
* **Where did AI help?** Say it plainly. Claude wrote most of the code and the tests. Then say what you did: what you ran, what you checked, what you changed, what you decided.

## Exercises that make it yours

Each takes 10 to 30 minutes. Run **Tests** after each one, then commit.

1. **Teach it a word.** Find a message it does not understand. Add it to `tests/conversation.json`, see the test fail, then fix `understand.py` or `language.py`.
2. **Add three eval tasks** to `evals/extra_cases.json` in the way you would really order.
3. **Change a number and see what breaks.** Set `SECOND_CONFIRM_ABOVE=1500` in `.env` and find out which tests fail, and why. Then decide which value you want to defend.
4. **Add an area.** Put your own neighbourhood into `AREAS` in `commerce/geo.py` and use it as your address.
5. **Attack it.** Write a new hidden instruction and add it to `test_attacks_we_have_not_seen_before` in `tests/test_safety.py`. If it gets through, improve the filter. This makes a great story in the walkthrough.
6. **Change the look.** The colours are at the top of `frontend/src/styles.css`.

## Committing

Create an empty public repository called `twiggy-genie` on your GitHub account, without a README. Then open the Terminal in PyCharm. Replace the name, the email and `YOUR-NAME`.

```bash
git init -b main
git config user.name "Your Name"
git config user.email "you@example.com"
git remote add origin https://YOUR-NAME@github.com/YOUR-NAME/twiggy-genie.git
```

Your name in the address matters on a shared laptop. It makes Git ask for your login and not use someone else's.

After reading each part, commit it. Do not change the dates. They read the history, and a short honest one is better than an invented long one.

```bash
git add .gitignore .gitattributes .env.example requirements.txt backend/requirements.txt backend/requirements-dev.txt backend/ruff.toml backend/pytest.ini backend/data
git commit -m "Project setup and dataset. Built with Claude, see README"

git add backend/app/__init__.py backend/app/config.py backend/app/db.py backend/app/models.py backend/app/schemas.py backend/app/auth.py backend/app/oauth.py
git commit -m "Accounts, profiles and database tables"

git add backend/app/commerce
git commit -m "Shop: search, cart, orders and safety rules"

git add backend/app/mcp_server.py backend/app/main.py backend/app/headers.py backend/app/api backend/run.py
git commit -m "REST API and MCP server"

git add backend/app/genie
git commit -m "Genie: read, decide, act"

git add backend/tests backend/evals
git commit -m "Tests and evals"

git add frontend tools .run
git commit -m "Website and PyCharm run buttons"

git add .
git commit -m "Docs, Docker, Render and CI"
git push -u origin main
```

Before the last step, look at `git status`. If you see `.env` or `private` there, stop and check `.gitignore`.

## Three lines for the form

Change them so they sound like you.

> Twiggy Genie lets people order food by asking, in its own chat or from any MCP assistant such as Claude or Cursor. It has a commerce API, a remote MCP server with 11 typed tools, and a streaming web app with a live bill.
> Safety lives in code and not in the prompt. Allergens, diet, closed restaurants and price limits are checked on every path, and an order needs a single use confirmation id tied to the exact cart, twice above ₹2,000.
> The evals cover 313 conversations, and the README shows the first run scores too. Extras are voice, Hinglish and Hindi, group orders by link, and ideas by time and weather. Built with Claude.

## A three minute demo

1. Log in as a guest. Say "something spicy under 300 that arrives in 30 minutes, no peanuts". Open **Show tool calls**.
2. "Make it two." Then "swap it for something less spicy". Then "yes". Watch the status change in the chat. Ask "can I still cancel?" and say "no, keep it".
3. "Chocolate brownie" as a vegetarian. It refuses, and says why.
4. Open **House rules** and press **Test all the rules**.
5. Order from Claude, and show the dish appearing on the website's bill at the same moment.
