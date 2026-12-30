"""Optional Claude features: tailoring advice for a job, and cover letters for the Chrome extension.

Needs Anthropic credentials on this machine: run `ant auth login` (Claude Console sign-in),
or set the ANTHROPIC_API_KEY environment variable. Your CV and the job text are sent to the
Anthropic API only when you ask for AI suggestions or an AI cover letter.
"""
from __future__ import annotations

from . import db

MODEL = "claude-opus-5-5"
SYSTEM = (
    "You are an experienced tech recruiter and product-management career coach. You help a candidate tailor "
    "their CV and application to one specific job posting. Be concrete and honest: never invent experience the "
    "CV does not show. Write in plain, direct English."
)
TAILOR_PROMPT = """Here is my CV and a job I want to apply for.

<cv>
{cv}
</cv>

<job title="{title}" company="{company}" location="{location}">
{description}
</job>

Give me, using short Markdown sections and bullets:
1. **Fit** — two sentences: how well I fit and the main risk a recruiter will see.
2. **Rewrite these CV bullets** — 3 to 5 of my existing bullets rewritten to mirror this posting's language and priorities (show the improved bullet only).
3. **Keywords to add** — words from the posting that ATS filters will look for and that I can truthfully include.
4. **Gaps and how to handle them** — each requirement I don't clearly meet, with one honest way to address it.
5. **Cover letter opening** — a 3-sentence opening paragraph specific to this company and role.
"""
COVER_PROMPT = """Write a cover letter for this application, using only facts from my CV.

<cv>
{cv}
</cv>

<job_page title="{title}" company="{company}" url="{url}">
{description}
</job_page>

Requirements:
- 200 to 280 words, three or four short paragraphs, first person, confident but not exaggerated.
- Open with the specific role and one reason this company or product interests me, based on the job page.
- Connect two or three of my concrete achievements (with numbers where the CV has them) to the job's main requirements.
- If the job page has little information, keep the company-specific part brief rather than inventing details.
- Start with "Dear Hiring Team," (or the hiring manager's name if the page gives it) and end with "Kind regards," followed by my name.
- Output only the letter text: no title, no notes, no Markdown.
"""

SETUP = (
    "AI features need Anthropic API access on this computer. Pick one:\n\n"
    "- Sign in with a Claude Console account: install the `ant` CLI and run `ant auth login`\n"
    "- Or create an API key at console.anthropic.com and set the environment variable `ANTHROPIC_API_KEY`\n\n"
    "Then restart the portal. API usage is billed to your Console account. Each request costs a few cents."
)


def _ask(prompt: str) -> dict:
    try:
        import anthropic
    except ImportError:
        return {"ok": False, "text": "The `anthropic` package is not installed. Run: .venv\\Scripts\\pip install anthropic"}
    try:
        resp = anthropic.Anthropic().beta.messages.create(
            model=MODEL,
            max_tokens=16000,
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
            output_config={"effort": "medium"},
            system=SYSTEM,
            messages=[{"role": "user", "content": prompt}],
        )
    except anthropic.AuthenticationError:
        return {"ok": False, "text": SETUP, "setup": True}
    except anthropic.RateLimitError:
        return {"ok": False, "text": "The Anthropic API is rate-limiting requests. Try again in a minute."}
    except anthropic.APIStatusError as e:
        return {"ok": False, "text": f"Anthropic API error ({e.status_code}): {e.message}"}
    except anthropic.APIConnectionError:
        return {"ok": False, "text": "Could not reach the Anthropic API. Check your internet connection."}
    except Exception as e:  # e.g. no credentials configured at all
        msg = str(e)
        if any(w in msg.lower() for w in ("api_key", "auth", "credential")):
            return {"ok": False, "text": SETUP, "setup": True}
        return {"ok": False, "text": f"AI request failed: {msg}"}
    if resp.stop_reason == "refusal":
        return {"ok": False, "text": "Claude declined this request."}
    text = "".join(b.text for b in resp.content if b.type == "text").strip()
    return {"ok": True, "text": text, "model": resp.model, "at": db.now()}


def tailor(job: dict, cv_text: str, refresh: bool = False) -> dict:
    cache_key = f"ai:{job['id']}"
    if not refresh and (cached := db.get_kv(cache_key)):
        return cached
    if not cv_text.strip():
        return {"ok": False, "text": "Upload your CV first (My CV tab)."}
    if not (job.get("description") or "").strip():
        return {"ok": False, "text": "This job has no description saved (it was imported or the site didn't provide one). "
                                     "Open the posting and use the rule-based tips instead."}
    result = _ask(TAILOR_PROMPT.format(cv=cv_text[:30000], title=job.get("title", ""), company=job.get("company", ""),
                                       location=job.get("location", ""), description=job["description"][:30000]))
    if result["ok"]:
        db.set_kv(cache_key, result)
    return result


def cover_letter(cv_text: str, title: str, company: str, url: str, description: str) -> dict:
    if not cv_text.strip():
        return {"ok": False, "text": "Upload your CV first (My CV tab)."}
    return _ask(COVER_PROMPT.format(cv=cv_text[:30000], title=title, company=company, url=url,
                                    description=(description or "")[:30000]))
