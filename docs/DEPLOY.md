# Put it online for free

This uses GitHub for the code, Neon for the database and Render for the server. It takes about 20 minutes. None of the keys below ever go into the code or the repository.

## 1. The database, on Neon

1. Sign up at https://neon.com and create a project called `twiggy`. Choose the region **Singapore**.
2. Press **Connect** and copy the connection string. It starts with `postgresql://`. Treat it like a password.

Why not Render's own free Postgres? It is deleted after 30 days, and the live link has to work until 31 January.

## 2. The server, on Render

1. Sign up at https://render.com with your GitHub account.
2. Choose **New**, then **Blueprint**, and pick the `twiggy-genie` repository. Render reads [render.yaml](../render.yaml) from it.
3. Render asks for three values.
   * `DATABASE_URL` is the string from Neon.
   * `GROQ_API_KEY` comes from https://console.groq.com/keys
   * `GEMINI_API_KEY` comes from https://aistudio.google.com/apikey. Add it too, because Groq's free plan stops at about 100 calls a day for each model. If you want to do it later and Render does not accept an empty field, type `none`.
4. Press **Apply**. The first build takes a few minutes. Your address is at the top of the page and looks like `https://twiggy-genie-xxxx.onrender.com`.

You do not have to set the public address anywhere. Render tells the app.

## 3. Check it like a grader would

Run this on your own computer, in the `backend` folder. In PyCharm, use the Terminal at the bottom.

```bash
python evals/check_mcp.py https://YOUR-APP.onrender.com
```

It gets test tokens and plays through allergen traps, budget traps, injected descriptions and full orders, over both versions of the protocol. All 96 checks should pass. Then open the website on your phone, order something, and watch the status change. Last, connect Claude or Cursor from the **Use in Claude** page and place one order there.

Now replace `YOUR-APP` in the README with your real address.

## 4. Keep it awake

A free Render server goes to sleep after 15 minutes without visitors, and the next visitor waits about a minute. An automatic test may not wait that long. There are two ways around it.

* **Paid.** Change to the smallest paid instance type until 31 January. It costs about $7 a month and never sleeps.
* **Free.** Let an uptime monitor such as https://uptimerobot.com open `https://YOUR-APP.onrender.com/healthz` every 10 minutes. The free plan has 750 hours a month and a month has at most 744, so this works for one service. That address does not touch the database, so Neon can still rest.

## If something goes wrong

| What you see | What to do |
| --- | --- |
| The build fails | Open the logs in Render and read the first red line, not the last |
| It starts, then stops with a database error | `DATABASE_URL` is wrong or has a space in it. Copy it again from Neon |
| You want it online before the database is ready | Leave `DATABASE_URL` empty. It then uses a file that is lost at every restart. Fine for a first look, not for the final link |
| Genie says it did not catch simple messages | That is not the LLM. Send the message to the tests in `backend/tests/conversation.json` and fix the rule |
| Open ended messages are never understood | Look for `groq could not read a message` in the logs. HTTP 401 means a wrong key, 429 means the free limit is used up for now. `python -m app.genie.llm` in the `backend` folder tests a key on your own computer |
| Claude cannot connect | Use the `https://` address with `/mcp` at the end |
