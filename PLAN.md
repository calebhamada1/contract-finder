# Contract Finder: project plan

A website that pulls new federal contract postings from SAM.gov every day, scores each one against a company's profile, and shows a short "bid on these" list.

## Who it's for
Any small company that sells to the government. In version 1 there is one shared company profile and no logins. Later, users will belong to a company, so coworkers share the same profile and pipeline.

## Tools
- Python
- SQLite (database file)
- Streamlit (website)
- SAM.gov Get Opportunities API (https://open.gsa.gov/api/get-opportunities-public-api/)
- Claude API for posting summaries (added later)

## Database
1. **companies**: name, description, NAICS codes, capability keywords, set-asides they qualify for, states they work in, contract size range
2. **users** (later): name, email, company_id
3. **opportunities**: SAM notice id, title, agency, notice type, NAICS, set-aside, place of performance, posted date, response deadline, SAM.gov link, description, AI summary and key facts
4. **matches**: company_id, opportunity_id, fit score 0-100, reasons
5. **pipeline**: company_id, opportunity_id, status (Interested, Pending, Bidding, Won, Lost, Archived, Deleted), notes, dates

## Screens
1. Profile
2. Today's Matches (ranked for the profile)
3. All New Postings
4. Search (keywords, scored against the profile)
5. Posting detail (SAM.gov link, key facts, AI summary)
6. Pipeline dashboard

## Build order
1. Pull real postings from SAM.gov into SQLite  <- start here
2. Company profile form
3. Scoring + Today's Matches
4. All postings, search, detail page
5. Pipeline dashboard
6. AI summaries
7. Daily automatic pull, then hosting online
