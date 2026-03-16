#!/usr/bin/env python3
"""
Retrieve specific Claude.ai projects using the claude.ai internal API.

Fetches the following projects (case-insensitive match):
    - Cadence
    - Seer
    - Kakanfo
    - Medicash API

Usage:
    Set your session key as an environment variable:
        export CLAUDE_SESSION_KEY="your-session-key"

    Then run:
        python retrieve_projects.py

How to get your session key:
    1. Log in to claude.ai in your browser
    2. Open Developer Tools (F12)
    3. Go to Application > Cookies > https://claude.ai
    4. Find the cookie named "sessionKey" and copy its value
"""

import json
import os
import sys

import requests


CLAUDE_API_BASE = "https://claude.ai/api"

# Projects to fetch (matched case-insensitively against project names)
TARGET_PROJECTS = {"cadence", "seer", "kakanfo", "medicash api"}


def get_session_key() -> str:
    key = os.environ.get("CLAUDE_SESSION_KEY")
    if not key:
        print("Error: CLAUDE_SESSION_KEY environment variable is not set.")
        print(__doc__)
        sys.exit(1)
    return key


def get_organization_id(session_key: str) -> str:
    """Retrieve the organization ID for the authenticated user."""
    headers = {
        "cookie": f"sessionKey={session_key}",
        "content-type": "application/json",
        "user-agent": "Mozilla/5.0",
    }

    response = requests.get(
        f"{CLAUDE_API_BASE}/organizations",
        headers=headers,
        timeout=30,
    )
    response.raise_for_status()

    orgs = response.json()
    if not orgs:
        raise ValueError("No organizations found for this account.")

    org_id = orgs[0]["uuid"]
    print(f"Organization: {orgs[0].get('name', 'Unknown')} (ID: {org_id})\n")
    return org_id


def retrieve_projects(session_key: str, org_id: str) -> list:
    """Retrieve all projects for the given organization."""
    headers = {
        "cookie": f"sessionKey={session_key}",
        "content-type": "application/json",
        "user-agent": "Mozilla/5.0",
    }

    response = requests.get(
        f"{CLAUDE_API_BASE}/organizations/{org_id}/projects",
        headers=headers,
        timeout=30,
    )
    response.raise_for_status()
    return response.json()


def filter_target_projects(projects: list) -> tuple[list, list]:
    """Split projects into matched targets and unmatched."""
    matched, missing_names = [], list(TARGET_PROJECTS)
    found_names = set()

    for project in projects:
        name = project.get("name", "")
        if name.lower() in TARGET_PROJECTS:
            matched.append(project)
            found_names.add(name.lower())

    not_found = sorted(TARGET_PROJECTS - found_names)
    return matched, not_found


def display_projects(projects: list) -> None:
    """Print projects in a readable format."""
    if not projects:
        print("No matching projects found.")
        return

    print(f"Found {len(projects)} matching project(s):\n")
    print("-" * 60)

    for i, project in enumerate(projects, 1):
        name = project.get("name", "Unnamed")
        project_id = project.get("uuid", "N/A")
        description = project.get("description", "")
        created_at = project.get("created_at", "")
        is_archived = project.get("is_archived", False)

        status = " [ARCHIVED]" if is_archived else ""
        print(f"{i}. {name}{status}")
        print(f"   ID:      {project_id}")
        if description:
            print(f"   Desc:    {description}")
        if created_at:
            print(f"   Created: {created_at}")
        print()


def main():
    session_key = get_session_key()

    try:
        print(f"Looking for projects: {', '.join(sorted(TARGET_PROJECTS))}\n")
        org_id = get_organization_id(session_key)
        all_projects = retrieve_projects(session_key, org_id)

        matched, not_found = filter_target_projects(all_projects)
        display_projects(matched)

        if not_found:
            print(f"Warning: {len(not_found)} project(s) not found: {', '.join(not_found)}")
            print("Check the name spelling or ensure the project exists in your account.\n")

        # Save matched projects to JSON
        output_file = "projects.json"
        with open(output_file, "w") as f:
            json.dump(matched, f, indent=2)
        print(f"Project data saved to {output_file}")

    except requests.HTTPError as e:
        print(f"HTTP error: {e.response.status_code} - {e.response.text}")
        sys.exit(1)
    except requests.RequestException as e:
        print(f"Request failed: {e}")
        sys.exit(1)
    except (KeyError, ValueError, json.JSONDecodeError) as e:
        print(f"Error parsing response: {e}")
        sys.exit(1)


if __name__ == "__main__":
    main()
