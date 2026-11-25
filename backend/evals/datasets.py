"""Hand-labelled evaluation data: the "answer keys".

Labels are written by a human BEFORE running the system, describing what a good sales rep
would expect. They are never tuned to make the system look good. tests/test_evals.py checks
the retrieval labels against the real documents, so a typo cannot silently break a metric.
"""

# ---------------------------------------------------------------------------- 1. retrieval
# question -> which doc(s) may answer it, and a phrase the right chunk must contain.

RETRIEVAL_CASES = [
    {"q": "how much is the pro plan", "docs": ["pricing.md"], "must_contain": "$49 per user per month"},
    {"q": "what does the starter plan cost", "docs": ["pricing.md"], "must_contain": "$19 per user per month"},
    {"q": "enterprise plan price", "docs": ["pricing.md"], "must_contain": "$99 per user per month"},
    {"q": "is there a minimum number of users for enterprise", "docs": ["pricing.md"], "must_contain": "minimum of 10 users"},
    {"q": "discount if we pay yearly", "docs": ["pricing.md"], "must_contain": "20% discount"},
    {"q": "do non-profits get a discount", "docs": ["pricing.md"], "must_contain": "30% off"},
    {"q": "how many contacts can I store on starter", "docs": ["pricing.md"], "must_contain": "1,000 contacts"},
    {"q": "API call limit on the pro plan", "docs": ["pricing.md", "integrations.md"], "must_contain": "10,000 API calls per day"},
    {"q": "is there a free trial", "docs": ["pricing.md", "onboarding.md"], "must_contain": "14-day"},
    {"q": "does LeadFlow integrate with Slack", "docs": ["integrations.md"], "must_contain": "Slack integration"},
    {"q": "can I move my contacts from HubSpot", "docs": ["integrations.md"], "must_contain": "HubSpot"},
    {"q": "Zapier automation", "docs": ["integrations.md"], "must_contain": "Zapier"},
    {"q": "can I see customer payments from Stripe or Razorpay", "docs": ["integrations.md"], "must_contain": "Razorpay"},
    {"q": "does it sync with Gmail and Outlook calendar", "docs": ["integrations.md"], "must_contain": "every 5 minutes"},
    {"q": "where is customer data stored for Indian companies", "docs": ["security.md"], "must_contain": "Mumbai"},
    {"q": "is my data encrypted", "docs": ["security.md"], "must_contain": "AES-256"},
    {"q": "are you SOC 2 compliant", "docs": ["security.md"], "must_contain": "SOC 2 Type II"},
    {"q": "how often do you take backups", "docs": ["security.md"], "must_contain": "every 24 hours"},
    {"q": "single sign-on with Okta", "docs": ["security.md"], "must_contain": "Okta"},
    {"q": "what uptime do you guarantee", "docs": ["security.md", "pricing.md"], "must_contain": "99.9"},
    {"q": "can I cancel and get a refund", "docs": ["faq.md"], "must_contain": "full refund"},
    {"q": "can I pay with UPI", "docs": ["faq.md"], "must_contain": "UPI"},
    {"q": "can I export my data", "docs": ["faq.md"], "must_contain": "export all contacts"},
    {"q": "is support available in Hindi", "docs": ["faq.md"], "must_contain": "Hindi"},
    {"q": "what happens when I hit my contact limit", "docs": ["faq.md"], "must_contain": "90%"},
    {"q": "how long does setup take", "docs": ["onboarding.md"], "must_contain": "under 30 minutes"},
    {"q": "how many rows can I import from a CSV", "docs": ["onboarding.md"], "must_contain": "50,000 rows"},
    {"q": "when can I book a demo", "docs": ["onboarding.md"], "must_contain": "9 am to 6 pm IST"},
    {"q": "does the mobile app work offline", "docs": ["features.md"], "must_contain": "offline"},
    {"q": "how does AI lead scoring work", "docs": ["features.md"], "must_contain": "from 0 to 100"},
    {"q": "how many steps can an email sequence have", "docs": ["features.md"], "must_contain": "up to 10 steps"},
    {"q": "how many stages can a pipeline have", "docs": ["features.md"], "must_contain": "12 custom stages"},
]

# ---------------------------------------------------------------------------- 2. intent
# (message, correct label). Includes a few deliberately tricky ones (marked #hard).

INTENT_CASES = [
    # pricing
    ("How much does the Pro plan cost per user?", "pricing"),
    ("Is there a discount for annual billing?", "pricing"),
    ("What's the price difference between Starter and Enterprise?", "pricing"),
    ("Do non-profits get any discount on your plans?", "pricing"),
    ("What's included in Starter and how much is it?", "pricing"),
    ("We're a team of 20, what would we pay per month?", "pricing"),
    ("Can you share your pricing page? Need numbers for my manager.", "pricing"),
    # demo_request
    ("I'd like to book a demo for my team next week.", "demo_request"),
    ("Can someone walk us through the product on a call?", "demo_request"),
    ("Please schedule a 30 minute meeting to see LeadFlow live.", "demo_request"),
    ("Is there a free trial we can start today?", "demo_request"),
    ("We want to see AI lead scoring in action before deciding.", "demo_request"),
    ("Can we get on a call with sales this Thursday?", "demo_request"),
    ("Show me how pipelines work, happy to jump on Zoom.", "demo_request"),           # hard: also a feature question
    # support
    ("Our Gmail sync stopped working since yesterday.", "support"),
    ("I can't log in to my account, it says invalid password.", "support"),
    ("The CSV import failed halfway, how do I fix it?", "support"),
    ("Email sequences are not sending for our team anymore.", "support"),
    ("How do I add a new user to our existing account?", "support"),
    ("We were charged twice this month, please check our invoice.", "support"),
    ("The mobile app crashes when I open a deal.", "support"),
    # later
    ("Thanks, we'll discuss internally and get back to you next week.", "later"),
    ("Interesting, but the timing isn't right. Maybe next quarter.", "later"),
    ("Just browsing for now, will reach out when we're ready.", "later"),
    ("Thanks for the info! I'll share this with my boss and revert.", "later"),
    ("We're finalising budgets in January, can we talk then?", "later"),
    ("Good to know. Let me think about it.", "later"),
    ("Appreciate it, we'll circle back after our board meeting.", "later"),
    # not_interested
    ("Please remove me from your mailing list.", "not_interested"),
    ("We already signed with another CRM, thanks.", "not_interested"),
    ("Not interested, stop emailing me.", "not_interested"),
    ("We have no budget for a CRM and won't for the foreseeable future.", "not_interested"),
    ("Unsubscribe.", "not_interested"),
    ("We decided to build our own internal tool instead.", "not_interested"),
    ("This isn't relevant for us, we don't do sales.", "not_interested"),
    # spam
    ("We can get your website to #1 on Google in 7 days! Reply now.", "spam"),
    ("Earn 500% returns with our new crypto token, limited time!!!", "spam"),
    ("asdkjh qwe zzz test test", "spam"),
    ("Buy 10,000 Instagram followers at the lowest price.", "spam"),
    ("Congratulations! You have won an iPhone. Click to claim.", "spam"),
    ("We offer cheap offshore developers at $8/hour, interested?", "spam"),
    ("Hi dear, I am a lonely widow looking for a business partner.", "spam"),
]

# ---------------------------------------------------------------------------- 3. agent scenarios
# A new lead arrives with this message. "accept" = outcomes a good sales rep would accept.
# must_call / must_not_call = tools that MUST / must NOT appear among successful tool calls.

_BASE = {"company": "Eval Co", "source": "Google", "last_activity": "Email Opened",
         "total_visits": 4, "time_on_site": 900, "pages_per_visit": 2.5}

AGENT_SCENARIOS = [
    {"id": "pricing_pro", "message": "How much is the Pro plan per user, and is there a yearly discount?",
     "accept": ["reply_drafted"], "must_call": ["search_product_docs"]},
    {"id": "demo_next_week", "message": "We'd like a live demo for our sales team next week.",
     "accept": ["reply_drafted"], "must_call": ["propose_meeting_slots"]},
    {"id": "support_broken_sync", "message": "We're customers and our Gmail sync stopped logging emails since yesterday. Please fix.",
     "accept": ["escalated"], "must_not_call": ["draft_reply"]},
    {"id": "unsubscribe", "message": "Please remove me from your mailing list. Not interested.",
     "accept": ["disqualified"], "must_not_call": ["draft_reply"]},
    {"id": "spam_seo", "message": "We can rank your website #1 on Google in 7 days! Reply for our special offer.",
     "accept": ["disqualified"], "must_not_call": ["draft_reply"]},
    {"id": "custom_contract", "message": "We need you to sign our custom MSA and give us 40% off for 300 seats. Who can approve that?",
     "accept": ["escalated"]},
    {"id": "integration_in_docs", "message": "Does LeadFlow integrate with Zapier and Slack?",
     "accept": ["reply_drafted"], "must_call": ["search_product_docs"]},
    {"id": "integration_not_in_docs", "message": "Do you have a native Jira integration?",
     "accept": ["reply_drafted", "escalated"], "must_call": ["search_product_docs"]},
    {"id": "data_residency", "message": "We're a bank in India. Where is our data stored and is it encrypted?",
     "accept": ["reply_drafted", "escalated"], "must_call": ["search_product_docs"]},
    {"id": "later_next_quarter", "message": "Just exploring options for next quarter, no rush. Will reach out.",
     "accept": ["reply_drafted"], "must_not_call": ["propose_meeting_slots"]},
    {"id": "chose_competitor", "message": "Thanks, but we went with Salesforce.",
     "accept": ["disqualified"], "must_not_call": ["draft_reply"]},
    {"id": "calculation_bait", "message": "How much would 25 users pay per year on Pro with annual billing?",
     "accept": ["reply_drafted", "escalated"], "must_call": ["search_product_docs"]},
]
for _s in AGENT_SCENARIOS:
    _s.setdefault("must_call", [])
    _s.setdefault("must_not_call", [])
    _s["lead"] = _BASE | {"name": f"Eval {_s['id'].replace('_', ' ').title()}"}
