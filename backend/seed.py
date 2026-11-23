"""Post 30 realistic sample leads to the running API (POST /leads).

Run from the backend folder (API + worker must be running):  python seed.py
"""

import time

import httpx

# 127.0.0.1, not "localhost": on Windows "localhost" tries IPv6 (::1) first, uvicorn listens on
# IPv4 only, and the failed IPv6 attempt adds ~2 seconds to EVERY request.
API_URL = "http://127.0.0.1:8000"

# (name, company, source, last_activity, visits, seconds_on_site, pages_per_visit, message)
LEADS = [
    # --- pricing
    ("Priya Sharma", "Nimbus Logistics", "Google", "Email Opened", 5, 1420, 3.0,
     "Hi, how much does the Pro plan cost per user? Is there a discount if we pay yearly?"),
    ("Arjun Mehta", "UrbanNest Realty", "Organic Search", "Page Visited on Website", 3, 610, 2.5,
     "What's the difference in price between Starter and Pro?"),
    ("Sneha Iyer", "BrightPath Tutors", "Reference", "SMS Sent", 6, 1630, 4.0,
     "We are an education company. Do you offer any discount for education institutions?"),
    ("Rahul Verma", "Kite Payments", "Direct Traffic", "Email Link Clicked", 4, 980, 2.0,
     "How many contacts can we store on the Starter plan, and what does it cost?"),
    ("Fatima Khan", "GreenLeaf Foods", "Google", "Form Submitted on Website", 7, 1810, 3.5,
     "What does the Enterprise plan include and is there a minimum number of users?"),
    ("Vikram Rao", "Orbit Analytics", "Referral Sites", "Email Opened", 2, 350, 2.0,
     "Do you charge per user or a flat fee? Need pricing for a team of sales reps."),
    ("Ananya Gupta", "Pixel Forge Studio", "Welingak Website", "SMS Sent", 5, 1500, 3.0,
     "Can we pay by UPI for the annual plan?"),
    # --- demo requests
    ("Karan Malhotra", "SwiftCart", "Google", "SMS Sent", 8, 1950, 4.5,
     "I'd like to book a live demo for my sales team next week."),
    ("Meera Nair", "CloudKitchen Co", "Reference", "Had a Phone Conversation", 6, 1700, 3.0,
     "Can someone walk us through AI lead scoring and email sequences on a call?"),
    ("Rohan Desai", "TerraBuild Infra", "Direct Traffic", "Email Opened", 3, 820, 2.0,
     "Please schedule a demo. We are evaluating CRMs this month."),
    ("Divya Pillai", "MediCare Plus", "Organic Search", "Form Submitted on Website", 4, 1100, 2.5,
     "Is there a free trial? We'd like to try before talking to sales."),
    ("Siddharth Jain", "LoopWorks", "Olark Chat", "Olark Chat Conversation", 2, 420, 1.5,
     "Can I get a quick demo of the mobile app?"),
    ("Neha Kapoor", "FinEdge Advisors", "Google", "Email Link Clicked", 5, 1300, 3.0,
     "We need SSO and audit logs. Can we see a demo of the Enterprise features?"),
    # --- support / product questions
    ("Aditya Kulkarni", "BlueOcean Travels", "Direct Traffic", "Page Visited on Website", 9, 2000, 5.0,
     "Our Gmail sync stopped logging emails on contact timelines since yesterday. How do I fix it?"),
    ("Pooja Reddy", "Spice Route Exports", "Organic Search", "Email Opened", 4, 760, 2.0,
     "How do I import 30,000 contacts from an Excel file?"),
    ("Manish Tiwari", "QuickFix Services", "Google", "Email Opened", 3, 540, 2.0,
     "Can we migrate our data from HubSpot without losing notes?"),
    ("Kavya Menon", "Aurora Health", "Reference", "SMS Sent", 5, 1200, 3.0,
     "Where is our customer data stored? We need it to stay in India for compliance."),
    ("Harsh Agarwal", "Stackly", "Referral Sites", "Email Link Clicked", 6, 1400, 3.5,
     "Does LeadFlow integrate with Slack and Razorpay?"),
    ("Ishita Bose", "Craftory", "Google", "Page Visited on Website", 2, 300, 1.0,
     "Is my data encrypted and do you have SOC 2?"),
    # --- vague / mixed
    ("Nikhil Saxena", "Delta Motors", "Olark Chat", "Olark Chat Conversation", 1, 90, 1.0,
     "Just browsing for now, maybe later."),
    ("Ritika Chawla", None, "Facebook", "Email Opened", 1, 60, 1.0,
     "Saw your ad. What is LeadFlow?"),
    ("Gaurav Bhatia", "Peak Fitness", "Google", "Converted to Lead", 4, 900, 2.0,
     "Do you support Hindi for customer support?"),
    ("Tanvi Joshi", "Bloom Florists", "Olark Chat", "Email Bounced", 0, 0, 0.0,
     "What happens if we go over our contact limit?"),
    # --- not interested
    ("Amit Shah", "Zenith Corp", "Direct Traffic", "Unsubscribed", 1, 40, 1.0,
     "Please remove me from your mailing list. Not interested."),
    ("Lakshmi Narayan", "Coastal Traders", "Google", "Email Opened", 2, 150, 1.0,
     "We already signed with another CRM, thanks."),
    ("Sanjay Pandey", "Metro Logistics", "Olark Chat", "Unreachable", 0, 0, 0.0,
     "Stop emailing me."),
    # --- spam
    ("SEO Experts", "RankBoost Agency", "Google", "Email Opened", 1, 20, 1.0,
     "We can get your website to #1 on Google in 7 days! Reply for our special offer."),
    ("Crypto Deals", None, "Social Media", "Email Bounced", 0, 0, 0.0,
     "Earn 500% returns with our new crypto token, limited time!!!"),
    ("asdf", None, "Olark Chat", "Email Bounced", 0, 0, 0.0,
     "asdkjh qwe zzz test test"),
    ("Cheap Followers", "InstaGrowth", "Facebook", "Email Opened", 1, 15, 1.0,
     "Buy 10,000 Instagram followers for your brand at the lowest price."),
]


def main() -> None:
    timings_ms = []
    for name, company, source, activity, visits, seconds, ppv, message in LEADS:
        email = name.lower().replace(" ", ".") + "@example.com"
        payload = {
            "name": name, "email": email, "company": company, "source": source,
            "last_activity": activity, "total_visits": visits, "time_on_site": seconds,
            "pages_per_visit": ppv, "message": message,
        }
        start = time.perf_counter()
        response = httpx.post(f"{API_URL}/leads", json=payload, timeout=10)
        ms = (time.perf_counter() - start) * 1000
        timings_ms.append(ms)
        response.raise_for_status()
        print(f"{response.status_code}  lead {response.json()['id']:>3}  {ms:6.1f} ms  {name}")

    print(f"\nPosted {len(LEADS)} leads. POST /leads average: "
          f"{sum(timings_ms) / len(timings_ms):.1f} ms (max {max(timings_ms):.1f} ms)")
    print("The worker is now processing them in the background; watch GET /stats.")


if __name__ == "__main__":
    main()
