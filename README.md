# Job Finder portal

A local web portal that searches job sites for product and analyst roles that fit your CV. It scores each job against the CV and suggests how to tailor your application. You open the posting and apply from the portal.

## Start it
Double-click **`start_portal.bat`**. The portal opens at **http://127.0.0.1:8765**.
Keep the black window open: searches run on schedule only while it is open. Close the window to stop.
The portal is served only on your own computer (127.0.0.1), so other devices can't reach it.

## Tabs
| Tab | What you can do |
|---|---|
| **Dashboard** | Key numbers, **live scraping progress** (each source, what it is doing now, the activity log, the next scheduled searches), top new matches, charts. Turn **auto-search** on or off here. |
| **Jobs** | Every matching job with filters and sorting. Change the **Status** inline. Click a row to open the details: skills you have or lack, tailoring tips, notes, the full description, **Apply ↗**, and AI suggestions. After you click Apply, the portal offers to mark the job as Applied. |
| **Websites** | **Add any website** (paste a URL, **Test**, **Connect**) and choose how often each one is searched (15 min to 24 h). Turn sources on or off, or **Run now**. |
| **Discover** | Searches the web for job boards and for companies hiring for your roles, then suggests sites with **Test / Connect / Dismiss**. Runs automatically every 24 h by default. |
| **My CV** | **Upload a new CV** (PDF/DOCX/TXT). All jobs are re-scored. Edit the skills used for matching, the search terms, experience and filters. **Suggestions from job descriptions** show the skills employers ask for that your CV lacks, and your strongest selling points. |

## Websites that work
- Built in: LinkedIn (Bangladesh and remote), Bdjobs, Himalayas, Remotive, Jobicy, RemoteOK and We Work Remotely. Indeed, Bayt, Google Jobs and LinkedIn Singapore/UAE are included but turned off.
- **Company boards on Greenhouse, Lever, Ashby, Workable and SmartRecruiters** are read through their public APIs and are the most reliable.
- **RSS feeds** and career pages with **schema.org JobPosting** data.
- **Search URLs**: put `{q}` where the keywords go, e.g. `https://site.com/jobs?q={q}`. Each of your search terms is run through it.
- Other pages: links that look like matching job titles are collected. Sites that block bots (SimplyHired, startup.jobs, Indeed's website) return an error on **Test**.

The web search uses DuckDuckGo, because Google blocks automated searches.

## AI suggestions (optional)
On a job's detail panel, **Get AI suggestions** asks Claude (`claude-opus-5-5`) to rewrite your CV bullets for that posting, list keywords, explain how to handle gaps and draft a cover-letter opening. It needs API access on this computer:
```
ant auth login        # or set the ANTHROPIC_API_KEY environment variable
```
Then restart the portal. Your CV and that job's text are sent to the Anthropic API only when you click the button. Usage is billed to your Console account. The rule-based tips work without it.

## Chrome extension: autofill applications
The `chrome_extension` folder holds **Job Finder Autofill**. It fills job application forms from your CV.

**Install (once):** open `chrome://extensions`, turn on **Developer mode**, click **Load unpacked** and choose `D:\My Projects\Job Finder\chrome_extension`. Then pin the extension.

**Use:** open a job's application form, click the extension, then **Autofill this page**.
- Fills name, email, phone, location, LinkedIn/GitHub/portfolio, current role and company, years of experience, education, GPA, skills and summary. It also answers common Yes/No questions (work authorisation, sponsorship, relocation, remote work) and dropdowns such as "1–3 years" or "Bachelor's Degree".
- **Attaches your CV file** to the resume upload field.
- Highlights each field **green** when filled and **amber** when you need to check it, and lists those fields in the popup. Gender, ethnicity, disability and similar questions are never filled. **Nothing is submitted for you.**
- **Write cover letter**: Claude writes one for this job from the page and your CV. Without API access you get a template letter. Edit it, then **Put into the form** or **Copy**.
- **Mark as applied**: updates the job in the portal, or adds it if the portal didn't have it.
- Greenhouse, Lever, Ashby, Workday, Workable, SmartRecruiters, Bdjobs and similar sites also show a floating **Autofill with Job Finder** button.

**Bangladeshi forms:** also fills father's and mother's name, date of birth (as a date picker, DD-MM-YYYY text, or Day/Month/Year dropdowns), age, NID, marital status, nationality, present and permanent address, district, educational qualification and institute. It recognises English and Bangla labels (পিতার নাম, জন্ম তারিখ, বৈবাহিক অবস্থা…). Phone numbers are stored as +8801XXXXXXXXX and entered as 01XXXXXXXXX where a field only takes 11 digits. Fields about another person (a parent's phone, an emergency contact) are never given your details. Religion, gender, blood group, signature and Bangla-script name fields are left for you.

**Photo:** upload one in **My CV → Application profile**. It is attached wherever a form asks for a photo or picture, as a 300 × 300 JPEG under 100 KB.

**Your answers:** the portal's **My CV → Application profile** shows what was read from your CV. Fill in expected salary, notice period, work authorisation and sponsorship there. Uploading a new CV updates every field you haven't edited.

The extension reads from the portal at `127.0.0.1:8765` and keeps a copy, so it still fills forms while the portal is closed. Cover letters and "Mark as applied" need the portal running. Sites with custom-built dropdowns (some Workday steps) may leave a few fields for you.

## Files
| File | Purpose |
|---|---|
| `app.py` | Portal server (Flask) |
| `jobfinder/` | Scraping (`sources.py`), scoring and CV logic (`profile.py`), scheduler and progress (`runner.py`), web discovery (`discover.py`), autofill profile (`applyprofile.py`), AI (`ai.py`), Excel export (`export.py`) |
| `chrome_extension/` | The Job Finder Autofill Chrome extension |
| `static/` | Portal UI |
| `config.json` | Search settings (the My CV tab edits this) |
| `jobfinder.db` | Your jobs, statuses, notes and websites (SQLite). Back this up. |
| `Job_Matches.xlsx` | Excel export, refreshed after every search, also on Jobs → *Download Excel*. Close it in Excel so it can be updated. Edit statuses in the portal: the export overwrites changes made in Excel. |
| `job_finder.py` | Optional: one search of all sources from the command line, without the portal |

## Still hiring?
- Every 30 minutes the portal opens up to 40 matching jobs (best scores first, not applied yet, not checked in the last day) and marks each as **Hiring**, **Not hiring** or leaves it unknown. A job counts as closed when its page was removed, its listed deadline passed, or it says "No longer accepting applications" or similar. LinkedIn is checked slowly (one page every 6 seconds) and skipped for the round if it answers "too many requests".
- **Check which are still hiring** on the Jobs tab checks up to 150 jobs now. Each job's panel has **Check now** and **Mark as closed / still hiring**.
- Indeed, Bayt, Bdjobs, Himalayas and Jobicy block automatic checks. For those, the Chrome extension (version 1.1) notices a closed posting when you open it and tells the portal. Reload the extension after updating.
- The Jobs tab hides closed jobs by default (**Still hiring?** filter), and the **Posted** filter limits jobs by posting date. Closed jobs never appear in Top new matches. The Excel export has a **Still hiring?** column.

## Notes
- LinkedIn throttles fast scraping (HTTP 429), so keep its interval at 4 hours or more. With many search terms, LinkedIn, Bdjobs and Indeed search 8 terms per run (`terms_per_run` in config.json) and rotate through the rest over the next runs.
- Every search term also counts as a matching job title, so roles you add (e.g. Forward Deployed Engineer) aren't filtered out.
- Remotive asks for at most about 4 API calls a day, so its default interval is 12 hours.
- **Open to BD?** says whether you can apply from Bangladesh: **Yes** (Bangladesh, or remote worldwide or in Asia), **Check** (the posting doesn't say), **Relocation** (on-site in another country).
