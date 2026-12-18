
import os
import requests
from dotenv import load_dotenv
from requests.auth import HTTPBasicAuth

load_dotenv()

jira_url = os.getenv("JIRA_URL", "").rstrip("/")
jira_email = os.getenv("JIRA_EMAIL")
jira_token = os.getenv("JIRA_API_TOKEN")

if not all([jira_url, jira_email, jira_token]):
    print("Missing Jira credentials in .env")
    raise SystemExit(1)

try:
    response = requests.get(
        f"{jira_url}/rest/api/3/myself",
        auth=HTTPBasicAuth(jira_email, jira_token),
        headers={"Accept": "application/json"},
        timeout=20
    )

    print("HTTP Status:", response.status_code)
    print("Content-Type:", response.headers.get("Content-Type"))
    print("Response preview:", response.text[:500])

    if response.status_code == 200:
        try:
            user = response.json()
            print("\nSUCCESS: Jira connection established!")
            print("Connected account:", user.get("displayName"))
        except ValueError:
            print("\nJira returned a non-JSON response. Check the URL or response.")
    else:
        print("\nJira connection failed. Check the status and response above.")

except requests.RequestException as error:
    print("Request error:", error)
