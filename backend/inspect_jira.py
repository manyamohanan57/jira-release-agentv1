
import os
import requests
from dotenv import load_dotenv
from requests.auth import HTTPBasicAuth

load_dotenv()

JIRA_URL = os.getenv("JIRA_URL", "").rstrip("/")
JIRA_EMAIL = os.getenv("JIRA_EMAIL")
JIRA_TOKEN = os.getenv("JIRA_API_TOKEN")
PROJECT_KEY = os.getenv("JIRA_PROJECT_KEY")

url = f"{JIRA_URL}/rest/api/3/issue/createmeta/{PROJECT_KEY}/issuetypes"

response = requests.get(
    url,
    auth=HTTPBasicAuth(JIRA_EMAIL, JIRA_TOKEN),
    headers={"Accept": "application/json"},
    timeout=30
)

print("HTTP Status:", response.status_code)

if response.status_code == 200:
    data = response.json()

    print("\nAvailable Jira issue types:\n")

    for issue_type in data.get("issueTypes", []):
        print(
            f"Name: {issue_type['name']} | "
            f"ID: {issue_type['id']}"
        )
else:
    print("Could not retrieve issue types.")
    print(response.text[:500])
